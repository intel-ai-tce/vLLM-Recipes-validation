#!/usr/bin/env python3
"""Publish one complete Xeon 7 validation, without release comparison."""
import argparse
import html
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile


def load(root, name):
    paths = sorted(root.rglob(name))
    if not paths:
        raise ValueError(f'{name} missing')
    records = [json.loads(p.read_text()) for p in paths]
    if any(r != records[0] for r in records):
        raise ValueError(f'Conflicting copies of {name}')
    return records[0]


def validate(root, number, attempt):
    meta = load(root, 'major-run-metadata.json')
    summary = load(root, 'weekly-summary.json')
    discovery = load(root, 'discovery.json')
    rows = summary['models']
    ids = [r['model'] for r in rows]
    expected = [r['hf_id'] for r in discovery['models']]
    if (meta.get('model') or meta.get('hardware') != 'xeon7'
            or meta.get('recipe_hardware') != 'xeon6'
            or summary.get('hardware') != 'xeon7'
            or discovery.get('hardware') != 'xeon6'
            or summary.get('run_id') != f'major-{number}-attempt-{attempt}'
            or not ids or len(set(ids)) != len(ids)
            or len(set(expected)) != len(expected) or set(ids) != set(expected)
            or discovery.get('discovery_errors')
            or any(r.get('hardware') != 'xeon7' or r.get('status') not in ('PASS', 'FAIL') for r in rows)
            or summary.get('tested') != len(ids)
            or summary.get('passed') != sum(r['status'] == 'PASS' for r in rows)
            or summary.get('failed') != sum(r['status'] == 'FAIL' for r in rows)):
        raise ValueError('Incomplete catalog or mismatched run metadata')
    tools = summary.get('recipe_tools') or {}
    if not tools.get('image') or not tools.get('image_id'):
        raise ValueError('Missing image provenance')
    return meta, summary


def platform_details(root):
    paths = sorted(p for p in root.rglob('system-info.txt')
                   if 'models' not in p.relative_to(root).parts)
    if not paths:
        return [('Platform information', 'Not recorded')]
    raw = paths[0].read_text(encoding='utf-8', errors='replace')
    fields = []
    for key in ('Architecture', 'Model name', 'CPU(s)', 'Socket(s)',
                'Core(s) per socket', 'Thread(s) per core', 'NUMA node(s)',
                'CPU max MHz'):
        match = re.search(r'^' + re.escape(key) + r':\s*(.+)$', raw, re.M)
        if match:
            fields.append((key, match.group(1).strip()))
    for label, pattern in (
        ('Memory', r'^Mem:\s+(\S+)'),
        ('Swap', r'^Swap:\s+(\S+)'),
        ('Kernel', r'^Linux\s+\S+\s+(\S+)'),
        ('Host Python', r'^Python\s+(\S+)'),
    ):
        match = re.search(pattern, raw, re.M)
        if match:
            fields.append((label, match.group(1)))
    return fields or [('Platform information', 'Not recorded')]


def generate(meta, summary, url, output, platform=None):
    tools = summary['recipe_tools']
    title = 'vLLM Recipes Xeon 7 Validation Report'
    count = summary['tested']
    fields = [('Validation run', summary['run_id']), ('Run date', summary.get('run_date', '')),
              ('Validation release label', meta['version']), ('Docker image', tools['image']),
              ('Image ID', tools['image_id']), ('Image source', meta.get('image_source', 'unknown')),
              ('Actual vLLM version(s)', ', '.join(sorted({str(r.get('runtime', {}).get('vllm_version') or 'unknown') for r in summary['models']}))),
              ('Hardware', 'Xeon 7'), ('Recipe hardware', 'Xeon 6'),
              ('Benchmark prompts', meta.get('bench_num_prompts', 'unknown')),
              ('Benchmark repetitions', meta.get('bench_num_runs', 'unknown')),
              ('Server startup timeout (s)', meta.get('server_start_timeout_sec', 'unknown')),
              ('Engine ready timeout (s)', meta.get('engine_ready_timeout_s', 'unknown')),
              ('Benchmark timeout (s)', meta.get('bench_timeout_sec', 'unknown')),
              ('Validation coverage', f'{count}/{count} (100%)'),
              ('Passed', str(summary['passed'])), ('Failed', str(summary['failed'])),
              ('Pass rate', f"{summary['passed']/count:.1%}"), ('Run URL', url)]
    note = 'Single-run functional validation; no release-to-release performance comparison.'
    if meta.get('image_override'):
        note += ' Custom image: the release label is not proof of an official release build.'
    def metric(row, key):
        v = (row.get('metrics') or {}).get(key)
        return f'{v:.2f}' if row['status'] == 'PASS' and isinstance(v, (int, float)) and math.isfinite(v) else '—'
    headers = ['Model', 'Status', 'Output tok/s', 'P99 TTFT (ms)',
               'P99 TPOT (ms)', 'Error reason']
    data = [[r['model'], r['status'], *[metric(r, k) for k in
             ('output_throughput', 'p99_ttft_ms', 'p99_tpot_ms')],
             r.get('error') or '—']
            for r in sorted(summary['models'], key=lambda r: r['model'])]
    failed_rows = [[r[0], r[1], r[-1]] for r in data if r[1] == 'FAIL']
    summary_fields = [f for f in fields if f[0] in
                      ('Validation run', 'Run date', 'Validation coverage',
                       'Passed', 'Failed', 'Pass rate')]
    fields = [f for f in fields if f not in summary_fields]
    summary_fields.insert(2, ('Tested', str(count)))
    software_keys = ('Docker image', 'Image ID', 'Image source',
                     'Actual vLLM version(s)')
    software = [f for f in fields if f[0] in software_keys]
    fields = [f for f in fields if f[0] not in software_keys]
    platform = platform or [('Platform information', 'Not recorded')]
    def md_table(head, rows):
        def line(row):
            return '| ' + ' | '.join(str(v).replace('|', r'\|').replace('\n', ' ') for v in row) + ' |'
        return '\n'.join([line(head), line(['---']*len(head)), *map(line, rows)])
    def html_table(head, rows):
        def line(row, tag):
            cells = []
            for i, value in enumerate(row):
                style = 'border:1px solid #cbd5e1;padding:6px;'
                if tag == 'th':
                    style += 'background-color:#e9eef5;font-weight:bold;'
                elif head[i] == 'Status':
                    style += {'PASS': 'background-color:#dcfce7;color:#166534;',
                              'FAIL': 'background-color:#fee2e2;color:#991b1b;'}.get(value, '')
                    style += 'font-weight:bold;'
                cells.append(f'<{tag} style="{style}">{html.escape(str(value))}</{tag}>')
            return '<tr>' + ''.join(cells) + '</tr>'
        return ('<table style="border-collapse:collapse;width:100%;font-size:13px">'
                + line(head, 'th') + ''.join(line(r, 'td') for r in rows) + '</table>')
    output.mkdir(parents=True, exist_ok=True)
    sections = [('Validation summary', ['Item', 'Value'], summary_fields),
                (f'Failed models ({len(failed_rows)})',
                 ['Model', 'Status', 'Error reason'], failed_rows),
                ('Model results', headers, data),
                ('Validation configuration', ['Configuration', 'Value'], fields),
                ('Software details', ['Software', 'Value'], software),
                ('Platform details', ['Platform', 'Value'], platform)]
    md = f'# {title}\n\n{note}\n\n' + '\n\n'.join(
        f'## {heading}\n\n' + (md_table(head, rows) if rows else 'No failed models.')
        for heading, head, rows in sections) + '\n'
    page = (f'<!doctype html><html><meta charset="utf-8"><title>{title}</title>'
            f'<body style="font-family:Aptos,Arial,sans-serif"><h1>{title}</h1>'
            f'<p>{html.escape(note)}</p>' + ''.join(
                f'<h2>{heading}</h2>' + (html_table(head, rows) if rows
                                           else '<p>No failed models.</p>')
                for heading, head, rows in sections) + '</body></html>')
    (output/'latest.md').write_text(md, encoding='utf-8')
    (output/'latest.html').write_text(page, encoding='utf-8')
    (output/'filename.txt').write_text(f"single-{summary['run_id']}.md\n")
    repo_url = url.split('/actions/runs/', 1)[0]
    report_url = f'{repo_url}/blob/report/major/xeon7'
    image_tag = tools['image'].rsplit(':', 1)[-1]
    notification = {
        'report_type': 'xeon7_major', 'comparison_mode': 'baseline',
        'hardware': 'xeon7', 'date': summary.get('run_date', ''),
        'tested': count, 'passed': summary['passed'],
        'failed': summary['failed'], 'skipped': 0,
        'email_subject': (f'{title}: {image_tag} - '
                          f"{summary.get('run_date', '')}"),
        'email_html': page,
        'exact_report_url': f"{report_url}/history/single-{summary['run_id']}.md",
        'report_url': f'{report_url}/latest.md', 'latest_run_url': url,
    }
    (output/'notification.json').write_text(
        json.dumps(notification, indent=2) + '\n', encoding='utf-8')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', required=True)
    p.add_argument('--output-dir', type=Path, required=True)
    p.add_argument('--run-number', default='')
    p.add_argument('--run-id', default='')
    a = p.parse_args()
    for value in (a.run_number, a.run_id):
        if value and not re.fullmatch(r'[1-9][0-9]*', value):
            p.error('Run selectors must be positive integers')
    api = f'repos/{a.repo}/actions/workflows/major-version-xeon7.yml/runs?status=completed&per_page=100'
    records = subprocess.check_output(['gh','api','--paginate',api,'--jq', '.workflow_runs[] | select(.event == "workflow_dispatch" and .head_branch == "main") | [.id,.run_number,.run_attempt,.html_url] | @tsv'], text=True)
    candidates = sorted([line.split('\t') for line in records.splitlines() if line], key=lambda r:(int(r[1]),int(r[2])), reverse=True)
    for rid, number, attempt, url in candidates:
        if (a.run_number and number != a.run_number) or (a.run_id and rid != a.run_id):
            continue
        with tempfile.TemporaryDirectory() as directory:
            try:
                subprocess.run(['gh','run','download',rid,'--repo',a.repo,'--name',f'xeon7-major-{number}-{attempt}','--dir',directory],check=True,timeout=180)
                meta, summary = validate(Path(directory), number, attempt)
            except (ValueError, KeyError, TypeError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                print(f'Skipping run {number} attempt {attempt}: {exc}')
                continue
            generate(meta, summary, url, a.output_dir,
                     platform_details(Path(directory)))
            return
    raise SystemExit('No complete Xeon 7 validation artifact found for requested selection')


if __name__ == '__main__':
    main()
