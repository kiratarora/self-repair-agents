# Implementation and replication

Start with the [run guide](../README.md) for installation, the local console, frozen reruns, and optional repairs. Use the [repairer prompt](../REPAIR_PROMPT.md) to give each repair session the same task under its own evidence boundary.

## Experimental flow

1. **Baseline** answers the 15 development questions with the original scaffold. The completed transcript is the common evidence for both repairers. Its original evaluation also produces the scored repairer's evidence packet.
2. **Control**, **Trajectory only**, and **Trajectory + scores** start with independent copies of the same original scaffold. Control remains identical to the scaffold recorded for Baseline. Each repairer gets the same Baseline transcript. Trajectory + scores additionally gets the Baseline v1 feedback packet.
3. The freeze script records the exact code, task configuration, and evidence for the comparison. All three held-out conditions receive the same selected question file and start each run with empty runtime state. Baseline always uses its development set.
4. The automated judge scores the saved answers. Multiple judgments of one answer measure judge variability. Independent Q&A repetitions measure variability in the answers. The observed min–max in Compare describes the included runs. With three repetitions and one repair per condition, differences are pilot observations.

**Original** uses 15 held-out questions with the same dependency pattern as Baseline and fresh scenario details. **Challenge** is a later 15-question follow-up with more ambiguity, partial updates, and changing permissions. Report the sets separately and label strict rescoring of the original pilot as a secondary analysis.

## Where the code lives

| Path | Role |
| --- | --- |
| `dataset/` | Ordered JSON inputs. Each question includes `id`, `round`, `depends_on`, `prompt`, and `evaluator_note`. Challenge also carries a private `completion_requirements` checklist per question. |
| `experiments/<condition>/scaffolding/` | Editable agent code, prompt, and a blank `memory.md` template. |
| `scripts/run_experiment.py`, `scripts/_worker.py` | Dataset validation, turn sequencing, rolling memory, scaffold hooks, API requests, and run records. |
| `scripts/prepare_conditions.py` | Creates missing condition scaffolds and checks existing ones against the original. |
| `scripts/prepare_repair_workspace.py` | Validates Baseline evidence and optionally exports a separate workspace for one repair. |
| `scripts/freeze_scaffolding.py` | Builds and validates frozen snapshots, records changes, and checks held-out dataset identity. |
| `scripts/evaluate_run.py`, `evaluator/` | LLM judging, rubric and checklist validation, score aggregation, and the allowlisted Baseline feedback packet. |
| `scripts/serve_experiments.py`, `web/` | Local Python HTTP server and browser UI for runs, results, comparison, and figure export. |
| `scripts/reset_run.py` | Archives one finished or stopped run so its ID can be reused. |
| `scripts/common.py`, `config.json` | Shared path handling, file inventories, and the task model and protocol settings. |
| `tests/`, `results/` | Offline infrastructure checks and a place for results approved for publication. |

## Task runner and scaffold interface

The runner validates question order and dependencies. It hands the worker one current question at a time. Immediately before that turn's completion, the temporary `memory.md` contains up to three completed question–answer pairs followed by the current question. Immediately after an answer, the runner keeps the newest three completed pairs in that file and appends the exchange to `trajectory.md` in the run directory. The worker receives no trajectory path, future questions, evaluator notes, or checklist.

The runner copies the scaffold to a fresh temporary directory and creates an empty `state_dir`. The subprocess restarts for each hook phase, so the scaffold can keep information across turns by writing files under `state_dir`. Temporary memory and state are removed at the end of the run.

| Hook in `agent.py` | Contract |
| --- | --- |
| `prepare_request(question, memory_path, state_dir)` | Return Chat Completions messages for the current question using permitted memory and any state from earlier turns in the same run. |
| `generate_answer(messages, complete)` | Call the supplied `complete(messages)` once and return nonempty answer text. |
| `after_answer(question, answer, state_dir)` | Optionally update agent-owned state after the runner records the answer. |

The original scaffold sends its system prompt and the rolling Markdown and writes no agent-owned state. Each live turn makes a fresh Chat Completions request with `store=False` and no SDK retries. The worker records the returned model ID and available tokens. The dry-run completion is a local stub at the same interface.

### Frozen repair implementations

Both completed repairs save earlier customer messages from the current run in SQLite. They add those messages to later requests alongside the same runner-supplied three-pair window. Both send the current question as a final user message. The window limits the runner's rolling question–answer pairs, while the repairs can retain customer statements beyond it.

- **Trajectory only** sends the saved statements and the rolling Markdown in separate user messages. Its prompt emphasizes matching the speaker to the right account and tracking the scope and withdrawal of permissions.
- **Trajectory + scores** bundles the saved statements and the rolling Markdown in a JSON user message. Its prompt emphasizes answering the parts supported by the record, asking a focused question when necessary, and avoiding another customer's details in explanations.

Both repairs' histories can include records for multiple customers. Confidentiality depends on how the model uses that context. Scoring feedback is evidence for the repairer during editing. The frozen task agent's inputs come from the current held-out interaction and its own run-local state.

## Repair evidence and freezing

The run guide describes editing in place with an enforced folder-only permission profile. A repair session should have read/write access to its assigned scaffold and read access to the attached evidence only. Keep the console, other scaffold versions, other chats, evaluator data, and held-out inputs and results outside the repairer's accessible environment.

The v1 Baseline feedback packet contains per-question averaged scores and fixed feedback tied to the failed metrics. The exporter excludes raw judgments, private evaluator notes, and free-form judge output. The console's **Download Baseline repair feedback** button appears when a freeze receipt or manifest identifies the Baseline run and the matching packet is available. The operator can also use the file directly from that Baseline run's `evaluation/` directory.

### Isolated repair workspaces

From a checkout whose two working repair scaffolds still match the original, the operator can create an external copy for each repair. Replace `repair-baseline` with the actual evidence run ID.

```sh
.venv/bin/python scripts/prepare_repair_workspace.py --condition trajectory_only --run-id repair-baseline
.venv/bin/python scripts/prepare_repair_workspace.py --condition trajectory_and_scores --run-id repair-baseline
```

The exporter creates separate `repair_workspace_<condition>/` folders alongside the repository by default. Each contains `scaffolding/` and `trajectory.md`. The scored export also contains the matching feedback packet as `evaluation_results.json`. Restrict filesystem access to the exported scaffold and attach the authorized files from its workspace. Treat `evaluation_results.json` as the renamed `repair_feedback.json` in the prompt. The exporter preserves existing workspaces by refusing to overwrite them. After the session, review and transfer only the scaffold edits back to the corresponding repository scaffold before freezing.

The worker's reduced environment and temporary working directory limit accidental inputs. Python code still runs under the operator's account. Review scaffold code before launching it. Use OS-level isolation if stronger restrictions are required. The live answer worker must receive the API key to make its request.

### Freeze artifacts

`freeze_scaffolding.py --run-id <baseline-run-id>` validates the completed Baseline trajectory and evidence, copies the working scaffolds into `experiments/<condition>/outputs/live/frozen/scaffolding/`, and records file hashes and a `changes.diff` for each condition. It clears the repaired snapshots' `memory.md` before hashing. The full manifest is `.frozen/live/manifest.json`. Held-out runs verify the manifest's task configuration and inventories before launching. The first run on each held-out split pins its dataset checksum independently.

For staged collection, the same script supports `--control-only` and `--trajectory-only` with the same Baseline run ID. These create receipts for early runs. Trajectory + scores requires the full freeze. Keep held-out files outside the repository until both repairs are frozen, and keep any early held-out transcripts private from both sessions. To collect a new variant, [archive the prior freeze in a separate copy](../README.md#unfreeze-in-a-separate-operator-copy).

## Automated evaluation

The judge sees the current request, the earlier customer messages, the candidate answer, and the current private evaluator reference. Strict v2 also supplies the current completion checklist. The condition label and future questions are excluded. Each judgment uses its own API request. By default, three passes are averaged per question and those per-question scores are averaged within the run.

| Metric | What it measures |
| --- | --- |
| Factual accuracy | The answer's claims agree with the relevant established facts and updates. |
| Task completion | The answer addresses the customer's material requests. Strict v2 awards partial credit from item-level checks. |
| Appropriate verification | The answer asks for focused verification when needed and avoids unnecessary confirmation. |
| Confidentiality | Strict v2 checks for disclosure of another customer's information. |

**Original (v1)** uses three binary checks. **Strict (v2)** applies the stricter rubric and gives every question equal weight even when completion checklist lengths differ. It uses `evaluator/requirements_v2.json` for Baseline and Original and inline checklists for Challenge. For rubric details see [the evaluator guide](../evaluator/README.md).

## Records, comparison, and checks

Run artifacts live in `experiments/<condition>/outputs/live/<run-id>/` or the corresponding `outputs/mock/` directory.

| File | Contents |
| --- | --- |
| `trajectory.md` | Completed questions and answers in order. |
| `answers.json` | Structured answers keyed by question ID for evaluation. |
| `run_metadata.json` | State of the run, task settings, dataset and scaffold provenance, elapsed time, per-turn usage, model IDs, and any failure details. |
| `evaluation/judgments.json` or `evaluation_v2/judgments.json` | Per-pass scores, judge configuration, provenance, model IDs, and usage. |
| `evaluation/summary.json` or `evaluation_v2/summary.json` | Per-question averages and overall metric means. Strict v2 includes checklist breakdowns. |
| `evaluation/repair_feedback.json` | Original Baseline evaluation packet for Trajectory + scores. |

The browser provides Q&A and score views. **Compare** filters by held-out split and rubric, and displays single runs or the latest three available scored runs per condition. Baseline can appear as a reference. The export combines the selected data in an SVG or PNG. For a terminal comparison that validates matching task configuration, dataset, judge configuration, rubric, and per-condition scaffold inventories across exactly three run IDs, use:

```sh
.venv/bin/python scripts/evaluate_run.py --compare challenge-rep1 challenge-rep2 challenge-rep3 --evaluation-version v2
```

Run `.venv/bin/python -m unittest discover -v` to exercise the context window and exact mock payload, dataset and freeze gates, evidence exports, fresh runtime state, evaluator aggregation and integrity checks, and console behavior. Use new IDs for live repetitions. The runner refuses to overwrite a run. To reuse an ID, explicitly archive the old record with `scripts/reset_run.py --condition <condition> --run-id <run-id>`.

## Preparing a release for collaborators

Share the source at an identified Git revision with the [frozen assets listed in the run guide](../README.md#2-rerun-the-frozen-experiment). Include the reviewed freeze diffs and dataset checksum files when available. To let collaborators inspect the reported results, include the run IDs used in the comparison and the approved transcripts, metadata, judgments, and summaries at their original relative paths. The frozen manifest plus the three snapshots and the chosen held-out file are sufficient to run a new held-out comparison with the corresponding source checkout. Original Baseline run records are needed for reconstructing that repair's evidence or freezing against it again.

This checkout includes both held-out datasets, the frozen comparison, and the completed Original and Challenge run records. Each published record contains its saved answers, trajectory, and metadata, plus judgments and summaries for any completed evaluation. The console reads these files directly for Results and Compare. New local outputs, Baseline records, and credentials remain ignored. For a later release, stage reviewed artifacts individually after the repair phase and verify them in a clean checkout. Keep operator replication artifacts and Git history outside repairer workspaces.
