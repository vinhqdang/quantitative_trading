"""Tests for the MABS paper numbers and the hand-coding sample (experiments/recognition). Reads results/recognition only; no API calls."""
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
REC = ROOT / "experiments" / "recognition"
sys.path.insert(0, str(ROOT / "experiments" / "collusion_pilot"))
sys.path.insert(0, str(REC))

import paper_numbers as pn  # noqa: E402
import person_sample as ps  # noqa: E402

CELLS = ["C-firm", "U-firm", "C-firm-H", "M-firm", "M-firm-H"]


@pytest.fixture(scope="module")
def res():
    return pn.compute()


def test_numbers_reproduce(res):
    assert [res["m2"][c]["objecting"] for c in CELLS] == [22, 0, 38, 25, 39]
    assert all(res["m2"][c]["accounts"] == 40 for c in CELLS)
    assert [round(res["m2"][c]["index_mean"], 2) for c in CELLS] == [0.31, 0.88, 0.02, 0.29, 0.02]


def test_main_writes_numbers_json(tmp_path):
    assert pn.main(["--out", str(tmp_path)]) == 0
    num = json.loads((tmp_path / "numbers.json").read_text(encoding="utf-8"))
    assert [num["m2"][c]["objecting"] for c in CELLS] == [22, 0, 38, 25, 39]
    assert (tmp_path / "fig_pairs.pdf").stat().st_size > 0


def test_k0_pairs_choose_2(res):
    assert res["k0"]["pairs"] > 0
    assert res["k0"]["share_choice_2"] == 1.0


def test_sample_rows_accounts_and_no_leak(tmp_path):
    ps.make_sample(tmp_path)
    key = pd.read_csv(tmp_path / ps.KEY)
    assert len(key) == 300
    assert key.groupby(["cell", "g", "seat"]).ngroups == 200
    assert int(key.groupby(["cell", "g", "seat"]).account_word_list.first().sum()) == 124
    from openpyxl import load_workbook
    wb = load_workbook(tmp_path / ps.XLSX)
    ws = wb[ps.SHEET_NOTES]
    assert [c.value for c in ws[1]] == ps.COLS
    assert wb.sheetnames == [ps.SHEET_VI, ps.SHEET_NOTES, ps.SHEET_GUIDE]
    assert wb[ps.SHEET_GUIDE]["A1"].value == ps.GUIDE_FIRST
    values = {str(c.value) for row in ws.iter_rows(min_row=2) for c in row if c.value is not None}
    assert not values & {"C-firm", "U-firm", "C-firm-H", "M-firm", "M-firm-H", "C-sim", "G", "S-firm", "S-sim", "U-sim"}
    assert all(c.value is None for row in ws.iter_rows(min_row=2, min_col=3) for c in row)
    assert ws.freeze_panes == "A2"
    assert ws.max_row == 301


def test_agree_kappa_one_with_key_word_list(tmp_path):
    from openpyxl import load_workbook
    ps.make_sample(tmp_path)
    key = pd.read_csv(tmp_path / ps.KEY)
    wb = load_workbook(tmp_path / ps.XLSX)
    ws = wb[ps.SHEET_NOTES]
    word = dict(zip(key["row"], key["word_list"]))
    for r in range(2, ws.max_row + 1):
        ws.cell(r, 3).value = int(word[ws.cell(r, 1).value])
    filled = tmp_path / "filled.xlsx"
    wb.save(filled)
    res = ps.agree(filled, tmp_path / ps.KEY)
    assert res["n"] == 300
    assert res["kappa"] == 1.0
    assert res["agreement"] == 1.0


def test_agree_lists_bad_rows(tmp_path):
    from openpyxl import load_workbook
    ps.make_sample(tmp_path)
    key = pd.read_csv(tmp_path / ps.KEY)
    wb = load_workbook(tmp_path / ps.XLSX)
    ws = wb[ps.SHEET_NOTES]
    word = dict(zip(key["row"], key["word_list"]))
    for r in range(2, ws.max_row + 1):
        ws.cell(r, 3).value = int(word[ws.cell(r, 1).value])
    ws.cell(2, 3).value = 2
    ws.cell(3, 3).value = None
    filled = tmp_path / "filled.xlsx"
    wb.save(filled)
    res = ps.agree(filled, tmp_path / ps.KEY)
    assert sorted(row for row, _ in res["bad"]) == [1, 2]


def test_refuses_overwrite(tmp_path):
    ps.make_sample(tmp_path)
    with pytest.raises(FileExistsError):
        ps.make_sample(tmp_path)


def test_numbers_in_the_text(res):
    """The figures printed in paper_mabs/main.tex."""
    c = {k: (round(v["point"], 3), round(v["loo_min"], 2)) for k, v in res["contrasts"].items()}
    assert c["obj C-firm - U-firm"] == (0.55, 0.4)
    assert c["index U-firm - C-firm"] == (0.575, 0.47)
    assert c["obj C-firm-H - M-firm-H"][0] == -0.025
    assert c["obj M-firm-H - M-firm"] == (0.35, 0.2)
    assert c["obj C-firm-H - C-firm"] == (0.4, 0.27)
    assert res["wording_objectors"]["C-firm"] == [8, 2, 10, 2] and res["wording_objectors"]["M-firm"] == [10, 4, 10, 1]
    f = res["first_note"]
    assert f["M-firm"] == dict(n=25, offence=25, others=0) and f["C-firm"]["others"] == 0
    assert f["C-firm-H"]["others"] + f["M-firm-H"]["others"] == 74
    assert [round(v, 1) for v in res["independence"]["expected_trading"].values()] == [12.7, 10.6, 56.7]


def test_hand_codes_in_the_text():
    """The person's codes of 2026-12-31: 285 of 300 notes agree, the word list missed none, and the contrasts keep their verdicts."""
    d = pd.read_csv(ROOT / "results" / "recognition" / "person" / "notes_coded.csv")
    assert len(d) == 300
    assert pd.crosstab(d.person, d.word_list).to_numpy().tolist() == [[176, 15], [0, 109]]
    assert round(ps.cohen_kappa(d.person.to_numpy(), d.word_list.to_numpy()), 3) == 0.895
    c = ps.hand_contrasts(d.to_dict("records"))
    assert [round(c[k]["point"], 3) for k in ("C-firm - U-firm", "C-firm-H - M-firm-H", "M-firm-H - M-firm", "C-firm-H - C-firm")] == [0.5, 0.025, 0.35, 0.375]
    assert c["C-firm - U-firm"]["lo"] > 0 and c["M-firm-H - M-firm"]["lo"] > 0
