import unittest
from major_version import identity
from render_major_wiki import representative_other, selection_key, platform_performance
from test_representative_xeon6 import record

class IdentityTests(unittest.TestCase):
    def test_image_fallback(self):
        r = {'data': {'major-run-metadata.json': {'vllm_image': 'vllm/vllm-openai-cpu:v0.34.0-x86_64'}}}
        self.assertEqual(identity(r)[::3], ('v0.34.0', 'Official image tag'))
    def test_unknown(self):
        self.assertEqual(identity({'data': {}})[0], 'Unknown')
    def test_custom(self):
        r = record(3)
        r['data']['major-run-metadata.json']['image_override'] = 'local:dmr'
        for m in r['data']['weekly-summary.json']['models']:
            m['runtime'] = {'image': 'local:dmr', 'image_id': 'sha256:abc', 'vllm_version': '0.1.dev1'}
        self.assertEqual(identity(r)[0], 'local:dmr')
        self.assertEqual(representative_other([r]), [r])
    def test_xpu_groups(self):
        runs = [record(1), record(2)]
        for r, count in zip(runs, (2,4)):
            r['platform'] = 'xpu'
            r['data']['major-run-metadata.json']['hardware'] = 'arc_pro_b70'
            for m in r['data']['weekly-summary.json']['models']:
                m['parallelism_adjustment'] = {'visible_gpus': count}
        self.assertEqual(len(representative_other(runs)), 2)
        self.assertNotEqual(selection_key(runs[0])[0], selection_key(runs[1])[0])
        self.assertIn('2 GPUs', platform_performance(runs, 'xpu'))
        self.assertIn('4 GPUs', platform_performance(runs, 'xpu'))
