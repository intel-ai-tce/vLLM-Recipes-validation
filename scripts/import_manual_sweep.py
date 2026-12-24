#!/usr/bin/env python3
"""Normalize manual sweep archives without executing archived code."""
import argparse, json, re, shutil, statistics, zipfile, tempfile, math
from pathlib import Path
import yaml
p=argparse.ArgumentParser(description=__doc__)
for name in ('sweep','perfspect','output'): p.add_argument('--'+name,type=Path,required=True)
for name in ('hardware','accelerator','csp','version','image','platform-name','recipe-hardware'): p.add_argument('--'+name,default='')
p.add_argument('--source-url',default='manual sweep')
a=p.parse_args()
def read(f): return json.loads(f.read_text())
def require(ok,msg):
    if not ok: raise ValueError(msg)
def unpack(src,dst):
    with zipfile.ZipFile(src) as z:
        require(sum(i.file_size for i in z.infolist()) <= 2*1024**3,'Archive too large')
        seen=set()
        for i in z.infolist():
            q=Path(i.filename)
            require(not q.is_absolute() and '..' not in q.parts and '\\' not in i.filename and (i.external_attr>>16)&0o170000 != 0o120000,'Unsafe archive entry')
            require(q not in seen,'Duplicate archive entry'); seen.add(q)
        z.extractall(dst)
def one(items,label):
    items=list(items); require(len(items)==1,f'Expected one {label}, found {len(items)}'); return items[0]
require(re.fullmatch(r'[a-zA-Z0-9_-]+',a.hardware),'Invalid hardware')
require(a.accelerator in ('cpu','gpu','xpu'),'Invalid accelerator')
require(a.csp in ('on-prem','aws'),'Invalid CSP')
with tempfile.TemporaryDirectory() as tmp:
    tmp=Path(tmp); unpack(a.sweep,tmp/'sweep')
    perf_dir=tmp/'perf'
    if a.perfspect.suffix.lower()=='.json':
        perf_dir.mkdir()
        shutil.copyfile(a.perfspect,perf_dir/a.perfspect.name)
    elif a.perfspect.suffix.lower()=='.zip':
        unpack(a.perfspect,perf_dir)
    else:
        raise ValueError('PerfSpect input must be a .json report or .zip archive')
    root=one((tmp/'sweep').rglob('concurrency-recommendation.json'),'concurrency recommendation').parent
    perf=one((f for f in (tmp/'perf').rglob('*.json') if isinstance(read(f),dict) and 'GPU' in read(f)), 'PerfSpect JSON')
    versions={f.read_text().strip().lstrip('vV') for d in (tmp/'sweep',tmp/'perf') for f in d.rglob('vllm-version.txt')}
    version=a.version.strip().lstrip('vV') or (next(iter(versions)) if len(versions)==1 else '')
    require(re.fullmatch(r'\d+\.\d+\.\d+[\w.+-]*',version),'Supply verified historical vLLM version')
    require(not versions or versions=={version},'Conflicting recorded vLLM versions')
    rec=read(root/'concurrency-recommendation.json'); config=root/'parallel-layout-config.yml'; cfg=yaml.safe_load(config.read_text())
    launcher=(root/'run_concurrency_sweep.sh').read_text()
    require(all(s in launcher for s in ('CONFIG_PATH="${SCRIPT_DIR}/parallel-layout-config.yml"','--dataset-name random','--request-rate inf')),'Unsupported concurrency launcher')
    selected={}; identity=None
    for candidate in rec['candidates']:
        c=candidate['max_concurrency']
        if not candidate.get('benchmark_valid',candidate.get('valid',False)): continue
        folder=one((d for d in (root/'results/concurrency-tuning').iterdir() if d.is_dir() and re.search(rf'(?:^|-)max_concurrency={c}(?:$|-)',d.name)),f'concurrency {c}')
        runs=[]
        for f in sorted(folder.glob('run=*.json')):
            d=read(f)
            if d.get('completed',0)<=0 or d.get('failed',0) or d.get('duration',0)<=0: continue
            key=(d['model_id'],d['random_input_len'],d['random_output_len'],d['request_rate'])
            if identity is None: identity=key
            require(key==identity and key[3]=='inf' and d['max_concurrency']==c,'Inconsistent workload')
            require(math.isfinite(d['output_throughput']),'Invalid throughput'); runs.append((f,d))
        require(runs and len(runs)==candidate['run_count'] and c not in selected,f'Invalid repetitions at {c}')
        median=statistics.median(d['output_throughput'] for _,d in runs)
        selected[c]=min(runs,key=lambda x:(abs(x[1]['output_throughput']-median),x[0].name))[0]
    require(selected,'No valid results'); model,inp,out,_=identity
    require(cfg.get('model')==model,'Config model mismatch')
    tp,dp,pp=(int(cfg.get(k,1)) for k in ('tensor-parallel-size','data-parallel-size','pipeline-parallel-size'))
    recommended=(rec.get('recommended') or {}).get('max_concurrency')
    require(recommended is None or recommended in selected,'Missing recommended point')
    manifest=dict(server_version=version,model=model,dataset='random',accelerator=a.accelerator,csp=a.csp,hardware=a.platform_name or perf.stem,tp_size=tp,pp_size=pp,dp_size=dp,input_tokens=inp,output_tokens=out,description=f'Manual {a.hardware} sweep; {a.source_url}; median output throughput repetition; recommended concurrency {recommended}; TP={tp}, DP={dp}, PP={pp}')
    if a.image: manifest['image']=a.image
    if a.recipe_hardware: manifest.update(recipe_hardware=a.recipe_hardware,server_command='source ./recipe_env.sh\nvllm serve --config ./recipe_config.yml')
    raw=a.output/'sweep'; export=a.output/'aihub'; shutil.copytree(root,raw); export.mkdir()
    shutil.copyfile(perf,raw/'perfspect.json'); shutil.copytree(tmp/'perf',raw/'platform-metadata')
    (raw/'vllm-version.txt').write_text(version+'\n')
    meta=dict(hardware=a.hardware,accelerator=a.accelerator,model=model,input_tokens=inp,output_tokens=out,stage='concurrency',source=a.source_url,version=version,tp=tp,dp=dp,pp=pp,csp=a.csp)
    (raw/'sweep-metadata.json').write_text(json.dumps(meta,indent=2))
    summary=dict(metadata=meta,recommendation=rec,selected_records={str(c):str(f.relative_to(root)) for c,f in selected.items()})
    lines=['# Manual recipe sweep', '',f'{a.hardware} | {model} | {inp}/{out} | vLLM {version} | TP={tp}, DP={dp}, PP={pp}', '',f'Recommended concurrency: {recommended}; SLA: {rec.get("slo")}', '', '| Concurrency | Mean output tok/s | Mean P99 TTFT ms | Mean P99 TPOT ms | SLA eligible |','|---:|---:|---:|---:|---|']
    for d in sorted(rec['candidates'],key=lambda d:d['max_concurrency']):
        if d['max_concurrency'] in selected: lines.append(f"| {d['max_concurrency']} | {d['mean_output_throughput']:.2f} | {d['mean_p99_ttft_ms']:.2f} | {d['mean_p99_tpot_ms']:.2f} | {d['sla_eligible']} |")
    for dest in (raw,export):
        (dest/'summary.md').write_text('\n'.join(lines)+'\n'); (dest/'summary.json').write_text(json.dumps(summary,indent=2))
    with zipfile.ZipFile(export/'concurrency-sweep.zip','w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('manifest.yaml',json.dumps(manifest,indent=2)); z.write(perf,'perfspect.json')
        if a.recipe_hardware: z.write(config,'recipe_config.yml'); z.write(root/'env.sh','recipe_env.sh')
        for c,f in sorted(selected.items()): z.write(f,f'results/c{c}.json')
