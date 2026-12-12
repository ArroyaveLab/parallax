#!/bin/bash
#SBATCH --job-name=lora-trial
#SBATCH --partition=gpu
#SBATCH --gres=gpu:a100:2
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --mem=160G
#SBATCH --time=02:30:00
#SBATCH --output=%x.%j.log
# Sizing trial: a few LoRA steps in 4 bit across both A100s, logging time and memory per example, then the adapter
# served by vLLM with one request, to show the trained file loads where the reader will use it.
# MODEL=gemma-4-31B-it (default), TAG=gemma for reader A's adapter or gemma_b for reader B's, each trained on its
# own half (build_training.py --half A or --half B). DATA is the folder build_training.py wrote (default
# $SCRATCH/reader_work/train_data); STEPS the number of steps (10). The adapter goes to $SCRATCH/adapters.
set -u
MODEL=${MODEL:-gemma-4-31B-it}; TAG=${TAG:-gemma}
case ${TAG%%_*} in
  # Gemma ran out of memory on the first GPU at about 12k tokens with the default split (trial 20923194).
  gemma) SERVE=(--reasoning-parser gemma4); UTIL=0.95; TRAIN=(--max-len 12000 --max-memory 0:9GiB,1:20GiB) ;;
esac
PARALLAX=${PARALLAX:-$SCRATCH/parallax}; DATA=${DATA:-$SCRATCH/reader_work/train_data}
PYTHONPATH=$PARALLAX/src $SCRATCH/envs/reader/bin/python -m parallax.prohibited $SCRATCH/models/$MODEL || exit 1
cd $SCRATCH/reader_work
SIF=${SIF:-$SCRATCH/containers/vllm-0.35.0.sif}
OUT=$SCRATCH/adapters/$TAG-trial-$SLURM_JOB_ID
mkdir -p $SCRATCH/adapters $SCRATCH/vhome
nvidia-smi --query-gpu=name,memory.total --format=csv
ENVS=HF_HOME=$SCRATCH/hf_home,HF_HUB_OFFLINE=1,TRITON_CACHE_DIR=$SCRATCH/triton_cache,XDG_CACHE_HOME=$SCRATCH/xdg_cache
singularity exec --nv --cleanenv --home $SCRATCH/vhome --bind $SCRATCH \
  --env PYTHONPATH=$SCRATCH/envs/ft_site,$ENVS,PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True,USE_HUB_KERNELS=NO $SIF \
  python3 $PARALLAX/local/training/train_lora.py --model $SCRATCH/models/$MODEL --data $DATA --out $OUT \
  --max-steps ${STEPS:-10} "${TRAIN[@]}"
echo "train exit $? $(date)"
ls -la $OUT
[ -f $OUT/adapter_config.json ] || exit 1

PORT=$((20000 + SLURM_JOB_ID % 10000))
singularity exec --nv --cleanenv --home $SCRATCH/vhome --bind $SCRATCH \
  --env $ENVS,VLLM_NO_USAGE_STATS=1,VLLM_CACHE_ROOT=$SCRATCH/vllm_cache $SIF \
  vllm serve $SCRATCH/models/$MODEL --served-model-name $TAG --host 127.0.0.1 --port $PORT \
  --tensor-parallel-size 2 --max-model-len 32768 --gpu-memory-utilization $UTIL --max-num-seqs 8 \
  --limit-mm-per-prompt '{"image": 1, "video": 0}' "${SERVE[@]}" \
  --enable-lora --max-loras 1 --max-lora-rank 64 --lora-modules $TAG-ft=$OUT > serve-trial.$SLURM_JOB_ID.log 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null; wait $SERVER 2>/dev/null' EXIT
for i in $(seq 1 120); do
  curl -sf http://127.0.0.1:$PORT/v1/models >/dev/null && break
  kill -0 $SERVER 2>/dev/null || { echo "server died"; grep -E "Error|error" serve-trial.$SLURM_JOB_ID.log | tail -20; exit 1; }
  sleep 10
done
curl -s http://127.0.0.1:$PORT/v1/models; echo
curl -s http://127.0.0.1:$PORT/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model": "'$TAG'-ft", "max_tokens": 40, "temperature": 0, "messages": [{"role": "user", "content": "Say OK."}]}'
echo; echo "serve test done $(date)"
