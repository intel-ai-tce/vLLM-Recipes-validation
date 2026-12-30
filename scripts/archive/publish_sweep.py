#!/usr/bin/env python3
"""Archive original sweep artifacts and render a permanent catalog."""
import argparse
import hashlib
import json
import math
import os
import re
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

from backfill_major import gh, api, pages

WORKFLOWS = ('sweep-xeon6.yml', 'sweep-xpu.yml', 'sweep-manual.yml')
ARTIFACT = re.compile(r'(xeon6|xpu-[a-zA-Z0-9_-]+|manual-[a-zA-Z0-9_-]+)-sweep-(\d+)-attempt-(\d+)$')


def inspect(path, hardware):
    with zipfile.ZipFile(path) as z:
        def read(name):
            matches = sorted((n for n in z.namelist() if n.split('/')[-1] == name), key=lambda n: (n.count('/'), n))
            return z.read(matches[0]) if matches else None
        def obj(name):
            try:
                d = json.loads(read(name) or b'null')
                return d if isinstance(d, dict) else {}
            except (ValueError, TypeError):
                return {}
        m = obj('sweep-metadata.json')
        tools = obj('recipe-tools.json')
        version = re.search(r'\b\d+\.\d+\.\d+[\w.+-]*', (read('vllm-version.txt') or b'').decode(errors='replace'))
        out = {k: m.get(k) for k in ('model','input_tokens','output_tokens','stage','ttft_sla_ms','tpot_sla_ms','sweep_rc')}
        out.update(hardware=m.get('hardware') or hardware, version=m.get('version') or (version[0] if version else None), image=tools.get('image'), report=bool(read('sweep-report.html')))
        out['version_source'] = 'metadata' if m.get('version') else 'runtime' if version else None
        if not out['version']:
            tag = str(out['image'] or '').rsplit(':', 1)[-1]
            match = re.fullmatch(r'v?(\d+\.\d+\.\d+)(?:-x86_64|\+cpu|\+xpu)?', tag)
            if match:
                out.update(version=match[1], version_source='Docker tag')
        try:
            devices = json.loads(read('xpu-devices.json') or b'null')
            out['gpus'] = len(devices) if isinstance(devices,list) and devices else None
        except ValueError:
            pass
        # Select one stage's recommendation and its own measurements; never maximize across candidates.
        for stage, filename in [('scheduler','recommendation.json'),('concurrency','concurrency-recommendation.json'),('parallel-layout','parallel-layout-recommendation.json')]:
            d = obj(filename)
            if not d:
                continue
            r = d.get('recommended') or {}
            measured = d.get('measured') or d.get('baseline_measured') or {}
            out.update(result_stage=stage, recommendation_status=d.get('status'), sla=d.get('slo'))
            if r and isinstance(r,dict):
                for k in ('tensor_parallel_size','data_parallel_size','pipeline_parallel_size','max_concurrency','max_num_seqs','max_num_batched_tokens','max_model_len','gpu_memory_utilization'):
                    out[k] = ('vLLM default' if k in ('max_num_seqs','max_num_batched_tokens') and k in r and r[k] is None else r.get(k))
                if stage == 'concurrency' and not measured:
                    matches = [c for c in d.get('candidates',[]) if c.get('max_concurrency') == r.get('max_concurrency') and c.get('sla_eligible') is True]
                    if len(matches)==1: measured=matches[0]
                for k in ('mean_output_throughput','mean_p99_ttft_ms','mean_p99_tpot_ms'):
                    out[k] = measured.get(k)
                if stage == 'concurrency' and m.get('tp') is not None:
                    out['tensor_parallel_size']=m['tp']; out['data_parallel_size']=m.get('dp')
            break
        # Keep stage-specific metrics intact; recover configuration from preceding stages.
        for filename in ('concurrency-recommendation.json', 'parallel-layout-recommendation.json'):
            rec = obj(filename).get('recommended') or {}
            if isinstance(rec, dict):
                for k in ('tensor_parallel_size','data_parallel_size','pipeline_parallel_size','max_concurrency'):
                    if out.get(k) is None and rec.get(k) is not None:
                        out[k] = rec[k]
        for k, mk in [('tensor_parallel_size','tp'),('data_parallel_size','dp'),('pipeline_parallel_size','pp'),('max_model_len','max_model_len')]:
            if out.get(k) is None: out[k] = m.get(mk)
        context = obj('context-length-results.json')
        if context.get('selected_max_model_len') is not None: out['max_model_len'] = context['selected_max_model_len']
        out['reserved_cpu'] = obj('env-sweep-results.json').get('recommended')
        return out, read('sweep-report.html'), read('summary.md')


def cell(v):
    return ('—' if v is None else f'{v:.2f}' if isinstance(v,float) else str(v)).replace('|','&#124;').replace('\n',' ').replace('<','&lt;').replace('>','&gt;')


def table(headers, rows):
    return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+['| '+' | '.join(map(cell,r))+' |' for r in rows])


def slug(s):
    return re.sub(r'[^a-zA-Z0-9_-]+','-',s)[:65]+'-'+hashlib.sha256(s.encode()).hexdigest()[:10]


def has_valid_performance(r):
    # Require a measured, positive throughput; reject malformed latency values
    # when present. Older artifacts may omit latency aggregates.
    def positive(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0
    return positive(r.get('mean_output_throughput')) and all(
        r.get(k) is None or positive(r[k])
        for k in ('mean_p99_ttft_ms', 'mean_p99_tpot_ms'))


def render(records, out):
    wiki=out/'wiki'; wiki.mkdir(parents=True,exist_ok=True)
    def write(name, body): (wiki/(name+'.md')).write_text(body+'\n',encoding='utf-8')
    groups=defaultdict(list)
    unresolved=[]
    excluded=0
    for r in records:
        if not has_valid_performance(r):
            excluded += 1
            continue
        if not all(r.get(k) and r.get(k) != 'Unknown' for k in ('hardware','model','input_tokens','output_tokens')): unresolved.append(r)
        else: groups[r['hardware']].append(r)
    overview=[]
    headers=['Model','Input','Output','TP','DP','PP','Concurrency','Max seqs','Max batched tokens','Max model len','GPU memory utilization','Reserved CPUs','Output tok/s','P99 TTFT ms','P99 TPOT ms','TTFT SLA ms','TPOT SLA ms','Stage / status','vLLM','Version source','GPUs','Run / attempt','Workflow','Original report / data']
    def row(r):
        links=' · '.join(f'[{label}]({r[k]})' for k,label in [('html_url','HTML'),('summary_url','Summary'),('archive_url','ZIP')] if r.get(k)) or r.get('archive_status','Missing')
        if os.getenv('SWEEP_PAGES_BASE_URL') and r.get('html_url'):
            links=f"[View HTML]({os.environ['SWEEP_PAGES_BASE_URL'].rstrip('/')}/sweep/{r['artifact_id']}.html) · "+links
        return [r.get(k) for k in ('model','input_tokens','output_tokens','tensor_parallel_size','data_parallel_size','pipeline_parallel_size','max_concurrency','max_num_seqs','max_num_batched_tokens','max_model_len','gpu_memory_utilization','reserved_cpu','mean_output_throughput','mean_p99_ttft_ms','mean_p99_tpot_ms','ttft_sla_ms','tpot_sla_ms')]+[f"{r.get('result_stage') or '—'} / {r.get('recommendation_status') or '—'}"]+[r.get(k) for k in ('version','version_source','gpus')]+[f"[#{r['run_number']}/{r['attempt']}]({r['run_url']})",r.get('conclusion'),links]
    for hw, rs in sorted(groups.items()):
        page='Sweep-'+slug(hw); models=defaultdict(list)
        for r in rs: models[r.get('model') or 'Unknown'].append(r)
        overview.append([f'[{hw}]({page})',len(models),len({(r.get('model'),r.get('input_tokens'),r.get('output_tokens')) for r in rs}),len(rs),sum(bool(r.get('archive_url')) for r in rs)])
        sections=[]
        for model, runs in sorted(models.items()):
            runs.sort(key=lambda r:(int(r.get('input_tokens') or 0),int(r.get('output_tokens') or 0),-int(r['run_number']),-int(r['attempt'])))
            mp=page+'-'+slug(model)
            sections.append(f'## [{model}]({mp})\n\n'+table(headers,[row(r) for r in runs]))
            workloads=defaultdict(list)
            for r in runs: workloads[(r.get('input_tokens'),r.get('output_tokens'))].append(r)
            write(mp,f'# {hw} / {model}\n\n[Back]({page})\n\n'+'\n\n'.join(f'## {i or "Unknown"} / {o or "Unknown"}\n\n'+table(headers,[row(r) for r in rr]) for (i,o),rr in workloads.items()))
        write(page,f'# {hw} sweep results\n\n[Dashboard](Sweep-Results-Dashboard)\n\n'+'\n\n'.join(sections))
    write('Sweep-Results-Dashboard','# Sweeping Results Dashboard\n\n[Major validation](Major-Validation-Dashboard)\n\nOnly runs with valid measured throughput are shown; missing values are not inferred. Metrics are reported stage aggregates, not pooled percentiles. HTML reports are original downloads; ZIPs preserve raw data.\n\n'+table(['Hardware','Models','Model / IO configurations','Records','Archived'],overview)+f'\n\nExcluded {excluded} runs without valid performance; {len(unresolved)} additional runs lack workload identity. All records remain in the archive index.')
    (out/'index.json').write_text(json.dumps({'schema_version':1,'records':records},indent=2)+'\n')


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--dry-run',action='store_true'); p.add_argument('--out',type=Path,default=Path('sweep-archive-report')); p.add_argument('--reindex',action='store_true'); a=p.parse_args()
    repo=os.environ['GITHUB_REPOSITORY']; records={}; releases={}
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        for rel in json.loads(gh('api','--paginate','--slurp',f'repos/{repo}/releases?per_page=100')):
            for item in rel:
                tag=item['tag_name']
                if not tag.startswith('sweep-archive-'): continue
                assets={x['name']:x for x in item['assets']}; releases[tag]=assets
                for name, asset in assets.items():
                    if not name.endswith('.zip.json'): continue
                    r=json.loads(gh('api',f'repos/{repo}/releases/assets/{asset["id"]}','-H','Accept: application/octet-stream',binary=True))
                    if name[:-5] in assets:
                        if a.reindex:
                            path=tmp/name[:-5]
                            path.write_bytes(gh('api',f'repos/{repo}/releases/assets/{assets[name[:-5]]["id"]}','-H','Accept: application/octet-stream',binary=True))
                            if hashlib.sha256(path.read_bytes()).hexdigest()!=r['sha256']: raise ValueError('Archive checksum mismatch')
                            info,_,_=inspect(path,r.get('hardware')); r.update(info); path.unlink()
                        records[r['artifact_id']]=r
        for workflow in WORKFLOWS:
            for run in pages(f'repos/{repo}/actions/workflows/{workflow}/runs','workflow_runs'):
                if run.get('status')!='completed': continue
                arts=[x for x in pages(f'repos/{repo}/actions/runs/{run["id"]}/artifacts','artifacts') if ARTIFACT.fullmatch(x['name'])]
                if not arts and not any(r['run_id']==run['id'] for r in records.values()):
                    records['missing-'+str(run['id'])]=dict(run_id=run['id'],run_number=run['run_number'],attempt=run['run_attempt'],run_url=run['html_url'],conclusion=run.get('conclusion'),hardware='xeon6' if workflow==WORKFLOWS[0] else 'Unknown',archive_status='No matching artifact')
                for art in arts:
                    if art['id'] in records: continue
                    match=ARTIFACT.fullmatch(art['name']); hw=match[1].removeprefix('xpu-').removeprefix('manual-')
                    r=dict(artifact_id=art['id'],run_id=run['id'],run_number=int(match[2]),attempt=int(match[3]),run_url=run['html_url'],conclusion=run.get('conclusion') if int(match[3])==run['run_attempt'] else None,hardware=hw,archive_status='Expired' if art['expired'] else 'Available')
                    records[art['id']]=r
                    if art['expired']: continue
                    tag='sweep-archive-'+run['created_at'][:7]; name=f'sweep-{run["id"]}-{match[3]}-{art["id"]}.zip'; path=tmp/name
                    path.write_bytes(gh('api',f'repos/{repo}/actions/artifacts/{art["id"]}/zip',binary=True))
                    info,html,summary=inspect(path,hw); r.update(info); r['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
                    if a.dry_run:
                        path.unlink(); continue
                    if tag not in releases:
                        gh('release','create',tag,'--repo',repo,'--title',tag,'--notes','Permanent sweep results'); releases[tag]={}
                    assets=releases[tag]; base=f'https://github.com/{repo}/releases/download/{tag}/'
                    def upload(file):
                        if file.name not in assets: gh('release','upload',tag,str(file),'--repo',repo); assets[file.name]=True
                        return base+quote(file.name)
                    r['archive_url']=upload(path); r['archive_status']='Archived'
                    for data,suffix,key in [(html,'.html','html_url'),(summary,'.md','summary_url')]:
                        if data:
                            f=tmp/(name+suffix); f.write_bytes(data); r[key]=upload(f); f.unlink()
                    side=tmp/(name+'.json'); side.write_text(json.dumps(r,indent=2)+'\n'); upload(side); path.unlink(); side.unlink()
        render(list(records.values()),a.out)


if __name__=='__main__': main()
