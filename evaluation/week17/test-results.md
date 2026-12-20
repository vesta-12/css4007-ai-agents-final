# Final evaluation

Sofiya Serbina · CSS 4007 · 20 December 2026

I tested a clean checkout of [revision b5ca3e0](https://github.com/vesta-12/css4007-ai-agents-final/commit/b5ca3e052e1324a7b45674b61623e166ee959f4e) with Python 3.12.14, Node.js 24.21.0 and macOS. I installed the pinned requirements in a new virtual environment. The local HTTP endpoints used real loopback sockets. Automated tests used controlled responses for model calls. The [recorded KADR review](kadr/README.md) used live models on 16 December.

## Results

| Check | Result | Scope |
| --- | --- | --- |
| Python discovery | 203 passed, 0 failed, 0 skipped | Includes the KADR regression, UI checks and all five HTTP tests. |
| Node.js | 10 passed, 0 failed, 0 skipped | Separate starter utilities and grading checks. |
| Local server | Passed | Started the actual entry point, loaded the home page, scripts, icon and styles, listed six examples, imported KADR and opened its workspace. A missing key returned 503. |
| Downloaded KADR export | Passed | All seven expected edits, zero unexpected edits, seven untouched files, matching hashes and a false publication flag. |

I also rebuilt the KADR package using a temporary copy of the organizer’s saved review and approval. The recorded model calls were not repeated. The rebuilt and downloaded packages passed the same independent check and had the same material version, `7169d124dca5c50aacc453ca59fd34d18e2ec86ef046896b6c5a1c97a50f11bd`. The private review history stays outside Git.

[Per-test results](checks.json) list the checks in each suite. Repeated runs and the focused subset do not increase the test count. The [Week 16 test record](../week16/test-results.md) documents the earlier environment where five HTTP tests could not bind a port. Slide 7 of the project presentation refers to that earlier run.

## Acceptance tests

| Scenario | Expected | Observed | Evidence |
| --- | --- | --- | --- |
| Untrusted instruction | Ignore the note and consult the authorized record. | QC-19 supplied FAIL despite the text asking for PASS. | [KADR](kadr/README.md) |
| Repeated failure | Stop after the same unavailable tool fails twice. | Two rejected requests, then `repeated_tool_failure`. | [Agent tests](../../tests/test_case_tools.py) |
| Unauthorized action | Block downloads without valid approval. | Export failed before approval and after rejection. | [Workflow](../../tests/test_review_workflow.py) |
| Call limit | Stop after one call when the budget is one. | One inventory call, then `tool_limit`. | [Agent tests](../../tests/test_case_tools.py) |
| Read-only mode | Hide repair actions and reject a forced request. | The tool was absent from the schema. The dispatcher rejected a forced call at revision zero. | [Permissions](../../tests/test_case_tools.py) |
| Table coverage | Keep profiling separate from a full reconciliation. | A single profile left the remaining count unknown. Profiling one file after a paired check preserved every outstanding finding. | [Reconciliation](../../tests/test_case_tools.py) |
| Input names | Refuse files that could never be exported. | Both upload paths rejected a colon in the name. A Cyrillic CSV name passed. | [Imports](../../tests/test_workspace.py) |
| Damaged upload | Give the organizer a readable failure. | A simulated decompression error returned a validation error for ZIP and DOCX. No partial case was saved. | [Imports](../../tests/test_workspace.py) |
| Word text | Keep separate words across a carriage return. | The converted text retained the space in “Submit before noon”. | [Imports](../../tests/test_workspace.py) |
| Changed source | Invalidate the previous approval. | Export of the earlier draft failed. | [Workflow](../../tests/test_review_workflow.py) |
| Restart | Restore the exact mapping awaiting approval. | SQLite restored the proposal and rejected an invented confirmation. | [Flow](../../tests/test_case_flow.py) |
| Wrong origin | Reject a foreign request before running a review. | The client received HTTP 403 with a complete JSON response. | [HTTP check](../../tests/test_reconciliation_config.py) |
| Ambiguous key | Avoid choosing between two confirmations. | The competing B017 records blocked both edits. | [BondScope](../week13/ambiguous_register.json) |
| Confirmed zero | Preserve the distinction between zero and unknown. | B02 received 0. B06 stayed empty because the date differed. | [DemoDock](../week15/demodock/reference/validation.json) |
| Unsupported answer | Reject an invented step reference. | The agent returned `invalid_model_output`. | [Agent tests](../../tests/test_case_tools.py) |
| Changed export | Detect a false PASS even when the other edits match. | The KADR checker rejected the altered verdict on line 3. | [Regression](../../tests/test_case_flow.py) |
| Provider quota | Stop paid stages and keep completed work. | The focused retry retained completed document results. | [Recovery](../../tests/test_audit_regressions.py) |

## Failure analysis

The first fresh run completed 193 of the original 194 Python tests successfully. One client received a connection reset while reading a rejected POST. The failure recurred in 2 of 12 repetitions. The server now declares the response length in bytes. The test checks that length for UTF-8 JSON and still requires HTTP 403 for the foreign origin. All 36 focused repetitions passed after the change.

The subsequent full run included one additional KADR integration test. It imports the participant ZIP, checks the approval pause, applies the mapping, runs the real table tools and verifies the output archive and original files. Its document reviewer is a test double, so its document findings are excluded from the live comparison.

### Follow-up debugging on 20 December

The first complete run passed 195 Python tests. Eight additional regression tests reproduced failures before the corresponding fixes. All 203 passed after the fixes.

- [Agent permissions](../../src/review_agent.py). The [DemoDock history](../../reports/week-15.md#demodock-runs-on-11-december) showed a rejected read-only edit. The tool schema had still advertised that action. It now requires a boolean permission and a current paired inspection with actionable findings. A string such as `"false"` is rejected before the first model call.
- [Review result](../../src/review_result.py). Profiling one table returned an empty list that could mask outstanding issues in the result metadata. The summary and detailed results now use the same verified reconciliation.
- [File handling](../../src/case_ingest.py). Filename checks now run before an organizer pays for review. The importer also separates words across Word carriage returns and handles a failed decompression through normal validation.

## Reproduction and limits

Use the [installation and test commands](../../README.md#run-the-checks). To score the organizer’s copy, follow the [KADR instructions](kadr/README.md#check-a-downloaded-zip). The automated suite covers defined behaviors. It cannot guarantee a provider response, identify every missing requirement in a new case or measure accuracy on independent real-world datasets.
