#!/usr/bin/env python3
"""Run a named experiment from bench/experiments.toml against a pinned bevyban commit.

Builds bevyban-cli at the experiment's commit in its own git worktree and
target dir under .build/, runs one CLI process per (config, level, repeat),
and writes results/<experiment>/<date>-<commit>/{runs.csv,meta.json}.

Wall time and peak RSS come from os.wait4 per process. Search stats must be
identical across repeats and across configs in the same group, except for
runs stopped by the time or memory limit; the run fails otherwise.

With `memory_max` set, each process runs in a systemd scope with that memory
cap; a process the kernel kills there is recorded as `stopped=memory`.

Each finished run is appended to progress.jsonl in the result dir right away.
Running an unfinished experiment again resumes it: runs already in
progress.jsonl are kept, and only the missing ones are run.

usage: bench/run.py EXPERIMENT
env:   BEVYBAN_REPO    bevyban checkout (default: a bevyban next to this repo, or
                       next to the repo that has this one as a submodule)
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
REPO = Path(os.environ.get("BEVYBAN_REPO") or next(
    (p for p in (ROOT.parent / "bevyban", ROOT.parent.parent / "bevyban") if p.exists()),
    ROOT.parent / "bevyban")).resolve()
LEVELS = Path(os.environ.get("BEVYBAN_LEVELS", REPO / "bevyban-game/assets/levels"))

# logfmt keys that name the configuration, not the search result.
CONFIG_KEYS = {"level", "solver", "heuristic", "tunnels", "corrals", "freeze", "partial_expansion", "threads"}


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


def run_cli(cli: Path, args: list[str], memory_max: str | None) -> tuple[dict[str, str], float, int]:
    """Runs the CLI once; returns its logfmt result pairs, wall seconds and peak RSS in KiB."""
    command = [str(cli), *args]
    if memory_max:
        # The scope runs the command in place, so wait4 still measures it.
        command = ["systemd-run", "--user", "--scope", "--quiet",
                   "-p", f"MemoryMax={memory_max}", "-p", "MemorySwapMax=0", *command]
    start = time.perf_counter()
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    out = proc.stdout.read()
    _, status, usage = os.wait4(proc.pid, 0)
    wall = time.perf_counter() - start
    proc.returncode = os.waitstatus_to_exitcode(status)
    line = next((l for l in out.splitlines() if l.startswith("level=")), None)
    if memory_max and proc.returncode == -9 and line is None:
        return {"solved": "false", "stopped": "memory"}, wall, usage.ru_maxrss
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
    # An unfinished run of this experiment and commit is resumed.
    existing = sorted((ROOT / "results" / name).glob(f"*-{commit[:7]}"))
    if any((d / "meta.json").exists() for d in existing):
        sys.exit(f"{name} at {commit[:7]} is done already; move its result dir away to rerun")
    out_dir = existing[-1] if existing else ROOT / "results" / name / f"{datetime.date.today()}-{commit[:7]}"
    out_dir.mkdir(parents=True, exist_ok=True)
    progress = out_dir / "progress.jsonl"
    done = {}
    if progress.exists():
        for line in progress.read_text().splitlines():
            row = json.loads(line)
            done[(row["config"], row["level"], row["repeat"])] = row
        print(f"resuming {out_dir}: {len(done)} runs done", file=sys.stderr)

    cli, rustc = build(commit)
    pack = LEVELS / exp["pack"]
    limits = []
    if "time_limit" in exp:
        limits += ["--time-limit", str(exp["time_limit"])]
    if "max_expanded" in exp:
        limits += ["--max-expanded", str(exp["max_expanded"])]

    started_file = out_dir / "started"
    if not started_file.exists():
        started_file.write_text(datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
    rows = []
    stats_seen: dict[tuple, tuple[str, dict]] = {}
    levels = level_range(exp["levels"], cli, pack)
    total = len(exp["configs"]) * len(levels) * exp["repeats"]
    for config in exp["configs"]:
        group = config.get("group", config["name"])
        for level in levels:
            for repeat in range(exp["repeats"]):
                row = done.get((config["name"], level, repeat))
                if row is None:
                    args = [*config["args"], "-p", str(pack), "-l", str(level), *limits]
                    pairs, wall, rss = run_cli(cli, args, exp.get("memory_max"))
                    # The CLI's own `level` pair is the same number as a string.
                    pairs.pop("level", None)
                    row = {"config": config["name"], "level": level, "repeat": repeat,
                           "wall_s": f"{wall:.6f}", "maxrss_kib": rss, **pairs}
                    with open(progress, "a") as f:
                        f.write(json.dumps(row) + "\n")
                    print(f"[{len(rows) + 1}/{total} {datetime.datetime.now():%H:%M}] "
                          f"{config['name']} level={level} repeat={repeat} solved={row['solved']} {wall:.3f}s",
                          file=sys.stderr)
                rows.append(row)
                if row.get("stopped") in ("time_limit", "memory"):
                    continue  # where a limit stops the search depends on speed
                stats = {k: v for k, v in row.items()
                         if k not in CONFIG_KEYS | {"config", "repeat", "wall_s", "maxrss_kib"}}
                seen = stats_seen.setdefault((group, level), (config["name"], stats))
                if seen[1] != stats:
                    sys.exit(f"stats differ on level {level}: {seen[0]} {seen[1]} vs "
                             f"{config['name']} repeat {repeat} {stats}")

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
        "started": started_file.read_text(),
        "finished": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "machine": machine(),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    progress.unlink(missing_ok=True)
    started_file.unlink()
    print(out_dir)


if __name__ == "__main__":
    main()
