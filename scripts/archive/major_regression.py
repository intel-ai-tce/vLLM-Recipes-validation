"""Observed release deltas; never infer equivalence from missing metadata."""
import math
import os
import re


def thresholds():
    minor = float(os.getenv('MAJOR_REGRESSION_MINOR_PCT', '3'))
    major = float(os.getenv('MAJOR_REGRESSION_MAJOR_PCT', '5'))
    if not (math.isfinite(minor) and math.isfinite(major) and 0 < minor < major):
        raise ValueError('Require finite thresholds: 0 < minor < major')
    return minor, major


def value(model, key):
    v = (model.get('metrics') or {}).get(key) if model and model.get('status') == 'PASS' else None
    return v if type(v) in (int, float) and math.isfinite(v) and v > 0 else None


def cpu_signature(run):
    info = run['data'].get('system-info.txt') or ''
    keys = ('Model name', 'Socket(s)', 'Core(s) per socket', 'Thread(s) per core', 'NUMA node(s)')
    fields = [re.search(r'^' + re.escape(k) + r':\s*(.+)$', info, re.M) for k in keys]
    return tuple(m[1].strip() for m in fields) if all(fields) else None


def compare(old_run, new_run, old, new, key, minor, major):
    a, b = value(old, key), value(new, key)
    if a is None or b is None:
        return None, 'Missing/non-pass metric', ''
    for field in ('workload', 'benchmark_profile'):
        if not old.get(field) or not new.get(field) or old[field] != new[field]:
            return None, 'Different or missing ' + field, ''
    cpu = cpu_signature(old_run)
    if not cpu or cpu != cpu_signature(new_run):
        return None, 'Different or missing CPU topology', ''
    for field in ('hardware', 'recipe_hardware', 'benchmark_trust_remote_code'):
        if old.get(field) is not None and new.get(field) is not None and old.get(field) != new.get(field):
            return None, 'Different ' + field, ''
    for field in ('tensor_parallel_size', 'pipeline_parallel_size', 'data_parallel_size', 'dtype', 'quantization'):
        if (old.get('runtime') or {}).get(field) != (new.get('runtime') or {}).get(field):
            return None, 'Different runtime ' + field, ''
    if old_run.get('platform') == 'xpu' or new_run.get('platform') == 'xpu':
        for field in ('visible_gpus', 'effective'):
            a_config = (old.get('parallelism_adjustment') or {}).get(field)
            b_config = (new.get('parallelism_adjustment') or {}).get(field)
            if not a_config or a_config != b_config:
                return None, 'Different or missing XPU ' + field, ''
    delta = (b / a - 1) * 100
    if not math.isfinite(delta):
        return None, 'Invalid delta', ''
    adverse = -delta if key == 'output_throughput' else delta
    # Tolerance prevents binary floating point errors at exact boundaries.
    if adverse >= major - 1e-9:
        status, icon = 'Major regression', '🔴'
    elif adverse >= minor - 1e-9:
        status, icon = 'Minor regression', '🟠'
    elif adverse <= -major + 1e-9:
        status, icon = 'Significant improvement', '🟢'
    elif adverse <= -minor + 1e-9:
        status, icon = 'Improvement', '🟢'
    else:
        status, icon = 'Stable', '⚪'
    return delta, status, icon
