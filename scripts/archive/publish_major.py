#!/usr/bin/env python3
"""Rebuild durable major index and Markdown from release assets and validated history."""
import hashlib
import io
import json
import os
import re
import zipfile
from pathlib import Path
from major_version import version_image
from backfill_major import gh, api, pages, WORKFLOWS, ARTIFACTS


def read_zip(data):
    result = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for key in ('weekly-summary.json', 'major-run-metadata.json', 'run-metadata.json', 'discovery.json', 'system-info.txt'):
            names = [n for n in z.namelist() if n.rsplit('/', 1)[-1] == key]
            if names:
                raw = z.read(min(names, key=lambda n: (n.count('/'), len(n))))
                result[key] = raw.decode(errors='replace') if key.endswith('.txt') else json.loads(raw)
    return result


def collect(repo):
    records = {}
    releases = json.loads(gh('api', '--paginate', '--slurp', f'repos/{repo}/releases?per_page=100'))
    for release in (r for page in releases for r in page):
        tag = release['tag_name']
        if not re.fullmatch(r'major-archive-\d{4}-\d{2}', tag):
            continue
        assets = json.loads(gh('api', '--paginate', '--slurp', f"repos/{repo}/releases/{release['id']}/assets?per_page=100"))
        assets = {a['name']: a for page in assets for a in page}
        for name, asset in assets.items():
            if not name.endswith('.zip.json') or name[:-5] not in assets:
                continue
            def download(n):
                return gh('release', 'download', tag, '--repo', repo, '--pattern', n, '--output', '-', binary=True)
            meta = json.loads(download(name))
            data = download(name[:-5])
            if hashlib.sha256(data).hexdigest() != meta['sha256']:
                raise ValueError(f'Checksum mismatch: {name}')
            match = ARTIFACTS[meta['platform']].fullmatch(meta['artifact_name'])
            attempt = int(match['attempt']) if match else meta['attempt']
            key = (meta['platform'], meta['run_id'], attempt)
            rec = records.setdefault(key, {'platform': key[0], 'run_id': key[1], 'attempt': key[2], 'run_number': meta.get('run_number'), 'conclusion': meta.get('conclusion'), 'run_url': meta.get('run_url'), 'sources': [], 'data': {}})
            rec['sources'].append(assets[name[:-5]]['browser_download_url'])
            payload = read_zip(data)
            for k, v in payload.items():
                if k not in rec['data'] or '-validated-' not in meta['artifact_name']:
                    rec['data'][k] = v
    # Discover missing runs independently of transient backfill inventories.
    for platform, workflow in WORKFLOWS.items():
        for run in pages(f'repos/{repo}/actions/workflows/{workflow}/runs', 'workflow_runs'):
            if run['status'] != 'completed':
                continue
            key = (platform, run['id'], run['run_attempt'])
            records.setdefault(key, {'platform': platform, 'run_id': run['id'], 'attempt': key[2], 'run_number': run['run_number'], 'conclusion': run['conclusion'], 'run_url': run['html_url'], 'sources': [], 'data': {}})
    # Recover summaries from published history, matching exact platform/run number/attempt.
    lookup = {(r['platform'], r['run_number'], r['attempt']): r for r in records.values()}
    branches = json.loads(gh('api', '--paginate', '--slurp', f'repos/{repo}/branches?per_page=100'))
    for branch in (b for page in branches for b in page):
        name = branch['name']
        platform = next((p for p, prefix in [('xeon6','validated-xeon6-'), ('xeon7','validated-xeon7-'), ('xpu','validated-arc_pro_b70-')] if name.startswith(prefix)), None)
        if not platform:
            continue
        tree = api(f"repos/{repo}/git/trees/{branch['commit']['sha']}?recursive=1")
        if tree.get('truncated'):
            raise RuntimeError(f'Truncated history tree: {name}')
        for item in tree['tree']:
            path = item['path']
            m = re.fullmatch(r'history/[^/]+/major(?:-xpu)?-(\d+)-attempt-(\d+)/(weekly-summary.json|major-run-metadata.json|run-metadata.json|discovery.json|system-info.txt)', path)
            if not m:
                continue
            rec = lookup.get((platform, int(m[1]), int(m[2])))
            if rec is None:
                # The Actions run may have aged out; retain branch-only history.
                number, attempt = int(m[1]), int(m[2])
                rec = {'platform': platform, 'run_id': None, 'attempt': attempt,
                       'run_number': number, 'conclusion': 'Unknown',
                       'run_url': f'https://github.com/{repo}/tree/{branch["commit"]["sha"]}/{path.rsplit("/", 1)[0]}',
                       'sources': [], 'data': {}}
                lookup[(platform, number, attempt)] = rec
                records[(platform, f'history-{number}', attempt)] = rec
            if m[3] in rec['data']:
                continue
            if m[3] == 'weekly-summary.json' and platform == 'xeon6':
                match = re.fullmatch(r'validated-xeon6-(v\d+\.\d+\.\d+)', name)
                if match:
                    rec['branch_version'] = match[1]
            import base64
            raw = base64.b64decode(api(f"repos/{repo}/git/blobs/{item['sha']}")['content'])
            rec['data'][m[3]] = raw.decode(errors='replace') if m[3].endswith('.txt') else json.loads(raw)
            rec['sources'].append(f'https://github.com/{repo}/blob/{branch["commit"]["sha"]}/{path}')
    return sorted(records.values(), key=lambda r: (r['platform'], -int(r['run_number']), -r['attempt']))


def cell(value):
    return str(value if value is not None else '—').replace('|', r'\|').replace('\n', ' ')


def render(records, out):
    out.mkdir(parents=True, exist_ok=True)
    (out/'index.json').write_text(json.dumps({'schema_version': 1, 'records': records}, indent=2)+'\n')
    lines = ['# Major Version Validation', '', 'Workflow conclusion and model validation are independent. Missing summaries are not failures.', '', '| Platform | Run / attempt | Version / image | Workflow | Tested | Pass | Fail | Source |', '|---|---|---|---|---:|---:|---:|---|']
    for r in records:
        d = r['data']; s = d.get('weekly-summary.json', {}); m = d.get('major-run-metadata.json', {})
        version = ' / '.join(version_image(r))
        source = ' · '.join(f'[data {i+1}]({url})' for i,url in enumerate(r['sources'])) or 'Missing'
        lines.append('| '+' | '.join(map(cell,[r['platform'], f"[#{r['run_number']} / {r['attempt']}]({r['run_url']})",version,r['conclusion'],s.get('tested'),s.get('passed'),s.get('failed'),source]))+' |')
    (out/'Major-Validation.md').write_text('\n'.join(lines)+'\n')


if __name__ == '__main__':
    render(collect(os.environ['GITHUB_REPOSITORY']), Path('major-archive-report'))
