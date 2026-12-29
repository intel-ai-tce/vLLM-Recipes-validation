#!/usr/bin/env python3
"""Render repository-independent Wiki pages from the permanent major index."""
import argparse
import json
from pathlib import Path
from collections import Counter
import math
import re
from major_version import version_image, identity, official
from major_regression import compare, thresholds, value

PLATFORMS = {'xeon6': 'Xeon 6', 'xeon7': 'Xeon 7', 'xpu': 'Intel XPU'}
METRICS = ('output_throughput', 'p99_ttft_ms', 'p99_tpot_ms')


def cell(v):
    return str(v if v is not None else '—').replace('|', '&#124;').replace('\n', ' ').replace('<', '&lt;').replace('>', '&gt;')


def table(headers, rows):
    return '\n'.join(['| ' + ' | '.join(headers) + ' |', '| ' + ' | '.join(['---'] * len(headers)) + ' |'] + ['| ' + ' | '.join(map(cell, row)) + ' |' for row in rows])


def summary(r):
    return r['data'].get('weekly-summary.json') or {}


def version(r):
    return version_image(r)[0]


def source(r):
    urls = r.get('sources', [])
    return 'Original archive' if any('/releases/download/' in u for u in urls) else 'Recovered history' if urls else 'Missing'


def run_label(r):
    return f"[#{r['run_number']} / {r['attempt']}]({r['run_url']})"


def metric(m, key):
    v = (m.get('metrics') or {}).get(key)
    return f'{v:.2f}' if isinstance(v, (int, float)) and math.isfinite(v) else '—'


def representative_xeon6(records):
    """Select complete official release runs, preferring workflow success."""
    return representative_other(records)


def selection_key(r):
    release, actual, image, provenance = identity(r)
    if release == 'Unknown':
        return None, provenance
    data = r['data']
    meta = data.get('major-run-metadata.json') or {}
    if any(meta.get(k) for k in ('model', 'test_model', 'skip_models')):
        return None, 'Partial/debug validation'
    models = summary(r).get('models') or []
    expected = {m.get('hf_id') for m in (data.get('discovery.json') or {}).get('models', [])}
    if not expected or None in expected or {m.get('model') for m in models} != expected or len(models) != len(expected) or summary(r).get('tested') != len(models) or any(not m.get('status') for m in models):
        return None, 'Incomplete or unverified model catalog'
    key = (release,)
    if not official(release):
        ids = {(m.get('runtime') or {}).get('image_id') for m in models} - {None, ''}
        if len(ids) != 1:
            return None, 'Custom image identity missing or mixed'
        key += (next(iter(ids)),)
    if r.get('platform') == 'xpu':
        counts = {(m.get('parallelism_adjustment') or {}).get('visible_gpus') for m in models} - {None, 0}
        if len(counts) != 1 or not meta.get('hardware'):
            return None, 'XPU hardware/card count missing or mixed'
        key += (meta['hardware'], next(iter(counts)))
    return key, ''


def representative_other(records):
    selected = {}
    for r in records:
        key, _ = selection_key(r)
        if key is None:
            continue
        rank = (r.get('conclusion') == 'success', int(r['run_number']), int(r['attempt']))
        if key not in selected or rank > selected[key][0]:
            selected[key] = (rank, r)
    return sorted((v[1] for v in selected.values()), key=release_order, reverse=True)


def display_version(r):
    label = version(r)
    if r.get('platform') == 'xpu':
        key, _ = selection_key(r)
        if key:
            label += f' ({key[-2]}, {key[-1]} GPUs)'
    return label


def release_order(r):
    v = official(version(r))
    if v:
        return (0, *map(int, v[1:].split('.')), int(r['run_number']), int(r['attempt']))
    return (1, int(r['run_number']), int(r['attempt']))


def history_row(r):
    s = summary(r)
    counts = Counter(str(m.get('status', 'UNKNOWN')) for m in s.get('models', []))
    return [run_label(r), display_version(r), *identity(r)[1:], r.get('conclusion'), s.get('tested'), counts.get('PASS', 0) if s else None, counts.get('FAIL', 0) if s else None, sum(v for k,v in counts.items() if k not in ('PASS','FAIL')) if s else None, source(r), ' '.join(f'[data {j}]({u})' for j,u in enumerate(r.get('sources', []),1))]


def performance_matrix(records):
    """One row per model; use exactly the representative records supplied."""
    minor, major = thresholds()
    records = sorted(records, key=release_order)
    headers = ['Model'] + [f"{display_version(r)} (#{r['run_number']}/{r['attempt']})" for r in records]
    by_run = [{m['model']: m for m in summary(r).get('models', [])} for r in records]
    names = sorted({name for models in by_run for name in models})
    titles = ('Output token throughput (tok/s) — higher is better', 'P99 TTFT (ms) — lower is better', 'P99 TPOT (ms) — lower is better')
    sections = []
    def result(i, j, name, key):
        return compare(records[i], records[j], by_run[i].get(name), by_run[j].get(name), key, minor, major)

    def comparison(i, j, title):
        counts, details, skipped = [], [], []
        for key in METRICS:
            c = Counter()
            for name in names:
                delta, status, icon = result(i, j, name, key)
                c[status if delta is not None else 'N/A'] += 1
                if delta is None:
                    skipped.append([name, key, status])
                elif 'regression' in status:
                    details.append([name, key, metric(by_run[i][name], key), metric(by_run[j][name], key), f'{delta:+.2f}%', icon + ' ' + status])
            counts.append([key, c['Major regression'], c['Minor regression'], c['Stable'], c['Improvement'] + c['Significant improvement'], c['N/A']])
        return ('## ' + title + ': ' + display_version(records[j]) + ' vs ' + display_version(records[i]) + '\n\n' +
                table(['Metric','Major','Minor','Stable','Improved','N/A'], counts) + '\n\n' +
                (table(['Model','Metric','Baseline','Current','Change','Status'], details) if details else 'No comparable regressions at the configured thresholds.') + '\n\n' +
                ('### Not compared\n\n' + table(['Model','Metric','Reason'], skipped) if skipped else ''))

    for key, title in zip(METRICS, titles):
        rows = []
        for name in names:
            cells = []
            for j, models in enumerate(by_run):
                m = models.get(name)
                v = value(m, key)
                label = f'{v:.2f}' if v is not None else '—'
                if j and v is not None:
                    delta, status, icon = result(j-1, j, name, key)
                    label += f' {icon} ({delta:+.2f}%)' if delta is not None else ' (N/A)'
                cells.append(label)
            rows.append([name, *cells])
        sections.append('## ' + title + '\n\n' + table(headers, rows))
    if len(records) < 2:
        sections.append('## Latest release regression summary\n\nAt least two distinct representative builds are required for comparison.')
    if len(records) > 1:
        sections.append(comparison(len(records)-2, len(records)-1, 'Latest release regression summary'))
    for j in range(1, len(records)-1):
        sections.append(comparison(j-1, j, 'Adjacent release comparison'))
    if len(records) > 2:
        sections.append(comparison(0, len(records)-1, 'Cumulative comparison'))
    note = (f'Observed performance changes: minor ≥ {minor:g}%, major ≥ {major:g}%. '
            'Each cell compares against the immediately preceding available representative release. '
            'Positive percentages mean higher measured values, not necessarily improvement. '
            '🔴 Major regression; 🟠 minor regression; ⚪ stable; 🟢 improvement. '
            '— means missing/non-pass metric; N/A means comparison unavailable. '
            'Matching recorded workload, benchmark profile and CPU topology are required. XPU also requires matching visible GPU count and effective parallelism. Custom images are listed after official releases in run order. Benchmark repeat counts may differ; see raw archive. '
            'These are observational comparisons: TP, recipe, memory configuration and software changes may remain unverified. '
            'P99 values are reported aggregates, not pooled percentiles. Counts are per metric, not unique models.')
    return note + '\n\n' + '\n\n'.join(sections)


def platform_performance(records, platform):
    if platform != 'xpu':
        return performance_matrix(records)
    groups = {}
    for r in records:
        key, _ = selection_key(r)
        groups.setdefault(key[-2:], []).append(r)
    return '\n\n'.join(f'# {hw} — {count} GPUs\n\n' + performance_matrix(group)
                         for (hw, count), group in sorted(groups.items())) or performance_matrix([])


def render(index, out):
    if index.get('schema_version') != 1:
        raise ValueError('Unsupported major archive schema')
    records = index['records']
    out.mkdir(parents=True, exist_ok=True)
    def write(name, body):
        (out / (name + '.md')).write_text(body + '\n', encoding='utf-8')
    overview = []
    for platform, title in PLATFORMS.items():
        rs = [r for r in records if r['platform'] == platform]
        rs.sort(key=lambda r: (int(r['run_number']), int(r['attempt'])), reverse=True)
        page = 'Major-' + platform
        overview.append([f'[{title}]({page})', len(rs), sum(bool(summary(r)) for r in rs), sum(source(r) == 'Original archive' for r in rs), sum(source(r) == 'Recovered history' for r in rs)])
        extra = ''
        all_runs = rs
        if platform in PLATFORMS:
            rs = representative_other(all_runs)
            write(page+'-All-Runs', f'# {title} all validation runs\n\n[Back]('+page+')\n\n'+table(['Run / attempt','Release / Build','Actual vLLM version','Docker image','Version source','Workflow','Tested','Pass','Fail','Other','Source','Data'], [history_row(r) for r in all_runs]))
            extra = f' · [All runs]({page}-All-Runs)\n\nOne representative full-catalog run per release/build and XPU hardware/card count; successful workflows preferred, then latest run/attempt. Unverified or incomplete runs remain in All runs. Selected {len(rs)} of {len(all_runs)} runs.'
        unresolved = [[run_label(r), version(r), selection_key(r)[1]] for r in all_runs if selection_key(r)[0] is None]
        history, failures, perf = [], [], []
        models = sorted({m['model'] for r in rs for m in summary(r).get('models', [])})
        matrix = {name: {} for name in models}
        for i, r in enumerate(rs):
            s = summary(r)
            history.append(history_row(r))
            for m in s.get('models', []):
                status = m.get('status', 'UNKNOWN'); matrix[m['model']][i] = status
                w = m.get('workload') or {}; rt = m.get('runtime') or {}
                if status != 'PASS':
                    failures.append([run_label(r), m['model'], status, str(m.get('error') or '')[:500]])
                else:
                    perf.append([m['model'], run_label(r), rt.get('vllm_version') or version(r), rt.get('image'), w.get('input_tokens'), w.get('output_tokens'), w.get('max_concurrency'), w.get('num_prompts'), *[metric(m,k) for k in METRICS]])
        write(page, f'# {title} major validation\n\n[Major validation overview](Major-Validation-Dashboard) · [Compatibility]({page}-Compatibility) · [Performance]({page}-Performance) · [Failures]({page}-Failures){extra}\n\n' + table(['Run / attempt','Release / Build','Actual vLLM version','Docker image','Version source','Workflow','Tested','Pass','Fail','Other','Source','Data'],history) + '\n\n## Unresolved or incomplete validation runs\n\n' + (table(['Run','Release / Build','Reason'], unresolved) if unresolved else 'None.'))
        write(page+'-Compatibility', '# Model compatibility\n\n[Back]('+page+')\n\nColumns are version and run / attempt. — means no model record.\n\n'+table(['Model']+[f"{display_version(r)} (#{r['run_number']}/{r['attempt']})" for r in rs], [[name]+[matrix[name].get(i,'—') for i in range(len(rs))] for name in models]))
        perf.sort(key=lambda row: row[0])
        if platform in PLATFORMS:
            write(page+'-Performance', '# Model performance by release\n\n[Back]('+page+') · [Raw performance history]('+page+'-Performance-Raw)\n\n'+platform_performance(rs, platform))
            raw = []
            for r in all_runs:
                for m in summary(r).get('models', []):
                    if m.get('status') != 'PASS':
                        continue
                    w = m.get('workload') or {}; rt = m.get('runtime') or {}
                    raw.append([m['model'], run_label(r), rt.get('vllm_version') or version(r), rt.get('image'), w.get('input_tokens'), w.get('output_tokens'), w.get('max_concurrency'), w.get('num_prompts'), *[metric(m,k) for k in METRICS]])
            raw.sort(key=lambda row: row[0])
            write(page+'-Performance-Raw', '# Raw model performance history\n\n[Back to release comparison]('+page+'-Performance)\n\nAll runs, including non-representative attempts.\n\n'+table(['Model','Run','Runtime version','Image','Input','Output','Concurrency','Prompts','Output tok/s','P99 TTFT ms','P99 TPOT ms'],raw))
        else:
            write(page+'-Performance', '# Model performance history\n\n[Back]('+page+')\n\nRaw reported aggregates; not a controlled regression comparison. Check hardware, GPU count, TP, recipe, workload and image before comparing. P99 values are reported aggregates, not pooled percentiles.\n\n'+table(['Model','Run','Runtime version','Image','Input','Output','Concurrency','Prompts','Output tok/s','P99 TTFT ms','P99 TPOT ms'],perf))
        write(page+'-Failures', '# Non-pass model outcomes\n\n[Back]('+page+')\n\n'+table(['Run','Model','Status','Reported error'],failures))
    write('Major-Validation-Dashboard', '# Major Version Validation\n\nMajor validation is the primary reporting area. Workflow conclusion and model status are independent.\n\n'+table(['Platform','Runs','Summaries','Original archives','Recovered history'],overview)+'\n\nSweep and weekly dashboards are planned separately.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('index', type=Path); p.add_argument('output', type=Path); a = p.parse_args()
    render(json.loads(a.index.read_text()), a.output)
