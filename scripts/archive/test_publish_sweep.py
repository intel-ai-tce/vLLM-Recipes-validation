import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from publish_sweep import inspect, render, ARTIFACT


class SweepTests(unittest.TestCase):
    def test_artifact_names(self):
        for name in ('xeon6-sweep-1-attempt-1','xpu-arc_pro_b70-sweep-2-attempt-3','manual-b200-sweep-3-attempt-1'):
            self.assertIsNotNone(ARTIFACT.fullmatch(name))
        self.assertIsNone(ARTIFACT.fullmatch('aihub-manual-b200-sweep-3-attempt-1'))

    def test_inspect_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); path=root/'artifact.zip'
            with zipfile.ZipFile(path,'w') as z:
                z.writestr('sweep-metadata.json',json.dumps(dict(model='org/model',hardware='arc_pro_b70',input_tokens=1024,output_tokens=512)))
                z.writestr('xpu-devices.json','[{},{}]')
                z.writestr('vllm-version.txt','0.36.0+xpu')
                z.writestr('sweep/concurrency-recommendation.json',json.dumps(dict(status='ok',recommended=dict(max_concurrency=8),measured=dict(mean_output_throughput=123))))
                z.writestr('sweep/sweep-report.html','<html>original</html>')
            r,html,_=inspect(path,'xpu'); self.assertEqual(r['gpus'],2); self.assertEqual(r['mean_output_throughput'],123); self.assertEqual(html,b'<html>original</html>')
            r.update(run_number=1,attempt=1,run_url='https://example.com',run_id=1)
            render([r,dict(r,attempt=2)],root/'out')
            self.assertEqual(len(list((root/'out/wiki').glob('*.md'))),3)
            self.assertIn('arc_pro_b70',(root/'out/wiki/Sweep-Results-Dashboard.md').read_text())
            self.assertEqual(len(json.loads((root/'out/index.json').read_text())['records']),2)

    def test_missing_recommendation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'a.zip'
            with zipfile.ZipFile(p,'w') as z: z.writestr('sweep/recommendation.json','{"status":"failed","measured":{"mean_output_throughput":999}}')
            r,_,_=inspect(p,'xeon6'); self.assertNotIn('mean_output_throughput',r)
