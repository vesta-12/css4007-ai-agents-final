"""Case-scoped tools. Repairs are verified drafts and cannot publish source changes."""
import copy
import csv
import hashlib
import io
import json
import os
import tempfile
import uuid
from collections import Counter, defaultdict
from functools import cached_property
from pathlib import Path

import bondscope
import evidence

MAX_BYTES = 512_000
MAX_ROWS = 5000
MAX_FINDINGS = 60
REPAIR_RULES = ("trim_key", "fill_from_register")
from case_profiles import reconciliation_profile
from table_quality import invalid_key, invalid_source_rows, problem, valid_value


def fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()


def read_table(raw):
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader, None)
    if not header or any(not h.strip() for h in header) or len(set(header)) != len(header):
        raise ValueError("CSV needs unique nonempty column names")
    rows, lines = [], []
    line_number = reader.line_num + 1
    for values in reader:
        if len(values) != len(header):
            raise ValueError("CSV row has a different number of columns")
        rows.append(dict(zip(header, values)))
        lines.append(line_number)
        line_number = reader.line_num + 1
        if len(rows) > MAX_ROWS:
            raise ValueError("CSV row limit exceeded")
    return {"header": header, "rows": rows, "lines": lines}


def table_bytes(table):
    handle = io.StringIO(newline="")
    writer = csv.DictWriter(handle, fieldnames=table["header"], lineterminator="\n")
    writer.writeheader()
    writer.writerows(table["rows"])
    return handle.getvalue().encode("utf-8")


def index_rows(table, key):
    result = defaultdict(list)
    for number, row in enumerate(table["rows"]):
        result[tuple(row[column] for column in key)].append(number)
    return result


BASELINE_RULES = (
    "train.csv is the training source. validation.csv is an independent development validation source.",
    "Accuracy is correct predictions divided by validation records. Select the majority using training labels only. For equal training counts select 0.",
)


def has_baseline(raw):
    """A read-only computation, enabled by the declared train/validation contract."""
    if not {'train.csv','validation.csv','data_dictionary.md'} <= raw.keys():
        return False
    rules = raw['data_dictionary.md'].decode('utf-8-sig', errors='replace').splitlines()
    return all(line in rules for line in BASELINE_RULES)


class CaseRun:
    def __init__(self, case_id):
        self.case_id = case_id
        self.reconciliation_version = 4
        self.profile = reconciliation_profile(case_id)
        self.materials = bondscope.list_materials(case_id)
        self.folder = bondscope.ROOT / "cases" / case_id
        self.run_id = uuid.uuid4().hex
        self.raw = {}
        for item in self.materials:
            path = self.folder / item["file"]
            if path.stat().st_size > MAX_BYTES:
                raise ValueError("Source file exceeds size limit")
            self.raw[item["file"]] = path.read_bytes()
        self.baseline = not self.profile and (case_id == "attendance_demo" or has_baseline(self.raw))
        self.spread = ({"brief.md","rubric.md","daily_summary.csv","trade_register.csv"} <= self.raw.keys()
                       and "спред" in self.raw["rubric.md"].decode("utf-8-sig", errors="replace").lower())
        self.revision = 0
        self.drafts = {}
        self.findings = {}
        self.repairs = {}
        self.trace = []

    def check_sources(self):
        current = bondscope.list_materials(self.case_id)
        if self.profile != reconciliation_profile(self.case_id):
            raise ValueError("Reconciliation rules changed; start a new run")
        if current != self.materials:
            raise ValueError("Source inventory changed; start a new run")
        for name, raw in self.raw.items():
            if (self.folder / name).read_bytes() != raw:
                raise ValueError("Source content changed; start a new run")

    @cached_property
    def csv_profiles(self):
        """Snapshot all original CSVs, including ones outside the selected pair."""
        pair = {self.profile['target'], self.profile['source']} if self.profile else set()
        result = []
        for name, raw in self.raw.items():
            if not name.lower().endswith('.csv'):
                continue
            item = dict(file=name, paired=name in pair)
            try:
                table = read_table(raw)
                rows = table['rows']
                item.update(rows=len(rows), columns=len(table['header']),
                            blanks=sum(not v.strip() for r in rows for v in r.values()),
                            repeats=len(rows)-len({tuple(r.values()) for r in rows}),
                            state='read' if rows else 'empty')
            except (ValueError, csv.Error):
                item.update(state='invalid')
            result.append(item)
        return result

    def list_materials(self):
        self.check_sources()
        mapping = ({k: self.profile[k] for k in ("target", "source", "key", "trim_column", "target_value", "source_value", "policy_file")} if self.profile else None)
        if mapping is not None: mapping["source_key"] = self.profile.get("source_key", self.profile["key"])
        return {"case_id": self.case_id, "materials": self.materials,
                "reconciliation": mapping,
                "baseline": {"train_id":"train.csv","validation_id":"validation.csv",
                             "target":"attended","metric":"accuracy"} if self.baseline else None,
                "repair_scope": "configured_reconciliation" if self.profile else "inspection_only"}

    def find_evidence(self, file_id, query):
        self.check_sources()
        return evidence.find_evidence(self.case_id, file_id, query)

    def table(self, name):
        if name not in self.raw or not name.lower().endswith(".csv"):
            raise ValueError("Expected an available case CSV ID")
        if name in self.drafts:
            return copy.deepcopy(self.drafts[name])
        return read_table(self.raw[name])

    def policy_evidence(self, rule):
        if not self.profile:
            return []
        file_id = self.profile["policy_file"]
        text = self.raw.get(file_id, b"").decode("utf-8-sig")
        required = [self.profile["policy"][rule]]
        if rule == "fill_from_register":
            required.append(self.profile["policy"]["authority"])
        passages = []
        for quote in required:
            matches = [n for n, line in enumerate(text.splitlines(), 1) if line == quote]
            if len(matches) != 1:
                return []
            passages.append({"file": file_id, "line": matches[0], "quote": quote})
        return passages

    def inspect_table(self, table_ids, key):
        self.check_sources()
        tables = {name: self.table(name) for name in table_ids}
        mapped = bool(self.profile and key == self.profile["key"] and set(tables) == {self.profile["target"], self.profile["source"]})
        def table_key(name):
            return self.profile.get("source_key", key) if mapped and name == self.profile["source"] else key
        profiles = []
        for name, table in tables.items():
            active_key = table_key(name)
            if active_key and not set(active_key).issubset(table["header"]):
                raise ValueError("Join key is missing from a table")
            groups = index_rows(table, active_key) if active_key else {}
            profiles.append({
                "file": name, "version": self.revision if name in self.drafts else "original",
                "columns": table["header"], "rows": len(table["rows"]),
                "missing": {h: sum(r[h] == "" for r in table["rows"]) for h in table["header"]},
                "duplicate_keys": [{"key": list(k), "lines": [table["lines"][i] for i in v]}
                                   for k, v in groups.items() if len(v) > 1][:MAX_FINDINGS],
            })
        coverage = None
        if len(tables) == 2 and key:
            left, right = (index_rows(t, table_key(n)) for n, t in tables.items())
            coverage = {
                "left_unmatched": [list(k) for k in left if k not in right][:MAX_FINDINGS],
                "left_unmatched_count": sum(k not in right for k in left),
                "right_unmatched_count": sum(k not in left for k in right),
            }
        found = []
        reconciliation_checked = bool(self.profile and
            set(tables) == {self.profile["target"], self.profile["source"]}
            and key == self.profile["key"])
        if reconciliation_checked:
            found = self.reconciliation_findings(tables)
        if self.reconciliation_version >= 3 and len(found) > MAX_FINDINGS:
            # Keep remaining work visible even if the beginning has many blocked rows.
            found.sort(key=lambda item: not item["repairable"])
        public = []
        for finding in found[:MAX_FINDINGS]:
            identity = json.dumps([self.revision, finding], ensure_ascii=False, sort_keys=True).encode()
            finding_id = "f-" + fingerprint(identity)[:16]
            self.findings[finding_id] = dict(finding, revision=self.revision)
            public.append(dict(finding, finding_id=finding_id, applied=False))
        return {"profiles": profiles, "coverage": coverage, "revision": self.revision,
                "findings": public, "findings_truncated": len(found) > MAX_FINDINGS,
                "reconciliation_checked": reconciliation_checked,
                "repair_scope": "configured_reconciliation" if self.profile else "inspection_only"}

    def reconciliation_findings(self, tables, policy_refs=None):
        p = self.profile
        summary, register = tables[p["target"]], tables[p["source"]]
        key, trim = p["key"], p["trim_column"]
        source_key = p.get("source_key", key)
        refs_for = (lambda rule: policy_refs.get(rule, [])) if policy_refs is not None else self.policy_evidence
        target_value, source_value = p["target_value"], p["source_value"]
        if not (set(key) | {target_value}).issubset(summary["header"]) or not (
                set(source_key) | {source_value} | ({p["source_id"]} if p["source_id"] is not None else set())).issubset(register["header"]):
            raise ValueError("Required reconciliation columns are missing")
        source_index = index_rows(register, source_key)
        normalized_keys = Counter(tuple(r[k].strip() if k == trim else r[k] for k in key)
                                  for r in summary["rows"])
        target_index = index_rows(summary, key)
        findings = []
        strict = self.reconciliation_version >= 3
        invalid_sources = set()
        if strict:
            for name, table in tables.items():
                if not table["rows"]:
                    findings.append(problem(name, 1, {}, "empty_table"))
            for i, col, reason in invalid_source_rows(p, register, source_key):
                record = register["rows"][i]
                findings.append(problem(p["source"], register["lines"][i],
                    dict(zip(key, (record[k] for k in source_key))), reason, col, record[col]))
                invalid_sources.add(i)
            for i, record in enumerate(register["rows"]):
                raw_key = tuple(record[k] for k in source_key)
                val = record[source_value]
                if raw_key not in target_index and i not in invalid_sources:
                    if len(source_index[raw_key]) > 1:
                        findings.append(problem(p["source"], register["lines"][i],
                            dict(zip(key, raw_key)), "duplicate_source_key"))
                    elif val and not valid_value(p, source_value, val):
                        findings.append(problem(p["source"], register["lines"][i],
                            dict(zip(key, raw_key)), "invalid_source_field", source_value, val))
        for index, row in enumerate(summary["rows"]):
            clean_key = tuple(row[k].strip() if k == trim else row[k] for k in key)
            key_value = tuple(row[k] for k in key)
            base = {"file": p["target"], "row": index, "line": summary["lines"][index],
                    "key": dict(zip(key, key_value))}
            matches = source_index.get(key_value, [])
            if strict:
                def reject(reason, column):
                    findings.append(problem(p["target"], base["line"], base["key"], reason,
                                            column, row.get(column)))
                bad = invalid_key(row, key)
                if bad:
                    reject("invalid_date" if row[bad].strip() else "incomplete_target_key", bad)
                    continue
                if len(target_index[key_value]) > 1:
                    reject("duplicate_target_key", key[0])
                    continue
                if row[target_value] and not valid_value(p, target_value, row[target_value]):
                    reject("invalid_target_value", target_value)
                    continue
                if "indicative_price" in row and not valid_value(p, "indicative_price", row["indicative_price"]):
                    reject("invalid_target_value", "indicative_price")
                    continue
                if any(i in invalid_sources for i in matches):
                    continue
            if trim and row[trim] != row[trim].strip():
                refs = refs_for("trim_key")
                allowed = (bool(refs) and all(v.strip() for v in clean_key) and normalized_keys[clean_key] == 1
                           and len(source_index.get(clean_key, [])) == 1
                           and not invalid_sources.intersection(source_index.get(clean_key, [])))
                findings.append(dict(base, column=trim, before=row[trim], after=row[trim].strip(),
                                     rule="trim_key", repairable=bool(allowed), evidence=refs,
                                     reason="surrounding_whitespace" if allowed else "trim_blocked_by_policy_or_key_ambiguity"))
            if len(matches) > 1:
                findings.append(dict(base, rule=None, repairable=False, reason="ambiguous_source_key",
                                     evidence=[], source_rows=[{
                                         "file": p["source"], "line": register["lines"][i],
                                         "values": register["rows"][i]} for i in matches]))
                continue
            value = register["rows"][matches[0]][source_value] if len(matches) == 1 else ""
            if strict and matches and row[target_value] and not valid_value(p, source_value, value):
                source_line = register["lines"][matches[0]]
                findings.append(problem(p["source"], source_line, base["key"], "invalid_source_field", source_value, value))
                continue
            if row[target_value] == "":
                refs = refs_for("fill_from_register")
                value_valid = (valid_value(p, source_value, value) if strict else
                               bool(value.strip()) and (p["allowed_values"] is None or value in p["allowed_values"]))
                allowed = value_valid and bool(refs) and len(target_index[key_value]) == 1 and all(v.strip() for v in key_value)
                finding = dict(base, column=target_value, before="", after=value or None,
                               rule="fill_from_register", repairable=bool(allowed), evidence=refs,
                               reason=("authoritative_match" if allowed else
                                       "incomplete_target_key" if not all(v.strip() for v in key_value) else
                                       "blocked_by_key_normalization" if trim and row[trim] != row[trim].strip() else
                                       "duplicate_target_key" if len(target_index[key_value]) > 1 else
                                       "missing_authority" if not refs else
                                       "invalid_source_value" if value and not value_valid else
                                       "missing_or_ambiguous_confirmation"))
                if matches:
                    finding["source"] = {"file": p["source"], "line": register["lines"][matches[0]],
                                         "column": source_value, "record_id": register["rows"][matches[0]][p["source_id"]] if p["source_id"] is not None else register["lines"][matches[0]], "record_id_column": p["source_id"]}
                findings.append(finding)
            elif not matches and self.reconciliation_version >= 2:
                findings.append(dict(base, column=target_value, before=row[target_value], after=None,
                                     rule=None, repairable=False, reason="unconfirmed_existing_value",
                                     evidence=refs_for("fill_from_register")))
            elif matches and row[target_value] != value:
                findings.append(dict(base, column=target_value, before=row[target_value], after=None,
                                     source_value=value, rule=None, repairable=False, reason=p["conflict_reason"],
                                     evidence=refs_for("fill_from_register"),
                                     source={"file": p["source"], "line": register["lines"][matches[0]],
                                             "column": source_value, "record_id": register["rows"][matches[0]][p["source_id"]] if p["source_id"] is not None else register["lines"][matches[0]], "record_id_column": p["source_id"]}))
        return findings

    def repair_table(self, finding_id, rule, *, persist=True, batch=False):
        self.check_sources()
        if finding_id in self.repairs:
            previous = self.repairs[finding_id]
            if previous["rule"] != rule:
                raise ValueError("Rule does not match the recorded repair")
            return dict(previous, repeated=True, current_revision=self.revision)
        finding = self.findings.get(finding_id)
        if not finding or finding["revision"] != self.revision:
            raise ValueError("Unknown or stale finding; inspect current tables")
        if finding.get("rule") != rule or not finding.get("repairable"):
            raise ValueError("This finding has no permitted repair")
        before = self.table(finding["file"])
        draft = copy.deepcopy(before)
        members = [(finding_id, finding)]
        if batch:
            peers = [(key, f) for key, f in self.findings.items()
                     if f["revision"] == self.revision and f.get("repairable")
                     and f.get("rule") == rule and f["file"] == finding["file"]]
            if len(peers) >= (2 if self.reconciliation_version >= 4 else 4):
                members = sorted(peers, key=lambda pair: pair[1]["row"])
        expected = []
        for _, item in members:
            row, column = item["row"], item["column"]
            if draft["rows"][row][column] != item["before"]:
                raise ValueError("Cell changed since inspection")
            draft["rows"][row][column] = item["after"]
            expected.append(dict(row=row, line=before["lines"][row], column=column,
                                 before=item["before"], after=item["after"]))
        diff = []
        for index, (old, new) in enumerate(zip(before["rows"], draft["rows"])):
            for field in before["header"]:
                if old[field] != new[field]:
                    diff.append({"row": index, "line": before["lines"][index], "column": field,
                                 "before": old[field], "after": new[field]})
        p = self.profile
        old_keys = index_rows(before, p["key"])
        new_keys = index_rows(draft, p["key"])
        collisions = any(len(v) > 1 and len(v) > len(old_keys.get(k, [])) for k, v in new_keys.items())
        raw = table_bytes(draft)
        reread = read_table(raw)
        source = self.table(p["source"])
        source_index = index_rows(source, p.get("source_key", p["key"]))
        if diff != expected or collisions or reread["rows"] != draft["rows"] or len(raw) > MAX_BYTES:
            raise ValueError("Post-repair verification failed")
        for edit, (_, item) in zip(diff, members):
            row = reread["rows"][edit["row"]]
            match = source_index.get(tuple(row[k] for k in p["key"]), [])
            if len(match) != 1:
                raise ValueError("No unique source after repair")
            if rule == "fill_from_register":
                value = source["rows"][match[0]][p["source_value"]]
                if (value != row[edit["column"]] or edit["before"] or
                        not valid_value(p, p["source_value"], value)):
                    raise ValueError("Unverified transfer")
            if len(members) > 1:
                edit["source"] = item.get("source")
        self.check_sources()
        folder = bondscope.ROOT / ".private" / "runs" / self.run_id
        draft_id = f"draft-{self.revision + 1}"
        destination = folder / (draft_id + ".csv")
        # Archive replay uses the same validators, but never rewrites saved drafts.
        # This internal flag is deliberately absent from the agent tool schema.
        if persist:
            for parent in (folder.parent.parent, folder.parent, folder):
                parent.mkdir(exist_ok=True)
                if parent.resolve() != parent:
                    raise ValueError("Draft directory must not be a symlink")
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(raw)
            try:
                if read_table(temporary.read_bytes())["rows"] != draft["rows"]:
                    raise ValueError("Written draft verification failed")
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
        self.revision += 1
        self.drafts[finding["file"]] = reread
        result = {"status": "verified_draft", "draft_id": draft_id, "rule": rule,
                  "path": str(destination.relative_to(bondscope.ROOT)), "file": finding["file"], "sha256": fingerprint(raw),
                  "diff": diff, "evidence": finding["evidence"], "source": finding.get("source"),
                  "verified": True, "export_approved": False, "revision": self.revision}
        if len(members) > 1:
            result["batch"] = [key for key, _ in members]
            result["source"] = None
        self.repairs[finding_id] = result
        return result

    def run_baseline(self, train_id, validation_id, target, metric):
        self.check_sources()
        if not self.baseline or (train_id, validation_id, target, metric) != (
                "train.csv", "validation.csv", "attended", "accuracy"):
            raise ValueError("No declared baseline configuration for these inputs")
        expected_rules = BASELINE_RULES
        dictionary = self.raw.get("data_dictionary.md", b"").decode("utf-8-sig").splitlines()
        if not all(rule in dictionary for rule in expected_rules):
            raise ValueError("Baseline data-role instructions changed")
        train, validation = self.table(train_id), self.table(validation_id)
        for table in (train, validation):
            if not {"participant_id", target}.issubset(table["header"]) or not table["rows"]:
                raise ValueError("Baseline requires IDs, labels and nonempty samples")
            ids = [r["participant_id"] for r in table["rows"]]
            if not all(ids) or len(set(ids)) != len(ids):
                raise ValueError("Baseline participant IDs must be nonempty and unique")
            if any(r[target] not in ("0", "1") for r in table["rows"]):
                raise ValueError("Labels must be exactly 0 or 1")
        if set(r["participant_id"] for r in train["rows"]) & set(r["participant_id"] for r in validation["rows"]):
            raise ValueError("Training and validation participants overlap")
        counts = Counter(r[target] for r in train["rows"])
        if len(counts) != 2:
            raise ValueError("Training must contain both classes")
        majority = max(("0", "1"), key=lambda label: counts[label])
        correct = sum(r[target] == majority for r in validation["rows"])
        return {"status": "measured", "method": "training_majority", "prediction": majority,
                "train_records": len(train["rows"]), "validation_records": len(validation["rows"]),
                "correct": correct, "accuracy": correct / len(validation["rows"]),
                "training_class_counts": dict(counts),
                "evidence": [{"file": "data_dictionary.md", "line": dictionary.index(rule) + 1, "quote": rule}
                             for rule in expected_rules]}
