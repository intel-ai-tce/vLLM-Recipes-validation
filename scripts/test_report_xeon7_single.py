import json
from pathlib import Path
import tempfile
import unittest
from report_xeon7_single import validate, generate


class SingleReportTests(unittest.TestCase):
    def test_custom_image_and_complete_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            meta = dict(version='v0.35.0', hardware='xeon7', recipe_hardware='xeon6', image_override='dmr')
            summary = dict(run_id='major-3-attempt-1', hardware='xeon7', tested=2, passed=1, failed=1, recipe_tools=dict(image='dmr', image_id='sha256:test'), models=[dict(model='a', hardware='xeon7', status='PASS'), dict(model='b', hardware='xeon7', status='FAIL')])
            discovery = dict(hardware='xeon6', models=[dict(hf_id='a'),dict(hf_id='b')])
            for name, data in [('major-run-metadata.json',meta),('weekly-summary.json',summary),('discovery.json',discovery)]:
                (root/name).write_text(json.dumps(data))
            generate(*validate(root,'3','1'), 'https://example.com/run', root/'out')
            self.assertIn('50.0%', (root/'out/latest.md').read_text())
            self.assertIn('Custom image', (root/'out/latest.html').read_text())
            with self.assertRaises(ValueError):
                validate(root,'2','1')
            discovery['models'].append(dict(hf_id='c'))
            (root/'discovery.json').write_text(json.dumps(discovery))
            with self.assertRaises(ValueError):
                validate(root,'3','1')
