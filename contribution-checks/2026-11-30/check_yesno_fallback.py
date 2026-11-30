"""Check a proposed localized fallback using the exact PR function body.

Usage: python3 check_yesno_fallback.py DEFAULTFILTERS_PY
Translation is a controlled stub, not Django's live translation machinery.
This does not run the repository suite or render templates.
"""

import ast
import json
import sys
from pathlib import Path

source = Path(sys.argv[1]).read_text()
old = 'bits = "yes,no,maybe".split(",")  # Fallback to default.'
new = '''bits = gettext("yes,no,maybe").split(",")
        if len(bits) < 2:
            bits = ["yes", "no", "maybe"]'''
assert source.count(old) == 1


def function(text, translation):
    tree = ast.parse(text)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'yesno')
    fn.decorator_list = []
    namespace = {'gettext': lambda message: translation}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[])), '<yesno>', 'exec'), namespace)
    return namespace['yesno']


scenarios = [
    ('valid localized default', 'oui,non,peut-être', 'broken', ['oui', 'non', 'peut-être']),
    ('malformed default translation', 'oui，non，peut-être', None, ['yes', 'no', 'maybe']),
    ('malformed translation and explicit argument', 'oui，non，peut-être', 'broken', ['yes', 'no', 'maybe']),
    ('explicit two-value mapping', 'oui,non,peut-être', 'on,off', ['on', 'off', 'off']),
    ('explicit three-value mapping', 'oui,non,peut-être', 'on,off,unknown', ['on', 'off', 'unknown']),
]
result = {}
for label, text in [('current', source), ('suggested', source.replace(old, new))]:
    result[label] = []
    for name, translation, argument, expected in scenarios:
        yesno = function(text, translation)
        actual = [yesno(v, argument) for v in (True, False, None)]
        result[label].append({'scenario': name, 'actual': actual, 'passed': actual == expected})
print(json.dumps(result, indent=2, ensure_ascii=False))
assert all(r['passed'] for r in result['suggested'])
assert not result['current'][0]['passed']
