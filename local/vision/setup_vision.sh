#!/bin/bash
# UNTESTED on VISION. One-time setup for run_readers.slurm, from the folder that holds parallax-src/:
#
#     READERS=<a folder in your VISION scratch> MODELS="inkling muse" bash setup_vision.sh
#
# Fills READERS with a Python environment (vLLM 0.35.0, the reader's PyMuPDF, the Hugging Face tool and uv), env.sh
# that run_readers.slurm sources, and the weights of each model in MODELS (inkling, gemma, muse; default inkling).
# Muse is set up by ../sol/setup_muse.sh in READERS/muse-glimmer. The documentation does not say whether compute
# nodes reach the internet, so run this where there is a connection (a login node, or a data transfer node if VISION
# asks for one for large downloads). It can be run again: a finished step is skipped and an interrupted download
# picks up where it stopped.
set -eu
: "${READERS:?set READERS to a folder in your VISION scratch}"
MODELS=${MODELS:-inkling}
SRC=$PWD/parallax-src
[ -d "$SRC/parallax" ] || { echo "run from the folder that holds parallax-src/"; exit 1; }
mkdir -p "$READERS"
READERS=$(cd "$READERS" && pwd)
export PIP_CACHE_DIR=$READERS/pip-cache HF_HOME=$READERS/hf

python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' \
  || { echo "need Python 3.10 or later for vLLM, found $(python3 --version); load a newer Python module first"; exit 1; }
if [ ! -x "$READERS/env/bin/vllm" ]; then
  python3 -m venv "$READERS/env"
  "$READERS/env/bin/pip" -q install -U pip
  "$READERS/env/bin/pip" -q install "vllm==0.35.0" "pymupdf==2.2" "huggingface_hub[cli]" uv
fi
cat > "$READERS/env.sh" <<EOF
# Made by setup_vision.sh; sourced by run_readers.slurm and setup_muse.sh.
export PATH=$READERS/env/bin:\$PATH HF_HOME=$READERS/hf
EOF
. "$READERS/env.sh"
python -c "import vllm, torch, pymupdf; print('vllm', vllm.__version__, 'torch', torch.__version__, 'pymupdf', pymupdf.__version__)"
PYTHONPATH=$SRC python -c "import parallax.local_reader; print('reader ok')"

for M in $MODELS; do
  case $M in
    inkling) REPO=thinkingmachines/Inkling-2-Mini ;;
    gemma)   REPO=google/gemma-4-31B-it-qat-w4a16-ct ;;
    muse)    READERS=$READERS MUSE=$READERS/muse-glimmer bash "$(dirname "$0")/../sol/setup_muse.sh"; continue ;;
    *) echo "unknown model $M (inkling, gemma or muse)"; exit 1 ;;
  esac
  # Refuse a model on the Texas prohibited list before a byte of it is fetched, and again on the files.
  PYTHONPATH=$SRC python -m parallax.prohibited "$REPO"
  hf download "$REPO" --max-workers 2
  DIR=$(python -c "from huggingface_hub import snapshot_download as s; print(s('$REPO', local_files_only=True))")
  PYTHONPATH=$SRC python -m parallax.prohibited "$DIR"
  # The Sol tests did not pin these two revisions; keep the one downloaded so a reading can be repeated.
  echo "$REPO $(basename "$DIR") $(date +%F)" >> "$READERS/revisions.txt"
  echo "$M ready: $DIR"
done
echo "setup done in $READERS"
