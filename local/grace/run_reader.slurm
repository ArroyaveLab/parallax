#!/bin/bash -l
#SBATCH --job-name=local-reader
#SBATCH --partition=gpu
#SBATCH --gres=gpu:a100:2
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --mem=160G
#SBATCH --time=08:00:00
#SBATCH --output=%x.%j.log
#
# sbatch run_reader.slurm <model folder> <tag> <paper ids...>
# e.g.   sbatch run_reader.slurm gemma-4-31B-it gemma O101 O109      (reader A jobs, jobs/O101_gemma)
#        sbatch run_reader.slurm gemma-4-31B-it gemma_b O101 O109    (reader B jobs, jobs/O101_gemma_b)
# A reader B job is read as variant B (another zoom, tables first, sampled with a fixed seed); see VARIANTS in
# local_reader.py. The two readers of a paper are two job folders made with --reader A and --reader B.
# Serves one model with vLLM on both A100s, reads the job folders $WORK/jobs/<paper>_<tag> one after another with the
# parallax code of this checkout, then stops the server. WORK defaults to $SCRATCH/reader_work and PARALLAX to
# $PARALLAX. Compute nodes have no internet, so nothing is fetched.
set -u
MODEL_DIR=$1; TAG=$2; shift 2
module load GCCcore/13.3.0 Python/3.12.3
# vLLM runs from the official container: its own system libraries, since vLLM's dependencies need a newer glibc than
# Grace's RHEL 8 has. The reader (parallax) runs outside it from a small venv. Home is replaced by a scratch folder so
# no cache lands in the 10 GB home.
SIF=${SIF:-$SCRATCH/containers/vllm-0.35.0.sif}
READER=$SCRATCH/envs/reader/bin/python
mkdir -p $SCRATCH/vhome
VLLM=(singularity exec --nv --cleanenv --home $SCRATCH/vhome --bind $SCRATCH
      --env HF_HOME=$SCRATCH/hf_home,HF_HUB_OFFLINE=1,VLLM_NO_USAGE_STATS=1,DO_NOT_TRACK=1
      --env VLLM_CACHE_ROOT=$SCRATCH/vllm_cache,TRITON_CACHE_DIR=$SCRATCH/triton_cache,XDG_CACHE_HOME=$SCRATCH/xdg_cache
      $SIF vllm)
PARALLAX=${PARALLAX:-$SCRATCH/parallax}; WORK=${WORK:-$SCRATCH/reader_work}
cd $WORK; export PYTHONPATH=$PARALLAX/src
# Models on the Texas prohibited technologies list, or built on one, are not served on A&M machines.
$READER -m parallax.prohibited $SCRATCH/models/$MODEL_DIR || exit 1
[ -z "${ADAPTER:-}" ] || $READER -m parallax.prohibited $ADAPTER || exit 1
mkdir -p results
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv

PORT=$((20000 + SLURM_JOB_ID % 10000))
# Thinking off: reading a page is transcription, and hidden reasoning would eat the answer budget. The reasoning
# parser keeps any think tags out of the answer text.
RARGS=()
case ${TAG%%_*} in
  # Gemma 4 31B left 3.3 GiB of cache at 0.90 (25k tokens); 0.95 adds ~4 GiB. Page requests on O101 ran to ~30k.
  # Its 40,960 tokens do not hold the whole paper's text plus the rules and a long page; it reads the page alone.
  gemma) EXTRA=(--reasoning-parser gemma4); LEN=40960; UTIL=0.95; RARGS=(--no-whole-text) ;;
  *)     EXTRA=(); LEN=32768 ;;
esac
# ADAPTER=<folder of a LoRA adapter> serves the base model with that adapter on top, under the name <tag>-ft; the
# reader then reads through the adapter. Without it the base model is read.
NAME=$TAG; LORA=()
if [ -n "${ADAPTER:-}" ]; then
  NAME=$TAG-ft
  LORA=(--enable-lora --max-loras 1 --max-lora-rank ${LORA_RANK:-64} --lora-modules $NAME=$ADAPTER)
fi
"${VLLM[@]}" serve $SCRATCH/models/$MODEL_DIR --served-model-name $TAG --host 127.0.0.1 --port $PORT \
  --tensor-parallel-size 2 --max-model-len $LEN --gpu-memory-utilization ${UTIL:-0.90} --max-num-seqs 8 \
  --limit-mm-per-prompt '{"image": 1, "video": 0}' "${EXTRA[@]}" "${LORA[@]}" > server.$SLURM_JOB_ID.log 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null; wait $SERVER 2>/dev/null' EXIT

for i in $(seq 1 120); do
  curl -sf http://127.0.0.1:$PORT/v1/models >/dev/null && break
  kill -0 $SERVER 2>/dev/null || { echo "server died"; tail -40 server.$SLURM_JOB_ID.log; exit 1; }
  sleep 10
done
curl -sf http://127.0.0.1:$PORT/v1/models >/dev/null || { echo "server not ready after 20 min"; tail -40 server.$SLURM_JOB_ID.log; exit 1; }
echo "server ready $(date) work=$WORK code=$PYTHONPATH model=$NAME adapter=${ADAPTER:-none}"

for P in "$@"; do
  echo "=== $P $TAG $(date)"
  $READER -m parallax.local_reader read jobs/${P}_$TAG --url http://127.0.0.1:$PORT/v1 --model $NAME \
    --max-tokens 8000 --read-figures ${FIGURES:-easy} "${RARGS[@]}" > results/${P}_$TAG.json 2> results/${P}_$TAG.err
  echo "exit $? $(date)"; cat results/${P}_$TAG.json
done
