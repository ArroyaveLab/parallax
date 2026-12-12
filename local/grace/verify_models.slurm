#!/bin/bash
#SBATCH --job-name=verify-models
#SBATCH --time=01:00:00
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=8G
#SBATCH --output=verify.%j.log
# Checks every weight file against the SHA-256 that Hugging Face lists for that revision (sha256.list, beside this
# script). A good download ends with "FAILED lines: 0".
#   cd $SCRATCH/models && sbatch $PARALLAX/local/grace/verify_models.slurm
LIST=${LIST:-$PARALLAX/local/grace/sha256.list}
cd $SCRATCH/models
split -n l/8 $LIST part.
for p in part.*; do sha256sum -c "$p" > "$p.out" 2>&1 & done; wait
cat part.*.out > sha256.result; rm -f part.*
echo "OK lines: $(grep -c ': OK$' sha256.result)  FAILED lines: $(grep -c -v ': OK$' sha256.result)"
