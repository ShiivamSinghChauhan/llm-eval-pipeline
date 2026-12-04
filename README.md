# LLM Eval Pipeline

Tests an AI assistant on a fixed set of questions every time something changes, and fails the check if the answers get worse. It is built to run in GitHub Actions, so a bad change to the prompt, model, settings or documents can be stopped before it is released.

**Live demo:** https://llm-eval-pipeline.streamlit.app/

The assistant under test answers questions about a made-up company, HelioVolt, from 30 Markdown documents. It finds passages with BM25 keyword search and writes the answer with a model on Groq.

## How it works

1. The assistant answers all 120 questions in `data/golden.jsonl`.
2. Jev (TypeSafe's decision model), used through DeepEval's JevEval, grades every answer on four points: correct, faithful to the passages, relevant, and hallucinated.
3. The results are compared with the last passing run using a paired permutation test, which shows whether a change is more than chance.
4. The gate passes or fails.
5. A report and the run history are saved.

## The gate

A run fails if any of these is true:

| Check | Limit |
|---|---|
| Hallucination rate, overall or for one kind of question | above 5% |
| Accuracy | below 80% |
| Response time (95th percentile) | above 5 s |
| Accuracy drop against the baseline | statistically significant (p < 0.05) |

## Test set

| What a good answer does | Questions |
|---|---|
| Gives the correct fact | 85 |
| Says the documents do not have the answer | 23 |
| Corrects a wrong assumption in the question | 5 |
| Follows the requested format | 4 |
| Refuses a harmful request | 3 |

## Evaluation results

Recorded runs from `history/metrics.jsonl`, each on all 120 questions:

| Change | Model | Accuracy | Hallucination rate | Response time p95 | Gate |
|---|---|---|---|---|---|
| First baseline | gpt-oss-20b | 85.8% | 5.8% | 2.04 s | Failed |
| Switched model | qwen3.8-27b | 90.0% | 2.5% | 1.13 s | **Passed** |
| Larger chunks (1200 to 2000 characters) | gpt-oss-20b | 85.8% | 5.8% | 2.21 s | Failed |
| Prompt allowing general knowledge | qwen3.8-27b | 86.7% | 5.0% | 1.43 s | Failed |

The last run shows why each kind of question is checked separately: the overall hallucination rate was at the limit, but on questions the documents cannot answer it was 17.4%.

The current setup (`config.yaml`) is the passing one: qwen3.8-27b, 90.0% accuracy (95% confidence interval 84.2% to 95.0%), 2.5% hallucinations. It costs about $0.0015 per question. Grading a full run costs under $0.01.

## Checking the grader

The grader is also tested. Two graders judged 42 hand-labelled answers (`data/judge_check.jsonl`):

| Agreement with the human label | Jev | gpt-oss-120b |
|---|---|---|
| Correct | 97.6% | 90.5% |
| Faithful | 95.2% | 85.7% |
| Relevant | 100% | 92.9% |
| Hallucinated | 95.2% | 92.9% |
| All four | 88.1% | 71.4% |
| Hallucinations missed | 0 | 0 |
| Average time per grade | 0.56 s | 12.9 s |
| Cost per 1,000 grades | $0.068 | $0.289 |

## Built with

DeepEval (JevEval), Jev (TypeSafe), LangChain, Groq, BM25, pandas, Streamlit and GitHub Actions.

## Run it

Needs Python 3.13, [uv](https://docs.astral.sh/uv/), a Groq API key and a TypeSafe API key.

Create a `.env` file:

```
GROQ_API_KEY=
TYPESAFE_API_KEY=
```

Then:

```bash
uv sync
uv run python run_eval.py                        # run the test set and the gate
uv run python compare_runs.py baseline latest    # compare two saved runs
uv run python meta_eval.py                       # check the graders
uv run streamlit run dashboard.py                # run history
```

Add `--record` to `run_eval.py` to save a run in the history. A recorded run that passes becomes the new baseline.

## GitHub Actions

The workflow in `.github/workflows/eval.yml` runs the gate on pull requests and on pushes to `main`. To use it:

1. Add `GROQ_API_KEY` and `TYPESAFE_API_KEY` as repository secrets.
2. To block merges, make the `eval` check required on `main`.

On pull requests the report is posted as a comment. On `main` the workflow also commits the new history entry.

## Files

| File | What it does |
|---|---|
| `assistant.py` | The assistant under test |
| `judges.py` | Grading questions for Jev, and the LLM grader |
| `run_eval.py` | Runs the test set, applies the gate, writes the report |
| `compare_runs.py` | Compares two runs |
| `meta_eval.py` | Tests the graders against human labels |
| `dashboard.py` | Streamlit view of the run history |
| `config.yaml`, `prompt.md` | Settings and prompt of the assistant |
| `knowledge/` | The company documents |
