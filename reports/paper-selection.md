# Research Paper Selection — Semester Week 14 (A level)

Sofiya Serbina · CSS 4007 · ОТК.ai

## Title

Agentic Data Cleaning Without a Clean Reference: An Experimental Study of Capabilities and Trade-offs

## Authors

Hadi Fadlallah

## Original Public Release Date

14 August 2026, arXiv version 1. The first public release falls within the course window of 22 June to 22 December 2026.

## Paper Link

[arXiv:2608.14765](https://arxiv.org/abs/2608.14765) · [Version 1 PDF](https://arxiv.org/pdf/2608.14765v1)

## Relevance and Technical Contribution

When a value looks unusual, what evidence would justify changing it? I chose this paper because ОТК.ai faces that question whenever an organizer supplies an incomplete register. In DemoDock, a recorded zero means a decision was made. A missing record leaves the answer unknown. Treating both as zero would hide an unresolved request.

Fadlallah studies how a cleaning agent can combine data profiles, executable checks and ranked sources to decide whether to repair a value, preserve it or ask for review. The experiment separates the ability to detect an issue from the ability to choose a defensible replacement. It also tracks the evidence and actions behind each decision.

ОТК.ai uses a narrower source of authority. The organizer confirms the mapping, and Python checks the full key and the allowed values before modifying a draft. I use the expected CSV only for scoring. The agent never needs that answer file to run.

## Figure, Algorithm, or Experiment to Explain

I will explain **Figure 2 and Tables 13–14**. The study reports 126 runs across seven configurations, three datasets, two evaluation settings and three repetitions. Synthetic errors supply known targets for scoring. The original datasets support descriptive analysis because their true corrections are unknown.

My main comparison is A2 versus A3. With executable Python tools, detection F1 rose from 0.307 to 0.402, while repair match reached only 0.028. A1, the deterministic baseline, reached 0.561 detection F1. A6 led the LLM configurations at 0.421 and made no direct repairs. Its zero unsafe-repair rate therefore needs to be read alongside the number of changes attempted.

For the discussion, I will ask how many justified repairs an overly cautious policy misses. A useful evaluation should count missed fixes, unsupported changes and correctly preserved values separately. The three datasets and synthetic errors limit how far these results can be generalized to real hackathon materials.
