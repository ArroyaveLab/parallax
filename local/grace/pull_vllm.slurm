#!/bin/bash -l
#SBATCH --job-name=pull-vllm
#SBATCH --time=02:00:00
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --output=pull_vllm.%j.log
# vLLM 0.35.0 as the official container. A pip install does not work on Grace: vLLM's dependencies need a newer glibc
# than RHEL 8 has. The container also holds PyTorch and transformers 5.25.1, which the training uses.
#   cd $SCRATCH/containers && sbatch $PARALLAX/local/grace/pull_vllm.slurm
module load WebProxy
export SINGULARITY_CACHEDIR=$TMPDIR/.singularity SINGULARITY_TMPDIR=$TMPDIR
cd $SCRATCH/containers
singularity pull vllm-0.35.0.sif docker://vllm/vllm-openai:v0.35.0
ls -la vllm-0.35.0.sif
singularity exec vllm-0.35.0.sif python3 -c "import vllm, torch; print('vllm', vllm.__version__, 'torch', torch.__version__, 'cuda', torch.version.cuda)"
echo PULL_DONE
