"""Copy tested Week 14 code into the PyCharm project; reports are excluded."""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "src"))
from model_config import DEFAULT_MODEL, set_env_model
TARGET = Path.home() / "PycharmProjects/css4007-ai-agents-final"
BASE = "ec2a8db"
FILES = [
    "frontend/run-progress.js", "tests/test_frontend_ui.py", "tests/frontend_ui.cjs",
    "src/action_plans.py", "tests/test_action_plans.py",
    "src/case_report.py", "tests/test_case_report.py",
    "src/archive_replay.py", "tests/test_archive_replay.py",
    "src/reconciliation_config.py", "frontend/mapping.js", "tests/test_reconciliation_config.py",
    "src/case_ingest.py", "src/case_overview.py", "frontend/workspace.js", "tests/test_workspace.py", "scripts/sync_week14.py",
    "scripts/check_quality_control.py",
    "src/evidence_audit.py", "src/document_quality.py", "src/report_snapshot.py", "tests/test_evidence_audit.py",
    "scripts/import_femtech.py", "tests/test_femtech_import.py",
    "scripts/benchmark_documents.py", "tests/test_document_benchmark.py",
    "src/document_review_direct.py", "src/document_facts.py", "tests/test_document_facts.py",
    "tests/test_document_evaluation.py",
    "scripts/check_model_switch.py",
    "src/model_config.py", "tests/test_model_config.py", ".env.example",
    "src/evidence.py", "tests/test_evidence.py", "src/app.py", "scripts/check_spread_variants.py", "scripts/check_week13.py",
    "scripts/import_decentrathon.py", "tests/test_decentrathon_import.py",
    "src/document_review.py", "tests/test_document_review.py", "scripts/check_documents.py",
    "src/bondscope.py", "src/case_catalog.py", "src/case_profiles.py", "src/case_tools.py",
    "src/review_agent.py", "src/review_result.py", "src/review_service.py", "src/inbox_server.py",
    "frontend/index.html", "frontend/inbox.js", "frontend/inbox.css",
    "tests/test_case_transfer.py", "tests/test_review_workflow.py", "scripts/check_week14.py",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--set-model", action="store_true", help="Set LLM_MODEL to Luna, preserving credentials")
    parser.add_argument("--include-femtech", action="store_true", help="Transfer the supplied regulation locally, excluded from Git")
    parser.add_argument("--commit", action="store_true", help="Commit only verified project files after tests; never push")
    parser.add_argument("--include-workspace", action="store_true", help="Transfer local uploaded cases, organizer settings and review history outside Git")
    args = parser.parse_args()
    files = list(FILES)
    private_paths = ["cases/femtech_buildathon", ".private/imports/femtech_buildathon", ".private/evaluation/femtech_buildathon"]
    if args.include_workspace:
        workspace_paths = ['.private/reconciliation', '.private/review_history', '.private/runs']
        for folder in sorted((SOURCE/'cases').glob('upload_*')):
            if folder.is_dir():
                workspace_paths.extend([str(folder.relative_to(SOURCE)), '.private/uploads/'+folder.name])
        private_paths.extend(workspace_paths)
        for relative in workspace_paths:
            files.extend(str(p.relative_to(SOURCE)) for p in (SOURCE/relative).rglob('*') if p.is_file() and not p.name.startswith('.'))
    if args.include_femtech:
        tracked = subprocess.run(["git", "ls-files", "--", *private_paths], cwd=TARGET, capture_output=True, text=True, check=True)
        if tracked.stdout.strip():
            raise SystemExit("Private regulation paths are already tracked; refusing transfer")
        manifest = json.loads((SOURCE / private_paths[1] / "manifest.json").read_text())
        for name, info in manifest["views"].items():
            if Path(name).name != name:
                raise SystemExit("Invalid imported view name")
            relative = private_paths[0] + "/" + name
            if hashlib.sha256((SOURCE / relative).read_bytes()).hexdigest() != info["sha256"]:
                raise SystemExit("Imported view changed: " + name)
            files.append(relative)
        if hashlib.sha256((SOURCE / private_paths[1] / "original.docx").read_bytes()).hexdigest() != manifest["original"]["sha256"]:
            raise SystemExit("Original regulation changed")
        files.extend(private_paths[1] + "/" + name for name in ("original.docx", "manifest.json"))
        reference = SOURCE / private_paths[2] / "reference-v1.json"
        if hashlib.sha256(reference.read_bytes()).hexdigest() != reference.with_suffix(".sha256").read_text().split()[0]:
            raise SystemExit("Frozen reference changed")
        files.extend(private_paths[2] + "/" + name for name in ("reference-v1.json", "reference-v1.sha256"))
    for relative in ("cases/shift_planner_control", "cases/shift_planner", "cases/volunteer_shifts", "cases/volunteer_complex", "evaluation/volunteer_shifts", "evaluation/volunteer_complex", "evaluation/week14"):
        files.extend(str(p.relative_to(SOURCE)) for p in (SOURCE / relative).glob("*")
                     if p.is_file() and p.suffix in (".csv", ".json", ".md")
                     and not (relative.startswith("evaluation/") and p.suffix == ".md"))
    # Versioned runs contain synthetic fixtures only; retain failed runs too.
    files.extend(str(p.relative_to(SOURCE)) for p in (SOURCE / "evaluation/week14/model-switch").rglob("*.json") if p.is_file())
    files.extend(str(p.relative_to(SOURCE)) for folder in (SOURCE / 'evaluation/week14').glob('quality-control-*')
                 for p in folder.glob('*.json') if p.is_file())
    prior_path = SOURCE / ".private/previous-transfer.json"
    prior = json.loads(prior_path.read_text()) if prior_path.exists() else {}
    pending = []
    for name in files:
        src, dest = SOURCE / name, TARGET / name
        if any(p.is_symlink() for p in (src, dest, *src.parents, *dest.parents)):
            raise SystemExit("Refusing symbolic link: " + name)
        if not src.is_file():
            raise SystemExit("Missing prepared file: " + name)
        if dest.is_file() and dest.read_bytes() == src.read_bytes():
            continue
        if dest.exists():
            original = subprocess.run(["git", "show", f"{BASE}:{name}"], cwd=TARGET, capture_output=True)
            unchanged_previous = prior.get(name) == hashlib.sha256(dest.read_bytes()).hexdigest()
            if not unchanged_previous and (original.returncode or dest.read_bytes() != original.stdout):
                raise SystemExit("Your version differs; merge before copying: " + name)
        pending.append(name)
    print(f"Ready to copy {len(pending)} files. Reports, proposal and original BondScope data are excluded.")
    print("Credentials are never copied. Model setting: " + (DEFAULT_MODEL if args.set_model else "unchanged"))
    if not args.apply:
        print("Use --apply to transfer and run tests.")
        return
    subprocess.run(['python3', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py', '-q'], cwd=SOURCE, check=True)
    subprocess.run(['node', '--check', 'frontend/inbox.js'], cwd=SOURCE, check=True)
    subprocess.run(['node', '--check', 'frontend/workspace.js'], cwd=SOURCE, check=True)
    subprocess.run(['node', '--check', 'frontend/mapping.js'], cwd=SOURCE, check=True)
    ignore = TARGET / '.gitignore'
    if ignore.is_symlink(): raise SystemExit('Refusing symbolic-link ignore file')
    old = ignore.read_text() if ignore.exists() else ''
    additions = [line for line in ('/.private/', '/cases/upload_*/') if line not in old.splitlines()]
    if additions: ignore.write_text(old.rstrip() + '\n\n# Local user imports\n' + '\n'.join(additions) + '\n')
    if args.include_femtech:
        ignore = TARGET / ".gitignore"
        if ignore.is_symlink():
            raise SystemExit("Refusing symbolic-link ignore file")
        old = ignore.read_text() if ignore.exists() else ""
        additions = ["/" + path + "/" for path in private_paths if "/" + path + "/" not in old.splitlines()]
        if additions:
            ignore.write_text(old.rstrip() + "\n\n# Local supplied regulation\n" + "\n".join(additions) + "\n")
    for name in pending:
        dest = TARGET / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / name, dest)
    if args.set_model:
        set_env_model(TARGET / ".env")
        print("Configured model: " + DEFAULT_MODEL)
    subprocess.run(["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"], cwd=TARGET, check=True)
    subprocess.run(["node", "--check", "frontend/inbox.js"], cwd=TARGET, check=True)
    subprocess.run(["node", "--check", "frontend/workspace.js"], cwd=TARGET, check=True)
    subprocess.run(["node", "--check", "frontend/mapping.js"], cwd=TARGET, check=True)
    prior.update({name: hashlib.sha256((SOURCE / name).read_bytes()).hexdigest() for name in files})
    prior_path.parent.mkdir(parents=True, exist_ok=True)
    prior_path.write_text(json.dumps(prior, indent=2))
    if args.commit:
        owned = [name for name in files if not name.startswith(tuple(private_paths))]
        owned.append('.gitignore')
        owned = sorted(set(owned))
        subprocess.run(['git', 'add', '--', *owned], cwd=TARGET, check=True)
        changes = subprocess.run(['git', 'diff', '--cached', '--quiet', '--', *owned], cwd=TARGET)
        if changes.returncode == 1:
            message = SOURCE / '.private/commit-message.txt'
            message.write_text('Fix responsive workspace, live progress and reconciliation completion\n\n'
                               'Constrain the case picker, align material rows and display real execution stages. '
                               'Disable required-field placeholders and warn about unmatched allowed values. '
                               'Enforce the authorized repair/reinspect cycle before finalization and report unconfirmed existing values. '
                               'Preserve replay of historical runs with versioned inspection rules.\n')
            subprocess.run(['git', 'commit', '--only', '--file', str(message), '--', *owned], cwd=TARGET, check=True)
        elif changes.returncode:
            raise SystemExit('Cannot inspect staged changes')
        print('Transfer and commit verified. No push was performed.')
    else:
        print("Transfer verified. No commit or push was performed.")


if __name__ == "__main__":
    main()
