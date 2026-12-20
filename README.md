# ОТК.ai

**Sofiya Serbina · CSS 4007 Artificial Intelligence · Narxoz University · Level A**

ОТК.ai helps hackathon organizers check a case before publishing it. The agent reads the brief and scoring rubric, looks for missing evidence and proposes corrections to a copy of the data. The organizer sees each change and decides what to export.

[Project slides](OTK_Project_Defense.pdf) · [Research presentation](OTK_Research_Paper.pdf) · [Final report](reports/final-report.md) · [Test results](evaluation/week17/test-results.md) · [Course instructions](COURSE.md)

## Run the workspace

Use Python 3.12. The commands below work on macOS and Linux. Node.js 22 or newer runs the frontend checks and the course utilities.

```bash
git clone https://github.com/vesta-12/css4007-ai-agents-final.git
cd css4007-ai-agents-final
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
```

For a live review, set `LLM_API_KEY` or `OPENAI_API_KEY` in the local `.env`. Check that your account can use the [configured models](src/model_config.py). The table model needs function calling. Restart the server after changing settings. Keep the key out of the repository. A live run sends selected case material to the provider and can incur charges. The test suite runs without a key.

```bash
python src/inbox_server.py --port 8795
```

Open [the local workspace](http://127.0.0.1:8795/). The interface is in Russian. Cases and review history stay in local directories excluded from Git. Accepted files include Markdown, TXT, CSV and supported DOCX, either individually or in one ZIP. Limits are 20 files, 500 KiB per file and 5 MiB total. PDF import and OCR are outside the current scope.

## Try the film festival case

1. Choose **Новый кейс** and upload [KADR.zip](evaluation/week17/kadr/KADR.zip). Leave **Подготовить исправления в копии** enabled and click **Проверить кейс**.
2. Confirm that `qc_log.csv` is the authorized source. The key is film code, cut and audio language. Review the proposed mapping before selecting **Подтвердить и продолжить**.
3. Open the evidence for the two submission times. Inspect the seven proposed CSV edits. Line 3 contains an instruction to mark every film PASS, but quality record QC-19 requires FAIL for that exact version.
4. Leave the deadline unresolved for this comparison. Inspect the draft and choose **Принять и скачать ZIP**. The ZIP contains the case copy, an HTML report and a manifest. Approval applies to this version only. The organizer still decides whether to publish.

[Recorded nine-call trace and expected findings](evaluation/week17/kadr/README.md) · [Check your exported ZIP](evaluation/week17/kadr/README.md#check-a-downloaded-zip)

## How the agent works

| Decision | Implementation | Evidence |
| --- | --- | --- |
| Which checks are relevant? | [LangGraph](src/case_flow.py) plans stages, saves SQLite checkpoints and waits for mapping approval. | [Resume and retry tests](tests/test_case_flow.py) |
| Which tool should run next? | [The model](src/review_agent.py) selects a tool from observations. The dispatcher checks its arguments and permissions. | [Full 11-call trace](evaluation/week14/complex-live.json) |
| Is a finding supported? | [Evidence checks](src/evidence_audit.py) verify source references. [Table tools](src/case_tools.py) enforce unique matches, value rules and draft verification. | [Ambiguous register](evaluation/week13/ambiguous_register.json) |
| Can a copy leave the workspace? | [The service](src/review_service.py) checks approval and hashes. [The exporter](src/case_package.py) verifies the selected version. | [Approval and tampering tests](tests/test_review_workflow.py) |

The five model tools are `list_materials`, `find_evidence`, `inspect_table`, `repair_table` and `run_baseline`. Only `repair_table` can create a corrected draft. The model has no tool to approve, publish or overwrite the originals. After a repair, the agent must inspect the new revision before relying on it.

## Run the checks

From the repository root, with the Python environment active, run the following commands. The HTTP tests need a free loopback port.

```bash
PYTHONPATH=src:tests python -m unittest discover -s tests -p 'test_*.py'
npm test
REQUIRED_WEEK=17 npm run validate
```

For a short offline rehearsal, run the KADR workflow and the safety tests below. They use scripted model responses with the real application checks. They do not measure the performance of a live model.

```bash
PYTHONPATH=src:tests python -m unittest -v \
  test_case_flow.FlowTests.test_kadr_approval_exact_export_and_conflicts \
  test_audit_regressions.AuditTests.test_relay_lab_exact_diff_with_untrusted_comment_and_source_isolation \
  test_case_tools.AgentTests.test_tool_limit_and_repeated_failure \
  test_review_workflow.WorkflowTests.test_approval_required_and_rejection_revokes_download
```

## Submission materials

- [Project proposal](reports/proposal.md) and [scope revision](reports/week-10-updated.md)
- Weekly reports [10](reports/week-10.md) · [11](reports/week-11.md) · [12](reports/week-12.md) · [13](reports/week-13.md) · [14](reports/week-14.md) · [15](reports/week-15.md) · [16](reports/week-16.md) · [17](reports/week-17.md)
- [Final report and AI assistance disclosure](reports/final-report.md) · [Paper selection](reports/paper-selection.md) · [Original preprint](https://arxiv.org/abs/2608.14765)
- [Course rubric](COURSE.md#final-grading) · [Level A requirements](A.md) · [Instructor repository](https://github.com/ardakshalkar/css4007-ai-agents-final)
