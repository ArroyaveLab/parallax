#!/bin/bash
#SBATCH -p public -q public -A YOUR_GROUP
#SBATCH --gres=gpu:a100:1 --mem=96G -c 8 -t 1-00:00:00
#SBATCH -J readers
#SBATCH -o readers.%A_%a.log
#
# Readings of each paper on ASU Sol, one per 80 GB A100. Inkling and Gemma read each paper three times (reader A,
# reader B and the scout), Muse twice (readers A and B, graphs read):
#
#     MODEL=inkling sbatch --array=0-$((3 * N - 1)) run_readers.slurm R001 R002 ...
#     MODEL=gemma   sbatch --array=0-$((3 * N - 1)) run_readers.slurm R001 R002 ...
#     MODEL=muse    sbatch --array=0-$((2 * N - 1)) run_readers.slurm R001 R002 ...
#
# Run it from a folder holding jobs/ (made with `local_reader job`, named <paper>_<tag> with the tags below) and
# parallax-src/ (this repository's src). READERS is the folder with env.sh and the Python environment that has vLLM;
# Inkling needs vLLM 0.35 or later, Gemma was tested on 0.34. Muse runs its own vLLM nightly from MUSE (made by
# setup_muse.sh). Task 3n is reader A of paper n, 3n+1 reader B, 3n+2 the scout; for Muse 2n is reader A, 2n+1
# reader B. A task cut off at the time limit resumes at its first unread page when run again.
set -u
READERS=${READERS:-$HOME/readers}
MUSE=${MUSE:-/scratch/$USER/muse-glimmer}
PAPERS=("$@")
K=3; [ "${MODEL:-}" = muse ] && K=2
I=$SLURM_ARRAY_TASK_ID; P=${PAPERS[$((I / K))]}; R=$((I % K))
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

. $READERS/env.sh
CACHE=/tmp/readers-$SLURM_JOB_ID-$I; mkdir -p $CACHE; trap 'rm -rf $CACHE' EXIT
[ "$MODEL" = muse ] && export HF_HOME=$MUSE/hf
export HF_HUB_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 TORCHINDUCTOR_COMPILE_THREADS=1
export VLLM_CACHE_ROOT=$CACHE/vllm TRITON_CACHE_DIR=$CACHE/triton XDG_CACHE_HOME=$CACHE/xdg
export PYTHONPATH=$PWD/parallax-src
mkdir -p results
MIB=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -1)
[ "$MIB" -ge 79000 ] || { echo "need an 80 GB A100, got $MIB MiB"; exit 1; }

DIR=$(python -c "from huggingface_hub import snapshot_download as s; print(s('$REPO', revision='$REV' or None, local_files_only=True))") || exit 1
python -m parallax.prohibited "$DIR" || exit 1
if [ "$MODEL" = gemma ]; then
  # Gemma's dense pages need more than 65,536 tokens; take 131,072 or the model's own limit.
  LEN=$(python -c "import json; c = json.load(open('$DIR/config.json')); t = c.get('text_config') or {}; print(min(131072, t.get('max_position_embeddings') or c.get('max_position_embeddings') or 0))")
  SERVE+=(--max-model-len $LEN)
fi
# One port per task, so two tasks placed on one node never share a server.
PORT=$((20000 + (SLURM_ARRAY_JOB_ID % 400) * 100 + I)); URL=http://127.0.0.1:$PORT/v1
$VLLM serve "$DIR" --served-model-name $TAG --host 127.0.0.1 --port $PORT --gpu-memory-utilization 0.92 \
  --limit-mm-per-prompt '{"image": 1, "video": 0}' "${SERVE[@]}" > results/server_${P}_$TAG.$SLURM_JOB_ID.log 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null; wait $SERVER 2>/dev/null; rm -rf $CACHE' EXIT
# Muse loads 60 GB from scratch and compiles on its first start, so it gets 40 minutes and the others 20.
for i in $(seq 1 $WAIT); do
  curl -sf $URL/models >/dev/null && break
  kill -0 $SERVER 2>/dev/null || { echo "server died"; tail -40 results/server_${P}_$TAG.$SLURM_JOB_ID.log; exit 1; }
  sleep 10
done
curl -sf $URL/models >/dev/null || { echo "server not ready after $((WAIT / 6)) min"; exit 1; }
echo "=== $P $TAG ($REPO) on $(hostname) $(date)"
python -m parallax.local_reader read jobs/${P}_$TAG --url $URL --model $TAG --no-whole-text "${READ[@]}" \
  > results/${P}_$TAG.json 2> results/${P}_$TAG.err
echo "exit $? $(date)"; cat results/${P}_$TAG.json
