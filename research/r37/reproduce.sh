#!/usr/bin/env bash
# Offline original-host recount. This entry cannot dispatch a physical cell.
# Rebuild only into one private, newly allocated directory. Do not delete it.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
test -x .venv/bin/python
: "${RAW:?locate the sealed J1 archive}" "${SPENT:?locate its spent marker}" "${R34:?locate the read-only parent of confirm34_deployable}"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 TZ=Asia/Tokyo
out=$(mktemp -d /tmp/r37-offline.XXXXXXXX)
echo "Read-only recount output $out"
mkdir "$out/g0"
run_stage() { .venv/bin/python -B -u -m "research.r37.$1" "${@:2}"; }
compare_stage() {
  .venv/bin/python -S -B - "$out" "$1" <<'PY'
from pathlib import Path
from sys import argv
from research.r37.records import REPORT, check, sha
root = Path(argv[1])
prefix = root / argv[2]
paths = sorted(p.relative_to(root) for p in prefix.rglob("*") if p.is_file())
check(paths, "no data")
for path in paths:
    check(sha(root/path)==sha(REPORT/path), "changed evidence "+str(path))
print("Exact matches",argv[2],len(paths))
PY
}
run_stage baseline "$out/g0/identities.json"
run_stage trace "$out/g0"
compare_stage g0
run_stage prefix "$out/screen"
compare_stage screen
run_stage clearance "$out/retrospective"
compare_stage retrospective

for stage in D V; do
  run_stage results "$stage" "$out/$stage"
  if test "$stage" = D; then
    run_stage forks D "$out/D/forks.csv" --reports "$out"
    run_stage transitions D "$out/D/transitions.csv" --reports "$out"
  else
    run_stage stopped "$out/V" --report "$out/V"
  fi
  compare_stage "$stage"
  run_stage diagnostics "$stage" "$out/diagnostics/$stage" --reports "$out"
  run_stage figures "$stage" "$out/diagnostics/$stage.svg" --reports "$out"
done
.venv/bin/python -S -B -m research.r37.recount --root "$out"
.venv/bin/python -B - <<'PY'
from research.r37.records import REPORT, data, check, sha
from research.r37.design import STATE
for stage in ("D","V"):
    root = REPORT/stage
    header = data(root/"stage.json")
    filename = f"run-{stage}-{header['E']}.log"
    check(sha(STATE/filename)==sha(root/"watch.jsonl"), "different supervisor receipt")
    check(sha(STATE/"session.json")==header["session"], "different session")
print("Original supervisor logs D and V verified")
PY
run_stage tapes "$out/diagnostics/tapes.csv"
run_stage pickup "$out/pickup"
run_stage approach "$out/pickup" --reports "$out"
compare_stage pickup
run_stage historical "$out/historical" --reports "$out"
run_stage historical_check --src "$out/historical" --write
compare_stage historical
run_stage forks34 "$out/forks34" --src "$out/historical"
run_stage plate34 "$out/forks34/results.svg" --src "$out/forks34"
compare_stage forks34
run_stage contact "$out/contact" --reports "$out"
run_stage outgoing "$out/outgoing" --reports "$out"
run_stage visibility "$out/outgoing/visibility.csv" --reports "$out"
run_stage verification_windows "$out/diagnostics/terminal.csv" --reports "$out"
run_stage incident "$out/incident" --reports "$out"
run_stage synopsis --reports "$out" --write "$out"
run_stage exhibits "$out/diagnostics" --reports "$out"
compare_stage .
.venv/bin/python -S -B - "$out" <<'PY'
from sys import argv
from pathlib import Path
from research.r37.records import REPORT,check
excluded={"M.sha256","watch.jsonl"}
for tile in ("g0","screen","retrospective","D","V","diagnostics","pickup","contact","outgoing","incident","historical","forks34"):
    def select(base,tile=tile):
        return sorted(p.relative_to(base) for p in (base/tile).rglob("*")
                      if p.is_file() and p.suffix!=".md" and p.name not in excluded)
    check(select(Path(argv[1]))==select(REPORT), "unexpected data membership "+tile)
print("Measurement membership verified (watch logs compared separately)")
PY
