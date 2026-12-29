"""Resolve historical version and image without guessing from run numbers."""
import re


def version_image(record):
    data = record['data']
    meta = data.get('major-run-metadata.json') or {}
    models = (data.get('weekly-summary.json') or {}).get('models', [])
    runtimes = [m.get('runtime') or {} for m in models]
    versions = {str(r['vllm_version']) for r in runtimes if r.get('vllm_version')}
    images = {str(r['image']) for r in runtimes if r.get('image')}
    normalized = {('v' + m[1]) if (m := re.fullmatch(r'v?(\d+\.\d+\.\d+)(?:\+cpu)?', v)) else v for v in versions}
    version = meta.get('version') or meta.get('requested_version')
    if not version:
        version = ', '.join(sorted(normalized)) or record.get('branch_version') or 'Unknown'
    image = ', '.join(sorted(images)) or meta.get('image_override') or meta.get('vllm_image') or 'Unknown'
    return version, image
