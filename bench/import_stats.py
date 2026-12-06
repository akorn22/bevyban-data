#!/usr/bin/env python3
"""Import the published XSokoban results of other solvers for comparison.

Reads the XSokoban pages of the Sokoban Solver Statistics, saved from
https://sokoban-solver-statistics.sourceforge.io/statistics/XSokoban/ into one
folder ("XSokoban.html" and one "<solver> - XSokoban.html" per solver), and
writes two CSVs to reference/:

  xsokoban-solvers.csv  solver, version, limit_s, level, solved, moves, pushes, time_s
                        for every solver and level (90 rows each)
  xsokoban-best.csv     level, lower_bound, best_pushes, as the pages list them

time_s is empty where the page shows no time (under a second).

usage: bench/import_stats.py PAGES_DIR
"""

import csv
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEVELS = 90
LIMITS = {"10 minutes": 600, "24 hours": 86400}


def text(cell: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()


def table(page: str) -> list[dict[str, str]]:
    """The per-level rows of a statistics page, keyed by column caption."""
    captions = re.search(r'<tr class="statistics_table_column_captions">(.*?)</tr>', page, re.S)
    keys = [text(c) for c in re.findall(r"<th.*?</th>", captions.group(1), re.S)]
    rows = [dict(zip(keys, (text(c) for c in re.findall(r"<td.*?</td>", row, re.S))))
            for row in re.findall(r'<tr class="table_row".*?</tr>', page, re.S)]
    if [r[keys[0]] for r in rows] != [str(level) for level in range(1, LEVELS + 1)]:
        sys.exit("expected levels 1-90 in order")
    return rows


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    pages = Path(sys.argv[1]).expanduser()
    out = ROOT / "reference"
    out.mkdir(exist_ok=True)

    rows = []
    for path in sorted(pages.glob("* - XSokoban.html")):
        page = path.read_text(encoding="utf-8")
        # One row per field: "Solver", "Version", "Author", "Time limit", ...
        info = " ".join(text(row) for row in re.findall(r'<tr class="solver_information_table_row">(.*?)</tr>', page, re.S))
        m = re.search(r"Solver (\S+) Version (\S+) .*?Time limit (\d+ \w+)", re.sub(r"\s+", " ", info))
        solver, version, limit = m.groups()
        solved = 0
        for r in table(page):
            ok = r["Solved?"] == "✓"
            solved += ok
            rows.append({"solver": solver, "version": version, "limit_s": LIMITS[limit], "level": r["XSokoban"],
                         "solved": ok, "moves": r["Moves"], "pushes": r["Pushes"], "time_s": r["Time (sec)"]})
        # The page's own total, e.g. "Solved puzzles ... 89 of 90".
        if f"{solved} of {LEVELS}" not in text(page):
            sys.exit(f"{path}: {solved} solved disagrees with the page's total")
        print(f"{solver} {version} {limit}: {solved} solved", file=sys.stderr)
    with open(out / "xsokoban-solvers.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    best = [{"level": r["XSokoban"], "lower_bound": r["Lower Bound"], "best_pushes": r["BP"]}
            for r in table((pages / "XSokoban.html").read_text(encoding="utf-8"))]
    by_level = {b["level"]: int(b["best_pushes"]) for b in best}
    if any(r["solved"] and int(r["pushes"]) < by_level[r["level"]] for r in rows):
        sys.exit("a solution has fewer pushes than the best known")
    with open(out / "xsokoban-best.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(best[0]))
        writer.writeheader()
        writer.writerows(best)


if __name__ == "__main__":
    main()
