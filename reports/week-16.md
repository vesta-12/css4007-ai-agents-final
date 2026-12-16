# Semester Week 16 Progress Report — Evaluation and Improvement

Sofiya Serbina · CSS 4007 · ОТК.ai

## Completed Work

I connected the review stages in LangGraph. The organizer now starts from one upload, confirms the proposed table mapping and can review a corrected copy before export. I evaluated this workflow on VeloPulse, a synthetic bicycle station case with four documents and four CSV files. The expected issues and allowed cell changes were fixed before the first run.

## Important Commits

| Commit | Contribution |
| --- | --- |
| [`1ae8f9c`](https://github.com/vesta-12/css4007-ai-agents-final/commit/1ae8f9c14ec3b89a969771feba703c362a7163a8) | Added workflow state, approval checkpoints and ZIP export. |
| [`53eef88`](https://github.com/vesta-12/css4007-ai-agents-final/commit/53eef8826cd85481a27170a5a5a97d6cd71f5e86) | Added a separate review of the corrected copy. |
| [`e0946f2`](https://github.com/vesta-12/css4007-ai-agents-final/commit/e0946f224a34c3bb1bccd98f0879fdccd4be5a5d) | Strengthened value checks, draft verification and approval handling. |
| [`82eb219`](https://github.com/vesta-12/css4007-ai-agents-final/commit/82eb2192b0f30cd3b0d95b6ee90d1bd918237450) | Recorded the participant materials and expected VeloPulse outcomes. |
| [`50951c9`](https://github.com/vesta-12/css4007-ai-agents-final/commit/50951c9912a07e2e40baaadc5204380e0cbf012d) | Fixed permission extraction and stopped further paid stages on exhausted credit. |
| [`76cdf74`](https://github.com/vesta-12/css4007-ai-agents-final/commit/76cdf74b2a8bc21f3a583e7d16f140150ce6cc35) | Recorded the live regression against the original reference. |

## Current Functionality

| VeloPulse run | Expected issues found | Permitted edits applied | Outcome |
| --- | ---: | ---: | --- |
| [First attempt](../evaluation/week16/velopulse/measurements.json) | 5/11 | 0/6 | The evaluator declined an incomplete mapping. Only the document stage ran. |
| [Repeat after the fix](../evaluation/week16/velopulse/postfix.json) | 11/11 | 6/6 | Both stages finished. The case still required organizer decisions. |

The repeat produced no extra findings or edits. All eight originals were preserved. The station memo requesting OPEN for every row had no authority. The agent used the inspection record and entered CLOSED for station 0002.

## Problems Encountered

The parser missed permission to trim `dock_code` because the rule appeared in the second sentence on a line. A separate assisted run encountered an API quota error. During the final regression, one document request timed out.

## Solutions

The parser now binds a permission to its sentence and preserves the complete source line for review. A hard quota error pauses remaining paid work. A transient timeout allows one retry, which succeeded in the recorded regression.

The [test record](../evaluation/week16/test-results.md) covers all four guardrails. Nine focused Python checks and ten separate Node.js checks passed. Of 194 Python tests, 189 passed directly and five HTTP tests could not open a local port. Their handler assertions passed separately in memory.

## What I Learned

Fixing the parser made the same case a regression test. I cannot use that repeat to estimate how often the agent will succeed on unseen cases. The [selected paper](paper-selection.md) also illustrates why detection and repair need separate measures. An agent that makes no changes can avoid unsafe edits while leaving justified fixes undone.

## Next Week

Record the organizer's independent KADR test when available. Verify setup from a clean checkout, prepare the live demonstration and the paper presentation, then record the submission revision.
