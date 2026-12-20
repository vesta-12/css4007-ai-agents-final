# Semester Week 14 Progress Report — Agent Workflow

Sofiya Serbina · CSS 4007 · ОТК.ai

## Completed Work

I connected the review tools to the organizer workspace. An organizer can import a case, inspect the source lines behind a finding, compare a draft with its original and approve the exact version to download. The [research paper selection](paper-selection.md) discusses the evidence needed to justify a repair. The completed selection was committed on 16 December in [33851a2](https://github.com/vesta-12/css4007-ai-agents-final/commit/33851a2176c6625ff9b130ca65e40bd9b2d27453).

## Important Commits

| Commit | Contribution |
| --- | --- |
| [`f0f7e8c`](https://github.com/vesta-12/css4007-ai-agents-final/commit/f0f7e8c69f924a0884d1e6977e5022d9b6e66528) | Routed document analysis, verification and table work to their respective models. |
| [`4664ba4`](https://github.com/vesta-12/css4007-ai-agents-final/commit/4664ba45f2ad2cc75f67d0d357b89a837018736e) | Added local imports and a combined view of the reviews for one case. |
| [`bc56aec`](https://github.com/vesta-12/css4007-ai-agents-final/commit/bc56aec604497c1110c8ffc450ea2175f456ec0a) | Added verified CSV downloads and replay of saved reviews. |
| [`82fddf9`](https://github.com/vesta-12/css4007-ai-agents-final/commit/82fddf9e9245006561bc9ae4661b57a8d002e7ed) | Enforced reinspection after a repair and improved progress feedback. |
| [`f2fc96d`](https://github.com/vesta-12/css4007-ai-agents-final/commit/f2fc96d0e3824d7bccfbbd5fcae819648ca95213) | Kept open questions visible when only part of a case had been checked. |

## Current Functionality

In the [volunteer scheduling run](../evaluation/week14/complex-live.json), the model made 11 tool calls. It read the instructions and compared assignments with check-ins by volunteer and shift. Removing a trailing space from `001 ` made a unique match possible. The next inspection allowed the agent to fill attendance with `1`. Another record had an explicit `0`, which the agent also copied.

All three edits matched the [expected CSV](../evaluation/volunteer_complex/expected_assignments.csv). The agent finished with 11 unresolved findings and requested organizer input. The original files stayed unchanged.

## Problems Encountered

In a separate LoopTrace run, the model tried to finish while supported repairs were still available. A previous inspection could also describe an older draft. That made a fluent summary a poor way to decide whether the current copy was ready for review.

## Solutions

The runtime tracks the current revision and the last full inspection. With repair permission, a supported finding requires a repair, and a changed draft requires another inspection. A final summary must refer to successful tool steps. The [LoopTrace check](../evaluation/week14/ui-final-check.json) recorded six verified edits, 18 remaining findings and a successful download of the approved CSV. Rejecting the draft removed the download option.

## What I Learned

The agent can complete its work while the organizer still has questions to answer. Showing execution status and outstanding issues separately made that distinction visible in the interface.

## Next Week

Test cases where two records look similar but refer to different days or locations. Check which actions remain blocked after a failed tool call or a change to an approved draft.
