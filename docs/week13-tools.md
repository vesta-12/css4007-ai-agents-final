# Week 13 tool integration

The archived [Week 13 results](../evaluation/week13/) used `gpt-4.1-mini`. For current installation steps and model settings, see the [README](../README.md) and [model configuration](../src/model_config.py).

Run the tests offline from the project root.

```bash
PYTHONPATH=src:tests python3 -m unittest discover -s tests -p 'test_*.py' -v
```

The following commands make billable model calls. The last command writes to `evaluation/week13/` and can replace the archived traces. Use a disposable checkout to rerun it.

```bash
python3 src/review_agent.py --case bondscope --allow-repairs --output .private/bondscope-run.json
python3 src/review_agent.py --case attendance_demo --goal "Inspect the declared data roles and run the majority baseline." --output .private/baseline-run.json
python3 scripts/check_week13.py
```

Use the existing OpenAI and python-dotenv installation and project-root .env. LLM_API_KEY or OPENAI_API_KEY supplies the key.

## Tool permissions

| Tool | Permitted operation | Runtime checks |
| --- | --- | --- |
| list_materials | Read the selected case's participant inventory | Registered case ID, ordinary files, no symlinks or hidden files |
| find_evidence | Read Markdown/TXT lines or a CSV header | Filename allowlist, type and size limits, original line references |
| inspect_table | Profile one or two supplied CSV files and compare their full keys | Validated columns, unique header names, row widths and size limits |
| repair_table | Write a verified draft within .private/runs/run_id | Current finding ID, permitted rule, dictionary evidence, unique match, cell diff and key-collision checks |
| run_baseline | Execute the fixed training-majority algorithm on attendance_demo | Declared roles, binary labels, unique disjoint participant IDs, validation-only scoring |

The model chooses tool names and arguments. The dispatcher rejects unknown tools, extra arguments, wrong types and a different case ID. There is no tool for shell execution, deletion, publication or approval. Draft creation requires the CLI flag --allow-repairs. The runtime blocks repair calls in read-only runs. Drafts report export_approved=false. The [Week 14 workflow](../reports/week-14.md) added approval of the exact draft before download.

## Supported cases and boundaries

BondScope supports two repairs to daily_summary.csv. The tool trims surrounding key whitespace only when its declared policy applies, uniqueness is preserved and one register row matches. It then permits filling an empty last_trade_price from the unique register row for the same bond and date. Existing conflicting values remain findings. B023 has no confirmation for the target date and stays empty.

Each repair refers to an inspection revision. A new inspection is required after a repair. Repeating the same completed repair returns its recorded result without another write. Any change to the source inventory or content stops use of that run. Concurrent runs have separate UUID draft folders.

The policy currently recognizes the supplied dictionary wording exactly. Onboarding another case requires an explicit case policy. Generic table profiling is available independently of these two repair rules. PDF extraction and arbitrary uploads remain future work.

attendance_demo contains six training records and four development validation records. Training majority is 0. The baseline gets three validation records right, giving accuracy 0.75. This synthetic example exercises scoring and does not estimate real attendance prediction quality.

## Execution and evidence

Defaults are ten model steps and twelve tool calls. The same failed tool request may execute at most twice. The CLI creates an OpenAI client with a 45-second timeout and one SDK retry. The trace stores observable tool calls, validated results, draft metadata and the stopping reason.

A premature final response receives one correction within the step budget. A repair-enabled run with current repairable findings or an outdated post-repair inspection cannot finish successfully. Final summary references must point to successful tool steps. The trace and draft results contain authoritative measurements. Semantic correctness of every sentence in the model's summary still requires review.

The new tools are exercised through the CLI. The Week 12 web workspace continues to provide its spread check and material previews. UI support for the new multi-step review and approval is planned for Week 14.

The live check script runs independent temporary copies and saves results in evaluation/week13. It compares repaired CSV cells against the held-out expected CSV outside the agent's accessible case folder.
