"""Exercise Browser Use's exact EXIT_SENDER string without sending telemetry.

Usage: python3 check_exit_sender.py BASE_SERVICE_PY HEAD_SERVICE_PY

Real temporary files are used. Open readers are deliberately retained to model
delayed finalization, and rename/unlink reject open readers to model Windows.
HTTP is stubbed. These are simulated lifetime checks, not tests on Windows.
"""

import ast
import builtins
import io
import json
import os
import sys
import tempfile
import urllib.request
from pathlib import Path
from unittest.mock import patch


def sender_source(path):
    tree = ast.parse(Path(path).read_text())
    assignment = next(n for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'EXIT_SENDER' for t in n.targets))
    return ast.literal_eval(assignment.value)


def exercise(source, scenario):
    original_open, original_remove, original_replace = builtins.open, os.remove, os.replace
    readers, requests = [], []
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'event.gz'
        payload = b'example payload; not user telemetry'
        path.write_bytes(payload)

        class Reader:
            def __init__(self, filename):
                self.filename = str(filename)
                self.file = original_open(filename, 'rb')

            def read(self):
                if scenario.startswith('read_error'):
                    raise OSError('simulated read error')
                return self.file.read()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.file.close()

        def retained_open(filename, mode='r', *args, **kwargs):
            if mode != 'rb' or not str(filename).endswith('.sending'):
                return original_open(filename, mode, *args, **kwargs)
            reader = Reader(filename)
            readers.append(reader)
            return reader

        def reject_open(filename):
            if any(r.filename == str(filename) and not r.file.closed for r in readers):
                raise PermissionError('simulated Windows open-file lock')

        def remove(filename, *args, **kwargs):
            reject_open(filename)
            return original_remove(filename, *args, **kwargs)

        def replace(src, dst, *args, **kwargs):
            reject_open(src)
            return original_replace(src, dst, *args, **kwargs)

        def urlopen(request, **kwargs):
            requests.append(request.data)
            if scenario.startswith('send_error'):
                raise OSError('simulated HTTP failure')
            return io.BytesIO(b'ok')

        once = scenario.endswith('_once')
        try:
            with patch('builtins.open', retained_open), patch('os.remove', remove), patch('os.replace', replace), patch('urllib.request.urlopen', urlopen), patch.object(sys, 'argv', ['sender', 'https://example.invalid/', ('!' if once else '') + str(path)]):
                exec(compile(source, '<EXIT_SENDER>', 'exec'), {})
            files = sorted(p.name for p in Path(directory).iterdir())
            expected = [] if once or scenario == 'success' else ['event.gz']
            restored_payload = not path.exists() or path.read_bytes() == payload
            closed = all(r.file.closed for r in readers)
            expected_requests = [] if scenario.startswith('read_error') else [payload]
            passed = files == expected and restored_payload and closed and requests == expected_requests
            return {'scenario': scenario, 'passed': passed, 'files': files, 'readers_closed': closed, 'http_attempts': len(requests)}
        finally:
            for reader in readers:
                reader.file.close()


results = {}
for label, path in zip(('base', 'head'), sys.argv[1:3]):
    scenarios = ['success', 'send_error', 'send_error_once', 'read_error', 'read_error_once']
    results[label] = [exercise(sender_source(path), scenario) for scenario in scenarios]
print(json.dumps(results, indent=2))
assert all(r['passed'] for r in results['head'])
assert not any(r['passed'] for r in results['base'])
