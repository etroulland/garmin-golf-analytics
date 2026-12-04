"""Performance by par (Par 3 / 4 / 5), GIR and Scrambling (gga-par)."""
from __future__ import annotations

import csv
import io
import json

import pytest

from garmin_golf_analytics import par_report

PARS_9 = {"1": 4, "2": 3, "3": 5, "4": 4, "5": 3, "6": 4, "7": 5, "8": 4, "9": 4}


def round_bundle(
    played_on: str,
    strokes_and_putts: list[tuple[int | None, int | None]],
    *,
    pars: dict[str, int] | None = None,
    start_hole: int = 1,
    sensor: bool = True,
    exclude: bool = False,
) -> dict:
    holes = []
    for offset, (strokes, putts) in enumerate(strokes_and_putts):
        holes.append({
            "number": start_hole + offset,
            "strokes": strokes,
            "putts": putts,
            "penalties": 0,
        })
    total = sum(s for s, _p in strokes_and_putts if s is not None)
    course = {"name": "Test Golf", "pars": PARS_9 if pars is None else pars}
    return {
        "scorecard": {
            "startTime": f"{played_on}T09:00:00.0",
            "strokes": total,
            "holes": holes,
            "excludeFromStats": exclude,
            "sensorOnPutter": sensor,
        },
        "course": course,
        "shots": {},
    }


def test_groups_by_par_and_computes_scoring_distribution():
    # Holes 1..9 with pars 4,3,5,4,3,4,5,4,4
    # Par 3s (holes 2, 5): strokes 3 (par), 5 (double) -> avg 4.0, +1.00/h, <=par 50%, 2+ 50%
    # Par 4s (holes 1,4,6,8,9): 3 (birdie), 4 (par), 5 (bogey), 5 (bogey), 6 (double)
    # Par 5s (holes 3, 7): 5 (par), 6 (bogey)
    data = round_bundle(
        "2026-05-01",
        [(3, 1), (3, 2), (5, 2), (4, 2), (5, 2), (5, 2), (6, 2), (5, 2), (6, 3)],
    )
    by_par = {row["par"]: row for row in par_report.par_profile([data])}
    assert sorted(by_par) == [3, 4, 5]

    p3 = by_par[3]
    assert p3["holes"] == 2
    assert p3["strokes_per_hole"] == pytest.approx(4.0)
    assert p3["to_par_per_hole"] == pytest.approx(1.0)
    assert (p3["birdie_or_better"], p3["pars"], p3["bogeys"], p3["double_or_worse"]) == (0, 1, 0, 1)
    assert p3["par_or_better_percent"] == pytest.approx(50.0)
    assert p3["double_plus_percent"] == pytest.approx(50.0)

    p4 = by_par[4]
    assert p4["holes"] == 5
    assert p4["strokes_per_hole"] == pytest.approx(4.6)
    assert p4["to_par_per_hole"] == pytest.approx(0.6)
    assert (p4["birdie_or_better"], p4["pars"], p4["bogeys"], p4["double_or_worse"]) == (1, 1, 2, 1)
    assert p4["par_or_better_percent"] == pytest.approx(40.0)
    assert p4["double_plus_percent"] == pytest.approx(20.0)


def test_gir_and_scrambling_with_measured_putts():
    # Par 3s (holes 2, 5):
    #   hole 2: 3 strokes, 2 putts -> 1 to green <= 1 -> GIR
    #   hole 5: 3 strokes, 1 putt  -> 2 to green > 1 -> missed GIR, par saved -> scramble
    # Par 4s (holes 1,4,6,8,9):
    #   hole 1: 4 strokes, 2 putts -> 2 <= 2 -> GIR
    #   hole 4: 3 strokes, 0 putts -> 3 > 2  -> chip-in birdie: missed GIR, scramble saved!
    #   hole 6: 2 strokes, 0 putts -> 2 <= 2 -> hole-out eagle: GIR!
    #   hole 8: 5 strokes, 2 putts -> 3 > 2  -> missed GIR, bogey: scramble failed
    #   hole 9: 5 strokes, 3 putts -> 2 <= 2 -> GIR (3-putt bogey)
    # Par 5s (holes 3, 7):
    #   hole 3: 5 strokes, 2 putts -> 3 <= 3 -> GIR
    #   hole 7: 5 strokes, 2 putts -> 3 <= 3 -> GIR (no missed GIR -> scramble_percent is None)
    data = round_bundle(
        "2026-05-01",
        [(4, 2), (3, 2), (5, 2), (3, 0), (3, 1), (2, 0), (5, 2), (5, 2), (5, 3)],
    )
    by_par = {row["par"]: row for row in par_report.par_profile([data])}

    assert by_par[3]["gir_hits"] == 1
    assert by_par[3]["gir_recorded"] == 2
    assert by_par[3]["gir_percent"] == pytest.approx(50.0)
    assert by_par[3]["scramble_saves"] == 1
    assert by_par[3]["scramble_opportunities"] == 1
    assert by_par[3]["scramble_percent"] == pytest.approx(100.0)

    assert by_par[4]["gir_hits"] == 3
    assert by_par[4]["gir_recorded"] == 5
    assert by_par[4]["gir_percent"] == pytest.approx(60.0)
    assert by_par[4]["scramble_saves"] == 1
    assert by_par[4]["scramble_opportunities"] == 2
    assert by_par[4]["scramble_percent"] == pytest.approx(50.0)

    assert by_par[5]["gir_hits"] == 2
    assert by_par[5]["gir_recorded"] == 2
    assert by_par[5]["gir_percent"] == pytest.approx(100.0)
    assert by_par[5]["scramble_opportunities"] == 0
    assert by_par[5]["scramble_percent"] is None


def test_constant_garmin_fill_putts_are_excluded_from_gir_and_scrambling():
    # All putts == 2 -> Garmin's default fill; GIR/Scrambling must stay None.
    data = round_bundle("2026-05-01", [(4, 2)] * 9, sensor=False)
    by_par = {row["par"]: row for row in par_report.par_profile([data])}
    assert by_par[4]["holes"] == 5
    assert by_par[4]["gir_recorded"] == 0
    assert by_par[4]["gir_unknown"] == 5
    assert by_par[4]["gir_percent"] is None
    assert by_par[4]["scramble_opportunities"] == 0
    assert by_par[4]["scramble_percent"] is None


def test_mixed_rounds_keep_all_holes_for_scoring_and_only_usable_putts_for_gir():
    measured = round_bundle(
        "2026-05-01",
        [(4, 2), (3, 1), (5, 2), (4, 2), (4, 2), (5, 2), (5, 2), (5, 3), (4, 1)],
    )
    unmeasured = round_bundle("2026-05-02", [(5, 2)] * 9, sensor=False)
    by_par = {row["par"]: row for row in par_report.par_profile([measured, unmeasured])}

    # Par 4 has 5 holes per round -> 10 holes total, only 5 with usable putts.
    p4 = by_par[4]
    assert p4["holes"] == 10
    assert p4["gir_recorded"] == 5
    assert p4["gir_unknown"] == 5
    assert p4["gir_percent"] == pytest.approx(60.0)


def test_invalid_or_missing_putts_on_one_hole_does_not_corrupt_the_round():
    # Putts vary overall (1, 2, 3), but hole 1 has putts=None and hole 4 has putts > strokes.
    data = round_bundle(
        "2026-05-01",
        [(4, None), (3, 1), (5, 2), (4, 6), (3, 2), (4, 2), (5, 3), (4, 1), (4, 2)],
    )
    by_par = {row["par"]: row for row in par_report.par_profile([data])}
    assert by_par[4]["holes"] == 5
    assert by_par[4]["gir_recorded"] == 3
    assert by_par[4]["gir_unknown"] == 2


def test_back_nine_joins_par_on_hole_number():
    back_pars = {str(n): 3 for n in range(10, 19)}
    back_pars["10"] = 5
    data = round_bundle(
        "2026-05-01",
        [(5, 2)] + [(3, 1)] * 8,
        pars=back_pars,
        start_hole=10,
    )
    by_par = {row["par"]: row for row in par_report.par_profile([data])}
    assert by_par[5]["holes"] == 1
    assert by_par[3]["holes"] == 8


def test_report_flags_low_sample_and_unknown_notes():
    data = round_bundle(
        "2026-05-01",
        [(4, 2)] * 9,
        sensor=False,
    )
    records = par_report.par_profile([data])
    lines = par_report.report(records, min_sample=5, unknown_par_holes=3)
    text = "\n".join(lines)
    assert "(low n)" in text
    assert "without usable putt data" in text
    assert "3 holes without par data were skipped" in text


def test_main_text_json_csv_and_exit_codes(tmp_path, capsys):
    assert par_report.main([str(tmp_path / "missing")]) == 2
    assert par_report.main([str(tmp_path)]) == 1

    # Round without pars -> exit 1
    no_pars = round_bundle("2026-05-01", [(4, 1)] * 9, pars={})
    (tmp_path / "round_2026-05-01_1.json").write_text(json.dumps(no_pars), encoding="utf-8")
    assert par_report.main([str(tmp_path)]) == 1
    assert "no hole with par data" in capsys.readouterr().err

    # Add a round with pars + an excluded round
    valid = round_bundle(
        "2026-05-02",
        [(4, 2), (3, 1), (5, 2), (4, 2), (3, 2), (5, 2), (6, 3), (4, 1), (4, 2)],
    )
    excluded = round_bundle("2026-05-03", [(4, 1)] * 9, exclude=True)
    (tmp_path / "round_2026-05-02_2.json").write_text(json.dumps(valid), encoding="utf-8")
    (tmp_path / "round_2026-05-03_3.json").write_text(json.dumps(excluded), encoding="utf-8")

    assert par_report.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Par 3" in out and "Par 4" in out and "Par 5" in out
    assert "Overall:" in out
    assert "9 holes without par data were skipped" in out

    assert par_report.main([str(tmp_path), "--format", "json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["par"] for row in rows] == [3, 4, 5]

    assert par_report.main([str(tmp_path), "--format", "csv", "--keep-excluded"]) == 0
    csv_rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert len(csv_rows) == 3
    # Excluded round had 5 par-4 holes; valid round had 5 par-4 holes (+ 9 holes with no par).
    par4_row = next(r for r in csv_rows if r["par"] == "4")
    assert par4_row["holes"] == "10"
