#!/bin/bash -l
# One-time setup on a Grace login node: the two small Python environments and the work folder. Light work only; the
# container pull, the model download check and every GPU step run as batch jobs.
#   bash setup_login.sh
set -eu
PARALLAX=${PARALLAX:-$SCRATCH/parallax}
module load GCCcore/13.3.0 Python/3.12.3 WebProxy
export PIP_CACHE_DIR=$SCRATCH/pip_cache
mkdir -p $SCRATCH/envs $SCRATCH/containers $SCRATCH/models $SCRATCH/adapters $SCRATCH/reader_work/jobs \
         $SCRATCH/reader_work/results

# The reader runs outside the container and needs only PyMuPDF; parallax itself comes from this checkout by PYTHONPATH.
python3 -m venv $SCRATCH/envs/reader
$SCRATCH/envs/reader/bin/pip -q install -U pip
$SCRATCH/envs/reader/bin/pip -q install "pymupdf==2.2"

# The Hugging Face command-line tool, for the model download.
python3 -m venv $SCRATCH/envs/hf
$SCRATCH/envs/hf/bin/pip -q install -U pip "huggingface_hub[cli]"

PYTHONPATH=$PARALLAX/src $SCRATCH/envs/reader/bin/python -c "import parallax.local_reader, pymupdf; print('reader ok', pymupdf.__version__)"
$SCRATCH/envs/hf/bin/hf version
