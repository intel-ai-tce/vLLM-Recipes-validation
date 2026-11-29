"""Resolve the configured TP/DP for validation reports."""

import os
import re


def xpu_reporting_enabled(hardware):
    """Opt in from the XPU workflow only; never enable for Xeon."""
    return (
        not hardware.lower().startswith("xeon")
        and os.environ.get("XPU_PARALLELISM_REPORT") == "true"
    )


def _size(value):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    return int(value) if re.fullmatch(r"[1-9][0-9]*", str(value)) else None


def _pair(values):
    tp, dp = _size(values.get("tp")), _size(values.get("dp"))
    return (tp, dp) if tp is not None and dp is not None else None


def configured_parallelism(path):
    """Read the flat, generated vLLM YAML config without extra dependencies."""
    try:
        content = path.read_text()
    except (OSError, UnicodeError):
        return None
    # Only infer vLLM defaults for a recognizable generated server config.
    if not re.search(r"^model:\s*[^#\s]", content, re.MULTILINE):
        return None
    values = {}
    for key, short in (("tensor-parallel-size", "tp"),
                       ("data-parallel-size", "dp")):
        matches = re.findall(rf"^{key}:[ \t]*([^\n]*)", content, re.MULTILINE)
        if len(matches) > 1:
            return None
        raw = matches[0].split("#", 1)[0].strip() if matches else "1"
        values[short] = _size(raw.strip("\"'"))
    return _pair(values)


def parallelism_label(row, config_path):
    if row.get("status") == "SKIP":
        return "N/A"
    adjustment = row.get("parallelism_adjustment") or {}
    original = _pair(adjustment.get("recipe") or {})
    effective = _pair(adjustment.get("effective") or {})
    effective = effective or configured_parallelism(config_path)
    if effective is None:
        return "Unknown"
    label = f"{effective[0]} / {effective[1]}"
    if original is not None and original != effective:
        label += f" (from {original[0]} / {original[1]})"
    return label
