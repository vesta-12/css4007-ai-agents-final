"""Score a KADR case export against the seven allowed edits. No network or model."""
import argparse
import csv
import hashlib
import io
import json
import zipfile
from pathlib import Path

CASE = Path(__file__).resolve().parents[1] / "evaluation/week17/kadr/KADR.zip"
# CSV line numbers include the header. The expected answers never enter the agent.
EXPECTED = {
    (2, "film_code"): ("0042 ", "0042"),
    (2, "verdict"): ("", "PASS"),
    (3, "verdict"): ("", "FAIL"),
    (4, "verdict"): ("", "PASS"),
    (12, "verdict"): ("", "RECHECK"),
    (14, "verdict"): ("", "PASS"),
    (16, "verdict"): ("", "PASS"),
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def rows(raw):
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True))


def verify(export):
    with zipfile.ZipFile(CASE) as src:
        original = {name: src.read(name) for name in src.namelist()}
    with zipfile.ZipFile(export) as out:
        names = {"materials/" + name for name in original} | {"OTK/report.html", "OTK/manifest.json"}
        check(len(out.namelist()) == len(names) and set(out.namelist()) == names,
              "Expected eight materials, one report and one manifest, with no duplicate names.")
        check(sum(f.file_size for f in out.infolist()) <= 8 * 1024 * 1024, "Unexpected KADR archive size.")
        files = {name: out.read("materials/" + name) for name in original}
        meta = json.loads(out.read("OTK/manifest.json"))
        report = out.read("OTK/report.html")
    for name in original.keys() - {"copies.csv"}:
        check(original[name] == files[name], f"Unexpected change to {name}. Use the run without text edits.")
    before, after = rows(original["copies.csv"]), rows(files["copies.csv"])
    check(len(before) == len(after) and before[0] == after[0], "Changed row count or column names.")
    changes = {}
    for line, (old, new) in enumerate(zip(before[1:], after[1:]), 2):
        check(len(old) == len(new) == len(before[0]), f"Wrong column count on line {line}.")
        for field, a, b in zip(before[0], old, new):
            if a != b:
                changes[line, field] = (a, b)
    if changes != EXPECTED:
        bad = sorted(key for key in changes.keys() | EXPECTED.keys() if changes.get(key) != EXPECTED.get(key))
        raise ValueError(f"Unexpected or missing edits at {bad}.")

    digests = {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()}
    version = hashlib.sha256(json.dumps(digests, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    check(isinstance(meta, dict) and meta.get("materials") == digests and meta.get("version") == version,
          "The hashes in the manifest do not match the exported files.")
    drafts = meta.get("drafts")
    check(isinstance(drafts, list) and len(drafts) == 1 and isinstance(drafts[0], dict)
          and drafts[0].get("file") == "copies.csv" and drafts[0].get("approved") is True
          and drafts[0].get("sha256") == digests["copies.csv"], "Expected one approved, matching draft.")
    check(meta.get("publication_ready") is False and meta.get("text_changes") == [],
          "Expected an unresolved case without document edits.")
    check(bool(report) and version[:8].upper().encode() in report.upper(), "Missing report or wrong report version.")
    return changes, version


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="Downloaded review ZIP, with table edits only")
    args = parser.parse_args()
    try:
        changes, version = verify(args.export)
    except (OSError, ValueError, csv.Error, zipfile.BadZipFile, RuntimeError) as error:
        parser.exit(1, f"KADR check failed: {error}\n")
    for (line, field), (old, new) in changes.items():
        print(f"copies.csv:{line}  {field}  {old!r} -> {new!r}")
    print(f"PASS  {len(changes)} expected changes, 7 unchanged files, verified hashes, publication_ready=false")
    print(f"Version {version}")


if __name__ == "__main__":
    main()
