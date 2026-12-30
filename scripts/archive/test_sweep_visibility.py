import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from publish_sweep import render, has_valid_performance
from render_portal import main


class SweepVisibilityTests(unittest.TestCase):
    def test_filter(self):
        for value in (None, 0, -1, float('nan'), float('inf'), True, '123'):
            self.assertFalse(has_valid_performance({'mean_output_throughput': value}))
        self.assertTrue(has_valid_performance({'mean_output_throughput': 12}))
        self.assertFalse(has_valid_performance({'mean_output_throughput': 12, 'mean_p99_tpot_ms': -1}))

    def test_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            r = dict(hardware='xeon6', model='org/model', input_tokens=1024,
                     output_tokens=512, run_number=1, attempt=1, run_url='https://example.com',
                     mean_output_throughput=12, tensor_parallel_size=2)
            render([r, dict(r, run_number=2, mean_output_throughput=None)], root)
            for p in (root/'wiki').glob('Sweep-*.md'):
                body = p.read_text()
                self.assertNotIn('#2/1', body)
                if 'Model | Input' in body:
                    self.assertIn('Model | Input | Output | TP | DP | PP', body)
            self.assertEqual(len(json.loads((root/'index.json').read_text())['records']), 2)
            dashboard = root/'wiki/Sweep-Results-Dashboard.md'
            dashboard.write_text(dashboard.read_text()+'\n## Unresolved / incomplete runs\n\nlegacy table\n')
            with patch('sys.argv', ['render_portal', str(root/'wiki')]):
                main()
            self.assertNotIn('legacy table', (root/'wiki/Home.md').read_text())
