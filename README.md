# bevyban-data

Benchmark harness and results for the push-optimal Sokoban solver in
[bevyban](https://github.com/akorn22/bevyban): an ablation of its lower
bounds and pruning techniques on Microban and XSokoban, engine measurements,
and XSokoban surveys at 10 s and 10 min.

| Path | What it is |
|---|---|
| `bench/experiments.toml` | The experiments: bevyban commit, level pack, levels, configurations, limits |
| `bench/run.py` | Runs one experiment against its pinned bevyban commit |
| `bench/batch.sh` | Runs a group of experiments (`b1-*`, `b2-*`) and keeps the machine awake |
| `bench/counterexample.py` | Checks the inconsistency counterexample of the combined lower bound |
| `bench/import_stats.py` | Turns saved statistics pages of other solvers into CSVs for the comparison |
| `results/<experiment>/<date>-<commit>/` | `runs.csv` (one row per run) and `meta.json` (commit, pack hash, machine, times) |

## Experiments

The final runs, at commit `19143ba` unless noted:

| Experiment | What it measures |
|---|---|
| `b1-microban` | Microban ablation: every configuration and BFS, 10 s per level |
| `b1-xsokoban-10s` | Default configuration on all 90 XSokoban levels, 10 s |
| `b1-xsokoban-ablation` | Earlier XSokoban ablation on the 13 levels the default solves in 10 s, 60 s; superseded by `b3-*` |
| `b1-threads` | Thread scaling at a fixed budget of three million expansions (level 4) |
| `b1-pea` | Partial Expansion A\* vs. plain A\* at the same budget (levels 2–5) |
| `b2-xsokoban-10min` | Default configuration on all 90 XSokoban levels, 10 min |
| `b3-xsokoban-ablation-all` | XSokoban ablation on all 90 levels, every A\* configuration but no-freeze, 60 s |
| `b3-xsokoban-ablation-all-nofreeze` | The no-freeze configuration of `b3`, 60 s, at `392f2cd` (fixes its panic) |
| `b4-xsokoban-close-levels` | Levels 34 and 79 with all eight A\* configurations, 300 s, at `392f2cd` |
| `counterexample` | A reachable state where one push drops the combined bound by 3 |

The other runs (`smoke`, `xsokoban`, `ablation-*`, `pea-*`, `threads`,
`rank-*`) are earlier, exploratory ones at older commits.

`runs.csv` has the configuration (`config`, `heuristic`, `tunnels`, `corrals`,
`freeze`, `partial_expansion`, `threads`), the result (`solved`, `stopped`,
`moves`, `pushes`), the search statistics (`generated`, `expanded`,
`reexpanded`, `reopened`, `visited`, `frontier`, `pruned_dead`,
`pruned_freeze`, `tunnel_pushes`, `corral_states`) and the measurements
(`wall_s`, `maxrss_kib`). Search statistics don't depend on the machine or
the thread count; wall times and peak memory do. The runs used an AMD Ryzen 7
9800X3D (8 cores) with 62 GiB RAM.

## Rerunning

Needs `nix`; `nix develop` (or direnv) provides `python3`. The harness builds
`bevyban-cli` at the experiment's commit inside bevyban's own dev shell, in a
git worktree under `.build/`.

```sh
bench/run.py b1-microban    # one experiment
bench/batch.sh b1           # every b1-* experiment
bench/counterexample.py 19143ba
```

The bevyban checkout is looked up next to this repo, or next to the repo that
has this one as a submodule (`BEVYBAN_REPO` overrides it). The level
packs come from the [Sokoban Solver Statistics](https://sourceforge.net/projects/sokoban-solver-statistics/)
"Large Test Suite" and aren't included, as they belong to their authors; by
default they're read from bevyban's `bevyban-game/assets/levels`
(`BEVYBAN_LEVELS` overrides it). `meta.json` records the sha256 of the pack
each run used.

A finished experiment isn't rerun; move its result directory away first.
Search statistics must be identical across repeats and across configurations
that share a `group`, or the run aborts.

## License

The harness (`bench/`) is under the MIT license (`LICENSE`). The results in
`results/` are under CC BY 4.0 (`LICENSE-DATA`).
