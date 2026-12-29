"""Resolve release identity and provenance from archived evidence."""
import re


def official(v):
    m = re.fullmatch(r'v?(\d+\.\d+\.\d+)(?:\+(?:cpu|xpu))?', str(v))
    return 'v' + m[1] if m else None


def identity(record):
    data = record['data']
    meta = data.get('major-run-metadata.json') or {}
    runtimes = [m.get('runtime') or {} for m in (data.get('weekly-summary.json') or {}).get('models', [])]
    versions = {str(r['vllm_version']) for r in runtimes if r.get('vllm_version') and str(r['vllm_version']).lower() != 'unknown'}
    images = {str(r['image']) for r in runtimes if r.get('image') and str(r['image']).lower() != 'unknown'}
    actual = ', '.join(sorted(versions)) or 'Unknown'
    image = ', '.join(sorted(images)) or meta.get('image_override') or meta.get('vllm_image') or 'Unknown'
    tag = image.rsplit(':', 1)[-1] if ':' in image and ',' not in image else ''
    image_release = official(re.sub(r'-(?:x86_64|aarch64)$', '', tag)) if re.fullmatch(r'(?:docker.io/)?vllm/vllm-openai(?:-cpu|-xpu)?:[^:]+', image) else None
    normalized = {official(v) or v for v in versions}
    if len(normalized) > 1 or len(images) > 1:
        return 'Unknown', actual, image, 'Conflicting observed runtimes/images'
    if (meta.get('image_override') or (versions and not all(official(v) for v in versions))) and image != 'Unknown' and not image_release:
        return image, actual, image, 'Custom image'
    if versions:
        v = official(next(iter(versions)))
        if v:
            if image_release and image_release != v:
                return 'Unknown', actual, image, 'Runtime/image version conflict'
            return v, actual, image, 'Observed runtime'
        return actual, actual, image, 'Observed custom runtime'
    for candidate, source in [(image_release, 'Official image tag'), (meta.get('version'), 'Metadata version'), (meta.get('requested_version'), 'Requested version'), (record.get('branch_version'), 'Validated branch')]:
        if official(candidate):
            return official(candidate), actual, image, source
    return 'Unknown', actual, image, 'Missing reliable version metadata'


def version_image(record):
    release, _, image, _ = identity(record)
    return release, image
