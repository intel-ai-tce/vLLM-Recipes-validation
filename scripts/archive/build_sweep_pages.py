"""Publish only archived HTML reports, never raw benchmark ZIPs."""
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit, unquote


def main():
    index, site = map(Path, sys.argv[1:]); repo=os.environ['GITHUB_REPOSITORY']
    if site.exists(): shutil.rmtree(site)
    (site/'sweep').mkdir(parents=True)
    links=[]
    for r in json.loads(index.read_text())['records']:
        if not r.get('html_url'): continue
        url=urlsplit(r['html_url']); prefix=f'/{repo}/releases/download/'
        if url.scheme!='https' or url.netloc!='github.com' or not url.path.startswith(prefix): raise ValueError('Unexpected HTML URL')
        tag, name=map(unquote,url.path[len(prefix):].split('/'))
        if not re.fullmatch(r'sweep-archive-\d{4}-\d{2}',tag) or not re.fullmatch(r'sweep-[\d-]+\.zip\.html',name): raise ValueError('Unexpected asset name')
        aid=int(r['artifact_id']); dest=site/'sweep'/f'{aid}.html'
        subprocess.run(['gh','release','download',tag,'--repo',repo,'--pattern',name,'--output',str(dest)],check=True)
        label=html.escape(f"{r.get('hardware')} / {r.get('model')} / {r.get('input_tokens')}/{r.get('output_tokens')} / #{r.get('run_number')}")
        links.append(f'<li><a href="sweep/{aid}.html">{label}</a></li>')
    (site/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>Sweep reports</title><h1>Sweep reports</h1><ul>'+''.join(links)+'</ul>')

if __name__=='__main__': main()
