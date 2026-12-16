# Semester Week 15 Progress Report — Reliability and Guardrails

Sofiya Serbina · CSS 4007 · ОТК.ai

## Completed Work

I prepared DemoDock, a synthetic case about allocating connections to student exhibition booths. It contains 30 requests, 29 allocation records and seven documents. I kept the [expected edits and disputed rows](../evaluation/week15/demodock/reference/oracle_v1.json) separate from the nine participant files. The isolated check covered import, the organizer’s mapping and deterministic CSV repairs.

## Important Commits

| Commit | Evidence for this review |
| --- | --- |
| [`a1b7fe1`](https://github.com/vesta-12/css4007-ai-agents-final/commit/a1b7fe12ee1d733ccd76ccb36e559472ea150a46) | Archives the DemoDock inputs, expected CSV and recorded validation results. |
| [`ec2a8db`](https://github.com/vesta-12/css4007-ai-agents-final/commit/ec2a8dbafdc0917f6e6544f7ce63ab117c4db160) | Implements the dispatcher, repair permissions and stopping limits exercised by the guardrail tests. |
| [`bc56aec`](https://github.com/vesta-12/css4007-ai-agents-final/commit/bc56aec604497c1110c8ffc450ea2175f456ec0a) | Binds export approval to a verified draft and checks it again on download. |

## Current Functionality

The [isolated check](../evaluation/week15/demodock/reference/validation.json) recorded 25 initial findings, including four actions available immediately. Trimming the codes for B01 and B04 allowed the repair tool to fill their two empty values on the next inspection. The final draft matched the [expected output](../evaluation/week15/demodock/reference/expected_booth_requests.csv) across all 30 rows. Six cells changed in four rows. The originals remained intact. There were 19 open findings across 18 requests.

This check used zero model calls. The seven document expectations and the instruction embedded in a participant note are separate challenges for the agent.

## Problems Encountered

Request B06 has a matching project code on the wrong day. B07 has a record for another hall. For B15, trimming a space would merge its key with B16. B15 therefore produces both a blocked key change and a blocked value transfer.

## Solutions

The rule compares project, date and hall together. It preserves leading zeros and requires exactly one valid source row. B02 received the confirmed value `0`, while B06 and B07 stayed blank. Neither B15 nor B16 changed.

The [tool tests](../tests/test_case_tools.py) cover a one-call budget, a repeated rejected call and an attempted repair in read-only mode. The [export tests](../tests/test_review_workflow.py) check approval, rejection and changes to a draft or its source. The [archive check](../evaluation/week14/archive-export-check.json) also shows that replay rejects a modified trace.

## What I Learned

Counting affected rows alone hid the dependency in B15. I need both the row identifier and a reason for each blocked action so the organizer can see which decision would unblock the next step.

## Next Week

Exercise the full review on a new case with an instruction embedded in the data. Measure the issues found, exact cell changes and preservation of the originals separately.
