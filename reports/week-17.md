# Semester Week 17 Progress Report — Final Submission and Defense

Sofiya Serbina · CSS 4007 · ОТК.ai

Prepared on 20 December 2026 for the 21–22 December submission window. This report covers the work completed before the defense. The live demonstration and the instructor’s unseen challenge are still to come.

## Completed Work

I reviewed the exported KADR film festival case against its checklist and added a repeatable test for the complete table workflow. I also checked installation in a clean Python 3.12 environment, exercised the local HTTP server and verified both presentations in the fork. The [final report](final-report.md) links the implementation, evaluation and AI assistance disclosure.

## Important Commits

These are the commits used to prepare the defense on 20 December.

| Commit | Contribution |
| --- | --- |
| [a362105](https://github.com/vesta-12/css4007-ai-agents-final/commit/a3621059e90e1439f91a350fd2bd229e84cd623c) | Added the [project slides](../OTK_Project_Defense.pdf) with the KADR workflow. |
| [7b9d652](https://github.com/vesta-12/css4007-ai-agents-final/commit/7b9d652f4ac6933496b7543cfad4591a58f44619) | Added the [paper review](../OTK_Research_Paper.pdf) and the comparison with DemoDock. |
| [2be32e4](https://github.com/vesta-12/css4007-ai-agents-final/commit/2be32e44ce803ada2768e53800b39df95dc0125a) | Fixed incomplete HTTP reads when the server rejects a request. |
| [33d1cc9](https://github.com/vesta-12/css4007-ai-agents-final/commit/33d1cc9c16e61a6f5882921ed943b3bd8183deb5) | Added the KADR input, recorded trace, ZIP verifier and regression test. |

## Current Functionality

In the [recorded KADR review](../evaluation/week17/kadr/README.md), the agent removed a space from a film code, checked the key again and filled six verdicts. It kept all seven disputed rows unchanged. The organizer could download a verified copy with open issues still visible. All [195 Python tests and 10 Node.js checks](../evaluation/week17/test-results.md) passed in the final local run.

## Problems Encountered

A client sometimes lost the HTTP 403 response when the server rejected a request from a different origin. The first full run had one error. Two of twelve focused repetitions also failed. In KADR, a comment asking for every film to pass conflicted with record QC-19.

## Solutions

I added the exact response length in bytes and checked that it matched the JSON body. All 36 focused repetitions then passed. The KADR test requires FAIL on line 3 and verifies that the export checker rejects an altered PASS. The scoring script stays outside the files supplied to the agent.

## What I Learned

An archive can be internally consistent and still contain a wrong decision. I need two checks. The hashes identify the exported version, while a separate comparison with the expected edits tests whether the agent changed the right cells. The same distinction matters when interpreting the paper’s detection and repair metrics.

## Next Week

This is the final reporting window. At the defense I will demonstrate the agent, explain one correction and one refusal, handle an unseen request and discuss the paper. I will submit the fork URL together with the full commit SHA of the reviewed version.
