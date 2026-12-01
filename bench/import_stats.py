#!/usr/bin/env python3
"""Import the published XSokoban results of other solvers for comparison.

Reads the Sokoban Solver Statistics download (the folder holding
"Sokoban Solver Statistics/") and writes two CSVs to reference/:

  xsokoban-solvers.csv  solver, version, limit_s, level, solved, moves, pushes, time_s
                        for every solver, time limit and level (90 rows each)
  xsokoban-best.csv     level, lower_bound, best_moves, best_pushes, as the
                        collection lists them

Moves and pushes are counted from each solution's LURD string (pushes are
upper case), not taken from headers, as the files use several formats.

usage: bench/import_stats.py STATISTICS_DIR
source: https://sourceforge.net/projects/sokoban-solver-statistics/
"""

import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEVELS = 90
LIMITS = {"10 Seconds": 10, "10 Minutes": 600}

# A line that starts a level's record, in the formats the files use.
LEVEL_HEADER = re.compile(r"^(?:Title: XSokoban (\d+)|Level (\d+)|XSokoban (\d+))$")
SOLUTION_HEADER = re.compile(r"^(?:Best )?Solution\b")
LURD = re.compile(r"^[lurdLURD]+$")


def parse_time(line: str) -> int | None:
    if m := re.match(r"^Time: (\d+) seconds?$", line):
        return int(m.group(1))
    if m := re.match(r"^Solver time: (\d+):(\d+):(\d+)$", line):
        h, mi, s = map(int, m.groups())
        return h * 3600 + mi * 60 + s
    return None


def parse_results(path: Path) -> dict[int, dict]:
    """Level number -> {moves, pushes, time_s} for every solved level."""
    results: dict[int, dict] = {}
    level = None
    solution = None  # LURD lines being collected
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if m := LEVEL_HEADER.match(line):
            level = int(next(g for g in m.groups() if g))
        elif SOLUTION_HEADER.match(line):
            if level is None:
                sys.exit(f"{path}: solution before any level header")
            solution = []
        elif solution is not None and LURD.match(line):
            solution.append(line)
        elif solution is not None:
            if solution:
                lurd = "".join(solution)
                if level in results:
                    sys.exit(f"{path}: level {level} has two solutions")
                results[level] = {"moves": len(lurd), "pushes": sum(c.isupper() for c in lurd), "time_s": None}
            solution = None
        if (t := parse_time(line)) is not None and level in results:
            results[level]["time_s"] = t
    if solution and level is not None:  # a solution on the file's last lines
        lurd = "".join(solution)
        results[level] = {"moves": len(lurd), "pushes": sum(c.isupper() for c in lurd), "time_s": None}
    return results


def parse_best(path: Path) -> list[dict]:
    rows, row = [], None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if m := re.match(r"^Title: XSokoban (\d+)$", line):
            row = {"level": int(m.group(1))}
            rows.append(row)
        elif row is not None and (m := re.match(r"^(Lower bound|Best known moves|Best known pushes): (\d+)$", line)):
            key = {"Lower bound": "lower_bound", "Best known moves": "best_moves",
                   "Best known pushes": "best_pushes"}[m.group(1)]
            row[key] = int(m.group(2))
    return rows


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    base = Path(sys.argv[1]).expanduser() / "Sokoban Solver Statistics"
    out = ROOT / "reference"
    out.mkdir(exist_ok=True)

    rows = []
    for path in sorted((base / "Solver Results" / "XSokoban").glob("*/*/*/*.sok")):
        solver, version, limit = path.parts[-4:-1]
        results = parse_results(path)
        if not results or max(results) > LEVELS:
            sys.exit(f"{path}: unexpected levels {sorted(results)[:5]}...")
        for level in range(1, LEVELS + 1):
            r = results.get(level)
            rows.append({"solver": solver, "version": version, "limit_s": LIMITS[limit], "level": level,
                         "solved": r is not None, "moves": r and r["moves"], "pushes": r and r["pushes"],
                         "time_s": r and r["time_s"]})
        print(f"{solver} {version} {limit}: {len(results)} solved", file=sys.stderr)
    with open(out / "xsokoban-solvers.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    best = parse_best(base / "Test Suites" / "XSokoban" / "XSokoban.txt")
    if [r["level"] for r in best] != list(range(1, LEVELS + 1)):
        sys.exit("XSokoban.txt: expected levels 1-90 in order")
    with open(out / "xsokoban-best.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["level", "lower_bound", "best_moves", "best_pushes"])
        writer.writeheader()
        writer.writerows(best)


if __name__ == "__main__":
    main()
