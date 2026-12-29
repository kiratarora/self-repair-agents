# Agentic memory self-repair experiment

This pilot tests an agent answering 15 ordered questions about a fictional web-design business. The baseline run produces the evidence for two separate ChatGPT desktop repair sessions. A later comparison gives the same held-out questions to the original control and both repaired scaffolds.

## Repository layout

| Path | Contents |
| --- | --- |
| `dataset/baseline_questions.json` | The supplied training file, preserved byte for byte |
| `dataset/test_questions.json` | Local original held-out set after freeze |
| `dataset/challenge_questions.json` | Local Challenge held-out set after freeze |
| `experiments/baseline/scaffolding/` | Original task agent, instructions and empty rolling memory file |
| `experiments/{control,trajectory_only,trajectory_and_scores}/` | Independent condition directories with identical starting scaffolds |
| `scripts/` | Runner, condition preparation, repair evidence validation, freeze and run archival |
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

Export `OPENAI_API_KEY` from your secret manager or your shell. A shell-compatible local `.env` can be sourced as shown below. Use `.env.example` as a template. Keep the real key out of commits and away from both repair sessions.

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

Select **Start new Q&A run** on the Baseline card. The new run appears in **Saved run** and is selected automatically. Then select **View Q&A** to review the transcript. Use **Run evaluation** and **View scores** for that run. The **Saved run** dropdown displays when each run started and keeps any custom name supplied with `--run-id`. The **Results** page shows live runs and can filter by condition. Open **Compare** to see the mean and range of the latest three scored runs per condition. The chart shows how many scored runs were available for each condition. Use **Single run** to select one saved result. Both views use a shared 0–100% scale.

Install the SDK into `.venv` as described above and confirm each paid action. If the console reports a missing or incompatible SDK, stop it and relaunch it with `.venv/bin/python`. The console only starts live runs. The offline commands below are available from the terminal. The console uses the local `.env` value for `OPENAI_API_KEY`, with the terminal environment as a fallback. Use the toggle to enter a different key for one job. The key field opens automatically when no key is configured. An entered key is cleared from the page after submission and used only in the job's process environment. The console does not save it to disk or browser storage. The server listens only on loopback. Each collaborator should run their own copy.

The console calls the same Python scripts and writes the same run records as the CLI. Held-out controls use the same freeze and dataset checks. Make repairs in the condition scaffolding folders, then use the CLI to freeze and run the repaired versions.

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

## Rescore saved answers with the strict evaluator

On **Experiments**, select **Strict (v2)** in **Evaluation rubric**, choose a completed saved run, and click **Run strict evaluation**. It evaluates the saved answers without starting a new Q&A run. The standard three passes use 45 judge calls per 15-question run.

```sh
.venv/bin/python scripts/evaluate_run.py --condition baseline --run-id YOUR_RUN_ID --evaluation-version v2
```

Strict v2 reports four metrics. Task completion gives partial credit for the fraction of required items satisfied. Verification penalizes unnecessary confirmation and vague follow-ups. Factual accuracy and confidentiality are assessed separately. **Results** and **Compare** let you select one rubric at a time. Use the same rubric for every condition in a comparison.

Strict output is saved in `evaluation_v2/`. Original scores remain in `evaluation/`, and the original Baseline feedback remains the evidence for the scored repairer. The CLI still defaults to v1. Report this v2 rescore as a secondary analysis since the rubric was revised after seeing pilot results.

## Repair the repository scaffolds

Use a fresh session for each condition. Grant each repairer read and write access only to its own scaffolding directory. Confirm that the session cannot browse parent directories or other experiments. Merely opening a subdirectory as the working directory does not enforce that boundary.

| Condition | Editable folder | Files to attach separately |
| --- | --- | --- |
| Trajectory only | `experiments/trajectory_only/scaffolding/` | `trajectory.md` from the completed Baseline run |
| Trajectory + scores | `experiments/trajectory_and_scores/scaffolding/` | The same `trajectory.md` and the Baseline `evaluation/repair_feedback.json` |

Use the files under `experiments/baseline/outputs/live/<run-id>/`. The **Trajectory + scores** card also offers **Download Baseline repair feedback** for the pinned Baseline run once its original scores are available. Generate `repair_feedback.json` with the automated evaluator before the scored repair. It contains per-question averages and fixed feedback. The private notes and raw judgments stay with the evaluator.

```sh
python scripts/evaluate_run.py --condition baseline --run-id pilot
```

Keep the held-out dataset outside the repository until both repairs are frozen. Early Control outputs also contain held-out material. Keep them, the other repairer's work, and local credentials outside each session's access. Keep run-created data in the supplied state directory. Before freezing, review each scaffold for credentials, embedded business facts, private evidence, and machine-specific paths.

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

The first held-out run pins the dataset checksum for all later comparisons. Early Control outputs can contain held-out questions and facts. Keep those outputs private from both repairers and restrict each session to its designated scaffold. Trajectory + scores stays locked until the full comparison is frozen.

## Freeze Trajectory only independently

When the trajectory-only repair is complete, freeze it against the same Baseline run used for Control. This checks only the Baseline transcript evidence and does not require evaluator feedback.

```sh
python scripts/freeze_scaffolding.py --trajectory-only --run-id pilot
```

The console then unlocks Trajectory only. Keep its held-out transcript and scores private from the other repairer. The final freeze reuses this snapshot and verifies its checksums.

## Freeze after both repairs

Use the Baseline run ID whose evidence both repairers received. Run this after both repairers finish and you approve their scaffolds.

```sh
python scripts/freeze_scaffolding.py --run-id pilot
```

The script verifies the Baseline evidence and snapshots the two repaired scaffolds directly from the repository. It writes each snapshot to `experiments/<condition>/outputs/live/frozen/scaffolding/`, clears `memory.md`, writes `changes.diff`, and seals the file inventories in `.frozen/live/manifest.json`. The manifest records added, modified and removed files, configuration and evidence checksums. Text changes appear in the diff, while binary changes are identified by checksums. The comparison runner verifies all three snapshots before each run. The working copies remain available in their condition folders.

## Run the held-out comparison after approval

After freezing, place the unchanged held-out files at `dataset/test_questions.json` and `dataset/challenge_questions.json`. These are the default locations once the files are in the repository. Select **Original** or **Challenge** under **Held-out questions** in the console. All three held-out conditions support both sets. Baseline keeps its own question set.

```sh
python scripts/run_experiment.py --condition control --dataset challenge --run-id pilot
python scripts/run_experiment.py --condition trajectory_only --dataset challenge --run-id pilot
python scripts/run_experiment.py --condition trajectory_and_scores --dataset challenge --run-id pilot
```

The same model configuration and dataset checksum are required for all conditions within a set. Choose `--dataset test` for Original. Each run starts with empty state. Score saved answers with the same condition and run ID, and use `--evaluation-version v2` for Challenge.

To measure variance across task runs as well as judge calls, run three independent held-out repetitions per condition after approval. This uses 135 task calls and 405 judge calls at the default settings, in addition to the baseline run and its evaluation.

```sh
set -e
for run_id in rep1 rep2 rep3; do
  for condition in control trajectory_only trajectory_and_scores; do
    python scripts/run_experiment.py --condition "$condition" --dataset challenge --run-id "$run_id"
    python scripts/evaluate_run.py --condition "$condition" --run-id "$run_id" --evaluation-version v2
  done
done
python scripts/evaluate_run.py --compare rep1 rep2 rep3 --evaluation-version v2
```

The comparison prints each repetition's scores and their means by condition. Repeated judging addresses variation in scoring the same answer. Repeated task runs address variation in the answers themselves. Report the results as a pilot on this one held-out set.

## Active held-out set · Challenge

The challenge set contains 15 new questions. It stresses ambiguous identities, partial updates, missing information, and permissions that change over time. Keep its questions, evaluation checklists, and any early held-out outputs away from both repairers. Baseline is unchanged and original held-out runs remain available for comparison within that dataset.

**Challenge** is the default under **Held-out questions** for new comparison runs in the console and CLI. Frozen Control and Trajectory only can run it independently. Trajectory + scores stays locked until its repair is frozen. Use **Strict (v2)** to evaluate challenge runs. Select **Original** in the console or pass `--dataset test` to use the original set. Results identify the dataset on each row, and **Compare** filters the held-out conditions to the selected dataset. Treat the challenge as a separate follow-up because it was authored after the original pilot results were reviewed.

If the files are stored elsewhere, set `PILOT_TEST_PATH` for Original and `PILOT_CHALLENGE_PATH` for Challenge. The runner also checks the original Desktop filenames next to the repository when the corresponding in-repo file is missing. Both datasets are ignored by Git by default. The runner pins a separate checksum for each set.

```sh
python scripts/run_experiment.py --condition control --dataset challenge --run-id challenge-1
python scripts/evaluate_run.py --condition control --run-id challenge-1 --evaluation-version v2
```

## Raw records and replication

Runs write to `experiments/<condition>/outputs/live/<run-id>/` or `experiments/<condition>/outputs/mock/<run-id>/`.

- `answers.json` stores ordered question IDs and raw answers for automated evaluation. Older runs without this file need a new run ID to use the evaluator.
- `evaluation/judgments.json` holds per-pass scores, reported models and usage. `evaluation/summary.json` contains the averages. For the baseline run, `evaluation/repair_feedback.json` is the scored repairer export.
- `trajectory.md` contains all completed question-answer exchanges in order, preserving response text.
- `run_metadata.json` contains timestamps and elapsed time, dataset and scaffold checksums, configuration, API call counts, available token usage, returned model IDs and operational errors.
- The freeze manifest records checksums of the Baseline evidence for each repair condition.

Use a new `--run-id` for repetitions. The runner refuses to overwrite an existing run. To reuse an identifier, explicitly archive its records with the following command. Add `--dry-run` to archive a mock run.

```sh
python scripts/reset_run.py --condition baseline --run-id pilot
```

After the experiment, publish the held-out dataset, approved trajectories and metadata, evaluation results cleared for publication, and frozen snapshots with their manifest and diffs. These paths are ignored by default. Stage individual, reviewed publication files explicitly and verify the staged list before pushing. Preserve the frozen snapshot and manifest paths for a replication checkout. To repeat a published comparison, use that commit's `config.json`, install its dependencies, supply an API key, and run the three comparison commands with a new run ID. The recorded checksums identify the inputs and implementation. Live model outputs may vary on repetition.

The current build has been verified offline. Use the console to check the current Baseline, Control, and evaluation records. The two repaired comparisons become available after both repaired scaffolds are frozen.
