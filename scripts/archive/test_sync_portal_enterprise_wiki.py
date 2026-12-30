import unittest
from sync_portal_enterprise_wiki import BEGIN, END, replace_section


class PortalTests(unittest.TestCase):
    def test_append_and_skip(self):
        old = '<p>Manual content</p>'
        result = replace_section(old, '<p>Dashboard</p>')
        self.assertTrue(result.startswith(old + BEGIN))
        self.assertEqual(result, replace_section(result, '<p>Dashboard</p>'))

    def test_update_preserves_surroundings(self):
        old = replace_section('<p>Before</p>', 'old') + '<p>After</p>'
        result = replace_section(old, 'new')
        self.assertTrue(result.startswith('<p>Before</p>' + BEGIN))
        self.assertTrue(result.endswith(END + '<p>After</p>'))
        self.assertEqual(result.count(BEGIN), 1)

    def test_invalid_boundaries(self):
        for old in (BEGIN, END, END + BEGIN, BEGIN + BEGIN + END):
            with self.assertRaises(ValueError):
                replace_section(old, 'new')
