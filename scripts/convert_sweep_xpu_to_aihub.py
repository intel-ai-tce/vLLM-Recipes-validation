#!/usr/bin/env python3
"""Export native concurrency records; never execute archived scripts."""
import argparse
import json
import re
import statistics
import zipfile
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--source', type=Path, required=True)
p.add_argument('--output', type=Path, required=True)
p.add_argument('--perfspect', type=Path, required=True)
p.add_argument('--version', required=True, help='Verified benchmark-time vLLM version')
p.add_argument('--env-file', type=Path, help='Original environment file if outside standard layout')
p.add_argument('--image', help='Benchmark-time Docker image (manual sweeps without recipe-tools.json)')
p.add_argument('--hardware', default='arc_pro_b70', help='Recipe hardware for manual sweeps')
p.add_argument('--run-url', default='manual sweep', help='Optional source URL or identifier')
p.add_argument('--csp', choices=['on-prem', 'aws'], default='on-prem')
a = p.parse_args()
root = a.source
sweep = root / 'sweep' if (root / 'sweep').is_dir() else root
def read(path):
    return json.loads(path.read_text())
rec = read(sweep / 'concurrency-recommendation.json')
base = sweep / 'results/concurrency-tuning'
if (root / 'sweep-metadata.json').is_file():
    meta = read(root / 'sweep-metadata.json')
else:
    # Manual Recipes Tool output has no validation-wrapper metadata.
    samples = [read(f) for f in sorted(base.glob('*/run=*.json'))]
    samples = [d for d in samples if d.get('completed', 0) > 0]
    if not samples:
        p.error('No completed native concurrency results')
    first = samples[0]
    meta = dict(stage='concurrency', hardware=a.hardware,
                model=first['model_id'], input_tokens=first['random_input_len'],
                output_tokens=first['random_output_len'], metadata_source='native results')
if not str(meta['hardware']).startswith('arc_'):
    p.error('Expected Intel Arc recipe hardware')
tools_path = root / 'recipe-tools.json'
tools = read(tools_path) if tools_path.is_file() else {}
if a.image:
    if tools.get('image') and tools['image'] != a.image:
        p.error('--image conflicts with recorded image')
    tools['image'] = a.image
if not tools.get('image'):
    p.error('Supply --image for a manual Docker sweep')
env_path = a.env_file or (root / 'env.sh' if (root / 'env.sh').is_file() else sweep.parent / 'env.sh')
if not env_path.is_file():
    p.error(f'Missing benchmark-time environment: {env_path}')
assert meta['stage'] in ('all', 'concurrency'), 'No concurrency stage'
a.version = a.version[1:] if a.version.startswith(('v', 'V')) else a.version
if not re.fullmatch(r'\d+\.\d+\.\d+[\w.+-]*', a.version):
    p.error('Invalid vLLM version: expected 0.35.0 or v0.35.0')
config = sweep / 'parallel-layout-config.yml'
# Generated launch script is the source of truth for the stage config.
launcher = (sweep / 'run_concurrency_sweep.sh').read_text()
assert 'CONFIG_PATH="${SCRIPT_DIR}/parallel-layout-config.yml"' in launcher, 'Unrecognized stage config'
assert '--dataset-name random' in launcher, 'Unsupported dataset'
assert '--request-rate inf' in launcher, 'Unsupported request rate'
read(a.perfspect)
base = sweep / 'results/concurrency-tuning'
selected = {}
provenance = {}
for candidate in rec['candidates']:
    c = candidate['max_concurrency']
    if not candidate.get('benchmark_valid', candidate.get('valid', candidate.get('run_count', 0) > 0)):
        continue
    dirs = [d for d in base.iterdir() if d.is_dir() and re.search(rf'(?:^|[-])max_concurrency={c}(?:$|[-])', d.name)]
    assert len(dirs) == 1, f'Ambiguous or missing concurrency {c}'
    runs = []
    for path in sorted(dirs[0].glob('run=*.json')):
        d = read(path)
        if d.get('completed', 0) <= 0 or d.get('failed', 0) or d.get('duration', 0) <= 0:
            continue
        assert d['max_concurrency'] == c and d['model_id'] == meta['model']
        assert d['random_input_len'] == meta['input_tokens'] and d['random_output_len'] == meta['output_tokens']
        assert d['request_rate'] == 'inf'
        runs.append((path, d))
    assert runs and len(runs) == candidate['run_count'], f'Repetition mismatch at {c}'
    median = statistics.median(d['output_throughput'] for _, d in runs)
    path, d = min(runs, key=lambda x: (abs(x[1]['output_throughput']-median), x[0].name))
    assert c not in selected
    selected[c] = path
    provenance[str(c)] = str(path.relative_to(root))
assert selected, 'No valid concurrency records'
recommended = rec.get('recommended') or {}
assert recommended.get('max_concurrency') in selected, 'Missing recommended concurrency'
manifest = dict(server_version=a.version, model=meta['model'], dataset='random', input_tokens=meta['input_tokens'], output_tokens=meta['output_tokens'], accelerator='xpu', csp=a.csp, image=tools['image'], recipe_hardware=meta['hardware'], server_command='source ./recipe_env.sh\nvllm serve --config ./recipe_config.yml', description=f"Concurrency sweep {a.run_url}; median-throughput repetition per point; recommended concurrency {recommended['max_concurrency']}; P99 SLA {rec['slo']}; aggregate recommendation retained separately.")
devices_path = root / 'xpu-devices.json'
if devices_path.is_file():
    devices = read(devices_path)
    manifest['description'] += '; benchmark-visible XPU devices: ' + json.dumps(devices)
a.output.mkdir(parents=True, exist_ok=True)
# JSON is valid YAML and keeps version strings quoted.
with zipfile.ZipFile(a.output / 'concurrency-sweep.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    z.writestr('manifest.yaml', json.dumps(manifest, indent=2))
    z.write(a.perfspect, 'perfspect.json')
    z.write(config, 'recipe_config.yml')
    z.write(env_path, 'recipe_env.sh')
    for c, path in sorted(selected.items()):
        z.write(path, f'results/c{c}.json')
summary = dict(source=meta, source_run=a.run_url, version=a.version, image=tools, concurrency_recommendation={k:v for k,v in rec.items() if k != 'candidates'}, selected_records=provenance, candidates=rec['candidates'])
(a.output/'recommendation.json').write_text(json.dumps(summary, indent=2)+'\n')
(a.output/'concurrency-config.yml').write_bytes(config.read_bytes())
lines=['# XPU concurrency export', '', f'Source: {a.run_url}', f'vLLM: {a.version}', f'Recommended concurrency: {recommended["max_concurrency"]}', '', '| Concurrency | Mean output tok/s | Mean P99 TTFT ms | Mean P99 TPOT ms | SLA eligible |', '|---:|---:|---:|---:|---|']
for c in sorted(selected):
    d=next(x for x in rec['candidates'] if x['max_concurrency']==c)
    lines.append(f"| {c} | {d['mean_output_throughput']:.2f} | {d['mean_p99_ttft_ms']:.2f} | {d['mean_p99_tpot_ms']:.2f} | {d['sla_eligible']} |")
(a.output/'summary.md').write_text('\n'.join(lines)+'\n')
