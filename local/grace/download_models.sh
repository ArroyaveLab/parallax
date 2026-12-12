#!/bin/bash -l
# Both models at the exact revisions the tests used (about 118 GB). Both are Apache-2.0 and need no Hugging Face
# login. Runs on a login node at low priority; it takes a few minutes.
#   nohup nice -n 19 bash download_models.sh > $SCRATCH/models/download.log 2>&1 &
set -u
module load GCCcore/13.3.0 Python/3.12.3 WebProxy
export HF_HOME=$SCRATCH/hf_home HF_HUB_DISABLE_TELEMETRY=1
cd $SCRATCH/models
H=$SCRATCH/envs/hf/bin/hf
$H download Qwen/Qwen3.8-27B --revision 37561816e66b5b9153b1b64c10968c18c1e6f4a0 --local-dir Qwen3.8-27B --max-workers 4 && echo QWEN_DONE
$H download google/gemma-4-31B-it --revision 842da3794eaa0b77d5f08bae87a17459d91ff475 --local-dir gemma-4-31B-it --max-workers 4 && echo GEMMA_DONE
echo ALL_FINISHED $(date)
