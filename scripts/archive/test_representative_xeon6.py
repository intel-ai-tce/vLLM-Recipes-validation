import unittest
from render_major_wiki import representative_xeon6


def record(n, version='v0.35.0', conclusion='failure', attempt=1):
    return dict(run_number=n, attempt=attempt, conclusion=conclusion, data={
        'major-run-metadata.json': {'version': version},
        'discovery.json': {'models': [{'hf_id': 'a'}, {'hf_id': 'b'}]},
        'weekly-summary.json': {'tested': 2, 'models': [
            {'model': 'a', 'status': 'PASS'}, {'model': 'b', 'status': 'FAIL'}]}})


class RepresentativeTests(unittest.TestCase):
    def test_success_preferred(self):
        self.assertEqual(representative_xeon6([record(24), record(23, conclusion='success')])[0]['run_number'], 23)

    def test_latest_fallback_and_attempt(self):
        self.assertEqual(representative_xeon6([record(17), record(14), record(17, attempt=2)])[0]['attempt'], 2)

    def test_partial_and_debug_excluded(self):
        partial = record(30)
        partial['data']['weekly-summary.json']['models'].pop()
        debug = record(31)
        debug['data']['major-run-metadata.json']['model'] = 'a'
        self.assertEqual(representative_xeon6([partial, debug, record(23)])[0]['run_number'], 23)

    def test_version_order(self):
        self.assertEqual([r['run_number'] for r in representative_xeon6([record(19, 'v0.33.0'), record(20, 'v0.34.0')])], [20, 19])
