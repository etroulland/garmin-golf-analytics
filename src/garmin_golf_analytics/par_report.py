"""Performance by par (Par 3 / 4 / 5), Greens in Regulation and Scrambling.

An overall score over par hides where strokes actually leak: a player can play
Par 5s near even and give everything back on Par 3s, or hit greens and 3-putt,
or miss greens and fail to get up and down.

Every figure respects the package's data rules:
  * per-hole par comes from `course.pars` joined on the hole number; holes
    without par data are skipped and reported rather than guessed;
  * GIR (`strokes - putts <= par - 2`) and Scrambling (par or better after a
    missed GIR) are computed ONLY on holes with usable putt data (via
    `putt_status`), never on Garmin's constant fill of 2 putts per hole.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict

from . import output
from .round_report import DEFAULT_MIN_HOLES, putt_status
from .rounds_common import load_bundles, played_holes, select
from .scoring import hole_pars, is_gir, is_scramble

DESCRIPTION = "Scoring by par (Par 3 / 4 / 5), Greens in Regulation and Scrambling."

DEFAULT_MIN_SAMPLE = 5


def _valid_hole_putts(hole: dict, strokes: int, round_has_putts: bool) -> int | None:
    if not round_has_putts:
        return None
    putts = hole.get("putts")
    if not isinstance(putts, int) or isinstance(putts, bool):
        return None
    if putts < 0 or putts > strokes:
        return None
    return putts


def _collect_by_par(bundles: list[dict]) -> tuple[dict[int, list[tuple[int, int | None]]], int]:
    """Group `(strokes, usable_putts)` pairs by hole par, counting unknown-par holes."""
    by_par: dict[int, list[tuple[int, int | None]]] = defaultdict(list)
    unknown_par_holes = 0

    for bundle in bundles:
        holes = played_holes(bundle)
        if not holes:
            continue
        pars = hole_pars(bundle)
        round_putts, _label = putt_status(bundle, holes)
        round_has_putts = round_putts is not None

        for hole in holes:
            number = hole.get("number")
            par = pars.get(int(number)) if number is not None else None
            if par is None:
                unknown_par_holes += 1
                continue
            strokes = int(hole["strokes"])
            putts = _valid_hole_putts(hole, strokes, round_has_putts)
            by_par[par].append((strokes, putts))

    return by_par, unknown_par_holes


def par_profile(bundles: list[dict]) -> list[dict]:
    """One record per par (3, 4, 5, ...): scoring distribution, GIR and Scrambling."""
    by_par, _unknown = _collect_by_par(bundles)
    records = []
    for par in sorted(by_par):
        entries = by_par[par]
        n_holes = len(entries)
        strokes_list = [strokes for strokes, _putts in entries]

        birdie_or_better = sum(1 for strokes in strokes_list if strokes < par)
        pars_count = sum(1 for strokes in strokes_list if strokes == par)
        bogeys = sum(1 for strokes in strokes_list if strokes == par + 1)
        double_or_worse = sum(1 for strokes in strokes_list if strokes >= par + 2)

        gir_hits = 0
        gir_recorded = 0
        scramble_saves = 0
        scramble_opps = 0
        for strokes, putts in entries:
            if putts is None:
                continue
            gir_recorded += 1
            if is_gir(strokes, putts, par):
                gir_hits += 1
            else:
                scramble_opps += 1
                if is_scramble(strokes, putts, par):
                    scramble_saves += 1

        records.append({
            "par": par,
            "holes": n_holes,
            "strokes_per_hole": round(sum(strokes_list) / n_holes, 2),
            "to_par_per_hole": round(sum(strokes - par for strokes in strokes_list) / n_holes, 2),
            "birdie_or_better": birdie_or_better,
            "pars": pars_count,
            "bogeys": bogeys,
            "double_or_worse": double_or_worse,
            "par_or_better_percent": round(100 * (birdie_or_better + pars_count) / n_holes, 1),
            "double_plus_percent": round(100 * double_or_worse / n_holes, 1),
            "gir_hits": gir_hits,
            "gir_recorded": gir_recorded,
            "gir_unknown": n_holes - gir_recorded,
            "gir_percent": round(100 * gir_hits / gir_recorded, 1) if gir_recorded else None,
            "scramble_saves": scramble_saves,
            "scramble_opportunities": scramble_opps,
            "scramble_percent": round(100 * scramble_saves / scramble_opps, 1) if scramble_opps else None,
        })
    return records


def _ratio(num: int, den: int, recorded: bool = True) -> str:
    return f"{num}/{den}" if recorded else "-"


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}%"


def report(records: list[dict], min_sample: int, unknown_par_holes: int = 0) -> list[str]:
    lines = [f"{'par':6} {'holes':>5} {'stk/h':>6} {'par/h':>6} {'<=par%':>7} {'2+%':>6} "
             f"{'GIR':>7} {'GIR%':>6} {'Scram':>7} {'Scram%':>7}"]
    lines.append("-" * 72)

    total_holes = 0
    total_to_par = 0.0
    total_gir_hits = 0
    total_gir_recorded = 0
    total_gir_unknown = 0
    total_scram_saves = 0
    total_scram_opps = 0

    for record in records:
        holes = record["holes"]
        has_gir = record["gir_recorded"] > 0
        gir_ratio = _ratio(record["gir_hits"], record["gir_recorded"], has_gir)
        scram_ratio = _ratio(record["scramble_saves"], record["scramble_opportunities"], has_gir)
        flag = "  (low n)" if holes < min_sample else ""
        par_label = f"Par {record['par']}"
        lines.append(
            f"{par_label:6} {holes:5d} "
            f"{record['strokes_per_hole']:6.2f} {record['to_par_per_hole']:+6.2f} "
            f"{record['par_or_better_percent']:6.1f}% {record['double_plus_percent']:5.1f}% "
            f"{gir_ratio:>7} {_pct(record['gir_percent']):>6} "
            f"{scram_ratio:>7} {_pct(record['scramble_percent']):>7}{flag}"
        )
        total_holes += holes
        total_to_par += record["to_par_per_hole"] * holes
        total_gir_hits += record["gir_hits"]
        total_gir_recorded += record["gir_recorded"]
        total_gir_unknown += record["gir_unknown"]
        total_scram_saves += record["scramble_saves"]
        total_scram_opps += record["scramble_opportunities"]

    if total_holes:
        lines.append("-" * 72)
        overall_to_par = total_to_par / total_holes
        gir_text = (f"{total_gir_hits}/{total_gir_recorded} ({100 * total_gir_hits / total_gir_recorded:.1f}%)"
                    if total_gir_recorded else "-")
        scram_text = (f"{total_scram_saves}/{total_scram_opps} "
                      f"({100 * total_scram_saves / total_scram_opps:.1f}%)"
                      if total_scram_opps else "-")
        lines.append(f"Overall: {total_holes} holes, {overall_to_par:+.2f}/hole | GIR {gir_text} | Scram {scram_text}")

    lines.append("")
    lines.append("<=par% = birdie or par. 2+% = double bogey or worse. "
                 "GIR = green reached in <= par - 2 strokes. Scram = par or better after a missed GIR.")
    if total_gir_unknown:
        lines.append(f"{total_gir_unknown} holes without usable putt data are excluded from GIR and Scrambling.")
    if unknown_par_holes:
        lines.append(f"{unknown_par_holes} holes without par data were skipped.")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gga-par", description=DESCRIPTION)
    parser.add_argument("directory", nargs="?", default="rounds",
                        help="directory of round_*.json bundles (default: rounds)")
    parser.add_argument("--min-holes", type=int, default=DEFAULT_MIN_HOLES,
                        help=f"drop rounds with fewer played holes (default: {DEFAULT_MIN_HOLES})")
    parser.add_argument("--min-sample", type=int, default=DEFAULT_MIN_SAMPLE,
                        help=f"flag a par bucket under this many holes (default: {DEFAULT_MIN_SAMPLE})")
    parser.add_argument("--keep-excluded", action="store_true",
                        help="also use rounds Garmin flagged excludeFromStats")
    parser.add_argument("--format", choices=("text", "json", "csv"), default="text",
                        help="text for a person, json or csv for anything that will outlive the "
                             "glance (default: text); json/csv go to stdout alone")
    args = parser.parse_args(argv)

    if not os.path.isdir(args.directory):
        print(f"no such directory: {args.directory}", file=sys.stderr)
        return 2
    bundles = load_bundles(args.directory)
    if not bundles:
        print(f"no round_*.json in {args.directory}", file=sys.stderr)
        return 1

    selection = select(bundles, args.min_holes, keep_excluded=args.keep_excluded)
    kept = [bundle for bundle in selection.kept if played_holes(bundle)]
    records = par_profile(kept)
    if not records:
        print("no hole with par data in the kept rounds", file=sys.stderr)
        return 1
    if args.format != "text":
        output.write(records, args.format)
        return 0
    _by_par, unknown_par_holes = _collect_by_par(kept)
    print(selection.describe())
    print("")
    for line in report(records, args.min_sample, unknown_par_holes=unknown_par_holes):
        print(line)
    return 0


def entry_point() -> None:
    sys.exit(main())


if __name__ == "__main__":
    entry_point()
