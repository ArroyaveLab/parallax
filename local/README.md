# Open models as readers (in testing)

`parallax.local_reader` lets an open vision model read a paper in place of a reader agent: Qwen3.8-27B and Gemma 4
31B, served by vLLM. The model only reads one page image at a time and writes rows; the program does the rest
(page order, row numbers, the checker, asking for fixes, tables column by column, the running text beside a table,
figures). The aim is the ORCHID pass: two local readers in place of the two Sonnet readers, with a Claude reviewer
settling their disagreements as before.

This folder holds what runs it on the Texas A&M HPRC Grace cluster, the fine-tuning of a LoRA adapter, and the
scorer used in the tests.

| Path | What is in it |
|---|---|
| `grace/setup_login.sh` | the reader's Python environment and the Hugging Face download tool (login node) |
| `grace/pull_vllm.slurm` | vLLM 0.35.0 as the official container (batch job) |
| `grace/download_models.sh`, `grace/sha256.list`, `grace/verify_models.slurm` | both models at the tested revisions, and the check of every weight file |
| `grace/run_reader.slurm` | serves one model on a node with two A100s and reads job folders |
| `grace/install_training.sh`, `grace/train_trial.slurm` | the fine-tuning libraries, and a short training run that ends by serving the adapter |
| `training/build_training.py`, `training/train_lora.py` | training examples from settled readings, and the 4-bit LoRA training |
| `rules/oxide_rules_verbatim.md` | 70 rules of the oxide project, word for word, that the local readers get with the ORCHID-entries prompt |
| `scoring/score.py` | a reading of one paper against its settled rows: found, missed, wrong sign, extra |

## Status (2026-12-12)

Tested on two settled oxide papers (Goldstein et al. 1961, vaporization of La2O3 and Nd2O3, 168 values; Lilova et
al. 2019, spinel calorimetry, 87 values), against the rows two Sonnet readers and a Claude reviewer settled:

| Reader | Paper 1 | Paper 2 |
|---|---|---|
| Sonnet, the second reader of the settled pair | 133 found, 35 with the wrong sign | 87 |
| Qwen3.8-27B, base model | 154 found, 1 wrong sign | 66 |
| Gemma 4 31B, base model | 162 found, 3 wrong sign, 3 wrong values | stopped on p.2 by a refused request; to rerun |

What is missing is mostly values in the running text beside a table; the request for the running text (in the code
now) is not yet scored. A request the server refuses now costs only that step of the page, and the server's reason
is logged with the page. Neither base model read the one figure tried (no usable axes or markers). No fine-tuned adapter exists yet: the
training was run only as a sizing trial (Qwen about 25 s and Gemma about 70 s per page example on two A100s, in
4 bit). When an adapter is trained it is served with `ADAPTER=<folder>` (below), nothing else changes.

## Setup on Grace

About 125 GB of scratch. Light steps on a login node, the rest as batch jobs.

```
cd $SCRATCH && git clone https://github.com/ArroyaveLab/parallax.git
bash $SCRATCH/parallax/local/grace/setup_login.sh
cd $SCRATCH/containers && sbatch $SCRATCH/parallax/local/grace/pull_vllm.slurm
nohup nice -n 19 bash $SCRATCH/parallax/local/grace/download_models.sh > $SCRATCH/models/download.log 2>&1 &
cd $SCRATCH/models && sbatch $SCRATCH/parallax/local/grace/verify_models.slurm   # after the download: FAILED lines: 0
```

Both models are Apache-2.0 and need no Hugging Face login. The revisions are fixed in `download_models.sh`, so a
reading can be repeated with the same weights.

## Reading papers

A job folder is one reading of one paper, with its own copy of the PDF and the prompt, so it can be built on any
machine with parallax (`pip install -e .`) and copied to the cluster. From an extractor folder that lists the paper
(on Grace, run it as `PYTHONPATH=$SCRATCH/parallax/src $SCRATCH/envs/reader/bin/python -m ...`):

```
python -m parallax.local_reader job --project <extractor folder> --paper O101 --reader A \
    --to $SCRATCH/reader_work/jobs/O101_qwen --profile orchid_entries \
    --rules $SCRATCH/parallax/local/rules/oxide_rules_verbatim.md
cd $SCRATCH/reader_work && sbatch $SCRATCH/parallax/local/grace/run_reader.slurm Qwen3.8-27B qwen O101
```

The job folder name is `<paper>_<tag>`, the tag `qwen` or `gemma`. One job serves the model once and reads every
paper named after the tag. The rows land in the job's `output/`; beside them `page_notes.jsonl` (what each page holds
that was left out, and why), `figures_to_read.jsonl` (figures left for a reader agent), `repeats_dropped.jsonl` and
`off_page.jsonl` (rows set aside, with the reason), and `local_reader.json` (time, rows and checker errors per page).

With an adapter: `sbatch --export=ALL,ADAPTER=$SCRATCH/adapters/<name> run_reader.slurm ...`.

## Training an adapter

```
bash $SCRATCH/parallax/local/grace/install_training.sh
python local/training/build_training.py <out> --pages-from <extractor with coded settled rows> \
    --figures-from <extractor with digitised figures>
sbatch --export=ALL,DATA=<out>,STEPS=10 $SCRATCH/parallax/local/grace/train_trial.slurm
sbatch --export=ALL,DATA=<out>,MODEL=gemma-4-31B-it,TAG=gemma $SCRATCH/parallax/local/grace/train_trial.slurm
```

Each training example is the reader's own prompt (the same system prompt, the same page request) with the settled
rows as the answer, so an adapter learns the requests it will be given. Change the prompt and the adapter is trained
again. A page example is 10,000 to 12,500 tokens, a few over 16,000; Qwen trains up to 16,000 and Gemma up to
12,000 on two 40 GB cards, longer ones are skipped.

## On another machine

Any machine with two GPUs of 40 GB or more (or one of 80 GB) runs the same: `vllm serve` with the arguments in
`run_reader.slurm` (one image per request, thinking off), then `python -m parallax.local_reader read <job> --url
http://localhost:<port>/v1 --model <name>`.

## Working on it

Changes come back as a pull request against `main`, with the scores before and after in its description. To keep
the work comparable from one change to the next:

1. **Hold out papers first.** Choose the papers to test on before tuning anything, list them in the pull request,
   and never tune the prompt or train on them. Tune on two or three others.
2. **Score every change** with `scoring/score.py` against settled readings, then read every miss and every extra on
   the page image before counting it. A key cut by checker or topic is coarser than the page, so some "misses" are
   values the prompt rightly leaves out, and some "extras" are right.
3. **Project rules stay word for word.** The rules file is copied from a project's refining loop and is not
   paraphrased; what may change is the program's own instructions (`LOCAL_NOTE` and the requests in
   `local_reader.py`) and its steps.
4. **A value is written as printed.** A model that corrects a misprint, copies a neighbouring line or writes a row
   the table does not have has made an error, whatever the true value is. Figure values come from parallax's
   digitising of the pixels the model gives, never from the model's own numbers.
5. **Tune the prompt first, then the model.** An adapter learns the exact requests it was trained on, so it is
   trained again after the prompt changes. Adapters are not committed: give their training data, steps, base
   revision and where the adapter is kept in the pull request.
6. **Tests.** `pytest` passes, and each bug fixed gets a test that fails on the code before the fix.
