#!/bin/bash
#SBATCH -p def --gres=gpu:1 -c 14 --mem=116G -t 48:00:00
#SBATCH -J readers
#SBATCH -o readers.%A_%a.log
#
# UNTESTED: written from the VISION documentation and the Sol script, never run on VISION.
#
# Readings on TAMUS VISION, one H200 per task. The model settings are those of ../sol/run_readers.slurm. One difference:
# a task serves the model once and reads PER papers (default 10) one after another, so the model is not loaded again
# for every paper. Submit with submit.sh, which works out the array size:
#
#     READERS=<folder made by setup_vision.sh> MODEL=inkling bash submit.sh papers.txt
#
# Run it from a folder holding jobs/ (made with `local_reader job`, named <paper>_<tag> with the tags below) and
# parallax-src/ (this repository's src). Inkling and Gemma read each paper three times (reader A, reader B and the
# scout), Muse twice. Task K*c + r is reader r of the c-th group of PER papers. A task cut off at the 48-hour limit
# resumes at its first unread page when run again; papers it finished are skipped.
set -u
: "${READERS:?set READERS to the folder made by setup_vision.sh}"
MUSE=${MUSE:-$READERS/muse-glimmer}
PER=${PER:-10}
PAPERS=("$@")
K=3; [ "${MODEL:-}" = muse ] && K=2
I=$SLURM_ARRAY_TASK_ID; R=$((I % K)); C=$((I / K))
GROUP=("${PAPERS[@]:$((C * PER)):$PER}")
[ ${#GROUP[@]} -gt 0 ] || { echo "task $I has no papers (array larger than the paper list)"; exit 0; }
VLLM=vllm; REV=; WAIT=120
case ${MODEL:-} in
  inkling)
    REPO=thinkingmachines/Inkling-2-Mini; TAGS=(inkling inkling_b inkling_scout); SEEDS=(11 7 23)
    SERVE=(--max-model-len 65536 --max-num-seqs 8 --reasoning-parser inkling)
    READ=(--max-tokens 32000 --temperature 1.0 --seed ${SEEDS[$R]} --read-figures none --text-every-page
          --chat-template-kwargs '{"reasoning_effort": "medium"}' --retry-template-kwargs '{"reasoning_effort": "low"}')
    ;;
  gemma)
    REPO=google/gemma-4-31B-it-qat-w4a16-ct; TAGS=(gemma gemma_b scout)
    SERVE=(--max-num-seqs 4 --reasoning-parser gemma4)
    READ=(--max-tokens 8000 --read-figures none)
    [ $R -lt 2 ] && READ+=(--text-every-page)
    ;;
  muse)
    # Image input for Muse Glimmer 1.5 is only in vLLM main (PR 75696), so it is served from the nightly in MUSE.
    REPO=meta-models/Muse-Glimmer-1.5-30B; REV=4bc2b4050e6e7ea0d989131dbe55d7eb5b1a72aa
    TAGS=(muse muse_b); SEEDS=(11 7); VLLM=$MUSE/env36/bin/vllm; WAIT=240
    SERVE=(--max-model-len 65536 --max-num-seqs 8 --reasoning-parser muse_glimmer --generation-config auto)
    READ=(--max-tokens 32000 --temperature 1.0 --seed ${SEEDS[$R]} --read-figures all --split-panels
          --figures-from-captions --text-every-page
          --chat-template-kwargs '{"reasoning_effort": "high"}' --retry-template-kwargs '{"reasoning_effort": "low"}')
    ;;
  *) echo "set MODEL=inkling, gemma or muse"; exit 1 ;;
esac
TAG=${TAGS[$R]}

# vLLM brings its own CUDA libraries, so no module is needed and a loaded one could only get in the way.
module purge 2>/dev/null || true
. "$READERS/env.sh"
CACHE=${TMPDIR:-/tmp}/readers-$SLURM_JOB_ID-$I; mkdir -p "$CACHE"; trap 'rm -rf "$CACHE"' EXIT
[ "$MODEL" = muse ] && export HF_HOME=$MUSE/hf
export HF_HUB_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 TORCHINDUCTOR_COMPILE_THREADS=1
export VLLM_CACHE_ROOT=$CACHE/vllm TRITON_CACHE_DIR=$CACHE/triton XDG_CACHE_HOME=$CACHE/xdg
export PYTHONPATH=$PWD/parallax-src
mkdir -p results
MIB=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -1)
[ "$MIB" -ge 79000 ] || { echo "need a GPU of 80 GB or more, got $MIB MiB"; exit 1; }

DIR=$(python -c "from huggingface_hub import snapshot_download as s; print(s('$REPO', revision='$REV' or None, local_files_only=True))") || exit 1
python -m parallax.prohibited "$DIR" || exit 1
if [ "$MODEL" = gemma ]; then
  # Gemma's dense pages need more than 65,536 tokens; take 131,072 or the model's own limit.
  LEN=$(python -c "import json; c = json.load(open('$DIR/config.json')); t = c.get('text_config') or {}; print(min(131072, t.get('max_position_embeddings') or c.get('max_position_embeddings') or 0))")
  SERVE+=(--max-model-len $LEN)
fi
# A port the system says is free, since eight tasks can share a node and array task numbers run past 100.
PORT=$(python -c "import socket; s = socket.socket(); s.bind(('127.0.0.1', 0)); print(s.getsockname()[1])")
URL=http://127.0.0.1:$PORT/v1
LOG=results/server_${TAG}_$C.$SLURM_JOB_ID.log
$VLLM serve "$DIR" --served-model-name $TAG --host 127.0.0.1 --port $PORT --gpu-memory-utilization 0.92 \
  --limit-mm-per-prompt '{"image": 1, "video": 0}' "${SERVE[@]}" > "$LOG" 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null; wait $SERVER 2>/dev/null; rm -rf "$CACHE"' EXIT
# Muse loads 60 GB and compiles on its first start, so it gets 40 minutes and the others 20.
for i in $(seq 1 $WAIT); do
  curl -sf $URL/models >/dev/null && break
  kill -0 $SERVER 2>/dev/null || { echo "server died"; tail -40 "$LOG"; exit 1; }
  sleep 10
done
curl -sf $URL/models >/dev/null || { echo "server not ready after $((WAIT / 6)) min"; exit 1; }

FAILED=0
for P in "${GROUP[@]}"; do
  echo "=== $P $TAG ($REPO) on $(hostname) $(date)"
  python -m parallax.local_reader read jobs/${P}_$TAG --url $URL --model $TAG --no-whole-text "${READ[@]}" \
    > results/${P}_$TAG.json 2> results/${P}_$TAG.err
  RC=$?; echo "exit $RC $(date)"; [ $RC -eq 0 ] || FAILED=$((FAILED + 1))
  # A server that died mid-paper fails every paper after it; stop so the task can be run again.
  kill -0 $SERVER 2>/dev/null || { echo "server died after $P"; tail -40 "$LOG"; exit 1; }
done
echo "done: ${#GROUP[@]} papers, $FAILED failed"
[ $FAILED -eq 0 ]
