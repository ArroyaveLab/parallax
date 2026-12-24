# Open models as readers (in testing)

`parallax.local_reader` lets an open vision model read a paper in place of a reader agent: Gemma 4 31B, served by
vLLM. The model only reads one page image at a time and writes rows; the program does the rest (page order, row
numbers, the checker, asking for fixes, tables column by column, the running text beside a table, figures). The aim
is the ORCHID pass: two local readers in place of the two Sonnet readers, with a Claude reviewer settling their
disagreements as before.

The two readers are two Gemma readings made to differ. Reader B sees the page at another zoom, reads the tables
before the rest of the page, and samples with a fixed seed (`VARIANTS` in `local_reader.py`); a job made with
`--reader B` is read that way. Their fine-tuned adapters are trained on separate halves of the papers
(`build_training.py --half A` and `--half B`), so they do not learn the same papers' mistakes. Values both readers
write alike can still share an error the same weights make, so the reviewer's checks on the page stay as they are.

**Models that may not be used.** Texas's prohibited technologies list
(<https://dir.texas.gov/information-security/covered-applications-and-prohibited-technologies>) bars the software of
Alibaba (Qwen), DeepSeek, Zhipu (GLM), Moonshot (Kimi), Baidu, ByteDance, Tencent, MiniMax, StepFun, iFlytek, Xiaomi,
the Beijing Academy of Artificial Intelligence and others, with their affiliates, from A&M devices and networks; the
A&M System reads it to cover open-weight models run locally. `parallax.prohibited` refuses such a model, or one built
on it, by name, config or base model, and the reader, the job scripts and the trainer all call it. Check a new
model with `python -m parallax.prohibited <name or folder>` before downloading it.

This folder holds what runs it on the Texas A&M HPRC Grace cluster, the fine-tuning of a LoRA adapter, and the
scorer used in the tests.

| Path | What is in it |
|---|---|
| `grace/setup_login.sh` | the reader's Python environment and the Hugging Face download tool (login node) |
| `grace/pull_vllm.slurm` | vLLM 0.35.0 as the official container (batch job) |
| `grace/download_models.sh`, `grace/sha256.list`, `grace/verify_models.slurm` | the model at the tested revision, and the check of every weight file |
| `grace/run_reader.slurm` | serves one model on a node with two A100s and reads job folders |
| `grace/install_training.sh`, `grace/train_trial.slurm` | the fine-tuning libraries, and a short training run that ends by serving the adapter |
| `training/build_training.py`, `training/train_lora.py` | training examples from settled readings, and the 4-bit LoRA training |
| `rules/oxide_rules_verbatim.md` | 70 rules of the oxide project, word for word, that the local readers get with the ORCHID-entries prompt |
| `scoring/score.py` | a reading of one paper against its settled rows: found, missed, wrong sign, extra |
| `rules/gemma_rules.md`, `rules/inkling_rules.md`, `rules/inkling_scout_rules.md` | the rules Gemma and Inkling get on top of the protocol (readers A and B, and Inkling's scout) |
| `sol/run_readers.slurm` | reads papers with Gemma, Inkling or Muse on ASU Sol, one GPU per reading (three readings per paper, two for Muse) |
| `sol/setup_muse.sh` | Muse's vLLM nightly and its weights at the tested revision, in scratch |
| `vision/setup_vision.sh`, `vision/run_readers.slurm`, `vision/submit.sh` | the same readings on TAMUS VISION, several papers per task (untested) |

## Status (2026-12-12)

Tested on two settled oxide papers (Goldstein et al. 1961, vaporization of La2O3 and Nd2O3, 168 values; Lilova et
al. 2019, spinel calorimetry, 87 values), against the rows two Sonnet readers and a Claude reviewer settled:

| Reader | Paper 1 | Paper 2 |
|---|---|---|
| Sonnet, the second reader of the settled pair | 133 found, 35 with the wrong sign | 87 |
| Gemma 4 31B, base model | 162 found, 3 wrong sign, 3 wrong values | stopped on p.2 by a refused request; to rerun |

What is missing is mostly values in the running text beside a table; the request for the running text (in the code
now) is not yet scored, nor is reader B. A request the server refuses now costs only that step of the page, and the
server's reason is logged with the page. The base model did not read the one figure tried (no usable axes or
markers). No fine-tuned adapter exists yet: the training was run only as a sizing trial (about 70 s per page example
on two A100s, in 4 bit). When an adapter is trained it is served with `ADAPTER=<folder>` (below), nothing else
changes.

## Gemma and Inkling on ASU Sol (2026-12-22)

Two open models were tested as the ORCHID pass's readers on 38 papers of a review of surface energetics in oxides,
sulfides and selenides, each paper read three times (reader A, reader B and the scout), one reading per 80 GB A100 on
ASU's Sol cluster (`sol/run_readers.slurm`). The key is the Sonnet pass of the same papers: two readers, a scout and a
Claude reviewer, settled on the page images, plus the values the scout found and both readers missed. The rules each
model gets on top of the protocol, and the reader fixes below, were written from mistakes on a pilot paper and 9 of the
38; the other 29 were not looked at while tuning and are the test.

Values from the text and tables of the 29 test papers (2,241 in the key), matched by page and number:

| Model | Reader A | Reader B | A and B together | Rows outside the key, per reader |
|---|---|---|---|---|
| Inkling 2 Mini (Thinking Machines) | 2,047 | 2,101 | 2,141 (95.5%) | about 1,100 |
| Gemma 4 31B (Google, 4-bit) | 2,060 | 2,059 | 2,091 (93.3%) | about 2,600 |

The rows outside the key are mostly values the protocol leaves out (facet area fractions, bond lengths, IR bands,
table labels); they cost the reviewer time, not accuracy. What both readers of a model miss is mostly side values:
chemical potential limits, desorption temperatures, transition sizes. A third of what both Gemma readers miss is the
signed energy differences of one paper whose signs a math font hides (below).

Gemma copies numbers from the text layer, Inkling reads them off the page image. Two faults of the text layer cost
Gemma most, and the reader now handles both.

- A table cell that prints a second value in parentheses ("257 (20529)") gave only its first value. Columns of such
  cells are now asked for the value in parentheses too (`_second_values`). In the test papers it came into play on one
  table, and all 12 values it added are in the key.
- Old math fonts (Mathematical Pi and its Universal and Advent copies) store signs as digits with no map back, so the
  text layer shows "20.043" for -0.043 and "2876" for 28 +/- 6. Eight of the 38 papers have them. The reader now
  tells the model on such a page what the digits stand for, and puts the sign back from the font
  (`SYMBOL_DIGITS`, `_set_written_signs`). Checked against the 114 key values where it applies, every repair agreed.
  Replayed on Gemma's existing readings it lifts Gemma from 91.7% to 93.3% of the values of all 38 papers and loses
  none. The readings above were made before it, and it was built from one of the test papers (Ricca et al. 2015), so
  it still needs a test on papers it was not built from.

Settings, as tested:

| | Inkling | Gemma |
|---|---|---|
| Model | `thinkingmachines/Inkling-2-Mini` | `google/gemma-4-31B-it-qat-w4a16-ct` |
| vLLM | 0.35, `--reasoning-parser inkling`, `--max-model-len 65536` | 0.34, `--reasoning-parser gemma4`, `--max-model-len` 131,072 |
| Reader | `--max-tokens 32000 --temperature 1.0`, seeds 11 (A), 7 (B), 23 (scout), reasoning effort medium with a low-effort retry | `--max-tokens 8000`, variants A and B as in `VARIANTS` |
| Rules (`job --rules`) | `rules/inkling_rules.md`, the scout `rules/inkling_scout_rules.md` | `rules/gemma_rules.md`, the scout none |
| Both | `--read-figures none --no-whole-text --text-every-page` (the Gemma scout without `--text-every-page`) | |

Figures were not read in this test.

## Graphs, and Muse Glimmer on ASU Sol (2026-12-23)

Ten papers of an oxide thermochemistry list were read with graphs on (`--read-figures all --split-panels
--figures-from-captions`), against the Sonnet pass of the same papers. The graph key is the 258 points both Sonnet
readers digitised alike. The printed-value key is the 401 values both Sonnet readers wrote alike with the same ORCHID
property code.

Inkling with graphs on found 97 (reader A) and 107 (reader B) of the 258 points, and 123 and 195 of its own points,
on graphs Sonnet read, matched no Sonnet point. Full runs with Inkling therefore keep `--read-figures none`, so each reading only lists the
graphs that hold data (`figures_to_read.jsonl`) for another reader.

Muse Glimmer 1.5 30B (Meta, BF16) read the same papers twice, with graphs on, the same prompt and Inkling's rules.
Inkling's printed values below are from its graphs-off readings.

| | Inkling A | Inkling B | Muse A | Muse B |
|---|---|---|---|---|
| Printed values found (of 401) | 385 (96.0%) | 387 (96.5%) | 399 (99.5%) | 398 (99.3%) |
| Graph points found within 5% of the tick span (of 258) | 97 (38%) | 107 (41%) | 70 (27%) | 192 (74%) |
| Graph points written | 370 | 405 | 866 | 920 |

- Most of the printed-value gap is one paper of 76 values, which Inkling read to 63 and 64 and Muse to 76 and 75. On
  the other nine the two models are close.
- Muse's reader A misread the axis tick labels on three papers and matched no key point there, while reader B found nearly every key point on six papers. One reading of
  a graph is not enough. A point is kept when both readings agree, and the rest go to the page image.
- Muse listed every graph Inkling's three readers listed (31) and 12 more, but wrote points for only 24 of its 43.
  A scanned paper gave neither reader usable points.
- A page took about 16 minutes per reading on one A100, graphs included. Inkling with graphs off took about 7.4.

Settings, as tested:

| | Muse |
|---|---|
| Model | `meta-models/Muse-Glimmer-1.5-30B`, revision `4bc2b405`, Apache-2.0 with Meta's usage policy, passes `parallax.prohibited` |
| vLLM | nightly `0.36.0rc1.dev727+gc966421b2` (image input for this model is only in vLLM main, PR 75696), `--reasoning-parser muse_glimmer --generation-config auto --max-model-len 65536` |
| Reader | `--max-tokens 32000 --temperature 1.0`, seeds 11 (A) and 7 (B), reasoning effort high with a low-effort retry, `--read-figures all --split-panels --figures-from-captions --text-every-page --no-whole-text` |
| Rules (`job --rules`) | `rules/inkling_rules.md` |

`sol/setup_muse.sh` builds the nightly and fetches the weights. At start vLLM logs that it could not find the
reasoning token IDs on its own; the readings were complete regardless.

A copy or a zip can drop a job's empty `output/` folder, and the first Sol pilot lost all 30 readings that way. The
reader now makes the folder when it is missing.

## On TAMUS VISION (untested)

The scripts in `vision/` have not been run on VISION. They follow its documentation (partition `def`, a 48-hour
limit, GPU count and time required) and keep the model settings of `sol/run_readers.slurm`, which were tested. Treat
the first run as the test: a few papers, then compare the readings with the same papers read on Sol.

One change from Sol: a task serves the model once and reads `PER` papers (default 10) in turn, so loading the weights
and compiling is paid once per group of papers, not once per paper. A task still uses one GPU (an H200 of 141 GB),
with the same settings as an 80 GB A100 on Sol.

```
git clone https://github.com/ArroyaveLab/parallax.git && mkdir -p work && cp -r parallax/src work/parallax-src
cd work   # put jobs/ here, made with `local_reader job` as below
READERS=<scratch folder>/readers MODELS="inkling muse" bash ../parallax/local/vision/setup_vision.sh
READERS=<scratch folder>/readers MODEL=inkling DRY=1 bash ../parallax/local/vision/submit.sh papers.txt
READERS=<scratch folder>/readers MODEL=inkling bash ../parallax/local/vision/submit.sh papers.txt
```

`submit.sh` checks that every job folder exists and works out the array size. `PER`, `MAX` (tasks at once),
`ACCOUNT` and `QOS` are optional; `DRY=1` prints the sbatch line only. Not known yet: which Python a fresh login
gives (setup needs 3.10 or later), whether large downloads must go through a data transfer node, and the time a page
takes on an H200. Inkling and Gemma were not pinned to a revision on Sol, so `setup_vision.sh` writes the revision it
downloads to `revisions.txt` in READERS; Muse stays at the revision of `sol/setup_muse.sh`.

## Setup on Grace

About 70 GB of scratch. Light steps on a login node, the rest as batch jobs.

```
cd $SCRATCH && git clone https://github.com/ArroyaveLab/parallax.git
bash $SCRATCH/parallax/local/grace/setup_login.sh
cd $SCRATCH/containers && sbatch $SCRATCH/parallax/local/grace/pull_vllm.slurm
nohup nice -n 19 bash $SCRATCH/parallax/local/grace/download_models.sh > $SCRATCH/models/download.log 2>&1 &
cd $SCRATCH/models && sbatch $SCRATCH/parallax/local/grace/verify_models.slurm   # after the download: FAILED lines: 0
```

Gemma 4 is Apache-2.0 and needs no Hugging Face login. The revision is fixed in `download_models.sh`, so a reading
can be repeated with the same weights.

## Reading papers

A job folder is one reading of one paper, with its own copy of the PDF and the prompt, so it can be built on any
machine with parallax (`pip install -e .`) and copied to the cluster. From an extractor folder that lists the paper
(on Grace, run it as `PYTHONPATH=$SCRATCH/parallax/src $SCRATCH/envs/reader/bin/python -m ...`):

```
python -m parallax.local_reader job --project <extractor folder> --paper O101 --reader A \
    --to $SCRATCH/reader_work/jobs/O101_gemma --profile orchid_entries \
    --rules $SCRATCH/parallax/local/rules/oxide_rules_verbatim.md
python -m parallax.local_reader job --project <extractor folder> --paper O101 --reader B \
    --to $SCRATCH/reader_work/jobs/O101_gemma_b --profile orchid_entries \
    --rules $SCRATCH/parallax/local/rules/oxide_rules_verbatim.md
cd $SCRATCH/reader_work
sbatch $SCRATCH/parallax/local/grace/run_reader.slurm gemma-4-31B-it gemma O101
sbatch $SCRATCH/parallax/local/grace/run_reader.slurm gemma-4-31B-it gemma_b O101
```

The job folder name is `<paper>_<tag>`, the tag `gemma` for reader A and `gemma_b` for reader B. One job serves the
model once and reads every paper named after the tag. The rows land in the job's `output/`; beside them `page_notes.jsonl` (what each page holds
that was left out, and why), `figures_to_read.jsonl` (figures left for a reader agent), `repeats_dropped.jsonl` and
`off_page.jsonl` (rows set aside, with the reason), and `local_reader.json` (time, rows and checker errors per page).

With an adapter: `sbatch --export=ALL,ADAPTER=$SCRATCH/adapters/<name> run_reader.slurm ...`.

## Training an adapter

```
bash $SCRATCH/parallax/local/grace/install_training.sh
python local/training/build_training.py <out_a> --half A --hold-out <held-out ids> \
    --pages-from <extractor with coded settled rows> --figures-from <extractor with digitised figures>
python local/training/build_training.py <out_b> --half B --hold-out <held-out ids> \
    --pages-from <extractor with coded settled rows> --figures-from <extractor with digitised figures>
sbatch --export=ALL,DATA=<out_a>,TAG=gemma,STEPS=10 $SCRATCH/parallax/local/grace/train_trial.slurm
sbatch --export=ALL,DATA=<out_b>,TAG=gemma_b,STEPS=10 $SCRATCH/parallax/local/grace/train_trial.slurm
```

Each training example is the reader's own prompt (the same system prompt, the same page request) with the settled
rows as the answer, so an adapter learns the requests it will be given. Change the prompt and the adapter is trained
again. A page example is 10,000 to 12,500 tokens, a few over 16,000; Gemma trains up to 12,000 on two 40 GB cards,
longer ones are skipped.

## On another machine

Any machine with two GPUs of 40 GB or more (or one of 80 GB) runs the same: `vllm serve` with the arguments in
`run_reader.slurm` (one image per request, thinking off), then `python -m parallax.local_reader read <job> --url
http://localhost:<port>/v1 --model <name>`. The prohibited-model rule above holds on any A&M machine.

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
