"""Page contracts: the top button runs only the open tab; audits start all checked."""
from pathlib import Path
import re
import unittest

WEB = Path(__file__).resolve().parents[1] / 'web-tool'


class RunTabButtonTests(unittest.TestCase):
    def setUp(self):
        self.html = (WEB / 'index.html').read_text(encoding='utf-8')
        self.app = (WEB / 'app.js').read_text(encoding='utf-8')

    def test_no_global_run_all_button(self):
        # "Run All" on every tab once started a new dump (clearing the dump folder) from Cellrefs.
        self.assertNotIn('id="btn-run-all"', self.html)
        self.assertNotIn("'btn-run-all'", self.app)
        self.assertIn('id="btn-run-tab"', self.html)

    def test_each_runnable_tab_has_its_own_run(self):
        panes = re.findall(r'<div class="tab-pane[^"]*" id="([^"]+)"', self.html)
        block = re.search(r'const TAB_RUNS = \{(.*?)\n\};', self.app, re.S).group(1)
        runs = re.findall(r"^  '([^']+)': \{", block, re.M)
        self.assertEqual(sorted(runs), ['tab-audits', 'tab-cellref', 'tab-enm-dump'])
        self.assertTrue(set(runs) <= set(panes))
        # Only the ENM Dump tab may start the dump flow.
        self.assertEqual(re.findall(r"run: runAll", block), ['run: runAll'])
        for button in ('btn-run-cellref', 'btn-run-claro-cellref', 'btn-run-audits'):
            self.assertIn(f'id="{button}"', self.html)
            self.assertIn(f"'{button}'", block)

    def test_run_asks_before_starting(self):
        body = re.search(r'function runActiveTab\(\) \{(.*?)\n\}', self.app, re.S).group(1)
        self.assertLess(body.index('confirm('), body.index('entry.run()'))
        self.assertLess(body.index('confirm('), body.index('target.click()'))


class AuditSelectionTests(unittest.TestCase):
    def test_ready_audits_start_checked_without_saved_selection(self):
        source = (WEB / 'audits.js').read_text(encoding='utf-8')
        self.assertIn('const previous = loaded ? selected() : loadDefaults()', source)
        self.assertIn("previous === null ? item.ready", source)


if __name__ == '__main__':
    unittest.main()
