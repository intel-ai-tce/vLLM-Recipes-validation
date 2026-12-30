import unittest
from sync_enterprise_wiki import render, titles


class RenderTest(unittest.TestCase):
    def test_table_and_links(self):
        result = render('# Test\n\n| Model | Result |\n| --- | --- |\n| a&#124;b | 🔴 &lt;bad&gt; |\n\n[Back](Major-xeon6)', titles(), 'MOIN', 'owner/repo')
        self.assertIn('<th>Model</th>', result)
        self.assertIn('<td>a|b</td>', result)
        self.assertIn('🔴 &lt;bad&gt;', result)
        self.assertIn('ri:content-title="vLLM Recipes - Major - Xeon 6"', result)

    def test_unpublished_link(self):
        self.assertIn('https://github.com/owner/repo/wiki/Major-xpu', render('[XPU](Major-xpu)', {}, 'MOIN', 'owner/repo'))

    def test_unsafe_link(self):
        with self.assertRaises(ValueError):
            render('[bad](javascript:alert)', {}, 'MOIN', 'owner/repo')
