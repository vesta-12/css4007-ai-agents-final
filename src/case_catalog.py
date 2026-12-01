"""Read participant inventories inside the local cases directory."""
import re


def list_case_materials(root, case_id):
    if not isinstance(case_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", case_id):
        raise ValueError("Invalid case ID")
    folder = root / "cases" / case_id
    if folder.resolve() != folder or not folder.is_dir():
        raise ValueError("Unknown or unsafe case directory")
    roles = {"brief.md": "case brief", "data_dictionary.md": "field definitions",
             "rubric.md": "judging criteria"}
    if case_id == "bondscope":
        roles.update({"daily_summary.csv": "daily bond summary with indicative prices and last trade prices where available",
                      "trade_register.csv": "partial register of confirmed bond trades included in the case sample"})
    return [{"file": item.name, "role": roles.get(item.name, "participant table" if item.suffix.lower() == ".csv" else "participant attachment")}
            for item in sorted(folder.iterdir())
            if not item.is_symlink() and item.is_file()
            and item.suffix.lower() in {".md", ".txt", ".csv", ".pdf"}
            and not item.name.startswith(".")]
