#!/bin/bash
# One-time setup for MODEL=muse in run_readers.slurm, from the folder that holds parallax-src/:
#
#     READERS=$HOME/readers bash setup_muse.sh
#
# Fills MUSE (default /scratch/$USER/muse-glimmer, about 70 GB) with a vLLM nightly environment (env36) and the BF16
# weights (hf/). Compute nodes have no internet, so it runs on a node that has. It can be run again: a finished step
# is skipped and an interrupted download picks up where it stopped. Sol flags big downloads on a login node; the
# 60 GB of weights got through there with two workers, but a larger model belongs on the data transfer node.
set -eu
READERS=${READERS:-$HOME/readers}
MUSE=${MUSE:-/scratch/$USER/muse-glimmer}
REPO=meta-models/Muse-Glimmer-1.5-30B
REV=4bc2b4050e6e7ea0d989131dbe55d7eb5b1a72aa
# Image input for Muse Glimmer 1.5 is only in vLLM main (PR 75696, merged 2026-12-21). This nightly is built from
# commit c966421 of 2026-12-23 and uses torch 2.14.0, the torch of the vLLM 0.35 environment Inkling runs on.
VLLM="vllm==0.36.0rc1.dev727+gc966421b2"
mkdir -p "$MUSE/licences"

. "$READERS/env.sh"             # uv, and the Python that runs parallax's checks
export UV_CACHE_DIR=$MUSE/uv-cache

if [ ! -x "$MUSE/env36/bin/vllm" ]; then
  uv venv --python 3.12 --python-preference only-managed "$MUSE/env36"
  uv pip install --python "$MUSE/env36/bin/python" "$VLLM" \
    --extra-index-url https://wheels.vllm.ai/nightly/cu132 --torch-backend cu132 \
    --prerelease allow --index-strategy unsafe-best-match
fi
"$MUSE/env36/bin/python" -c "import vllm, torch; print('vllm', vllm.__version__, 'torch', torch.__version__)"

# The fast transfer path was cut off on Sol's login node; two workers without it got through.
export HF_HOME=$MUSE/hf HF_HUB_DISABLE_XET=1
"$MUSE/env36/bin/hf" download "$REPO" --revision "$REV" --max-workers 2
DIR=$("$MUSE/env36/bin/python" -c "from huggingface_hub import snapshot_download as s; print(s('$REPO', revision='$REV', local_files_only=True))")
cp "$DIR/LICENSE" "$DIR/USAGE_POLICY.md" "$MUSE/licences/"
PYTHONPATH=$PWD/parallax-src python -m parallax.prohibited "$DIR" && echo "prohibited check: allowed"
echo "$(ls "$DIR"/*.safetensors | wc -l) weight files (12 expected)"
echo "setup done: $DIR"
