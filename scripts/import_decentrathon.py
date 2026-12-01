"""Local-only import of supplied Support Copilot files; never calls an LLM.

Originals and derived case materials are excluded from Git before copying.
Text views are mechanical conversions, not expected findings for the evaluator.
"""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET

CASE = "decentrathon_support"


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def dataset_profile(path):
    """Scan every JSONL record; do not disclose message text or player IDs."""
    counts = {key: Counter() for key in ("fields", "kind", "lang", "roles")}
    result = {"records": 0, "invalid_json_lines": [], "non_object_lines": [],
              "category_present": 0, "category_nonempty": 0,
              "priority_present": 0, "priority_nonempty": 0,
              "records_with_admin_reply": 0, "duplicate_ticket_ids": 0,
              "missing_ticket_ids": 0}
    ids, reporters, texts = set(), set(), set()
    dates = defaultdict(list)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                result["invalid_json_lines"].append(line_number)
                continue
            if not isinstance(row, dict):
                result["non_object_lines"].append(line_number)
                continue
            result["records"] += 1
            counts["fields"].update(row.keys())
            counts["kind"][str(row.get("kind"))] += 1
            counts["lang"][str(row.get("lang"))] += 1
            for key in ("category", "priority"):
                result[key + "_present"] += key in row
                result[key + "_nonempty"] += row.get(key) not in (None, "")
            roles = [message.get("role") for message in row.get("messages", []) if isinstance(message, dict)]
            counts["roles"].update(roles)
            result["records_with_admin_reply"] += "admin" in roles
            ticket = row.get("ticket_id")
            if ticket is None:
                result["missing_ticket_ids"] += 1
            else:
                result["duplicate_ticket_ids"] += ticket in ids
                ids.add(ticket)
            if row.get("reporter_hash"):
                reporters.add(row["reporter_hash"])
            text = "\n".join(m.get("text", "") for m in row.get("messages", [])
                             if isinstance(m, dict) and m.get("role") == "player")
            if text:
                texts.add(hashlib.sha256(text.encode()).hexdigest())
            if isinstance(row.get("created_at"), str):
                dates[str(row.get("kind"))].append(row["created_at"])
    result.update({key: dict(value) for key, value in counts.items()})
    result["date_ranges_lexical"] = {key: [min(value), max(value)] for key, value in dates.items()}
    result["distinct_reporters"] = len(reporters)
    result["source_sha256"] = sha(path)
    result["scope"] = "all lines; structural counts only, no semantic judgment or label generation"
    return result, (ids, reporters, texts)


def protect_local_data(root):
    paths = [f"cases/{CASE}", f".private/imports/{CASE}", f".private/evaluation/{CASE}"]
    if (root / ".git").exists():
        tracked = subprocess.run(["git", "ls-files", "--", *paths], cwd=root,
                                 capture_output=True, text=True, check=True).stdout
        if tracked.strip():
            raise ValueError("Restricted case paths already tracked; review them before importing")
    ignore = root / ".gitignore"
    if ignore.is_symlink():
        raise ValueError("Refusing symbolic-link .gitignore")
    old = ignore.read_text() if ignore.exists() else ""
    lines = [f"/{path}/" for path in paths]
    extra = [line for line in lines if line not in old.splitlines()]
    if extra:
        ignore.write_text(old.rstrip() + "\n\n# Local restricted case data (never publish)\n" + "\n".join(extra) + "\n")
    if (root / ".git").exists():
        for path in paths:
            subprocess.run(["git", "check-ignore", "-q", path + "/probe"], cwd=root, check=True)


def safe_directory(root, relative):
    dest = root / relative
    if any(p.is_symlink() for p in [dest, *dest.parents] if p != root.parent):
        raise ValueError("Refusing symbolic-link destination")
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def import_case(sources, root):
    root = root.resolve()
    if not (root / "src").is_dir():
        raise ValueError("Target must be an existing OTK project")
    if len(sources) != 7 or any(not Path(p).is_file() or Path(p).is_symlink() for p in sources.values()):
        raise ValueError("Expected seven regular source files")
    protect_local_data(root)
    original = safe_directory(root, f".private/imports/{CASE}/originals")
    case = safe_directory(root, f"cases/{CASE}")
    copied, manifest = {}, {"case_id": CASE, "originals": {}, "views": {}, "model_run": False}
    for role, path in sources.items():
        path = Path(path)
        dest = original / path.name
        if dest.exists() and (dest.is_symlink() or sha(dest) != sha(path)):
            raise ValueError("Original differs; refusing overwrite: " + dest.name)
        if not dest.exists():
            shutil.copy2(path, dest)
        copied[role] = dest
        manifest["originals"][role] = {"filename": dest.name, "sha256": sha(dest), "bytes": dest.stat().st_size}

    def view(name, text, source, transform):
        dest = case / name
        if dest.is_symlink():
            raise ValueError("Refusing symbolic-link view")
        dest.write_text(text, encoding="utf-8")
        manifest["views"][name] = {"source": source, "transformation": transform, "sha256": sha(dest)}

    text = copied["brief_txt"].read_text(encoding="utf-8-sig")
    kk = text.index("СЕРІКТЕСТЕР ҰСЫНҒАН КЕЙСТЕР")
    en = text.index("PARTNER CHALLENGES")
    parts = {"brief.md": text[:kk], "brief_kk.md": text[kk:en], "brief_en.md": text[en:]}
    for name, part in parts.items():
        # Only whitespace and exported page separators are removed.
        lines = [line.strip() for line in part.splitlines() if line.strip() and set(line.strip()) != {"_"}]
        view(name, "\n".join(lines) + "\n", "brief_txt", "language section; blank lines and page separators removed")
    ru = parts["brief.md"]
    rubric = ru[ru.index("Критерии оценки"):ru.index("Ограничения", ru.index("Критерии оценки"))]
    view("rubric.md", "# Дословный фрагмент брифа: критерии оценки\n\n" + rubric,
         "brief_txt", "verbatim Russian rubric excerpt, not an additional organizer file")
    view("README.md", copied["readme"].read_text(encoding="utf-8-sig"), "readme", "unchanged text")
    taxonomy = json.loads(copied["taxonomy"].read_text())
    view("taxonomy.md", "# taxonomy.json — представление без изменения значений\n\n" + json.dumps(taxonomy, ensure_ascii=False, indent=2) + "\n",
         "taxonomy", "JSON formatting only")
    rules = json.loads(copied["rules"].read_text())
    # Keep both original full text and parsed points: their consistency is itself auditable.
    for section in rules["rules"]:
        name = f"rules_{section['id']}.md"
        lines = ["# " + section["category"], "Источник: rules.json; section.id=" + str(section["id"]),
                 "## Полный текст поля text", section.get("text", ""), "## Исходные points[]"]
        lines.extend(json.dumps(p, ensure_ascii=False) for p in section.get("points", []))
        view(name, "\n".join(lines) + "\n", "rules", "section full text and all points preserved; section id retained")

    profiles, sets = {}, {}
    for role in ("train", "valid"):
        profiles[role], sets[role] = dataset_profile(copied[role])
    profiles["overlap"] = dict(zip(("ticket_ids", "reporter_hashes", "distinct_nonempty_player_texts"),
                                  (len(a & b) for a, b in zip(sets["train"], sets["valid"]))))
    view("dataset_profile.md", "# Структурная сводка JSONL\n\nПолучена программно по всем строкам исходных файлов. Это производный материал, не документ организатора. Тексты обращений и персональные идентификаторы здесь не приводятся.\n\n" + json.dumps(profiles, ensure_ascii=False, indent=2) + "\n",
         ["train", "valid"], "deterministic full scan, no LLM and no expected verdicts")
    with zipfile.ZipFile(copied["brief_docx"]) as archive:
        xml = ET.fromstring(archive.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        docx_text = "\n".join("".join(t.text or "" for t in p.findall(".//w:t", ns)) for p in xml.findall(".//w:p", ns))
    normalize = lambda value: re.sub(r"\s+", "", value.replace("________________", ""))
    manifest["txt_docx_same_text_ignoring_layout"] = normalize(text) == normalize(docx_text)
    view("import_scope.md", "# Область импорта\n\nЭто реальный предоставленный комплект Grand Mobile × Decentrathon 6.0.\nОригиналы семи файлов сохранены локально в .private/imports/decentrathon_support/originals. Они не изменены.\nБриф разделён по языкам, критерии вынесены дословно из него; отдельного rubric.md организатор не присылал.\nПравила представлены по разделам с исходными id, полным text и points[]. Таксономия переформатирована без исправлений.\nJSONL и gzip пока не читаются агентом напрямую: ему доступна только полная структурная сводка. Нельзя считать её анализом смысла всех обращений.\nРучные ожидаемые результаты не входят в этот каталог.\nДанные и производные материалы исключены из Git. Исходные ограничения использования сохраняются; локальное хранение не расширяет разрешения организатора.\n",
         list(sources), "import metadata only")
    manifest_path = root / f".private/imports/{CASE}/manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    (root / f".private/imports/{CASE}/profile.json").write_text(json.dumps(profiles, ensure_ascii=False, indent=2))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-manifest", type=Path, required=True,
                        help="Local JSON mapping the seven roles to supplied file paths")
    parser.add_argument("--target", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    manifest = import_case(json.loads(args.source_manifest.read_text()), args.target)
    print(json.dumps({"case": CASE, "originals": len(manifest["originals"]), "views": len(manifest["views"]),
                      "txt_docx_same_text": manifest["txt_docx_same_text_ignoring_layout"], "model_run": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
