import unittest
from render_major_wiki import performance_matrix
from test_representative_xeon6 import record

class PerformanceMatrixTests(unittest.TestCase):
    def test_pivot(self):
        a, b = record(23), record(25, 'v0.36.0')
        for r, value in [(a, 108.66), (b, 106.71)]:
            r['data']['weekly-summary.json']['models'][0]['metrics'] = {'output_throughput': value, 'p99_ttft_ms': 10, 'p99_tpot_ms': 20}
        result = performance_matrix([a,b])
        self.assertIn('| a | 108.66 | 106.71 (N/A) |', result)
        self.assertEqual(result.count('| b | — | — |'), 3)
        self.assertIn('| a | 10.00 | 10.00 (N/A) |', result)
        self.assertIn('| a | 20.00 | 20.00 (N/A) |', result)
