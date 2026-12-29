import unittest
from major_regression import compare


class RegressionTests(unittest.TestCase):
    def test_direction_and_boundaries(self):
        run = {'data': {'system-info.txt': 'Model name: CPU\nSocket(s): 2\nCore(s) per socket: 72\nThread(s) per core: 2\nNUMA node(s): 4'}}
        def model(v):
            return dict(status='PASS', workload={'input_tokens': 128}, benchmark_profile={'backend': 'vllm'}, benchmark_run_count=1, metrics={'output_throughput': v, 'p99_ttft_ms': v})
        for key, v, expected in [('output_throughput',95,'Major regression'), ('output_throughput',97,'Minor regression'), ('p99_ttft_ms',105,'Major regression'), ('p99_ttft_ms',95,'Significant improvement'), ('output_throughput',99,'Stable')]:
            self.assertEqual(compare(run,run,model(100),model(v),key,3,5)[1],expected)
        b = model(90); b['workload']['input_tokens'] = 256
        self.assertIsNone(compare(run,run,model(100),b,'output_throughput',3,5)[0])
        self.assertIsNone(compare(run,run,model(0),model(90),'output_throughput',3,5)[0])
        self.assertIsNone(compare({'data': {}},run,model(100),model(90),'output_throughput',3,5)[0])
