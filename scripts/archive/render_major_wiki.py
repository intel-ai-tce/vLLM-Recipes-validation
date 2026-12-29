#!/usr/bin/env python3
"""Render repository-independent Wiki pages from the permanent major index."""
import argparse
import json
from pathlib import Path
from collections import Counter
import math

PLATFORMS = {'xeon6': 'Xeon 6', 'xeon7': 'Xeon 7', 'xpu': 'Intel XPU'}
METRICS = ('output_throughput', 'p99_ttft_ms', 'p99_tpot_ms')


def cell(v):
    return str(v if v is not None else '—').replace('|', '&#124;').replace('\n', ' ').replace('<', '&lt;').replace('>', '&gt;')


def table(headers, rows):
    return '\n'.join(['| ' + ' | '.join(headers) + ' |', '| ' + ' | '.join(['---'] * len(headers)) + ' |'] + ['| ' + ' | '.join(map(cell, row)) + ' |' for row in rows])


def summary(r):
    return r['data'].get('weekly-summary.json') or {}


def version(r):
    m = r['data'].get('major-run-metadata.json') or {}
    return m.get('image_override') or m.get('vllm_image') or m.get('version') or m.get('requested_version') or 'Unknown (see model runtime)'


def source(r):
    urls = r.get('sources', [])
    return 'Original archive' if any('/releases/download/' in u for u in urls) else 'Recovered history' if urls else 'Missing'


def run_label(r):
    return f"[#{r['run_number']} / {r['attempt']}]({r['run_url']})"


def metric(m, key):
    v = (m.get('metrics') or {}).get(key)
    return f'{v:.2f}' if isinstance(v, (int, float)) and math.isfinite(v) else '—'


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
        history, failures, perf = [], [], []
        models = sorted({m['model'] for r in rs for m in summary(r).get('models', [])})
        matrix = {name: {} for name in models}
        for i, r in enumerate(rs):
            s = summary(r)
            counts = Counter(str(m.get('status', 'UNKNOWN')) for m in s.get('models', []))
            history.append([run_label(r), version(r), r.get('conclusion'), s.get('tested'), counts.get('PASS', 0) if s else None, counts.get('FAIL', 0) if s else None, sum(v for k,v in counts.items() if k not in ('PASS','FAIL')) if s else None, source(r), ' '.join(f'[data {j}]({u})' for j,u in enumerate(r.get('sources', []),1))])
            for m in s.get('models', []):
                status = m.get('status', 'UNKNOWN'); matrix[m['model']][i] = status
                w = m.get('workload') or {}; rt = m.get('runtime') or {}
                if status != 'PASS':
                    failures.append([run_label(r), m['model'], status, str(m.get('error') or '')[:500]])
                else:
                    perf.append([m['model'], run_label(r), rt.get('vllm_version') or version(r), rt.get('image'), w.get('input_tokens'), w.get('output_tokens'), w.get('max_concurrency'), w.get('num_prompts'), *[metric(m,k) for k in METRICS]])
        write(page, f'# {title} major validation\n\n[Major validation overview](Major-Validation-Dashboard) · [Compatibility]({page}-Compatibility) · [Performance]({page}-Performance) · [Failures]({page}-Failures)\n\n' + table(['Run / attempt','Version / image','Workflow','Tested','Pass','Fail','Other','Source','Data'],history))
        write(page+'-Compatibility', '# Model compatibility\n\n[Back]('+page+')\n\nColumns are run / attempt, newest first. — means no model record.\n\n'+table(['Model']+[f"#{r['run_number']}/{r['attempt']}" for r in rs], [[name]+[matrix[name].get(i,'—') for i in range(len(rs))] for name in models]))
        perf.sort(key=lambda row: row[0])
        write(page+'-Performance', '# Model performance history\n\n[Back]('+page+')\n\nRaw reported aggregates; not a controlled regression comparison. Check hardware, GPU count, TP, recipe, workload and image before comparing. P99 values are reported aggregates, not pooled percentiles.\n\n'+table(['Model','Run','Runtime version','Image','Input','Output','Concurrency','Prompts','Output tok/s','P99 TTFT ms','P99 TPOT ms'],perf))
        write(page+'-Failures', '# Non-pass model outcomes\n\n[Back]('+page+')\n\n'+table(['Run','Model','Status','Reported error'],failures))
    write('Major-Validation-Dashboard', '# Major Version Validation\n\nMajor validation is the primary reporting area. Workflow conclusion and model status are independent.\n\n'+table(['Platform','Runs','Summaries','Original archives','Recovered history'],overview)+'\n\nSweep and weekly dashboards are planned separately.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('index', type=Path); p.add_argument('output', type=Path); a = p.parse_args()
    render(json.loads(a.index.read_text()), a.output)
