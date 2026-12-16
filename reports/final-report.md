# ОТК.ai — Reviewing Hackathon Cases Before Publication

Sofiya Serbina · CSS 4007 Artificial Intelligence · Level A · Working report, 16 December 2026

## Fork URL and Final Commit Hash

- [Project fork](https://github.com/vesta-12/css4007-ai-agents-final)
- Application snapshot covered by this report: `76cdf74b2a8bc21f3a583e7d16f140150ce6cc35`.
- The submission revision will be selected after the organizer walkthrough and final documentation check. The full SHA will accompany the fork URL in the submission.

## Demonstrated Level and Functionality

I built ОТК.ai for organizers who need to decide whether a hackathon case gives participants enough information to meet the judging criteria. The application checks the brief, rubric and supporting files together. An organizer can open the source of a finding, inspect proposed changes and export a verified copy.

BondScope illustrates the two decisions at the center of this project. A uniquely matched trade gives the missing price for bond B017. The draft can use that price. The rubric also asks for the closing bid–ask spread, but the supplied tables lack the necessary closing quotes. A trade price cannot supply either quote. The organizer must provide the missing data or revise the criterion.

The project targets the [A-level requirements](../A.md) with one agent, five callable tools, explicit state, conditional execution, bounded recovery and approval of consequential actions.

## Setup and Execution

Use Python 3.12 and Node.js 22 or newer. From the root of a fresh checkout on macOS or Linux, create an isolated environment.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

For live reviews, copy [.env.example](../.env.example) to `.env` only if the file is absent. Set `LLM_API_KEY` or `OPENAI_API_KEY` locally. The [model settings](../src/model_config.py) allow separate document, verification and table models. Choose model IDs available to the account. Keep credentials out of Git.

```bash
python src/inbox_server.py --port 8795
```

Open [the local workspace](http://127.0.0.1:8795/). For a reproducible demonstration, upload only the eight files under [VeloPulse materials](../evaluation/week16/velopulse/materials/). Leave the expected results outside the upload. Enable draft repairs, inspect the match between station, day and round, and confirm it only if the source agrees with the dictionary. Review the evidence and cell differences before downloading the ZIP. Its `materials/` directory contains the case copy. The `OTK/` directory contains the HTML report and a manifest with file hashes.

The application accepts Markdown, TXT, CSV, supported DOCX files or one ZIP. Inputs are limited to 20 files, 500 KiB per file and 5 MiB in total. PDF and OCR are outside this implementation. The service stores cases and review history locally. Starting a live review sends selected material to the configured model provider.

## Architecture and Decisions

| Component | Responsibility |
| --- | --- |
| [Local service](../src/inbox_server.py) and [importer](../src/case_ingest.py) | Validate uploads, preserve original bytes and expose a case-specific workspace. |
| [LangGraph workflow](../src/case_flow.py) | Inspect the input, plan relevant stages, pause for mapping approval and resume from a SQLite checkpoint. A focused retry can reuse completed stages. |
| [Document review](../src/document_quality.py) and [evidence checks](../src/evidence_audit.py) | Check claims against the supplied passages. Python verifies quoted lines and source versions. An unresolved interpretation stays visible. |
| [Agent loop](../src/review_agent.py) and [tools](../src/case_tools.py) | Select tools from observations, validate calls, verify each draft and inspect the new revision. |
| [Export](../src/case_package.py) and [versioning](../src/case_versions.py) | Bind approval to a specific copy, generate a report and recheck corrections as a separate version. |

The organizer authorizes the source and the permitted operation. The model can request an action within that scope. Python decides whether the current evidence satisfies its preconditions. A fresh inspection is required after each repair. This division of responsibilities prevents a proposed value from being counted as an executed change.

## Evaluation Results and Limitations

| Case | Evidence and outcome |
| --- | --- |
| [BondScope](../evaluation/week13/bondscope.json) | Six live tool calls, two verified edits, exact CSV match. B023 stayed blank. A [second matching trade](../evaluation/week13/ambiguous_register.json) blocked both edits in the variant. |
| [Attendance](../evaluation/week13/attendance_demo.json) | The training majority was 0. Three of four validation predictions were correct, giving 0.75 accuracy. This verifies the scoring path on a small fixture. |
| [ShiftPlanner](../evaluation/week14/document-evaluation.json) | The development case exposed conflicting formats, missing inputs and an undefined objective. The paired control produced no false issues in the recorded check. |
| [DemoDock](../evaluation/week15/demodock/reference/validation.json) | Isolated tool validation reproduced six cell changes in four requests. Nineteen findings remained across 18 requests. No model was called. |
| [VeloPulse](../evaluation/week16/velopulse/postfix.json) | The live regression matched 11 distinct issues and six permitted edits with no extras. All eight original files were preserved. The final status was `needs_attention`. |

The [first VeloPulse attempt](../evaluation/week16/velopulse/measurements.json) found 5 of 11 issues. The evaluator declined an incomplete mapping, so the table stage was skipped. A separate assisted attempt encountered provider errors. After the parser fix, the repeat used the same inputs and a scripted confirmation against the frozen reference. The full run took about 296 seconds, including a timeout and retry. The same AI assistant designed and scored this synthetic case. These results support regression testing. An independent organizer walkthrough with KADR is still pending.

The [test record](../evaluation/week16/test-results.md) documents the full suite and reproduction commands. The latest run passed 189 Python tests directly. Five local HTTP tests were blocked at server setup and their handler assertions passed in memory. All ten starter Node.js checks passed separately. The application can still miss a requirement, and a valid citation alone cannot prove that the model interpreted it correctly. A completed workflow never authorizes publication.

## Tool Selection Evidence (C/A)

The model can call `list_materials`, `find_evidence`, `inspect_table`, `repair_table` and `run_baseline`. The runtime restricts the next action when an authorized repair is pending or the latest inspection has become stale.

- In the [ambiguous register trace](../evaluation/week13/ambiguous_register.json), inventory and inspection revealed competing confirmations. The agent stopped after two calls with zero edits.
- In the [attendance trace](../evaluation/week13/attendance_demo.json), the model read the brief and dictionary, inspected both splits and chose the declared majority baseline.
- For an [explanation-only request](../tests/test_audit_regressions.py), the runtime disables tools. The test recovered from one simulated timeout and returned an explanation with zero tool calls.

## State, Multi-step Trace, and Guardrails (A)

The graph stores the case version, goal, permissions, plan, completed runs, skipped stages and stopping reason. The table agent also records validated arguments, tool results, finding IDs and draft revisions. Changing a source invalidates the previous review.

The [complete volunteer run](../evaluation/week14/complex-live.json) contains all 11 calls. The following table groups the matching trace entries.

| Calls | Observation and action |
| --- | --- |
| 1–4 | The model listed the case and retrieved the brief, dictionary and rubric. |
| 5–7 | Inspection identified a trailing space in the ID on line 2. The agent trimmed it, kept the leading zeros and inspected revision 1. |
| 8–9 | The corrected key now matched check-in C01. The agent filled attendance with 1 and checked revision 2. |
| 10–11 | C02 supplied an explicit zero on line 3. The agent filled it and inspected revision 3. The final CSV matched the reference. |

The loop stopped with `model_finished`. The case still had 11 open findings. More recent versions can batch eligible changes under the same rule while retaining cell-level evidence.

The [four guardrail scenarios](../evaluation/week16/test-results.md#a-level-guardrails) cover prompt injection, repeated tool failure, unauthorized actions and exhaustion of the call budget. The web review allows up to 20 model steps and 24 tool calls for its table stage. Two identical rejected tool requests stop the loop. Draft eligibility, approval and download are checked separately. The model has no tool for approving a draft or publishing a case.

## Research Paper and Presentation (A)

I selected Hadi Fadlallah’s [Agentic Data Cleaning Without a Clean Reference: An Experimental Study of Capabilities and Trade-offs](https://arxiv.org/abs/2608.14765). My [presentation plan](paper-selection.md) uses Figure 2 and Tables 13–14 to explain why detection, repair and abstention need separate measures. I will illustrate this with two requests in DemoDock. A confirmed zero justifies a fill for B02. The wrong date leaves B06 unresolved.

## AI Assistance Disclosure

I used ChatGPT and Codex for planning, implementation, interface design, debugging, synthetic cases, test development, evaluation and drafting these reports. The assistants also helped compare the article with the project's design. I selected the topic and paper, set the scope of the repair workflow and reviewed the interface through successive iterations. Generated fixtures, automated approvals in test runs and model-assisted scoring are identified separately from independent user evaluation. I am responsible for checking the results and explaining the implementation at the defense.
