import tempfile
import unittest
from pathlib import Path
from sync_sweep_enterprise_wiki import discover, publish, ROOT


class SweepSyncTest(unittest.TestCase):
    def test_plan_and_hierarchy(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / (ROOT + '.md')).write_text('# Sweep\n\n[Major](Major-Validation-Dashboard)\n\n| Hardware |\n| --- |\n| [b200](Sweep-b200-abc) |\n')
            (p / 'Sweep-b200-abc.md').write_text('# B200\n\n[Dashboard](Sweep-Results-Dashboard)\n\n## [org/model](Sweep-b200-abc-model-def)\n')
            (p / 'Sweep-b200-abc-model-def.md').write_text('# Model\n\n[Back](Sweep-b200-abc)\n\n## 1024 / 1024\n')
            self.assertEqual(discover(p)['Sweep-b200-abc-model-def'][1], 'Sweep-b200-abc')
            calls = []
            def api(path, method='GET', payload=None):
                calls.append(method)
                if path.startswith('content/123?'):
                    return {'space': {'key': 'MOIN'}, 'type': 'page'}
                return {'results': []}
            publish(p, 'sweep-plan', api, 'MOIN', '123', 'org/repo')
            self.assertEqual(calls, ['GET'] * 4)
            (p / 'Sweep-b200-abc-model-def.md').unlink()
            with self.assertRaises(FileNotFoundError):
                discover(p)
