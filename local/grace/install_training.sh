#!/bin/bash -l
# The fine-tuning libraries, installed into a folder the container reads by PYTHONPATH (the container's own
# transformers and torch are used as they are). Needs the container from pull_vllm.slurm. Login node, a few minutes.
#   bash install_training.sh
set -eu
module load WebProxy
cd $SCRATCH
SIF=${SIF:-$SCRATCH/containers/vllm-0.35.0.sif}
PIP=(singularity exec --cleanenv --env http_proxy=$http_proxy,https_proxy=$https_proxy,PIP_CACHE_DIR=$SCRATCH/pip_cache
     $SIF python3 -m pip install --quiet --target envs/ft_site --no-deps)
"${PIP[@]}" peft==0.22.0 trl==1.20.0 datasets==5.2.0 bitsandbytes==0.51.0 dill==0.4.1 multiprocess==0.70.19 \
  xxhash==4.1.0 pyarrow==26.0.1
"${PIP[@]}" pandas==3.1.2 python-dateutil==4.0.0 tzdata==2026.6
# Qwen's linear-attention layers; without these it trains on a slow fallback.
"${PIP[@]}" flash-linear-attention==0.6.1 fla-core==0.6.1
singularity exec --cleanenv --env PYTHONPATH=$SCRATCH/envs/ft_site,HF_HUB_OFFLINE=1,USE_HUB_KERNELS=NO $SIF python3 -c \
  "import peft, trl, datasets, bitsandbytes, transformers; print('peft', peft.__version__, 'trl', trl.__version__, 'transformers', transformers.__version__)"
