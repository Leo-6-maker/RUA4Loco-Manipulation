#!/usr/bin/env bash
# Only after the one-time batch is closed. No launcher or live service.
set -euo pipefail
umask 077
export LC_ALL=C.UTF-8 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1 GIT_OPTIONAL_LOCKS=0
unset PYTHONPATH
cd "$(dirname "$0")/../.."
PY="$PWD/.venv/bin/python"
PKG=research.r36_j1_results
DEST=reports/r36_joint/results
: "${RAW:?original sealed J1 root}" "${WATCH:?original watchdog log}"
: "${SPENT:?read-only marker}" "${R34:?archived R34 output root}"
: "${B3:?original B3 root}" "${G3:?original G3 root}" "${B43:?original B4.3 root}"
for directory in "$RAW" "$R34" "$B3" "$G3" "$B43"; do test -d "$directory"; done
test -f "$WATCH" && test -f "$SPENT" || exit 1
test -x "$PY"
OUT=$(mktemp -d /tmp/rua-j1-post.XXXXXXXX)
printf 'Read-only output %s\n' "$OUT"
"$PY" -B -m "$PKG.audit" --raw "$RAW" --watch "$WATCH" --spent "$SPENT" \
  --template "$R34/cache_template" --out "$OUT/physical"
prior=(--b3 "$B3" --g3 "$G3" --b43 "$B43")
args=(--raw "$RAW" --evidence "$OUT/physical")
"$PY" -B -m "$PKG.history" --r34 "$R34" "${prior[@]}" --out "$OUT/history"
"$PY" -B -m "$PKG.clocks" "${args[@]}" --out "$OUT/clocks"
"$PY" -B -m "$PKG.support" "${args[@]}" --out "$OUT/support"
mkdir "$OUT/merged"
cp "$OUT/physical/commands.csv" "$OUT/physical/reference.csv" "$OUT/physical/raw_index.csv" "$OUT/history/history_sources.csv" "$OUT/merged/"
"$PY" -B -m "$PKG.headroom" --raw "$RAW" --evidence "$OUT/merged" "${prior[@]}" --out "$OUT/headroom"
"$PY" -B -m "$PKG.contact_map" "$OUT/support" "$OUT/map"
"$PY" -B -m "$PKG.visual" --raw "$RAW" --folder "$OUT/physical" --history "$OUT/history" \
  --headroom "$OUT/headroom" --support "$OUT/support" --out "$OUT/index.html"
"$PY" -B -m "$PKG.figure" "$OUT/index.html" "$OUT/contacts.svg"
mkdir "$OUT/evidence"
for file in "$OUT"/{physical,history,clocks,support,headroom}/* "$OUT/map/support_counts.csv"; do
    test ! -e "$OUT/evidence/$(basename "$file")"
    cp "$file" "$OUT/evidence/"
done
diff -qr "$DEST/evidence" "$OUT/evidence"
cmp "$DEST/index.html" "$OUT/index.html"
cmp "$DEST/contacts.svg" "$OUT/contacts.svg"
cmp "$DEST/support.svg" "$OUT/map/support.svg"
printf 'Exact evidence and visual match. Original archive unchanged.\n'
