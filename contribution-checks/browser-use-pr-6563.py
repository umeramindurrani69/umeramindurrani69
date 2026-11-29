"""Focused, dependency-free review checks for Browser Use PR #6563.

Usage: python3 check_mcp_config.py /path/to/browser_use/cli.py

Loads the actual CLI module without importing browser_use/__init__.py. Only
browser_use.exceptions.removed (error-message formatting) and the legacy
attribute hook are stubbed. No browser,
MCP transport, provider, or cloud is started; this is not an integration test.
"""

import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(sys.argv.pop(1)).resolve()
exceptions = types.ModuleType('browser_use.exceptions')
exceptions.removed = lambda feature, instead='': f'{feature}: {instead}'
spec = importlib.util.spec_from_file_location('reviewed_cli', SOURCE)
cli = importlib.util.module_from_spec(spec)
legacy = types.ModuleType('browser_use.legacy')
def missing(name):
    raise AttributeError(name)
legacy.removed_names = lambda name: missing
with patch.dict(sys.modules, {'browser_use.legacy': legacy}):
    spec.loader.exec_module(cli)


class MCPConfigChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # Never read the user's real configuration or proxy environment.
        self.enterContext(patch.dict(os.environ, {'BROWSER_USE_CONFIG_DIR': str(self.root)}, clear=True))
        self.enterContext(patch.dict(sys.modules, {'browser_use.exceptions': exceptions}))

    def write(self, profiles):
        (self.root / 'config.json').write_text(json.dumps({'browser_profile': profiles}))

    def test_explicit_booleans(self):
        for value in (True, False):
            with self.subTest(value=value):
                self.write({'p': {'default': True, 'headless': value}})
                self.assertEqual(cli._mcp_browser_options(), {'headless': value})

    def test_unset(self):
        self.write({'p': {'default': True}})
        self.assertEqual(cli._mcp_browser_options(), {})

    def test_non_boolean_values_are_ignored(self):
        for value in (None, 'false', 'true', 0, 1, [], {}):
            with self.subTest(value=value):
                self.write({'p': {'default': True, 'headless': value}})
                self.assertEqual(cli._mcp_browser_options(), {})

    def test_default_profile_overrides_first(self):
        self.write({'first': {'headless': True}, 'chosen': {'default': True, 'headless': False}})
        self.assertEqual(cli._mcp_browser_options(), {'headless': False})

    def test_first_profile_fallback(self):
        self.write({'first': {'headless': False}, 'second': {'headless': True}})
        self.assertEqual(cli._mcp_browser_options(), {'headless': False})

    def test_explicit_config_path_precedes_directory(self):
        self.write({'p': {'headless': True}})
        custom = self.root / 'custom.json'
        custom.write_text(json.dumps({'browser_profile': {'p': {'headless': False}}}))
        os.environ['BROWSER_USE_CONFIG_PATH'] = str(custom)
        self.assertEqual(cli._mcp_browser_options(), {'headless': False})

    def test_domains_coexist_with_false_headless(self):
        self.write({'p': {'headless': False, 'allowed_domains': ['old.example'], 'prohibited_domains': ['deny.example']}})
        os.environ['BROWSER_USE_ALLOWED_DOMAINS'] = 'new.example, , second.example '
        self.assertEqual(cli._mcp_browser_options(), {
            'headless': False,
            'allowed_domains': ['new.example', 'second.example'],
            'prohibited_domains': ['deny.example'],
        })
        self.assertNotIn('BROWSER_USE_ALLOWED_DOMAINS', os.environ)

    def test_proxy_still_refuses(self):
        self.write({'p': {'headless': False, 'proxy': {'server': 'http://localhost:8080'}}})
        with self.assertRaisesRegex(ValueError, 'with a proxy'):
            cli._mcp_browser_options()


if __name__ == '__main__':
    unittest.main(verbosity=2)
