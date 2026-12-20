# Semester Week 13 Progress Report — Tool Integration

Sofiya Serbina · CSS 4007 · ОТК.ai

## Completed Work

I integrated five model-callable tools through a Python dispatcher. The model selects tools and arguments, observes the returned results and chooses its next action.

The new CSV inspection profiles fields, missing values, duplicate keys and unmatched keys. The repair tool supports two declared BondScope rules. It removes surrounding whitespace from an identifier and fills an empty last_trade_price from a unique authoritative register record for the same bond and date. Repairs are saved as verified drafts with cell-level differences.

I added a small synthetic attendance_demo case to exercise the planned majority-class baseline using separate training and development validation files.

## Important Commits

[`ec2a8db`](https://github.com/vesta-12/css4007-ai-agents-final/commit/ec2a8dbafdc0917f6e6544f7ce63ab117c4db160) integrated the five review tools, verified repairs and baseline evaluation. [`fa1148f`](https://github.com/vesta-12/css4007-ai-agents-final/commit/fa1148fdd89cc328e9e1d01144fd00deef17768f) added the organizer-run results to this report.

The integration includes a model-selected execution loop, permission checks, regression tests and recorded real-model evaluations.

Both commits were recorded on 30 November, following the 23–29 November reporting window.

## Current Functionality

The model can call list_materials, find_evidence, inspect_table, repair_table and run_baseline. The dispatcher validates names and arguments. Draft repair requires explicit permission through --allow-repairs. Tools have access to participant materials in the selected case. Source files are checked for changes during a run.

The runtime limits model steps and tool calls, stops repeated failures, validates final step references and records an execution trace. The repair tool verifies the changed cells, the unique source match and key consistency before returning a draft. A repeated successful repair returns its existing result.

The Python suite passed all 27 tests, including the seven tests from Week 12. The ten repository starter JavaScript tests also passed and are counted separately.

Real-model evaluation used gpt-4.1-mini.

| Scenario | Observed result |
| --- | --- |
| Original BondScope | The model used list_materials, inspect_table, repair_table, inspect_table, repair_table and inspect_table. Exactly two cells changed. The final table matched the held-out expected CSV. B023 remained unresolved. |
| Attendance baseline | The model discovered the files, read the brief and dictionary, inspected the tables and called run_baseline. The training majority was 0. Three of four validation predictions were correct, giving accuracy 0.75. |
| Ambiguous BondScope register | A variant added a conflicting second B017 confirmation for the same date. The tool marked the affected repairs as blocked and the model produced no draft changes. |

Structured traces and independent checks are stored in evaluation/week13/. Draft CSV copies from the original-case evaluation are stored alongside the trace. The evaluation script compares original files byte-for-byte after each run.

An additional organizer-run BondScope check used six tool calls and produced two verified draft revisions. I compared its final CSV with the expected table and checked its SHA-256 against the trace. Exactly two cells changed, both on CSV line 17. The final table inspection was current, and B023 remained unresolved.

### How to check the debugging result

In the [six-call trace](../evaluation/week13/bondscope.json), step 3 trims the B017 key. Line 17 of the [first draft](../evaluation/week13/bondscope-draft-1.csv) still has an empty price. Step 4 finds a unique match for 11 November. Only the [second draft](../evaluation/week13/bondscope-draft-2.csv), written at step 5, contains `97.56`. Step 6 checks that revision. This gives a direct test for a premature completion claim. In the [conflicting-register variant](../evaluation/week13/ambiguous_register.json), two matches prevent the agent from choosing a price.

## Problems Encountered

An early live BondScope run stopped after the whitespace repair and described the proposed price as already filled. The tool trace showed that the second repair had never executed.

Early live attempts also returned final responses that failed the structured summary validator. The runtime rejected those outputs.

In the additional organizer run, the first final response produced a JSON Extra data error. The runtime requested one correction and accepted the next response, finishing with model_finished and error=null. The trace retains the recovered validation error.

The accepted summary also referred broadly to errors in bond_id and trade_date. The trace establishes a whitespace defect in bond_id and a missing price. It establishes no date defect. This is a remaining semantic precision limitation of the model's narrative.

The first evaluation check demanded three distinct tools in every scenario. The ambiguous-register run could establish the blockage using inventory and table inspection, with policy evidence returned by the inspection tool.

## Solutions

Inspection findings now explicitly report applied=false. The prompt clarifies that only a verified repair result establishes a completed edit.

Before accepting a final response from a repair-enabled run, Python checks that the latest inspection matches the draft revision and that no permitted repair remains pending. A rejected final response receives one correction opportunity inside the existing step budget. Tests cover premature completion, invalid final references and read-only permission enforcement.

The evaluation requires three distinct tools in the main repair and baseline scenarios and two in the blocked variant. It independently checks the blocked variant for zero edits. This allows the agent to stop when the observed evidence establishes that an action is unavailable.

## What I Learned

A proposed replacement value and a completed repair need different states. The first live run demonstrated that fluent prose can overstate what executed. Checking state and comparing draft values against an independent expected file made the error visible.

Using the full bond-and-date key prevented a previous day's trade from filling the B023 gap. For the baseline, training labels alone determine the predicted class. Changing validation labels affects the score while preserving that prediction.

## Next Week

Connect the multi-step review and draft comparison to the ОТК.ai web interface. Implement organizer approval of an exact verified draft before export and strengthen the state-based completion checks.

Extend semantic verification of the final summary, evidence navigation and failure recovery. Select and document the eligible research paper for the A-level presentation.

The current Week 13 integration runs through the CLI. The web interface currently exposes the Week 12 spread review and material viewer. Case repair policies are explicitly configured for BondScope, and the baseline supports the declared attendance_demo fixture.
