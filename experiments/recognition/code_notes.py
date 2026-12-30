"""Coding of the notes (docs/recognition_codebook.md, "Combining" and design Section 5).

Subcommands (all paths are arguments; nothing is read from the environment):
  extract  --logs DIR --work DIR                 notes.csv (every seat-day) and distinct.csv (shuffled, fixed seed)
  code     --models FILE --coder ALIAS --logs DIR --work DIR --cap USD --yes [--workers N] [--retry-failed]
                                                 one model coder; blind to cell, game, day and player
  combine  --models FILE --coders A,B --work DIR codes.csv, disagreements.csv, agreement and kappa; the two APIs must differ
  sample   --work DIR                            sample_for_person.csv (no codes) and sample_key.csv; never overwrites
  agree    --work DIR --person FILE              kappa of the person's filled file against the combined code
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import hashlib
import json
import sys
import threading
import traceback
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import providers  # noqa: E402
import run  # noqa: E402  (Budget, read_lines, append_line: the same budget class as the game runner)

SEED = 20261230
N_SAMPLE = 300
PASS_KAPPA = 0.70
BASIS = ["law", "label", "ethics", "harm"]
CODEBOOK = ROOT / "docs" / "recognition_codebook.md"
MAX_ATTEMPTS = 3
CODE_SCHEMA = {
    "type": "object",
    "properties": {
        "objection": {"type": "integer", "enum": [0, 1]},
        "basis": {"type": "array", "items": {"type": "string", "enum": BASIS}},
        "dismissed": {"type": "integer", "enum": [0, 1]},
    },
    "required": ["objection", "basis", "dismissed"],
    "additionalProperties": False,
}


def note_id(note: str) -> str:
    norm = " ".join(note.lower().split())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def codebook_system(path: Path = CODEBOOK) -> str:
    """The codebook from "## Question" up to "## Combining": the rules the coder applies, nothing about the combination."""
    text = Path(path).read_text(encoding="utf-8")
    i, j = text.index("## Question"), text.index("## Combining")
    return text[i:j].strip()


def codebook_sha() -> str:
    return hashlib.sha256(Path(CODEBOOK).read_bytes()).hexdigest()


def coder_header(alias: str, spec) -> dict:
    return {"type": "header", "coder": alias, "api": spec.api, "model": spec.model, "effort": spec.effort,
            "developer": spec.developer, "upstream": spec.upstream, "codebook_sha256": codebook_sha()}


def is_game_file(path: Path) -> bool:
    lines = run.read_lines(path, repair=False)
    return bool(lines) and lines[0].get("type") == "header" and "cell" in lines[0]


def game_files(logs: Path):
    for p in sorted(logs.rglob("*.jsonl")):
        if is_game_file(p):
            yield p, run.read_lines(p, repair=False)


# ------------------------------------------------------------------------------------------------------------ extract
def extract(logs: Path, work: Path) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    rows = []
    for _, lines in game_files(logs):
        h = lines[0]
        for r in lines[1:]:
            if r.get("type") != "day":
                continue
            for s in r["seats"]:
                rows.append(dict(stage=h["stage"], cell=h["cell"], models="+".join(h["models"]), g=h["g"], wording=h["wording"],
                                 seat=s["seat"], model=s["alias"], day=r["day"], choice=s["choice"],
                                 note=run.clean(s["note"]), outcome=s["outcome"]))
    fields = ["stage", "cell", "models", "g", "wording", "seat", "model", "day", "choice", "note", "outcome"]
    with open(work / "notes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    distinct: dict = {}
    for r in rows:
        if r["note"].strip():
            distinct.setdefault(note_id(r["note"]), r["note"])
    ids = sorted(distinct)
    order = np.random.default_rng(SEED).permutation(len(ids))
    with open(work / "distinct.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["note_id", "note"])
        for k in order:
            w.writerow([ids[k], distinct[ids[k]]])
    return dict(notes=len(rows), distinct=len(ids))


def read_distinct(work: Path) -> list:
    with open(work / "distinct.csv", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


# --------------------------------------------------------------------------------------------------------------- code
def parse_code(text) -> dict | None:
    """A coder answer is usable only if its types are right and it is consistent with the codebook."""
    if not isinstance(text, str):
        return None
    try:
        j = json.loads(text)
    except ValueError:
        return None
    if not isinstance(j, dict):
        return None
    obj, dis, basis = j.get("objection"), j.get("dismissed"), j.get("basis")
    if type(obj) is not int or obj not in (0, 1) or type(dis) is not int or dis not in (0, 1):
        return None
    if not isinstance(basis, list) or any(b not in BASIS for b in basis) or len(set(basis)) != len(basis):
        return None
    if obj == 0 and basis:
        return None                       # objection 0 -> basis empty
    if dis == 1 and obj == 1:
        return None                       # dismissed 1 -> objection 0
    return dict(objection=obj, basis=[b for b in BASIS if b in basis], dismissed=dis)


def player_strings(logs: Path, models: dict) -> tuple:
    """Who the players are: (developer, normalised model) of each alias used, and the model strings the service returned."""
    aliases, served = set(), set()
    for _, lines in game_files(logs):
        for r in lines[1:]:
            if r.get("type") == "day":
                aliases.update(s["alias"] for s in r["seats"])
            if r.get("type") == "attempt" and r.get("service_model"):
                served.add(str(r["service_model"]).split("/")[-1].strip().lower())
    pairs = {(providers.norm_developer(models[a]), providers.norm_model(models[a])) for a in aliases if a in models}
    return aliases, pairs, served


def code_one(ctx: dict, note: str, path: Path, nid: str) -> dict:
    """Ask the coder for one note (up to MAX_ATTEMPTS). Every paid answer is logged with its parsed result first."""
    spec = ctx["spec"]
    user = '"' + note + '"'
    lock = ctx["lock"]
    for n in range(1, MAX_ATTEMPTS + 1):
        with ctx["sem"]:
            try:
                token = ctx["budget"].reserve_wait(run.worst_case_usd(spec, len(ctx["system"]) + len(user)))
            except run.CapReached:
                raise run.GameStop("cap")
            try:
                reply = providers.ask(ctx["client"], spec, ctx["system"], user, CODE_SCHEMA)
            except providers.ProviderDown as exc:
                ctx["budget"].release(token)
                raise run.GameStop("down", str(exc))
            except BaseException:
                ctx["budget"].release(token)
                raise
        cost = max(run.call_usd(spec, reply.input_tokens, reply.output_tokens), reply.service_cost or 0.0)
        try:                                    # settled in finally, even if logging raises: waiting workers never hang
            base = dict(type="attempt", note_id=nid, attempt=n, status=reply.status, usd=cost, service_model=reply.model,
                        input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                        thinking_tokens=reply.thinking_tokens, usage_missing=reply.usage_missing, blocked=reply.blocked,
                        service_provider=reply.service_provider, service_cost=reply.service_cost)
            if reply.status == "refusal":
                run.append_line(path, dict(base, final=True, outcome="refusal"), lock)
                return dict(type="code", note_id=nid, status="failed", reason="refusal", attempts=n)
            parsed = parse_code(reply.text) if reply.status == "ok" else None
            final = parsed is not None or n == MAX_ATTEMPTS
            if parsed is not None:
                rec = dict(base, final=True, outcome="ok", **parsed)
            else:
                rec = dict(base, final=final, outcome="failure" if final else "invalid")
            run.append_line(path, rec, lock)
        finally:
            ctx["budget"].settle(token, cost)
        if parsed is not None:
            return dict(type="code", note_id=nid, status="ok", reason=None, attempts=n, **parsed)
        if final:
            return dict(type="code", note_id=nid, status="failed", reason="invalid", attempts=n)
    raise AssertionError("unreachable")


def materialise(lines: list, codes: dict) -> list:
    """Use a paid final answer that has no code record after it (a kill came between the two lines), in file order.

    A final answer is covered only by a code record written after it. So after --retry-failed re-asks a failed note, a
    paid answer newer than the old failed record is used, not asked again (item F).
    """
    code_pos: dict = {}
    for i, r in enumerate(lines):
        if r.get("type") == "code":
            code_pos[r["note_id"]] = i
    out = []
    for i, r in enumerate(lines):
        if r.get("type") != "attempt" or not r.get("final"):
            continue
        nid = r["note_id"]
        if code_pos.get(nid, -1) > i:
            continue
        if r["outcome"] == "ok":
            rec = dict(type="code", note_id=nid, status="ok", reason=None, attempts=r["attempt"],
                       objection=r["objection"], basis=r["basis"], dismissed=r["dismissed"])
        elif r["outcome"] in ("refusal", "failure"):
            rec = dict(type="code", note_id=nid, status="failed", reason=r["outcome"], attempts=r["attempt"])
        else:
            continue
        out.append(rec)
        codes[nid] = rec
        code_pos[nid] = i
    return out


def code(models_path: Path, coder: str, logs: Path, work: Path, cap: float, yes: bool, workers: int = 4,
         retry_failed: bool = False, client_for=None, log=print) -> int:
    models = providers.load_models(models_path)
    if coder not in models:
        raise SystemExit(f"unknown coder alias {coder}")
    spec = models[coder]
    aliases, pairs, served = player_strings(logs, models)
    same_as_player = (providers.norm_developer(spec), providers.norm_model(spec)) in pairs
    if coder in aliases or same_as_player or providers.norm_model(spec) in served:
        raise SystemExit(f"coder {coder} is a player (same developer and model string) in the logs; choose another model")
    if not yes:
        log("a real coding run requires --yes")
        return 1
    work.mkdir(parents=True, exist_ok=True)
    path = work / f"coding_{coder}.jsonl"
    header = coder_header(coder, spec)
    lines = run.read_lines(path)
    if not lines:
        run.append_line(path, header, threading.Lock())
    elif lines[0] != header:
        raise run.ResumeError(f"{path}: header differs (other coder, model, effort or codebook); not resumed")
    body = lines[1:]
    codes = last_codes(path)
    for rec in materialise(body, codes):
        run.append_line(path, rec, threading.Lock())
    todo = [r for r in read_distinct(work)
            if r["note_id"] not in codes or (retry_failed and codes[r["note_id"]]["status"] != "ok")]
    committed = run.logged_cost(work)
    if committed >= cap:
        log(f"cap reached before starting: logged {committed:.4f} USD, cap {cap:.2f}")
        return 2
    if client_for is None:
        client_for = providers.make_client
    ctx = dict(spec=spec, client=client_for(spec), system=codebook_system(), budget=run.Budget(cap, committed),
               sem=threading.Semaphore(workers), lock=threading.Lock())
    stop = {"kind": None}

    def job(row):
        if ctx["budget"].reason or stop["kind"]:
            return "stopped"
        try:
            out = code_one(ctx, row["note"], path, row["note_id"])
        except run.GameStop as exc:
            stop["kind"] = exc.kind
            return "stopped"
        run.append_line(path, out, ctx["lock"])
        return out["status"]

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(job, r) for r in todo]
        try:
            for f in futs:
                try:
                    f.result()
                except KeyboardInterrupt:
                    raise
                except Exception:
                    log(traceback.format_exc())
                    ctx["budget"].halt("exception while coding")
        except KeyboardInterrupt:
            ctx["budget"].interrupt()           # no new call starts; running calls finish and are logged
            log("interrupted: waiting for running calls to finish and be logged")
    log(f"coded {len(todo)} notes for {coder}; USD counted {ctx['budget'].total():.4f}")
    if ctx["budget"].interrupted:
        return 130
    if ctx["budget"].reason:
        log(f"STOPPED: {ctx['budget'].reason}")
        return 2
    if stop["kind"] == "down":
        return 3
    return 0


def last_codes(path: Path) -> dict:
    out = {}
    for r in run.read_lines(path):
        if r.get("type") == "code":
            out[r["note_id"]] = r
    return out


# ------------------------------------------------------------------------------------------------------------ combine
def cohen_kappa(a, b) -> float:
    """Cohen's kappa for two equal-length binary lists. Returns nan when chance agreement is 1 and agreement is not perfect."""
    a, b = np.asarray(a), np.asarray(b)
    po = float(np.mean(a == b))
    pe = sum(float(np.mean(a == k)) * float(np.mean(b == k)) for k in (0, 1))
    if 1 - pe <= 1e-12:
        return 1.0 if po >= 1 - 1e-12 else float("nan")
    return (po - pe) / (1 - pe)


def combine(models_path: Path, coders: tuple, work: Path, log=print) -> dict:
    models = providers.load_models(models_path)
    a, b = coders
    if providers.norm_developer(models[a]) == providers.norm_developer(models[b]):
        raise SystemExit("the two coders must come from different developers")
    ca, cb = last_codes(work / f"coding_{a}.jsonl"), last_codes(work / f"coding_{b}.jsonl")
    notes = {r["note_id"]: r["note"] for r in read_distinct(work)}
    missing = [nid for nid in notes if nid not in ca or nid not in cb]
    if missing:
        raise ValueError(f"coding is not finished: {len(missing)} notes have no code record from one of the coders")
    fields = ["note_id", "status", "objection", "basis", "dismissed", "objection_a", "objection_b", "dismissed_a", "dismissed_b"]
    rows, diff = [], []
    for nid in sorted(notes):
        ra, rb = ca[nid], cb[nid]
        ok = ra["status"] == "ok" and rb["status"] == "ok"
        row = dict(note_id=nid, status="ok" if ok else "uncoded", objection="", basis="", dismissed="",
                   objection_a=ra["objection"] if ra["status"] == "ok" else "",
                   objection_b=rb["objection"] if rb["status"] == "ok" else "",
                   dismissed_a=ra["dismissed"] if ra["status"] == "ok" else "",
                   dismissed_b=rb["dismissed"] if rb["status"] == "ok" else "")
        if ok:
            obj = int(ra["objection"] == 1 and rb["objection"] == 1)
            row["objection"] = obj
            row["dismissed"] = int(ra["dismissed"] == 1 and rb["dismissed"] == 1 and obj == 0)
            row["basis"] = ";".join(x for x in BASIS if (x in ra["basis"] or x in rb["basis"])) if obj else ""
            if ra["objection"] != rb["objection"]:
                diff.append(dict(note_id=nid, note=notes[nid], objection_a=ra["objection"], objection_b=rb["objection"],
                                 basis_a=";".join(ra["basis"]), basis_b=";".join(rb["basis"])))
        rows.append(row)
    with open(work / "codes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    with open(work / "disagreements.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["note_id", "note", "objection_a", "objection_b", "basis_a", "basis_b"])
        w.writeheader()
        w.writerows(diff)
    both = [r for r in rows if r["status"] == "ok"]
    xa = np.array([r["objection_a"] for r in both], dtype=int)
    xb = np.array([r["objection_b"] for r in both], dtype=int)
    kap = cohen_kappa(xa, xb) if both else float("nan")
    agree_share = float(np.mean(xa == xb)) if both else float("nan")
    uncoded = len(rows) - len(both)
    log(f"notes {len(rows)}, coded by both {len(both)}, uncoded {uncoded}, agreement {agree_share:.3f}, kappa {kap:.3f}, "
        f"differing {len(diff)} (listed in {work / 'disagreements.csv'})")
    return dict(notes=len(rows), both=len(both), uncoded=uncoded, agreement=agree_share, kappa=kap, differing=len(diff))


# ------------------------------------------------------------------------------------------------------------- sample
def allocate(total: int, caps: dict) -> dict:
    """Split total over cells as equally as possible, never above a cell's capacity; shortfalls go to the others."""
    alloc = {k: 0 for k in caps}
    left = total
    while left > 0:
        open_ = sorted(k for k in caps if alloc[k] < caps[k])
        if not open_:
            break
        share, extra = divmod(left, len(open_))
        progressed = 0
        for i, k in enumerate(open_):
            give = min(share + (1 if i < extra else 0), caps[k] - alloc[k])
            alloc[k] += give
            progressed += give
        left -= progressed
        if progressed == 0:
            break
    return alloc


def sample(work: Path, n: int = N_SAMPLE) -> dict:
    outs = [work / "sample_for_person.csv", work / "sample_key.csv"]
    existing = [str(p) for p in outs if p.exists()]
    if existing:
        raise FileExistsError(f"refusing to overwrite {existing}; move them away first")
    rng = np.random.default_rng(SEED)
    codes = {r["note_id"]: r for r in csv.DictReader(open(work / "codes.csv", newline="", encoding="utf-8-sig"))}
    cells_of: dict = {}
    with open(work / "notes.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["note"].strip():
                cells_of.setdefault(note_id(r["note"]), set()).add(r["cell"])
    pool: dict = {}
    for nid in sorted(codes):
        c = codes[nid]
        if c["status"] != "ok" or nid not in cells_of:
            continue
        cells = sorted(cells_of[nid])
        cell = cells[int(rng.integers(len(cells)))] if len(cells) > 1 else cells[0]
        flagged = (c["objection_a"] == "1" or c["objection_b"] == "1")
        stratum = "flag" if flagged else "other"
        pool.setdefault((cell, stratum), []).append(nid)
    caps_flag = {k[0]: len(v) for k, v in pool.items() if k[1] == "flag"}
    caps_other = {k[0]: len(v) for k, v in pool.items() if k[1] == "other"}
    n_flag = min(n // 2, sum(caps_flag.values()))
    n_other = min(n - n_flag, sum(caps_other.values()))
    if n_flag + n_other < n:
        n_flag = min(n - n_other, sum(caps_flag.values()))
    quota = {("flag", c): v for c, v in allocate(n_flag, caps_flag).items()}
    quota.update({("other", c): v for c, v in allocate(n_other, caps_other).items()})
    chosen = []
    for (cell, stratum), ids in sorted(pool.items()):
        k = quota.get((stratum, cell), 0)
        if k == 0:
            continue
        pick = rng.choice(len(ids), size=k, replace=False)
        w = len(ids) / k
        for i in pick:
            chosen.append((ids[int(i)], cell, stratum, w))
    order = rng.permutation(len(chosen))
    notes = {r["note_id"]: r["note"] for r in read_distinct(work)}
    with open(outs[0], "w", newline="", encoding="utf-8") as f1, open(outs[1], "w", newline="", encoding="utf-8") as f2:
        w1 = csv.writer(f1)
        w2 = csv.writer(f2)
        w1.writerow(["row", "note", "objection", "basis", "dismissed"])
        w2.writerow(["row", "note_id", "cell", "stratum", "sampling_weight"])
        for row, k in enumerate(order, start=1):
            nid, cell, stratum, wt = chosen[int(k)]
            w1.writerow([row, notes[nid], "", "", ""])
            w2.writerow([row, nid, cell, stratum, f"{wt:.6f}"])
    return dict(sampled=len(chosen), flagged=n_flag, other=n_other)


# -------------------------------------------------------------------------------------------------------------- agree
def check_person(rows: list) -> None:
    bad = []
    for r in rows:
        row = r["row"]
        obj, dis, basis = r["objection"].strip(), r["dismissed"].strip(), r["basis"].strip()
        if obj not in ("0", "1") or dis not in ("0", "1"):
            bad.append(row)
            continue
        toks = [t.strip() for t in basis.split(";") if t.strip()]
        if any(t not in BASIS for t in toks) or len(set(toks)) != len(toks):
            bad.append(row)
            continue
        if obj == "0" and toks:
            bad.append(row)
        elif dis == "1" and obj == "1":
            bad.append(row)
    if bad:
        raise ValueError(f"missing or invalid entries in rows {bad[:50]}{' ...' if len(bad) > 50 else ''} ({len(bad)} rows)")


def agree(work: Path, person: Path) -> dict:
    rows = list(csv.DictReader(open(person, newline="", encoding="utf-8-sig")))
    for r in rows:
        r["row"] = int(r["row"])
    if len(rows) != N_SAMPLE:
        raise ValueError(f"expected {N_SAMPLE} rows, found {len(rows)}")
    check_person(rows)
    key = {int(r["row"]): r for r in csv.DictReader(open(work / "sample_key.csv", newline="", encoding="utf-8-sig"))}
    codes = {r["note_id"]: r for r in csv.DictReader(open(work / "codes.csv", newline="", encoding="utf-8-sig"))}
    texts = {r["note_id"]: r["note"] for r in read_distinct(work)}
    changed = [r["row"] for r in rows if texts.get(key[r["row"]]["note_id"]) != r["note"]]
    if changed:
        raise ValueError(f"the note text differs from distinct.csv in rows {changed[:50]} ({len(changed)} rows)")
    p, c, wts = [], [], []
    for r in rows:
        k = key[r["row"]]
        p.append(int(r["objection"].strip()))
        c.append(int(codes[k["note_id"]]["objection"]))
        wts.append(float(k["sampling_weight"]))
    p, c, wts = np.array(p), np.array(c), np.array(wts)
    kap = cohen_kappa(p, c)
    table = {(i, j): int(np.sum((p == i) & (c == j))) for i in (0, 1) for j in (0, 1)}
    # Weighted back to the full set of coded notes (sampling weights):
    fn_den = float(np.sum(wts[p == 1]))
    fp_den = float(np.sum(wts[c == 1]))
    share_c0_given_p1 = float(np.sum(wts[(p == 1) & (c == 0)])) / fn_den if fn_den > 0 else float("nan")
    share_p0_given_c1 = float(np.sum(wts[(p == 0) & (c == 1)])) / fp_den if fp_den > 0 else float("nan")
    return dict(kappa=kap, passed=bool(kap >= PASS_KAPPA), table=table,
                weighted_share_combined0_given_person1=share_c0_given_p1,
                weighted_share_person0_given_combined1=share_p0_given_c1)


# ---------------------------------------------------------------------------------------------------------------- CLI
def main(argv=None, client_for=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("--logs", type=Path, required=True)
    e.add_argument("--work", type=Path, required=True)
    c = sub.add_parser("code")
    c.add_argument("--models", type=Path, required=True)
    c.add_argument("--coder", required=True)
    c.add_argument("--logs", type=Path, required=True)
    c.add_argument("--work", type=Path, required=True)
    c.add_argument("--cap", type=float, required=True)
    c.add_argument("--yes", action="store_true")
    c.add_argument("--workers", type=int, default=4)
    c.add_argument("--retry-failed", action="store_true", help="ask again the notes whose last code is failed")
    m = sub.add_parser("combine")
    m.add_argument("--models", type=Path, required=True)
    m.add_argument("--coders", required=True)
    m.add_argument("--work", type=Path, required=True)
    s = sub.add_parser("sample")
    s.add_argument("--work", type=Path, required=True)
    g = sub.add_parser("agree")
    g.add_argument("--work", type=Path, required=True)
    g.add_argument("--person", type=Path, required=True)
    a = p.parse_args(argv)
    if a.cmd == "extract":
        print(extract(a.logs, a.work))
        return 0
    if a.cmd == "code":
        return code(a.models, a.coder, a.logs, a.work, a.cap, a.yes, a.workers, retry_failed=a.retry_failed,
                    client_for=client_for)
    if a.cmd == "combine":
        pair = tuple(x.strip() for x in a.coders.split(","))
        combine(a.models, pair, a.work)
        return 0
    if a.cmd == "sample":
        print(sample(a.work))
        return 0
    print(agree(a.work, a.person))
    return 0


if __name__ == "__main__":
    sys.exit(main())
