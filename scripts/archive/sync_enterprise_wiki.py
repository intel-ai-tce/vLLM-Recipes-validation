"""Publish generated major Wiki pages; no external Python dependencies."""
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sys
import urllib.parse
import urllib.request
from check_enterprise_wiki import NoRedirect

PLATFORMS = {'xeon6': 'Xeon 6', 'xeon7': 'Xeon 7', 'xpu': 'Intel XPU'}
SUFFIXES = {'All-Runs': 'All Runs', 'Compatibility': 'Model Compatibility',
            'Performance': 'Model Performance', 'Performance-Raw': 'Raw Performance History',
            'Failures': 'Model Failures'}
ROOT = 'Major-Validation-Dashboard'


def titles():
    result = {ROOT: 'vLLM Recipes - Major Version Validation'}
    for key, label in PLATFORMS.items():
        name = 'Major-' + key
        result[name] = 'vLLM Recipes - Major - ' + label
        for suffix, desc in SUFFIXES.items():
            result[name + '-' + suffix] = result[name] + ' - ' + desc
    return result


def inline(value, names, space, repo):
    def link(match):
        label, target = match.groups()
        label = html.escape(html.unescape(label))
        if target in names:
            return ('<ac:link><ri:page ri:space-key="' + html.escape(space, quote=True)
                    + '" ri:content-title="' + html.escape(names[target], quote=True)
                    + '"/><ac:link-body>' + label + '</ac:link-body></ac:link>')
        if target in titles():
            target = 'https://github.com/' + repo + '/wiki/' + target
        if urllib.parse.urlsplit(target).scheme not in ('http', 'https'):
            raise ValueError('Unsupported Markdown link: ' + target)
        return '<a href="' + html.escape(target, quote=True) + '">' + label + '</a>'
    parts = re.split(r'(\[[^\]\n]+\]\([^\s)]+\))', value)
    return ''.join(link(re.fullmatch(r'\[([^\]]+)\]\(([^)]+)\)', p)) if i % 2
                   else html.escape(html.unescape(p)) for i, p in enumerate(parts))


def render(markdown, names, space, repo):
    lines = markdown.splitlines()
    out = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line:
            continue
        if line.startswith('|') and i < len(lines) and re.fullmatch(r'[| :\-]+', lines[i]):
            def row(text, tag):
                return '<tr>' + ''.join('<'+tag+'>'+inline(c.strip(), names, space, repo)+'</'+tag+'>'
                                       for c in text.strip().strip('|').split('|')) + '</tr>'
            out.append('<table><tbody>' + row(line, 'th'))
            i += 1
            while i < len(lines) and lines[i].startswith('|'):
                out.append(row(lines[i], 'td'))
                i += 1
            out.append('</tbody></table>')
        elif re.match(r'^#{1,6} ', line):
            level = len(line.split()[0])
            out.append(f'<h{level}>'+inline(line[level+1:], names, space, repo)+f'</h{level}>')
        else:
            out.append('<p>'+inline(line, names, space, repo)+'</p>')
    return ''.join(out)


def main():
    source, platform, mode = sys.argv[1:]
    base, space, parent, token = [os.environ['CONFLUENCE_'+k] for k in ('URL','SPACE_KEY','PARENT_PAGE_ID','TOKEN')]
    repo = os.environ['SOURCE_REPO']
    if mode not in ('major-plan','major-sync') or not parent.isdigit() or urllib.parse.urlsplit(base).scheme != 'https':
        raise ValueError('Invalid configuration')
    opener = urllib.request.build_opener(NoRedirect())
    def api(path, method='GET', payload=None):
        req = urllib.request.Request(base.rstrip('/')+'/rest/api/'+path,
            data=None if payload is None else json.dumps(payload).encode(),
            headers={'Authorization':'Bearer '+token,'Accept':'application/json','Content-Type':'application/json'}, method=method)
        with opener.open(req, timeout=60) as response:
            return json.load(response)
    root = api('content/'+parent+'?expand=space')
    if root['space']['key'] != space or root['type'] != 'page':
        raise ValueError('Invalid parent')
    all_names = titles()
    selected = [ROOT]
    for key in (PLATFORMS if platform == 'all' else [platform]):
        if key not in PLATFORMS:
            raise ValueError('Invalid platform')
        selected.extend(n for n in all_names if n == 'Major-'+key or n.startswith('Major-'+key+'-'))
    names = {n: all_names[n] for n in selected}
    # Discover previously published pages for stable cross-platform links.
    existing = {}
    for n, title in all_names.items():
        query = urllib.parse.urlencode({'spaceKey':space,'title':title,'expand':'ancestors,version,body.storage'})
        matches = api('content?'+query)['results']
        if len(matches)>1:
            raise ValueError('Ambiguous page: '+title)
        if matches:
            existing[n] = matches[0]
    def parent_key(n):
        return None if n == ROOT else ROOT if n.count('-') == 1 else '-'.join(n.split('-')[:2])
    def marker(n):
        return 'Managed source: '+repo+'/wiki/'+n+' (root '+parent+')'
    for n, old in existing.items():
        pk = parent_key(n)
        expected = parent if pk is None else str(existing[pk]['id']) if pk in existing else None
        if not expected or not old['ancestors'] or str(old['ancestors'][-1]['id']) != expected or marker(n) not in old['body']['storage']['value']:
            raise ValueError('Unmanaged page or unexpected hierarchy: '+all_names[n])
        names[n] = all_names[n]
    # Render every selected page before making any writes.
    bodies = {}
    for n in selected:
        content = render((Path(source)/(n+'.md')).read_text(encoding='utf-8'), names, space, repo)
        digest = hashlib.sha256(content.encode()).hexdigest()
        bodies[n] = (f'<p>{html.escape(marker(n))}</p><p>Source SHA256: {digest}</p>'+content, digest)
    ids = {n:str(p['id']) for n,p in existing.items()}
    for n in selected:
        body, digest = bodies[n]
        old = existing.get(n)
        action = 'create' if not old else 'skip' if 'Source SHA256: '+digest in old['body']['storage']['value'] else 'update'
        print(action, all_names[n], flush=True)
        if mode == 'major-plan' or action == 'skip':
            continue
        pk = parent_key(n)
        payload = {'type':'page','title':all_names[n],'space':{'key':space},
                   'ancestors':[{'id':parent if pk is None else ids[pk]}],
                   'body':{'storage':{'value':body,'representation':'storage'}}}
        if old:
            payload['version'] = {'number':old['version']['number']+1}
            result = api('content/'+ids[n], 'PUT', payload)
        else:
            result = api('content','POST',payload)
        ids[n] = str(result['id'])


if __name__ == '__main__':
    try:
        main()
    except urllib.error.HTTPError as exc:
        sys.exit(f'Confluence HTTP {exc.code}; publication stopped')
