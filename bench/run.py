#!/usr/bin/env python3
"""Run a named experiment from bench/experiments.toml against a pinned bevyban commit.

Builds bevyban-cli at the experiment's commit in its own git worktree and
target dir under .build/, runs one CLI process per (config, level, repeat),
and writes results/<experiment>/<date>-<commit>/{runs.csv,meta.json}.

Wall time and peak RSS come from os.wait4 per process. Search stats must be
identical across repeats and across configs in the same group, except for
runs stopped by the time limit; the run fails otherwise.

usage: bench/run.py EXPERIMENT
env:   BEVYBAN_REPO    bevyban checkout (default: ../bevyban next to this repo)
       BEVYBAN_LEVELS  level pack dir (default: $BEVYBAN_REPO/bevyban-game/assets/levels)
"""

import csv
import datetime
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = Path(os.environ.get("BEVYBAN_REPO", ROOT.parent / "bevyban")).resolve()
LEVELS = Path(os.environ.get("BEVYBAN_LEVELS", REPO / "bevyban-game/assets/levels"))

# logfmt keys that name the configuration, not the search result.
CONFIG_KEYS = {"level", "solver", "heuristic", "tunnels", "corrals", "partial_expansion", "threads"}


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, capture_output=True, text=True).stdout.strip()


def build(commit: str) -> tuple[Path, str]:
    """Builds bevyban-cli at `commit` and returns the binary and the rustc version."""
    worktree = ROOT / ".build" / commit
    if not worktree.exists():
        git("worktree", "add", "--detach", str(worktree), commit)
    # Its own target dir: a shared one has silently reused stale binaries before.
    env = dict(os.environ, CARGO_TARGET_DIR=str(ROOT / ".build" / f"target-{commit}"))
    # The commit's own dev shell pins its toolchain.
    shell = ["nix", "develop", str(worktree), "--command"]
    subprocess.run([*shell, "cargo", "build", "--release", "--quiet", "-p", "bevyban-cli"],
                   cwd=worktree, env=env, check=True)
    rustc = subprocess.run([*shell, "rustc", "-V"], cwd=worktree, check=True,
                           capture_output=True, text=True).stdout.strip()
    return Path(env["CARGO_TARGET_DIR"]) / "release" / "bevyban-cli", rustc


def run_cli(cli: Path, args: list[str]) -> tuple[dict[str, str], float, int]:
    """Runs the CLI once; returns its logfmt result pairs, wall seconds and peak RSS in KiB."""
    start = time.perf_counter()
    proc = subprocess.Popen([str(cli), *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    out = proc.stdout.read()
    _, status, usage = os.wait4(proc.pid, 0)
    wall = time.perf_counter() - start
    proc.returncode = os.waitstatus_to_exitcode(status)
    line = next((l for l in out.splitlines() if l.startswith("level=")), None)
    if proc.returncode != 0 or line is None:
        sys.exit(f"CLI failed (exit {proc.returncode}): {cli} {' '.join(args)}")
    pairs = dict(kv.split("=", 1) for kv in line.split())
    return pairs, wall, usage.ru_maxrss  # ru_maxrss is KiB on Linux


def level_range(spec: str | list[int], cli: Path, pack: Path) -> list[int] | range:
    if isinstance(spec, list):
        return spec
    if spec == "all":
        err = subprocess.run([str(cli), "-p", str(pack), "-l", "1", "--max-expanded", "1"],
                             capture_output=True, text=True).stderr
        count = int(re.search(r"Level pack loaded: (\d+) levels", err).group(1))
        return range(1, count + 1)
    first, last = spec.split("-")
    return range(int(first), int(last) + 1)


def machine() -> dict:
    cpuinfo = Path("/proc/cpuinfo").read_text()
    meminfo = Path("/proc/meminfo").read_text()
    return {
        "cpu": re.search(r"model name\s*: (.*)", cpuinfo).group(1),
        "cpus": os.cpu_count(),
        "mem_total": re.search(r"MemTotal:\s*(.*)", meminfo).group(1),
        "kernel": platform.release(),
        "python": platform.python_version(),
    }


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    name = sys.argv[1]
    exp = tomllib.loads((ROOT / "bench/experiments.toml").read_text())[name]
    commit = git("rev-parse", exp["commit"])
    out_dir = ROOT / "results" / name / f"{datetime.date.today()}-{commit[:7]}"
    if out_dir.exists():
        sys.exit(f"{out_dir} exists; move it away to rerun")

    cli, rustc = build(commit)
    pack = LEVELS / exp["pack"]
    limits = []
    if "time_limit" in exp:
        limits += ["--time-limit", str(exp["time_limit"])]
    if "max_expanded" in exp:
        limits += ["--max-expanded", str(exp["max_expanded"])]

    started = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    rows = []
    stats_seen: dict[tuple, tuple[str, dict]] = {}
    for config in exp["configs"]:
        group = config.get("group", config["name"])
        for level in level_range(exp["levels"], cli, pack):
            for repeat in range(exp["repeats"]):
                pairs, wall, rss = run_cli(cli, [*config["args"], "-p", str(pack), "-l", str(level), *limits])
                rows.append({"config": config["name"], "level": level, "repeat": repeat,
                             "wall_s": f"{wall:.6f}", "maxrss_kib": rss, **pairs})
                print(f"{config['name']} level={level} repeat={repeat} solved={pairs['solved']} {wall:.3f}s",
                      file=sys.stderr)
                if pairs.get("stopped") == "time_limit":
                    continue  # where a time limit stops the search depends on speed
                stats = {k: v for k, v in pairs.items() if k not in CONFIG_KEYS}
                seen = stats_seen.setdefault((group, level), (config["name"], stats))
                if seen[1] != stats:
                    sys.exit(f"stats differ on level {level}: {seen[0]} {seen[1]} vs "
                             f"{config['name']} repeat {repeat} {stats}")

    out_dir.mkdir(parents=True)
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with open(out_dir / "runs.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    meta = {
        "experiment": name,
        "spec": exp,
        "commit": commit,
        "rustc": rustc,
        "pack": exp["pack"],
        "pack_sha256": hashlib.sha256(pack.read_bytes()).hexdigest(),
        "started": started,
        "finished": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "machine": machine(),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(out_dir)


if __name__ == "__main__":
    main()
