"""Update only the managed section of the configured Confluence parent."""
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
from sync_enterprise_wiki import render, titles
from sync_sweep_enterprise_wiki import discover

BEGIN = '<p>vLLM Recipes managed portal BEGIN</p>'
END = '<p>vLLM Recipes managed portal END</p>'


def replace_section(old, content):
    digest = hashlib.sha256(content.encode()).hexdigest()
    section = BEGIN + '<p>Portal SHA256: ' + digest + '</p>' + content + END
    if 'vLLM Recipes managed portal BEGIN' not in old and 'vLLM Recipes managed portal END' not in old:
        return old + section
    if old.count(BEGIN) != 1 or old.count(END) != 1 or old.index(BEGIN) >= old.index(END):
        raise ValueError('Managed portal boundaries changed; refusing to overwrite parent')
    start, end = old.index(BEGIN), old.index(END) + len(END)
    if '<p>Portal SHA256: ' + digest + '</p>' in old[start:end]:
        return old
    return old[:start] + section + old[end:]


def publish(source, mode, api, space, parent, repo):
    if mode not in ('portal-plan', 'portal-sync'):
        raise ValueError('Invalid portal mode')
    root = api('content/' + parent + '?expand=space,version,body.storage')
    if str(root['id']) != parent or root['space']['key'] != space or root['type'] != 'page':
        raise ValueError('Invalid portal parent')
    names = titles()
    names.update({k: v[0] for k, v in discover(source).items()})
    md = (source / 'Home.md').read_text(encoding='utf-8')
    # Require both dashboard sources and all referenced internal destinations.
    for key in ('Major-Validation-Dashboard', 'Sweep-Results-Dashboard'):
        if not (source / (key + '.md')).is_file():
            raise ValueError('Missing dashboard: ' + key)
    referenced = set(re.findall(r'\[[^\]\n]+\]\(([^\s)]+)\)', md))
    referenced.update(('Major-Validation-Dashboard', 'Sweep-Results-Dashboard'))
    for key in sorted(referenced & names.keys()):
        query = urllib.parse.urlencode({'spaceKey': space, 'title': names[key], 'expand': 'ancestors,body.storage'})
        matches = api('content?' + query)['results']
        marker = 'Managed source: ' + repo + '/wiki/' + key + ' (root ' + parent + ')'
        if (len(matches) != 1 or parent not in [str(a['id']) for a in matches[0]['ancestors']]
                or html.escape(marker) not in matches[0]['body']['storage']['value']):
            raise ValueError('Missing or unmanaged portal destination: ' + key)
    md = re.sub(r'^# [^\n]*\n', '', md, count=1)
    navigation = '[Major Version Validation](Major-Validation-Dashboard) · [Sweeping Results](Sweep-Results-Dashboard)\n\n'
    content = render(navigation + md, names, space, repo)
    old = root['body']['storage']['value']
    body = replace_section(old, content)
    print('skip' if body == old else 'update', root['title'], flush=True)
    if mode == 'portal-plan' or body == old:
        return
    api('content/' + parent, 'PUT', {'id': parent, 'type': 'page', 'title': root['title'],
        'version': {'number': root['version']['number'] + 1},
        'body': {'storage': {'value': body, 'representation': 'storage'}}})


def main():
    source, mode = sys.argv[1:]
    base, space, parent, token = [os.environ['CONFLUENCE_' + k] for k in ('URL', 'SPACE_KEY', 'PARENT_PAGE_ID', 'TOKEN')]
    if not parent.isdigit() or urllib.parse.urlsplit(base).scheme != 'https':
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
        sys.exit(f'Confluence HTTP {exc.code}; portal publication stopped')
