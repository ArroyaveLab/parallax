#!/bin/bash
# UNTESTED on VISION. Submits run_readers.slurm for the papers listed in a file, one id per line:
#
#     READERS=<folder made by setup_vision.sh> MODEL=inkling bash submit.sh papers.txt
#     READERS=... MODEL=muse PER=5 MAX=16 QOS=standard bash submit.sh papers.txt
#
# Run it from the folder that holds jobs/ and parallax-src/. PER papers go to one task (default 10; Muse reads a page in
# about 16 minutes, so 5 keeps a task of long papers inside 48 hours). MAX caps how many tasks run at once, ACCOUNT and
# QOS are passed to sbatch when set, and DRY=1 prints the sbatch line instead of running it.
set -eu
: "${READERS:?set READERS to the folder made by setup_vision.sh}"
: "${MODEL:?set MODEL=inkling, gemma or muse}"
LIST=${1:?give the file of paper ids}
PER=${PER:-10}
case $MODEL in
  inkling) TAGS=(inkling inkling_b inkling_scout) ;;
  gemma)   TAGS=(gemma gemma_b scout) ;;
  muse)    TAGS=(muse muse_b) ;;
  *) echo "set MODEL=inkling, gemma or muse"; exit 1 ;;
esac
K=${#TAGS[@]}
mapfile -t PAPERS < <(grep -v '^[[:space:]]*$' "$LIST" | tr -d '\r')
N=${#PAPERS[@]}
[ "$N" -gt 0 ] || { echo "no paper ids in $LIST"; exit 1; }
for P in "${PAPERS[@]}"; do
  for T in "${TAGS[@]}"; do
    [ -d "jobs/${P}_$T" ] || { echo "missing job folder jobs/${P}_$T"; exit 1; }
  done
done
[ -d parallax-src/parallax ] || { echo "missing parallax-src/parallax"; exit 1; }
NGROUPS=$(( (N + PER - 1) / PER ))
ARRAY=0-$(( K * NGROUPS - 1 ))${MAX:+%$MAX}
OPTS=(--export=ALL,READERS=$READERS,MODEL=$MODEL,PER=$PER --array=$ARRAY)
[ -n "${ACCOUNT:-}" ] && OPTS+=(-A "$ACCOUNT")
[ -n "${QOS:-}" ] && OPTS+=(-q "$QOS")
HERE=$(cd "$(dirname "$0")" && pwd)
echo "$N papers, $PER per task, $K readings each: $(( K * NGROUPS )) tasks"
if [ -n "${DRY:-}" ]; then
  echo sbatch "${OPTS[@]}" "$HERE/run_readers.slurm" "${PAPERS[@]}"
else
  sbatch "${OPTS[@]}" "$HERE/run_readers.slurm" "${PAPERS[@]}"
fi
