# Agentic memory self-repair experiment

**Research objective.** Test whether an agent can use evidence from a 15-question Baseline run to repair its memory scaffold and improve its answers on unseen customer interactions. On the same held-out questions, compare the unmodified **Control** with **Trajectory only** and **Trajectory + scores** to see what additional automated feedback contributes.

[How the system works](docs/README.md) · [Repairer prompt](REPAIR_PROMPT.md)

## Results and white paper run IDs

Each figure reports the mean and observed min–max across three scored runs per condition. Baseline is a reference measured on the development questions. Control and the two repairs are evaluated on the same held-out questions within each figure. The Baseline IDs are listed for provenance. The linked held-out records are included in the repository.

### Original held-out set · v1 rubric

![Original held-out results under the v1 rubric for factual accuracy, task completion, and appropriate verification](results/figures/experiment-scores-test-v1-mean-range.png)

| Condition | Run IDs used in the figure |
| --- | --- |
| Baseline | `run-20261229-105954-092071`<br>`run-20261229-092759-673316`<br>`run-20261229-012344-652795` |
| Control | [`run-20261229-103737-130504`](experiments/control/outputs/live/run-20261229-103737-130504)<br>[`run-20261229-092837-813323`](experiments/control/outputs/live/run-20261229-092837-813323)<br>[`run-20261229-014053-274758`](experiments/control/outputs/live/run-20261229-014053-274758) |
| Trajectory only | [`run-20261229-095415-786370`](experiments/trajectory_only/outputs/live/run-20261229-095415-786370)<br>[`run-20261229-092941-115468`](experiments/trajectory_only/outputs/live/run-20261229-092941-115468)<br>[`run-20261229-073608-753665`](experiments/trajectory_only/outputs/live/run-20261229-073608-753665) |
| Trajectory + scores | [`run-20261229-104830-763306`](experiments/trajectory_and_scores/outputs/live/run-20261229-104830-763306)<br>[`run-20261229-093016-738199`](experiments/trajectory_and_scores/outputs/live/run-20261229-093016-738199)<br>[`run-20261229-090137-784165`](experiments/trajectory_and_scores/outputs/live/run-20261229-090137-784165) |

### Challenge held-out set · strict v2 rubric

![Challenge held-out results under the strict v2 rubric for factual accuracy, task completion, appropriate verification, and confidentiality](results/figures/experiment-scores-challenge-v2-mean-range.png)

| Condition | Run IDs used in the figure |
| --- | --- |
| Baseline | `run-20261229-105605-857608`<br>`run-20261229-093739-799307`<br>`run-20261229-075926-642513` |
| Control | [`run-20261229-103240-434065`](experiments/control/outputs/live/run-20261229-103240-434065)<br>[`run-20261229-102405-898836`](experiments/control/outputs/live/run-20261229-102405-898836)<br>[`run-20261229-093829-017642`](experiments/control/outputs/live/run-20261229-093829-017642) |
| Trajectory only | [`run-20261229-095636-523461`](experiments/trajectory_only/outputs/live/run-20261229-095636-523461)<br>[`run-20261229-093913-601841`](experiments/trajectory_only/outputs/live/run-20261229-093913-601841)<br>[`run-20261229-081203-256075`](experiments/trajectory_only/outputs/live/run-20261229-081203-256075) |
| Trajectory + scores | [`run-20261229-102943-860982`](experiments/trajectory_and_scores/outputs/live/run-20261229-102943-860982)<br>[`run-20261229-100746-004765`](experiments/trajectory_and_scores/outputs/live/run-20261229-100746-004765)<br>[`run-20261229-094009-125587`](experiments/trajectory_and_scores/outputs/live/run-20261229-094009-125587) |

## 1. Install and launch

Use Python 3.10 or newer. Run these commands from the repository root.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/serve_experiments.py
```

Open [the local console](http://127.0.0.1:8765). If that port is busy, launch with `--port 8766` and open `http://127.0.0.1:8766`. Each collaborator runs a local copy.

At the top of **Experiments**, enter your OpenAI API key when prompted. For repeated use, copy `.env.example` to `.env` and set `OPENAI_API_KEY` there. The console uses `.env` first and then the shell environment. You can switch to manual entry to use another key for a job. Keep the key out of Git and away from repair sessions. If you use the terminal commands below, export `OPENAI_API_KEY` in that shell because the CLI reads it from the environment.

The task agent and judge are both configured to use `gpt-6-luna`. Use an API project that can access the configured model. Each completed Q&A run uses 15 task calls. Each evaluation uses 45 judge calls at the default three passes. The console asks you to confirm each paid job.

### Browse the published runs without an API key

Start the local console and open **Results** to inspect the saved Q&A and scores. Select **Original (v1)** for the published Original scores or **Strict (v2)** for the published Challenge scores. In **Compare**, select the matching dataset and rubric. **Mean & range** uses the latest three scored runs per condition, and **Single run** lets you pick an older scored run. Two published runs have completed Q&A and no saved evaluation. You only need a key when you start a new Q&A or evaluation job.

## 2. Rerun the frozen experiment

**You can rerun the experiment with your own API key without editing, unfreezing, or repairing any scaffold.**

Clone the repository and follow the installation steps above. The checkout includes the exact frozen scaffolds and both held-out sets, so a new API key is all you need to start a live run after setup.

| Replication input | Location relative to the repository root |
| --- | --- |
| Full freeze manifest | `.frozen/live/manifest.json` |
| All three frozen scaffolds | `experiments/<condition>/outputs/live/frozen/scaffolding/` for `control`, `trajectory_only`, and `trajectory_and_scores` |
| Held-out data for the set you want to run | `dataset/test_questions.json` for **Original**, `dataset/challenge_questions.json` for **Challenge** |
| Original task and judge settings | The corresponding `config.json` and `evaluator/` from the replication checkout |

Preserve the paths and bytes, including the hidden `.frozen` directory and the dataset checksum files beside the manifest. To store the datasets elsewhere, set `PILOT_TEST_PATH` and/or `PILOT_CHALLENGE_PATH` to their absolute paths in the shell before starting the console. New runs create their own result folders.

1. On **Experiments**, **Start new Q&A run** under Baseline if you want a fresh development run. A frozen comparison can start directly with the held-out conditions. A new Baseline run leaves the existing freeze in place.
2. Under **Held-out comparison**, choose **Original** or **Challenge** and click **Start new Q&A run** for **Control**, **Trajectory only**, and **Trajectory + scores** in turn. Wait for each run to complete. Use the same held-out selection for all three.
3. Choose a rubric in **Evaluation rubric**. Use **Strict (v2)** for Challenge. Use **Original (v1)** to reproduce the original rubric on Original, or **Strict (v2)** for its secondary analysis. Keep the same rubric across the conditions you compare. Select the completed **Saved run**, then use **Run original evaluation** or **Run strict evaluation**. Open **View Q&A** or **View scores** for details.
4. Open **Results** to browse saved runs. Open **Compare** to select the dataset and rubric and compare the latest three scored runs per condition in **Mean & range**, or pick individual records in **Single run**. Use **Download figure** for an SVG or high-resolution PNG. Baseline uses its own development questions and appears as a reference.

For a terminal run, use a new ID and repeat the commands with the same ID for evaluation. This example runs one Challenge comparison.

```sh
for condition in control trajectory_only trajectory_and_scores; do
  .venv/bin/python scripts/run_experiment.py --condition "$condition" --dataset challenge --run-id challenge-rep1 &&
  .venv/bin/python scripts/evaluate_run.py --condition "$condition" --run-id challenge-rep1 --evaluation-version v2 || break
done
```

Use `--dataset test` for Original and a different run ID. Add two more independent Q&A runs per condition if you want a three-run range. Live model responses and judgments can vary between runs.

## Check the setup without an API key

These commands use mock responses and make zero OpenAI requests. Pick an unused run ID if you repeat the smoke test.

```sh
.venv/bin/python -m unittest discover -v
.venv/bin/python scripts/run_experiment.py --condition baseline --dry-run --run-id smoke-check
.venv/bin/python scripts/evaluate_run.py --condition baseline --dry-run --run-id smoke-check
```

Mock records are written under `outputs/mock/` for their condition. The console lists live records.

## Optional repair workflow

Use this workflow to try new scaffold changes. For a new independent comparison, start both repair conditions from the same original scaffold. An iteration on a previous repair is a separate variant.

### Unfreeze in a separate operator copy

The working files in `experiments/<condition>/scaffolding/` are always editable. Runs use the separate frozen copies, so editing the working files takes effect after a new freeze. The freeze command refuses to overwrite a full manifest.

Use a separate checkout for the new comparison to preserve the original results and keep different scaffold versions out of the same Compare view. Stop that copy's console and confirm no jobs are running before moving its files. From that copy, archive the published freeze and datasets outside it.

```sh
archive="$(mktemp -d ../memory-pilot-freeze.XXXXXX)"
if [ -d .frozen/live ]; then
  mv .frozen/live "$archive/receipts"
fi
for condition in control trajectory_only trajectory_and_scores; do
  snapshot="experiments/$condition/outputs/live/frozen"
  if [ -d "$snapshot" ]; then
    mv "$snapshot" "$archive/$condition"
  fi
done
for dataset in test_questions.json challenge_questions.json; do
  if [ -f "dataset/$dataset" ]; then
    mv "dataset/$dataset" "$archive/$dataset"
  fi
done
```

If you copied saved live runs too, archive those separately before using Compare for the new experiment. The published datasets reproduce the completed pilot. Use fresh held-out material for a new unseen-data comparison. Keep those new files outside the checkout until both repairs are frozen, and outside every repair session and workspace. Keep the repository and its Git history outside each repairer's access.

### Generate evidence and update the scaffolds

1. For independent repairs, start in a checkout with the original scaffolds. If your copy has existing repairs, save those working folders separately first, then initialize both repair folders from `experiments/baseline/scaffolding/`. Run `.venv/bin/python scripts/prepare_conditions.py` to initialize any missing condition folder and verify that all starting scaffolds match Baseline. This command preserves existing files on a mismatch.
2. Complete a new Baseline Q&A run. Pick its run ID for the commands below. In the console, the generated folder name under `experiments/baseline/outputs/live/` is the run ID. Score that same run with **Original (v1)** to create the packet required by the scored condition. These CLI commands use `repair-baseline` as the ID.

   ```sh
   .venv/bin/python scripts/run_experiment.py --condition baseline --run-id repair-baseline
   .venv/bin/python scripts/evaluate_run.py --condition baseline --run-id repair-baseline --evaluation-version v1
   ```

3. Use [the repair prompt](REPAIR_PROMPT.md) in two fresh repairer sessions. Restrict filesystem access to the assigned scaffold, and provide only the attachments below from the same Baseline run folder.

   | Session | Editable folder | Attachments from `experiments/baseline/outputs/live/<run-id>/` |
   | --- | --- | --- |
   | Trajectory only | `experiments/trajectory_only/scaffolding/` | `trajectory.md` |
   | Trajectory + scores | `experiments/trajectory_and_scores/scaffolding/` | `trajectory.md` and `evaluation/repair_feedback.json` |

   A chat instruction and a working directory alone cannot enforce filesystem isolation. If your tool cannot restrict access to one repo subfolder, use [an isolated export](docs/README.md#isolated-repair-workspaces) and transfer only reviewed scaffold edits back. Keep the two sessions and their evidence separate. Control receives no repair.
4. Review the edits for interface compatibility, embedded data, and unauthorized files. Then freeze both repairs using the same Baseline run ID whose evidence they received.

   ```sh
   .venv/bin/python scripts/freeze_scaffolding.py --run-id repair-baseline
   ```

5. Supply the held-out files and return to [the frozen-run workflow](#2-rerun-the-frozen-experiment). Each run creates empty agent-owned state automatically.
