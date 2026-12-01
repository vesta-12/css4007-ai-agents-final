"""Import one supplied regulation locally, preserving its original and provenance."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET

CASE = "femtech_buildathon"
NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def blocks(raw_path):
    with zipfile.ZipFile(raw_path) as archive:
        info = archive.getinfo("word/document.xml")
        if info.file_size > 8_000_000:
            raise ValueError("Document text exceeds import limit")
        document = ET.fromstring(archive.read(info))
        if document.findall(".//w:del", NS) or document.findall(".//w:ins", NS):
            raise ValueError("Resolve tracked revisions before importing")
        if document.findall(".//w:drawing", NS) or document.findall(".//w:txbxContent", NS):
            raise ValueError("Document contains visual/textbox content requiring separate inspection")
        extra = [n for n in archive.namelist() if n.startswith(("word/header", "word/footer", "word/footnotes", "word/endnotes")) and n.endswith(".xml")]
        if extra:
            raise ValueError("Additional text parts require explicit import handling")
        body = document.find("w:body", NS)
        if body is None:
            raise ValueError("Missing document body")

        def paragraph(node):
            parts = []
            for item in node.iter():
                if item.tag == "{" + NS["w"] + "}t":
                    parts.append(item.text or "")
                elif item.tag in {"{" + NS["w"] + "}tab", "{" + NS["w"] + "}br"}:
                    parts.append(" ")
            return "".join(parts).strip()

        result = []
        for index, node in enumerate(body):
            if node.tag.endswith("}p"):
                text = paragraph(node)
                if text:
                    result.append({"block": index, "text": text})
            elif node.tag.endswith("}tbl"):
                for row_id, row in enumerate(node.findall("w:tr", NS)):
                    cells = [" / ".join(paragraph(p) for p in cell.findall("w:p", NS)) for cell in row.findall("w:tc", NS)]
                    result.append({"block": index, "row": row_id, "text": " | ".join(cells)})
        return result


def install(source, root):
    source, root = Path(source).resolve(), Path(root).resolve()
    records = blocks(source)  # Validate before creating any derived materials.
    marker = next((i for i, r in enumerate(records) if r["text"].startswith("Приложение №1.")), None)
    if marker is None:
        raise ValueError("Expected judging appendix is absent; do not invent a rubric")
    paths = [f"cases/{CASE}", f".private/imports/{CASE}", f".private/evaluation/{CASE}"]
    if (root / ".git").exists():
        tracked = subprocess.run(["git", "ls-files", "--", *paths], cwd=root, capture_output=True, text=True, check=True).stdout
        if tracked.strip():
            raise ValueError("Private import paths are already tracked")
    ignore = root / ".gitignore"
    if ignore.is_symlink():
        raise ValueError("Refusing symbolic-link ignore file")
    old = ignore.read_text() if ignore.exists() else ""
    additions = ["/" + path + "/" for path in paths if "/" + path + "/" not in old.splitlines()]
    if additions:
        ignore.write_text(old.rstrip() + "\n\n# Local supplied regulation\n" + "\n".join(additions) + "\n")
    case = root / "cases" / CASE
    private = root / ".private/imports" / CASE
    for folder in (case, private):
        if any(p.is_symlink() for p in [folder, *folder.parents]):
            raise ValueError("Refusing symbolic-link import destination")
        folder.mkdir(parents=True, exist_ok=True)
    original = source.read_bytes()
    payloads = {
        "brief.md": "\n\n".join(r["text"] for r in records) + "\n",
        "rubric.md": "\n\n".join(r["text"] for r in records[marker:]) + "\n",
        "import_scope.md": (
            "# Область импорта\n\n"
            "Предоставлен один документ: Положение_WWAI_FemTech_Buildathon.docx.\n\n"
            "brief.md — весь текст положения, включая таблицы и приложение; rubric.md — дословное извлечение приложения №1 из того же документа. "
            "Это два представления одного источника, не независимые документы организатора.\n\n"
            "Порядок абзацев и строк таблиц сохранён. Ячейки таблиц разделены знаком |; переносы внутри абзаца нормализованы пробелами. "
            "Ссылки на строки относятся к этим текстовым представлениям, не к страницам Word.\n\n"
            "Регистрационная форма, переписка и результаты соревнования не предоставлены и не проверялись. "
            "Содержимое внешних сайтов не входит в область проверки. Исходный документ сохранён без изменений.\n"
        ),
    }
    # Refuse to overwrite independently edited originals/views.
    planned = {private / "original.docx": original, **{case / name: text.encode() for name, text in payloads.items()}}
    for path, raw in planned.items():
        if path.is_symlink() or (path.exists() and path.read_bytes() != raw):
            raise ValueError("Existing import differs: " + path.name)
    for path, raw in planned.items():
        path.write_bytes(raw)
    manifest = {"case_id": CASE, "original": {"filename": source.name, "stored_as": "original.docx", "sha256": digest(original), "bytes": len(original)},
                "views": {name: {"sha256": digest(text.encode()), "bytes": len(text.encode())} for name, text in payloads.items()},
                "source_map": [{"file": "brief.md", "line": 2 * i + 1, **r} for i, r in enumerate(records)]}
    (private / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    result = install(args.source, args.root)
    print(json.dumps({"case": CASE, "files": list(result["views"]), "source_sha256": result["original"]["sha256"]}))
