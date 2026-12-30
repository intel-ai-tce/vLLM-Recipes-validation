"""Mirror reachable generated sweep pages, retaining original report links."""
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

from check_enterprise_wiki import NoRedirect
from sync_enterprise_wiki import render

ROOT = 'Sweep-Results-Dashboard'
LINK = re.compile(r'\[([^\]\n]+)\]\((Sweep-[A-Za-z0-9_-]+)\)')


def discover(source):
    pages = {}
    def add(key, label, parent):
        if key in pages:
            raise ValueError('Duplicate sweep page: ' + key)
        body = (source / (key + '.md')).read_text(encoding='utf-8')
        title = 'vLLM Recipes - Sweep - ' + label
        if len(title) > 220:
            title = title[:200] + ' - ' + hashlib.sha256(key.encode()).hexdigest()[:12]
        pages[key] = (title, parent, body)
        return body
    dashboard = add(ROOT, 'Dashboard', None)
    for label, hw in LINK.findall(dashboard):
        body = add(hw, html.unescape(label), ROOT)
        for model, key in LINK.findall(body):
            if key == ROOT:
                continue
            if not key.startswith(hw + '-'):
                raise ValueError('Unexpected model page: ' + key)
            add(key, html.unescape(label + ' - ' + model), hw)
    if len({v[0] for v in pages.values()}) != len(pages):
        raise ValueError('Duplicate destination titles')
    return pages


def publish(source, mode, api, space, parent, repo):
    root = api('content/' + parent + '?expand=space')
    if root['space']['key'] != space or root['type'] != 'page':
        raise ValueError('Invalid parent')
    pages = discover(source)
    names = {k: v[0] for k, v in pages.items()}
    existing, bodies = {}, {}
    def marker(key):
        return 'Managed source: ' + repo + '/wiki/' + key + ' (root ' + parent + ')'
    for key, (title, pk, md) in pages.items():
        query = urllib.parse.urlencode({'spaceKey': space, 'title': title,
                                       'expand': 'ancestors,version,body.storage'})
        matches = api('content?' + query)['results']
        if len(matches) > 1:
            raise ValueError('Ambiguous page: ' + title)
        if matches:
            old = matches[0]
            expected = parent if pk is None else str(existing[pk]['id']) if pk in existing else None
            if (not expected or not old['ancestors'] or
                    str(old['ancestors'][-1]['id']) != expected or
                    marker(key) not in old['body']['storage']['value']):
                raise ValueError('Unmanaged page or unexpected hierarchy: ' + title)
            existing[key] = old
        # Phase 2 renderer handles native tables and links, including the major dashboard fallback.
        content = render(md, names, space, repo)
        digest = hashlib.sha256(content.encode()).hexdigest()
        bodies[key] = (f'<p>{html.escape(marker(key))}</p><p>Source SHA256: {digest}</p>' + content, digest)
    ids = {k: str(v['id']) for k, v in existing.items()}
    for key, (title, pk, _) in pages.items():
        body, digest = bodies[key]
        old = existing.get(key)
        action = 'create' if not old else 'skip' if 'Source SHA256: ' + digest in old['body']['storage']['value'] else 'update'
        print(action, title, flush=True)
        if mode == 'sweep-plan' or action == 'skip':
            continue
        payload = {'type': 'page', 'title': title, 'space': {'key': space},
                   'ancestors': [{'id': parent if pk is None else ids[pk]}],
                   'body': {'storage': {'value': body, 'representation': 'storage'}}}
        if old:
            payload['version'] = {'number': old['version']['number'] + 1}
            result = api('content/' + ids[key], 'PUT', payload)
        else:
            result = api('content', 'POST', payload)
        ids[key] = str(result['id'])


def main():
    source, mode = sys.argv[1:]
    base, space, parent, token = [os.environ['CONFLUENCE_' + k] for k in ('URL', 'SPACE_KEY', 'PARENT_PAGE_ID', 'TOKEN')]
    if mode not in ('sweep-plan', 'sweep-sync') or not parent.isdigit() or urllib.parse.urlsplit(base).scheme != 'https':
        raise ValueError('Invalid configuration')
    opener = urllib.request.build_opener(NoRedirect())
    def api(path, method='GET', payload=None):
        req = urllib.request.Request(base.rstrip('/') + '/rest/api/' + path,
            data=None if payload is None else json.dumps(payload).encode(),
            headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json', 'Content-Type': 'application/json'}, method=method)
        with opener.open(req, timeout=60) as response:
            return json.load(response)
    publish(Path(source), mode, api, space, parent, os.environ['SOURCE_REPO'])


if __name__ == '__main__':
    try:
        main()
    except urllib.error.HTTPError as exc:
        sys.exit(f'Confluence HTTP {exc.code}; publication stopped')
