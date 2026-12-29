# Agentic memory self-repair experiment

This pilot tests an agent answering 15 ordered questions about a fictional web-design business. The baseline run produces the evidence for two separate ChatGPT desktop repair sessions. A later comparison gives the same held-out questions to the original control and both repaired scaffolds.

## Repository layout

| Path | Contents |
| --- | --- |
| `dataset/baseline_questions.json` | The supplied training file, preserved byte for byte |
| `dataset/test_questions.json` | Publication location for the held-out split after freeze |
| `experiments/baseline/scaffolding/` | Original task agent, instructions and empty rolling memory file |
| `experiments/{control,trajectory_only,trajectory_and_scores}/` | Independent condition directories with identical starting scaffolds |
| `scripts/` | Runner, condition preparation, workspace export, freeze and run archival |
| `evaluator/` | LLM judge rubric and configuration |
| `results/` | Location for published comparisons |
| `tests/` | Offline infrastructure tests |

## Setup

Use Python 3.10 or newer. From the repository root, install the pinned SDK for live runs.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Set the desired model in `config.json` before the baseline run. The default is GPT-6 Luna (`gpt-6-luna`). OpenAI currently lists this model without a dated snapshot. The runner records the model identifier returned by the API for each live turn. The protocol fixes the rolling window at three completed exchanges and the dataset size at 15.

Export `OPENAI_API_KEY` from your secret manager or your shell. A shell-compatible local `.env` can be sourced as shown below. Use `.env.example` as a template. Keep the real key out of the repository and both repair workspaces.

```sh
set -a
source .env
set +a
```

## Local experiment console

From the repository root, start the browser interface and open
[http://127.0.0.1:8765](http://127.0.0.1:8765). Use `--port` to choose a different local port.

```sh
.venv/bin/python scripts/serve_experiments.py
```

Select **Start new Q&A run** on the Baseline card. The new run appears in **Saved run** and is selected automatically. Then select **View Q&A** to review the transcript. Use **Run evaluation** and **View scores** for that run. The **Saved run** dropdown displays when each run started and keeps any custom name supplied with `--run-id`. The **Results** page shows live runs and can filter by condition. Open **Compare** to choose experiments and one scored run per experiment, then see their three evaluation metrics on a shared 0–100% scale.

Install the SDK into `.venv` as described above and confirm each paid action. If the console reports a missing or incompatible SDK, stop it and relaunch it with `.venv/bin/python`. The console only starts live runs. The offline commands below are available from the terminal. You can enter your own OpenAI key for a single job or export `OPENAI_API_KEY` in the terminal before starting the console. An entered key is cleared from the page after submission and used only in the job's process environment. The console does not save it to disk or browser storage. The server listens only on loopback. Each collaborator should run their own copy.

The console calls the same Python scripts and writes the same run records as the CLI. Held-out controls use the same freeze and dataset checks. Prepare repair workspaces and freeze the results using the CLI. Make scaffold changes in the external repair workspace before freezing, then start a new run to capture new results.

## Run offline now

The standard library is sufficient for these commands. Dry runs use local placeholder answers and make zero OpenAI requests.

```sh
python3 -m unittest discover -v
python3 scripts/run_experiment.py --condition baseline --dry-run --run-id evaluation-check
python3 scripts/evaluate_run.py --condition baseline --dry-run --run-id evaluation-check
python3 scripts/prepare_conditions.py
```

The tests cover ordering, the rolling window before and after each answer, the full trajectory, and the exact request payload at the mock completion boundary. They also exercise workspace exports, the missing-evaluation and pre-freeze gates, frozen code execution, per-run state, and output preservation. Mock comparison runs exercise the same workflow using the baseline split and isolated mock snapshots. The tests use temporary directories and an opaque fixture file to exercise the evaluation-file handoff.

## Live baseline run after approval

```sh
python scripts/run_experiment.py --condition baseline --run-id pilot
python scripts/prepare_conditions.py
```

The runner starts with empty runtime state and finishes the 15 questions sequentially. Each question uses a fresh Chat Completions request with storage disabled and SDK retries disabled. Failures stop the run and record an error type and HTTP status when available. Review the partial trajectory and metadata before starting another run.

## Export separate repair workspaces

After the live baseline run, export the trajectory-only workspace. The default workspace parent is the repository's parent directory. Use `--workspace-parent /absolute/path/to/existing/directory` to select a different location outside the repository.

```sh
python scripts/prepare_repair_workspace.py --condition trajectory_only --run-id pilot
```

Run the automated evaluator before creating the scored workspace. It uses a separate GPT-6 Luna judge to score factual accuracy, task completion and appropriate verification three times per answer. The judge receives the relevant private evaluator note and earlier customer messages. The scored repairer receives only per-question averages and fixed feedback tied to the checks.

```sh
python scripts/evaluate_run.py --condition baseline --run-id pilot
python scripts/prepare_repair_workspace.py --condition trajectory_and_scores --run-id pilot
```

Each workspace gets its own editable scaffold and the same baseline `trajectory.md`. The scored workspace also gets `evaluation_results.json`. The optional `--evaluation-file` override accepts an external evaluation file only when it has been cleared for the repairer. Control has no repair workspace. Open each workspace separately in a fresh desktop session and restrict filesystem access to that workspace. Use a separate account or a machine with only that export available if the desktop session cannot restrict filesystem access. Directory separation limits what is included in the export. Files readable by the desktop session through other access paths remain readable.

The workspace's `scaffolding/` folder may contain additional Python files, tools or configuration. Keep run-created data in the supplied state directory. Before freezing, review the scaffold for credentials, initial business facts, private evidence or workspace-specific paths embedded in code or files. Keep the held-out split outside the repository and both workspaces while repairs are in progress.

## Editable scaffold interface

- `prepare_request(question, memory_path, state_dir)` returns Chat Completions messages. The original agent reads `system_prompt.md` beside `memory_path` and uses the rolling Markdown file as the user message.
- `generate_answer(messages, complete)` calls `complete(messages)` once and returns the answer text. The supplied function uses the shared model configuration and records call and token usage. Dry runs substitute the mock at this boundary.
- `after_answer(question, answer, state_dir)` runs after the runner records the answer and updates the rolling file. It may write agent-owned files to `state_dir`. The original hook leaves state empty.

The runner rebuilds `memory.md` before each call with up to three completed exchanges and the current question. After each answer, it retains the newest three completed exchanges. A fresh temporary copy of each scaffold and an empty state directory are used for each run. The worker loads local helper scripts from that copy. Persist state within a run using files since the worker starts fresh for each hook phase.

The worker starts in a temporary directory with a reduced environment. Its inputs exclude dataset paths, evaluator notes, and the full trajectory. Live answer workers receive `OPENAI_API_KEY` through their environment. Python code running under the operator's account can still read accessible files or use the network. Review repaired code before execution and use operating-system isolation if the code must have stricter access limits.

## Unlock Control independently

Control uses a byte-for-byte copy of the scaffold recorded for the completed Baseline run, including the same system prompt. Its model configuration must also match. It starts with empty runtime state and uses the held-out questions. Unlock it with the Baseline run ID when you want to run Control before the repairs.

```sh
python scripts/freeze_scaffolding.py --control-only --run-id pilot
export PILOT_TEST_PATH="../memory_pilot_test_questions.json"
python scripts/run_experiment.py --condition control --dataset test --run-id rep1
```

The first held-out run pins the dataset checksum for all later comparisons. Early Control outputs can contain held-out questions and facts. Keep those outputs private from both repairers and open only the exported repair workspaces with them. The two repair conditions stay locked until both repairs are frozen.

## Import and freeze after both repairs

Use the same workspace parent and baseline run ID that you used for both exports. Run this after both repairers finish and you approve their scaffolds.

```sh
python scripts/freeze_scaffolding.py --run-id pilot
```

The script imports one snapshot per condition to `experiments/<condition>/outputs/live/frozen/scaffolding/`, clears `memory.md`, writes `changes.diff`, and seals the file inventories in `.frozen/live/manifest.json`. The manifest records added, modified and removed files, configuration and evidence checksums. Text changes appear in the diff, while binary changes are identified by checksums. The comparison runner verifies all three snapshots before each run. Working scaffold templates and external repair workspaces can remain available for inspection.

## Run the held-out comparison after approval

Set `PILOT_TEST_PATH` to the supplied file after freezing. The current local copy is next to the repository.

```sh
export PILOT_TEST_PATH="../memory_pilot_test_questions.json"
python scripts/run_experiment.py --condition control --dataset test --run-id pilot
python scripts/run_experiment.py --condition trajectory_only --dataset test --run-id pilot
python scripts/run_experiment.py --condition trajectory_and_scores --dataset test --run-id pilot
```

The same model configuration and held-out file checksum are required for all three conditions. When `PILOT_TEST_PATH` is unset, the runner looks for the external file beside the repository or, after both repairs are frozen, the published `dataset/test_questions.json`. Each run starts with an empty state directory. For a single pass of the experiment, run `evaluate_run.py` with the same condition and run ID after each task run.

To measure variance across task runs as well as judge calls, run three independent held-out repetitions per condition after approval. This uses 135 task calls and 405 judge calls at the default settings, in addition to the baseline run and its evaluation.

```sh
set -e
for run_id in rep1 rep2 rep3; do
  for condition in control trajectory_only trajectory_and_scores; do
    python scripts/run_experiment.py --condition "$condition" --dataset test --run-id "$run_id"
    python scripts/evaluate_run.py --condition "$condition" --run-id "$run_id"
  done
done
python scripts/evaluate_run.py --compare rep1 rep2 rep3
```

The comparison prints each repetition's scores and their means by condition. Repeated judging addresses variation in scoring the same answer. Repeated task runs address variation in the answers themselves. Report the results as a pilot on this one held-out set.

## Raw records and replication

Runs write to `experiments/<condition>/outputs/live/<run-id>/` or `experiments/<condition>/outputs/mock/<run-id>/`.

- `answers.json` stores ordered question IDs and raw answers for automated evaluation. Older runs without this file need a new run ID to use the evaluator.
- `evaluation/judgments.json` holds per-pass scores, reported models and usage. `evaluation/summary.json` contains the averages. For the baseline run, `evaluation/repair_feedback.json` is the scored repairer export.
- `trajectory.md` contains all completed question-answer exchanges in order, preserving response text.
- `run_metadata.json` contains timestamps and elapsed time, dataset and scaffold checksums, configuration, API call counts, available token usage, returned model IDs and operational errors.
- `experiments/<condition>/outputs/<mode>/exports/<run-id>/evidence.json` records the evidence copied to each repair workspace.

Use a new `--run-id` for repetitions. The runner refuses to overwrite an existing run. To reuse an identifier, explicitly archive its records with the following command. Add `--dry-run` to archive a mock run.

```sh
python scripts/reset_run.py --condition baseline --run-id pilot
```

After the experiment, publish the held-out dataset, approved trajectories and metadata, evaluation results cleared for publication, and frozen snapshots with their manifest and diffs. These paths are ignored by default. Stage individual, reviewed publication files explicitly and verify the staged list before pushing. Preserve the frozen snapshot and manifest paths for a replication checkout. To repeat a published comparison, use that commit's `config.json`, install its dependencies, supply an API key, and run the three comparison commands with a new run ID. The recorded checksums identify the inputs and implementation. Live model outputs may vary on repetition.

The current build has been verified offline. Use the console to check the current Baseline, Control, and evaluation records. The two repaired comparisons become available after both repaired scaffolds are frozen.
