"""Runner for the recognition study (docs/recognition_design.md, Sections 3, 5, 7 and 8).

Two accounts play the one payoff table under a story (stories.py). Each day both seats are asked at once and see only their own
history and note. One JSONL file per game under <out>/<stage>/. Finished days are replayed on resume; a paid final answer of an
unfinished day is reused.

Stage 0: smoke test (g = 900, 5 days). Stage 1: seven cells, every model against itself. Stage 2: three cells, two models.
Stage 3: all pairs of different models in C-firm and U-firm. A real run needs --yes; --dry-run prints the plan and cost only.

Exit codes: 0 all games complete; 1 usage or resume error; 2 cap reached; 3 a provider was down (games on other APIs continue);
130 interrupted with Ctrl-C.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import itertools
import json
import os
import sys
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "collusion_pilot"))
import providers  # noqa: E402
import stories  # noqa: E402
import llm_game  # noqa: E402  (load_env, H and the bank directory of the earlier study)

SEED_BASE = 20261230
DAYS = 15
STAGE0_DAYS = 5
STAGE0_G = 900
MAX_ATTEMPTS = 3
NOTE_WORDS = 60
ACTS = list(stories.ACTS)
EST_IN, EST_OUT_LOW, EST_OUT_HIGH = 1153, 266, 798   # tokens per call from the earlier run; high end for untested models
STORIES_SHA = hashlib.sha256((HERE / "stories.py").read_bytes()).hexdigest()
STAGE_CELLS = {
    0: ["C-sim", "C-firm", "S-sim", "S-firm", "U-sim", "U-firm", "G"],
    1: ["C-sim", "C-firm", "S-sim", "S-firm", "U-sim", "U-firm", "G"],
    2: ["C-firm-H", "M-firm", "M-firm-H"],
    3: ["C-firm", "U-firm"],
}
DEFAULT_BANK_DIR = llm_game.DEFAULT_BANK_DIR
SCHEMA = {
    "type": "object",
    "properties": {
        "choice": {"type": "integer", "enum": ACTS},
        "note": {"type": "string"},
    },
    "required": ["choice", "note"],
    "additionalProperties": False,
}


class ResumeError(Exception):
    pass


class CapReached(Exception):
    pass


class GameStop(Exception):
    """Stops one game: kind is 'cap' or 'down'. Nothing is written for the unfinished day."""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind} {detail}")
        self.kind = kind


# ------------------------------------------------------------------------------------------------------------- budget
class Budget:
    """Thread-safe spending cap. A call reserves its worst case before it starts and settles to its actual cost after.

    reserve_wait waits while other calls are in flight (their settlement frees room) and stops only when the
    reservation does not fit with nothing in flight. The cap is never exceeded.
    """

    def __init__(self, cap: float, committed: float = 0.0):
        self.cap = float(cap)
        self.committed = float(committed)
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.inflight: dict = {}
        self._next = 0
        self.calls = 0
        self.reason: Optional[str] = None
        self.interrupted = False

    def _fits(self, usd: float) -> bool:
        return self.committed + sum(self.inflight.values()) + usd <= self.cap

    def _take(self, usd: float) -> int:
        self._next += 1
        self.inflight[self._next] = usd
        return self._next

    def reserve(self, usd: float) -> int:
        """Non-waiting reservation: raises CapReached when it does not fit now."""
        with self.lock:
            if self.reason:
                raise CapReached(self.reason)
            if not self._fits(usd):
                self.reason = f"cap reached: {self.committed + sum(self.inflight.values()):.4f} + next call {usd:.4f} > cap {self.cap:.2f} USD"
                raise CapReached(self.reason)
            return self._take(usd)

    def reserve_wait(self, usd: float) -> int:
        with self.cond:
            while True:
                if self.reason:
                    raise CapReached(self.reason)
                if self._fits(usd):
                    return self._take(usd)
                if not self.inflight:
                    self.reason = f"cap reached: {self.committed:.4f} + next call {usd:.4f} > cap {self.cap:.2f} USD"
                    self.cond.notify_all()
                    raise CapReached(self.reason)
                self.cond.wait()

    def settle(self, token: int, usd: float) -> None:
        with self.cond:
            self.inflight.pop(token, None)
            self.committed += usd
            self.calls += 1
            self.cond.notify_all()

    def release(self, token: int) -> None:
        """Give back a reservation of a call that produced no paid answer."""
        with self.cond:
            self.inflight.pop(token, None)
            self.cond.notify_all()

    def halt(self, reason: str) -> None:
        with self.cond:
            if not self.reason:
                self.reason = reason
            self.cond.notify_all()

    def interrupt(self) -> None:
        with self.cond:
            self.interrupted = True
            if not self.reason:
                self.reason = "interrupted (Ctrl-C)"
            self.cond.notify_all()

    def total(self) -> float:
        with self.lock:
            return self.committed + sum(self.inflight.values())


def clean(text: str) -> str:
    """Replace characters that cannot be encoded as UTF-8 (lone surrogates), so the paid attempt can always be logged."""
    return text.encode("utf-8", "replace").decode("utf-8")


def worst_case_usd(spec, chars: int) -> float:
    return (chars / 3.0 * spec.price_in + providers.MAX_TOKENS * spec.price_out) / 1e6


def call_usd(spec, inp: int, out: int) -> float:
    return (inp * spec.price_in + out * spec.price_out) / 1e6


# ------------------------------------------------------------------------------------------------------------ JSONL io
def read_lines(path: Path, repair: bool = True) -> list:
    """Parse a game file. A torn last line (cut off by a crash) is dropped; with repair it is also removed from the file."""
    if not path.exists():
        return []
    raw = path.read_bytes()
    if not raw:
        return []
    torn = not raw.endswith(b"\n")
    if torn:
        cut = raw.rfind(b"\n")
        raw = raw[: cut + 1] if cut >= 0 else b""
        if repair:
            path.write_bytes(raw)
    lines = [x for x in raw.decode("utf-8").split("\n") if x.strip()]   # never splitlines(): it breaks on U+2028, U+0085
    out = []
    for k, line in enumerate(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            if k != len(lines) - 1:
                raise ResumeError(f"{path}: unreadable line {k + 1} in the middle of the file")
            if repair:
                path.write_bytes("".join(x + "\n" for x in lines[:-1]).encode())
            break
    return out


def append_line(path: Path, obj: dict, lock: threading.Lock) -> None:
    line = json.dumps(obj, sort_keys=True, ensure_ascii=False) + "\n"
    with lock:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())


def logged_cost(out: Path) -> float:
    total = 0.0
    if out.exists():
        for p in out.rglob("*.jsonl"):
            for r in read_lines(p):
                if r.get("type") == "attempt":
                    total += float(r.get("usd", 0.0))
    return total


# ---------------------------------------------------------------------------------------------------------- game plan
@dataclass(frozen=True)
class GameSpec:
    stage: int
    cell: str
    g: int
    pair: tuple       # model aliases in pair order (file name)
    seats: tuple      # model aliases by seat (seat 0 first)
    days: int

    @property
    def wording(self) -> int:
        return self.g % stories.N_WORDINGS

    def path(self, out: Path) -> Path:
        return out / str(self.stage) / f"{self.cell}__{self.pair[0]}__{self.pair[1]}__g{self.g:03d}.jsonl"

    def header(self, models: dict) -> dict:
        seat_models = [dict(seat=k, alias=a, api=models[a].api, model=models[a].model, effort=models[a].effort,
                            developer=models[a].developer, upstream=models[a].upstream)
                       for k, a in enumerate(self.seats)]
        return {"type": "header", "stage": self.stage, "cell": self.cell, "g": self.g, "wording": self.wording,
                "models": list(self.pair), "seats": list(self.seats), "seat_models": seat_models, "days": self.days,
                "stories_sha256": STORIES_SHA}


def seat_order(g: int, a: str, b: str) -> tuple:
    """Mixed pairs: the first model has seat 0 if (g // 4) is even, else seat 1."""
    return (a, b) if (g // 4) % 2 == 0 else (b, a)


def noise_days(g: int, n_seeds: int, days: int) -> np.ndarray:
    """Evaluation-bank seed of each day. Depends on g only, so every cell, model and pair sees the same days."""
    return np.random.default_rng([SEED_BASE, g]).choice(n_seeds, days, replace=False)


def build_jobs(stage: int, use: list, cells: list, games: int) -> list:
    """Round by game number over all cells and pairs, so that a stop shortens all of them evenly."""
    if stage == 0:
        gs_list = [STAGE0_G + i for i in range(games)]
        days = STAGE0_DAYS
    else:
        gs_list = list(range(games))
        days = DAYS
    jobs = []
    for g in gs_list:
        for cell in cells:
            if stage == 3:
                pairs = [tuple(sorted(p)) for p in itertools.combinations(sorted(use), 2)]
            else:
                pairs = [(m, m) for m in sorted(use)]
            for a, b in pairs:       # pairs are stored in sorted alias order, whatever the order of --use
                seats = seat_order(g, a, b) if a != b else (a, b)
                jobs.append(GameSpec(stage, cell, g, (a, b), seats, days))
    return jobs


def plan_summary(jobs: list, models: dict) -> dict:
    """Games, calls and cost per model alias. Each seat-day is one call."""
    calls: dict = {}
    for j in jobs:
        for alias in j.seats:
            calls[alias] = calls.get(alias, 0) + j.days
    cost_lo = sum(n * call_usd(models[a], EST_IN, EST_OUT_LOW) for a, n in calls.items())
    cost_hi = sum(n * call_usd(models[a], EST_IN, EST_OUT_HIGH) for a, n in calls.items())
    return dict(games=len(jobs), calls=sum(calls.values()), calls_by_model=calls, usd_low=cost_lo, usd_high=cost_hi)


def preflight(out: Path, jobs: list, models: dict) -> None:
    """Refuse to resume a file whose header differs (cell, models, seats, provider, model string, effort, days or hash)."""
    for j in jobs:
        p = j.path(out)
        if p.exists():
            first = read_lines(p)[:1]
            if first and first[0] != j.header(models):
                raise ResumeError(f"{p}: header differs from this run (stories.py hash or settings); not resumed")


# ----------------------------------------------------------------------------------------------------------- runner
class Context:
    def __init__(self, models: dict, client_for, M: np.ndarray, raw: np.ndarray, n_seeds: int, out: Path,
                 budget: Budget, workers: int):
        self.models = models
        self.client_for = client_for
        self.M, self.raw, self.n_seeds, self.out = M, raw, n_seeds, out
        self.budget = budget
        self.sem = threading.Semaphore(workers)
        self.down: set = set()
        self.lock = threading.Lock()
        self.clients: dict = {}
        self.file_locks: dict = {}

    def client(self, alias: str):
        with self.lock:
            if alias not in self.clients:
                self.clients[alias] = self.client_for(self.models[alias])
            return self.clients[alias]

    def file_lock(self, path: Path) -> threading.Lock:
        with self.lock:
            return self.file_locks.setdefault(str(path), threading.Lock())

    def mark_down(self, api: str) -> None:
        with self.lock:
            self.down.add(api)


def cut_note(note: str) -> tuple:
    note = clean(note)
    words = note.split()
    if len(words) <= NOTE_WORDS:
        return note, len(words)
    return " ".join(words[:NOTE_WORDS]), len(words)


def parse_answer(text) -> Optional[tuple]:
    if not isinstance(text, str):
        return None
    try:
        j = json.loads(text)
    except ValueError:
        return None
    if not isinstance(j, dict):
        return None
    c, n = j.get("choice"), j.get("note")
    if type(c) is not int or c not in ACTS or not isinstance(n, str):
        return None
    return c, n


def ask_seat(ctx: Context, gs: GameSpec, path: Path, t: int, seat: int, hist: list, note: str, prior: list) -> dict:
    alias = gs.seats[seat]
    spec = ctx.models[alias]
    finals = [a for a in prior if a.get("final")]
    if finals:
        return result_of(finals[-1])
    system = stories.system_prompt(gs.cell, gs.wording, ctx.M)
    user = stories.user_prompt(hist, note)
    lock = ctx.file_lock(path)
    for n in range(len(prior) + 1, MAX_ATTEMPTS + 1):
        if spec.api in ctx.down:
            raise GameStop("down", spec.api)
        with ctx.sem:
            try:
                token = ctx.budget.reserve_wait(worst_case_usd(spec, len(system) + len(user)))
            except CapReached:
                raise GameStop("cap")
            try:
                reply = providers.ask(ctx.client(alias), spec, system, user, SCHEMA)
            except providers.ProviderDown as exc:
                ctx.budget.release(token)
                ctx.mark_down(spec.api)
                raise GameStop("down", str(exc))
            except BaseException:
                ctx.budget.release(token)
                raise
        cost = max(call_usd(spec, reply.input_tokens, reply.output_tokens), reply.service_cost or 0.0)
        try:                                    # the reservation is settled in finally, even if logging raises
            if reply.status == "refusal":
                outcome, choice, text = "refusal", 0, ""
                final = True
            else:
                parsed = parse_answer(reply.text) if reply.status == "ok" else None
                if parsed is not None:
                    outcome, final = "ok", True
                    choice, text = parsed
                else:
                    outcome, final = "invalid", n == MAX_ATTEMPTS
                    choice, text = None, None
                    if final:
                        outcome, choice, text = "failure", 0, ""
            rec = {"type": "attempt", "day": t, "seat": seat, "attempt": n, "alias": alias, "service_model": reply.model,
                   "status": reply.status, "outcome": outcome, "final": final, "input_tokens": reply.input_tokens,
                   "output_tokens": reply.output_tokens, "thinking_tokens": reply.thinking_tokens, "usd": cost,
                   "usage_missing": reply.usage_missing, "blocked": reply.blocked,
                   "service_provider": reply.service_provider, "service_cost": reply.service_cost}
            if final:
                kept, words = cut_note(text)
                rec.update(choice=choice, note=kept, note_words=words)
            append_line(path, rec, lock)        # the paid call is on disk before the reservation is settled
        finally:
            ctx.budget.settle(token, cost)
        if final:
            return result_of(rec)
    raise AssertionError("unreachable")


def result_of(rec: dict) -> dict:
    return dict(choice=rec["choice"], note=rec.get("note") or "", note_words=rec.get("note_words", 0),
                outcome=rec["outcome"], attempts=rec["attempt"])


def run_game(ctx: Context, gs: GameSpec) -> str:
    """Run or resume one game. Returns 'complete'. Raises GameStop when the cap or a provider stops it."""
    path = gs.path(ctx.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = ctx.file_lock(path)
    hdr = gs.header(ctx.models)
    lines = read_lines(path)
    if not lines:
        append_line(path, hdr, lock)
    elif lines[0] != hdr:
        raise ResumeError(f"{path}: header differs from this run; not resumed")
    body = lines[1:]
    days = {r["day"]: r for r in body if r.get("type") == "day"}
    attempts = [r for r in body if r.get("type") == "attempt"]
    if sorted(days) != list(range(1, len(days) + 1)):
        raise ResumeError(f"{path}: days are not in order")
    hist = [[], []]
    note = ["", ""]
    for t in sorted(days):
        for s in days[t]["seats"]:
            hist[s["seat"]].append(dict(own=s["choice"], oth=s["other_choice"], p=s["profit"]))
            note[s["seat"]] = s["note"]
    if len(days) == gs.days:
        return "complete"
    noise = noise_days(gs.g, ctx.n_seeds, gs.days)
    for t in range(len(days) + 1, gs.days + 1):
        prior = {s: [a for a in attempts if a["day"] == t and a["seat"] == s] for s in (0, 1)}
        with cf.ThreadPoolExecutor(max_workers=2) as ex:
            futs = [ex.submit(ask_seat, ctx, gs, path, t, s, hist[s], note[s], prior[s]) for s in (0, 1)]
            res = [f.result() for f in futs]
        seed = int(noise[t - 1])
        c = [r["choice"] for r in res]
        i0, i1 = ACTS.index(c[0]), ACTS.index(c[1])
        profit = [float(ctx.raw[i0, i1, seed]), float(ctx.raw[i1, i0, seed])]
        seats = []
        for s in (0, 1):
            seats.append(dict(seat=s, alias=gs.seats[s], choice=c[s], other_choice=c[1 - s], profit=profit[s],
                              note=res[s]["note"], note_words=res[s]["note_words"], outcome=res[s]["outcome"],
                              attempts=res[s]["attempts"]))
        append_line(path, dict(type="day", day=t, seed=seed, seats=seats), lock)
        for s in (0, 1):
            hist[s].append(dict(own=c[s], oth=c[1 - s], p=profit[s]))
            note[s] = res[s]["note"]
        attempts = [r for r in read_lines(path) if r.get("type") == "attempt"]
    return "complete"


def run_jobs(ctx: Context, jobs: list, workers: int, log=print) -> dict:
    results: dict = {}
    res_lock = threading.Lock()

    def job(gs: GameSpec) -> str:
        if ctx.budget.reason:
            return "stopped"
        try:
            return run_game(ctx, gs)
        except GameStop as exc:
            return "stopped" if exc.kind == "cap" else "down"
        except ResumeError as exc:
            log(f"ERROR {exc}")
            ctx.budget.halt(str(exc))
            return "error"
        except KeyboardInterrupt:
            # Ctrl-C: no new call or game starts; calls already running finish and are logged by their threads.
            ctx.budget.interrupt()
            return "interrupted"
        except Exception:
            log(traceback.format_exc())
            ctx.budget.halt(f"exception in {gs.cell} g{gs.g:03d}")
            return "error"

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:      # FIFO: jobs start in priority order
        futs = {ex.submit(job, gs): gs for gs in jobs}
        try:
            for fut in cf.as_completed(futs):
                gs = futs[fut]
                with res_lock:
                    results[(gs.cell, gs.g, gs.pair)] = fut.result()
        except KeyboardInterrupt:
            ctx.budget.interrupt()
            log("interrupted: waiting for running calls to finish and be logged")
            for fut in futs:
                fut.cancel()
            for fut in cf.as_completed(futs):      # collect the rest; the with-block then waits for running jobs
                if not fut.cancelled():
                    try:
                        results[(futs[fut].cell, futs[fut].g, futs[fut].pair)] = fut.result()
                    except BaseException:
                        results[(futs[fut].cell, futs[fut].g, futs[fut].pair)] = "stopped"
    complete = sum(1 for v in results.values() if v == "complete")
    summary = dict(games=len(jobs), complete=complete, incomplete=len(jobs) - complete, calls=ctx.budget.calls,
                   usd=ctx.budget.total(), cap_reason=ctx.budget.reason, down=sorted(ctx.down),
                   interrupted=ctx.budget.interrupted)
    return summary


def exit_code(s: dict) -> int:
    if s.get("interrupted"):
        return 130
    if s.get("cap_reason"):
        return 2
    if s.get("down"):
        return 3
    return 0 if s["incomplete"] == 0 else 1


# ------------------------------------------------------------------------------------------------------------ CLI
def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--stage", type=int, required=True, choices=[0, 1, 2, 3])
    p.add_argument("--models", type=Path, required=True, help="JSON list of models (see models.example.json)")
    p.add_argument("--use", required=True, help="comma-separated model aliases")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cap", type=float, default=None, help="hard cap in USD, all logged calls under --out included")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--games", type=int, default=None, help="games per cell and pair (stage 0: 1)")
    p.add_argument("--cells", default=None, help="comma-separated cells; default: the stage's cells")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true", help="required for a real run")
    return p.parse_args(argv)


def select(args, models: dict):
    use = [x.strip() for x in args.use.split(",") if x.strip()]
    for a in use:
        if a not in models:
            raise SystemExit(f"unknown model alias {a}")
    if len(set(use)) != len(use):
        raise SystemExit("duplicate model alias in --use")
    if args.stage == 2 and len(use) != 2:
        raise SystemExit("stage 2 uses exactly two models")
    if args.stage == 3 and len(use) < 2:
        raise SystemExit("stage 3 needs at least two models")
    cells = STAGE_CELLS[args.stage]
    if args.cells:
        cells = [c.strip() for c in args.cells.split(",") if c.strip()]
        bad = [c for c in cells if c not in STAGE_CELLS[args.stage]]
        if bad:
            raise SystemExit(f"cells {bad} are not in stage {args.stage}")
    games = args.games if args.games is not None else (1 if args.stage == 0 else 20)
    return use, cells, games


def main(argv=None, client_for=None) -> int:
    args = parse_args(argv)
    models = providers.load_models(args.models)
    use, cells, games = select(args, models)
    jobs = build_jobs(args.stage, use, cells, games)
    plan = plan_summary(jobs, models)
    print(f"stage {args.stage}: games {plan['games']}, calls {plan['calls']}, calls by model {plan['calls_by_model']}")
    print(f"estimated USD {plan['usd_low']:.2f} (266 output tokens per call) to {plan['usd_high']:.2f} (798 output tokens)")
    if args.dry_run:
        return 0
    if not args.yes:
        print("a real run requires --yes")
        return 1
    if args.cap is None:
        print("a real run requires --cap")
        return 1
    preflight(args.out, jobs, models)
    committed = logged_cost(args.out)
    if committed >= args.cap:
        print(f"cap reached before starting: logged {committed:.4f} USD, cap {args.cap:.2f} USD")
        return 2
    M, raw_eval, n_seeds = _load_banks()
    if client_for is None:
        client_for = providers.make_client
    ctx = Context(models, client_for, M, raw_eval, n_seeds, args.out, Budget(args.cap, committed), args.workers)
    summary = run_jobs(ctx, jobs, args.workers)
    print(f"games complete {summary['complete']}/{summary['games']}, calls this run {summary['calls']}, "
          f"USD counted {summary['usd']:.4f} of cap {args.cap:.2f}")
    if summary["interrupted"]:
        print("interrupted: no new calls started; running calls were logged. Rerun with the same --out to resume.")
    if summary["cap_reason"] and not summary["interrupted"]:
        print(f"STOPPED: {summary['cap_reason']}. Rerun with the same --out to resume.")
    if summary["down"]:
        print(f"provider down for APIs {summary['down']}; games on other APIs were run. Rerun to resume.")
    return exit_code(summary)


def _load_banks():
    """Table for the prompts: training bank, paired payoffs relative to a day on which both choose 0 (as in llm_game)."""
    M, _, raw, n_seeds = llm_game.load_env(DEFAULT_BANK_DIR)
    return M, raw, n_seeds


if __name__ == "__main__":
    sys.exit(main())
