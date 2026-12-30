"""Verify Confluence connectivity; optionally create/update a dedicated test page."""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    base, space, parent, token = [os.environ.get('CONFLUENCE_' + k, '') for k in
                                 ('URL', 'SPACE_KEY', 'PARENT_PAGE_ID', 'TOKEN')]
    if not all((base, space, parent, token)) or not parent.isdigit():
        raise ValueError('Missing configuration or invalid parent page ID')
    if urllib.parse.urlsplit(base).scheme != 'https':
        raise ValueError('HTTPS is required')
    opener = urllib.request.build_opener(NoRedirect())

    def api(path, method='GET', payload=None):
        req = urllib.request.Request(base.rstrip('/') + '/rest/api/' + path,
            data=None if payload is None else json.dumps(payload).encode(),
            headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
                     'Content-Type': 'application/json'}, method=method)
        with opener.open(req, timeout=30) as response:
            return json.load(response)

    api('user/current')
    page = api('content/' + parent + '?expand=space,version')
    if page['space']['key'] != space or page['type'] != 'page':
        raise ValueError('Parent page does not match configured space/type')
    print(f"Authenticated; parent={parent}, space={space}, version={page['version']['number']}")
    if sys.argv[1] == 'check':
        print('Read-only check passed; write permissions not tested.')
        return
    if sys.argv[1] != 'write-test':
        raise ValueError('Unknown mode')
    title = f'vLLM Recipes Validation - API Test ({parent})'
    marker = 'Managed by vLLM Recipes Validation API connectivity test.'
    query = urllib.parse.urlencode({'spaceKey': space, 'title': title,
                                    'expand': 'ancestors,version,body.storage'})
    matches = api('content?' + query)['results']
    payload = {'type': 'page', 'title': title, 'space': {'key': space},
               'ancestors': [{'id': parent}],
               'body': {'storage': {'value': '<p>' + marker + '</p>',
                                    'representation': 'storage'}}}
    if matches:
        if len(matches) != 1:
            raise ValueError('Ambiguous test page')
        old = matches[0]
        if (not old['ancestors'] or str(old['ancestors'][-1]['id']) != parent
                or marker not in old['body']['storage']['value']):
            raise ValueError('Existing test page is not managed under target parent')
        payload['version'] = {'number': old['version']['number'] + 1}
        result = api('content/' + str(old['id']), 'PUT', payload)
        print('Updated test page:', result['id'])
    else:
        result = api('content', 'POST', payload)
        print('Created test page:', result['id'])


if __name__ == '__main__':
    try:
        main()
    except urllib.error.HTTPError as exc:
        sys.exit(f'Confluence HTTP {exc.code}; check authentication, permissions or redirects')
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
        sys.exit(f'Confluence check failed: {exc}')
