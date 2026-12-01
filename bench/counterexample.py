#!/usr/bin/env python3
"""Reproduce the inconsistency counterexample of the combined bound.

bevyban's unit test `freezing_a_box_can_drop_the_frozen_estimate_by_3`
(src/heuristic/linear_conflicts.rs) asserts that one push, which freezes a box
on its goal, drops the default bound from 23 + 2 = 25 to 22. Its two boards
are a state of Grigr2001 level 65 and the state after that push.

This script checks, at a pinned bevyban commit:
  1. the test's "before" board is reachable from the start of Grigr2001
     level 65 (breadth-first search over pushes), and its "after" board is
     one push from it;
  2. the unit test passes, i.e. the bound has exactly those values.
and writes results/counterexample/<date>-<commit>/{result.json,meta.json}.

usage: bench/counterexample.py COMMIT
"""

import datetime
import json
import os
import re
import subprocess
import sys
from collections import deque
from pathlib import Path

from run import LEVELS, ROOT, build, git, machine

TEST = "freezing_a_box_can_drop_the_frozen_estimate_by_3"
PACK = "Grigr2001_100.xsb"
LEVEL = 65
MAX_STATES = 2_000_000
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def test_boards(source: str) -> tuple[list[str], list[str]]:
    """The `before` and `after` boards of the test, from its source."""
    body = source[source.index(f"fn {TEST}"):]
    boards = re.findall(r'let (before|after) = "\\\n(.*?)";', body, re.S)
    found = {name: board.splitlines() for name, board in boards[:2]}
    return found["before"], found["after"]


def pack_level(path: Path, number: int) -> list[str]:
    """Level `number` (1-based) of an .xsb pack: the board lines only."""
    blocks, current = [], []
    for line in path.read_text(encoding="utf-8", errors="replace").replace("\r", "").split("\n"):
        if line.strip() and set(line.strip()) <= set("#@$.*+ -_"):
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks[number - 1]


def parse(board: list[str]):
    walls, goals, boxes, player = set(), set(), set(), None
    for y, row in enumerate(board):
        for x, c in enumerate(row):
            if c == "#":
                walls.add((x, y))
            if c in ".*+":
                goals.add((x, y))
            if c in "$*":
                boxes.add((x, y))
            if c in "@+":
                player = (x, y)
    return walls, goals, frozenset(boxes), player


def region(walls, boxes, player):
    """Cells the player can walk to, as a frozenset (the state's identity)."""
    seen, todo = {player}, [player]
    while todo:
        x, y = todo.pop()
        for dx, dy in DIRS:
            n = (x + dx, y + dy)
            if n not in seen and n not in walls and n not in boxes:
                seen.add(n)
                todo.append(n)
    return frozenset(seen)


def pushes(walls, boxes, reach):
    """Successor box sets after one push, with the player on the box's old cell."""
    for (x, y) in boxes:
        for dx, dy in DIRS:
            if (x - dx, y - dy) in reach:
                to = (x + dx, y + dy)
                if to not in walls and to not in boxes:
                    yield (boxes - {(x, y)}) | {to}, (x, y)


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    commit = git("rev-parse", sys.argv[1])
    out_dir = ROOT / "results" / "counterexample" / f"{datetime.date.today()}-{commit[:7]}"
    if out_dir.exists():
        sys.exit(f"{out_dir} exists; move it away to rerun")
    cli, rustc = build(commit)
    worktree = ROOT / ".build" / commit
    source = (worktree / "bevyban-solver/src/heuristic/linear_conflicts.rs").read_text()
    before_board, after_board = test_boards(source)

    walls, goals, start, player = parse(pack_level(LEVELS / PACK, LEVEL))
    b_walls, b_goals, before, b_player = parse(before_board)
    a_walls, _, after, a_player = parse(after_board)
    if b_goals != goals or b_walls != a_walls:
        sys.exit("the test boards don't have the level's goals")
    # The test boards fill the unreachable outside with walls, so player
    # regions (the state identity) are the same sets in both grids.
    target = (before, region(b_walls, before, b_player))

    # 1a. Breadth-first search over pushes from the level's start.
    first = (start, region(walls, start, player))
    depth = {first: 0}
    queue = deque([first])
    found = None
    while queue and len(depth) < MAX_STATES:
        state = queue.popleft()
        if state == target:
            found = state
            break
        boxes, reach = state
        for succ, new_player in pushes(walls, boxes, reach):
            nxt = (succ, region(walls, succ, new_player))
            if nxt not in depth:
                depth[nxt] = depth[state] + 1
                queue.append(nxt)

    # 1b. The "after" board is one push from "before".
    one_push = any(
        succ == after and a_player in region(b_walls, succ, new_player)
        for succ, new_player in pushes(b_walls, before, target[1])
    )

    # 2. The unit test at this commit asserts the bound's values.
    env_target = ROOT / ".build" / f"target-{commit}"
    test = subprocess.run(
        ["nix", "develop", str(worktree), "--command", "cargo", "test", "--release", "-q",
         "-p", "bevyban-solver", "--lib", TEST],
        cwd=worktree, env={**os.environ, "CARGO_TARGET_DIR": str(env_target)},
        capture_output=True, text=True,
    )
    passed = test.returncode == 0 and "1 passed" in test.stdout

    result = {
        "level": f"{PACK} level {LEVEL}",
        "before_reachable": found is not None,
        "pushes_from_start": depth[found] if found else None,
        "states_searched": len(depth),
        "after_is_one_push_from_before": one_push,
        "test": TEST,
        "test_passed": passed,
        "bound_before": "23 + 2 = 25 (matching + penalty)",
        "bound_after": 22,
        "test_output": test.stdout.strip().splitlines()[-3:],
    }
    out_dir.mkdir(parents=True)
    (out_dir / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    meta = {"experiment": "counterexample", "commit": commit, "rustc": rustc, "machine": machine(),
            "finished": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    if not (found and one_push and passed):
        sys.exit("counterexample NOT reproduced")


if __name__ == "__main__":
    main()
