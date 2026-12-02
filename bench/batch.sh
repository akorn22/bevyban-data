#!/usr/bin/env bash
# usage: bench/batch.sh PREFIX
# Runs every experiment named PREFIX-* in bench/experiments.toml, in file
# order, logging to results/<name>.log. Finished experiments are skipped and
# an interrupted one resumes, so rerunning continues where it stopped.
#
# The machine can't suspend while the batch runs (systemd sleep inhibitor);
# afterwards the usual idle suspend applies again.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -eq 1 ]] || { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }

if [[ -z ${BATCH_INHIBITED:-} ]]; then
  BATCH_INHIBITED=1 exec systemd-inhibit --what=sleep:idle --who=bevyban-data \
    --why="benchmark batch $1" "$0" "$@"
fi

experiments=$(python3 -c '
import sys, tomllib
names = tomllib.load(open("bench/experiments.toml", "rb"))
print("\n".join(n for n in names if n.startswith(sys.argv[1] + "-")))' "$1")
[[ -n $experiments ]] || { echo "no experiments named $1-*" >&2; exit 2; }

for e in $experiments; do
  if ls results/"$e"/*/meta.json >/dev/null 2>&1; then echo "== $e done"; continue; fi
  echo "== $e ($(date +%H:%M)), follow with: tail -f results/$e.log"
  python3 bench/run.py "$e" 2>>"results/$e.log" || { echo "FAILED $e, see results/$e.log"; exit 1; }
done
echo "== batch $1 finished ($(date +%H:%M))"
