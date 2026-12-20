# Semester Week 10 Progress Report — Proposal and Planning

Sofiya Serbina · CSS 4007 · Artificial Intelligence

## Completed Work

I chose an A-level project for hackathon organizers. The agent will review the same materials a participant receives and check whether the judging criteria can be met from those materials. I defined the initial tools, the review workflow and an evaluation plan in the [proposal](proposal.md).

## Important Commits

| Commit | Contribution |
| --- | --- |
| [`d20e4c8`](https://github.com/vesta-12/css4007-ai-agents-final/commit/d20e4c88ff9f4e1d98783010b471bd2e4fede6e7) | Defined the user problem, tool interfaces and evaluation plan. |
| [`1409ec2`](https://github.com/vesta-12/css4007-ai-agents-final/commit/1409ec212e5001183bf28e4991e8af15285546f0) | Recorded the planning milestone and the first integration task. |

The first proposal and planning report were committed on 9 November, after the 2–8 November reporting window.

### Architecture decision

I assigned the sequence of checks to one agent. An organizer can ask about a scoring rule or a missing value, so the next useful file depends on the previous observation. Python validates each request against the selected case, executes the tool and enforces the stopping limits. This division lets the model choose where to look while keeping the accessible files and the cost of a run bounded.

The [original design](https://github.com/vesta-12/css4007-ai-agents-final/blob/d20e4c88ff9f4e1d98783010b471bd2e4fede6e7/reports/proposal.md) specified four tools. The [16 November scope update](week-10-updated.md) introduced a fifth tool for verified draft repairs after instructor feedback.

## Current Functionality

The design specifies how the agent will list files, find evidence and inspect CSV tables. The first planned demonstration asks the model to discover the materials in one case. Implementation and measurements follow in the [Week 11 report](week-11.md).

## Problems Encountered

A missing dataset can be a serious problem for a scoring task. A team pitching a product concept may need only a brief. A rule that flags every case without a CSV would mislead organizers.

## Solutions

I made the required deliverable the starting point for each check. A finding should identify the requirement, cite the relevant material and explain what a participant cannot do. I also planned to keep expected results outside the participant folder.

## What I Learned

The first useful decision is which evidence to look for. A request to explain a concept can be answered directly, while a claim about a particular case needs a source.

## Next Week

Set up Python and the model API, prepare a synthetic case, and record the first model-selected call to `list_materials`. The [scope update](week-10-updated.md) explains how instructor feedback later extended this plan to verified draft repairs.
