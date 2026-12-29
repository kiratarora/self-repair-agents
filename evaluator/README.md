# Automated evaluator

The rubric defines three independent binary checks for factual accuracy, task completion, and appropriate verification. The judge sees the candidate answer, the current request, earlier customer messages, and the current question's private evaluator note. It receives neither the experimental condition label nor future questions.

The runner defaults to three independent judgments per answer. It averages each check by question and across questions. For the scored repair workspace, feedback uses fixed text tied to the failed checks. The exporter includes no free-form judge text or private reference material. The underlying per-pass scores and returned model IDs remain in the run's evaluation directory.

Use `config.json` in this directory to choose the judge and number of passes. The default judge is GPT-6 Luna (`gpt-6-luna`). It runs in separate calls from the task agent and does not see the condition label. Keep the rubric and judge configuration fixed across comparisons. Automated judging improves repeatability and removes the need for manual graders. Repeated judgments can reduce sampling noise, while systematic errors in the rubric or judge may persist. Save the raw judgments and configuration alongside the summaries for replication.


## Strict evaluator (v2)

Use `--evaluation-version v2` to rescore an existing run. The judge gives a binary mark to each material requirement listed in `requirements_v2.json`. The evaluator averages those marks within each question, then gives each question equal weight in the run mean. Factual accuracy, strict verification and cross-customer confidentiality remain separate binary checks. These checklists apply to the paired 15-question pilot and contain no customer names or agreed values.

Strict scores, checklist marks and the checksums of the rubric and checklist are recorded in `evaluation_v2/`. Original judgments, output and repair feedback remain in `evaluation/`. The scored repairer continues to use the original feedback.

The optional challenge dataset supplies its own private completion checklist inline with each question. The evaluator loads it only for challenge records and sends neither the checklist nor the private reference to the task agent.
