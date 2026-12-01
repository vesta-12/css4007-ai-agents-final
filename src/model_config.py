"""Shared model selection and bounded completion budgets for all entry points."""
import os
import re

DEFAULT_MODEL = "gpt-5.6-luna"
REASONING_MODELS = (DEFAULT_MODEL, "gpt-5.6-terra")
TASK_MODELS = {
    "analysis": "gpt-5.6-terra", "correction": "gpt-5.6-terra",
    "verification": "gpt-5.6-terra", "tables": DEFAULT_MODEL,
    "recommendations": DEFAULT_MODEL, "report_style": DEFAULT_MODEL,
    "report_facts": None,
}


def task_model(task):
    """Explicit task routing. A global light-model override cannot downgrade analysis."""
    if task not in TASK_MODELS:
        raise ValueError("Unknown model task")
    if TASK_MODELS[task] is None:
        return None  # Facts, quotations, statistics and exports are assembled by code.
    return os.getenv("LLM_" + task.upper() + "_MODEL", "").strip() or (get_model() if task == "tables" else TASK_MODELS[task])


def get_model():
    return os.getenv("LLM_MODEL", "").strip() or DEFAULT_MODEL


def completion_options(model, output_tokens=2200, *, tools=False):
    # Reasoning tokens also consume max_completion_tokens. Leave room for JSON.
    family = next((name for name in REASONING_MODELS if model == name or model.startswith(name + "-")), None)
    if family:
        # Luna's Chat Completions endpoint accepts function tools only with
        # reasoning_effort=none. Document-only reviews retain medium reasoning.
        if tools and family == DEFAULT_MODEL:
            return {"reasoning_effort": "none", "max_completion_tokens": output_tokens}
        return {"reasoning_effort": "medium",
                "max_completion_tokens": output_tokens + 10000}
    return {"max_completion_tokens": output_tokens}


def set_env_model(path, model=DEFAULT_MODEL):
    """Change only the nonsecret model setting; preserve all other bytes."""
    if path.is_symlink():
        raise ValueError("Refusing a symbolic-link environment file")
    raw = path.read_bytes() if path.exists() else b""
    replacement = b"LLM_MODEL=" + model.encode("ascii")
    pattern = rb"(?m)^[ \t]*(?:export[ \t]+)?LLM_MODEL[ \t]*=[^\r\n]*"
    updated, count = re.subn(pattern, lambda match: replacement, raw)
    if not count:
        newline = b"\r\n" if b"\r\n" in raw else b"\n"
        updated = raw + (newline if raw and not raw.endswith(b"\n") else b"") + replacement + newline
    if updated != raw:
        path.write_bytes(updated)
