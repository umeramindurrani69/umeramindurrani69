"""Execute focused Day 1 checks against downloaded, exact PR source revisions.

Usage: python check_python_reviews.py RESEARCH_DIRECTORY
Dependencies: numpy, scipy, scikit-learn, django, boto3==1.34.96.

Functions are AST-extracted without their decorators to avoid importing entire
applications. Statistics and signing use real dependencies. These checks do not
run repository suites, databases, live AWS requests, or browser applications.
"""

import ast
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

ROOT = Path(sys.argv[1])


def load_function(path, name, namespace):
    tree = ast.parse(path.read_text())
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    function.decorator_list = []
    module = ast.Module(body=[function], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), str(path), 'exec', flags=__import__('__future__').annotations.compiler_flag), namespace)
    return namespace[name]


def check_django():
    from django.conf import settings
    if not settings.configured:
        settings.configure(USE_I18N=True, INSTALLED_APPS=[])
    import django
    django.setup()
    from django.utils.translation import gettext, override
    out = {}
    for label in ('base', 'head'):
        yesno = load_function(ROOT / f'django-19791-0-{label}.py', 'yesno', {'gettext': gettext})
        with override('fr'):
            out[label] = {
                'default': [yesno(v) for v in (True, False, None)],
                'one_token': [yesno(v, 'broken') for v in (True, False, None)],
                'four_tokens': [yesno(v, 'yes,no,maybe,extra') for v in (True, False, None)],
            }
    assert out['head']['default'] == ['oui', 'non', 'peut-être']
    assert out['head']['one_token'] == ['yes', 'no', 'maybe']
    assert out['base']['one_token'] == [True, False, None]
    assert out['head']['four_tokens'] == out['base']['four_tokens'] == ['yes', 'no', 'no']
    return {'django_version': django.get_version(), 'observations': out}


def check_dowhy():
    import numpy as np
    import scipy
    from scipy import stats
    import sklearn
    from sklearn.linear_model import LinearRegression
    namespace = {'np': np, 'stats': stats, 'LinearRegression': LinearRegression}
    constants = {}
    exec((ROOT / 'dowhy-constant.py').read_text(), constants)
    namespace['EPS'] = constants['EPS']
    load_function(ROOT / 'dowhy-general.py', 'shape_into_2d', namespace)
    functions = {label: load_function(ROOT / f'dowhy-1881-0-{label}.py', 'estimate_ftest_pvalue', dict(namespace)) for label in ('base', 'head')}
    rng = np.random.default_rng(123)
    x = rng.normal(size=2000)
    y = 0.001 * x
    args = (x[:1000], np.array([]), y[:1000], x[1000:], np.array([]), y[1000:])
    exact = {label: float(f(*args)) for label, f in functions.items()}
    assert exact['base'] > 0.05 and exact['head'] == 0.0
    comparisons = []
    for seed in range(30):
        rng = np.random.default_rng(seed)
        x = rng.normal(size=(400, 2))
        y = x[:, 0] + 0.2 * x[:, 1] + rng.normal(size=400)
        args = (x[:200], x[:200, :1], y[:200], x[200:], x[200:, :1], y[200:])
        base, head = [functions[label](*args) for label in ('base', 'head')]
        np.testing.assert_allclose(head, base, rtol=1e-12, atol=1e-15)
        comparisons.append(float(abs(head - base)))
    # Preserve the both-perfect branch and invalid-degrees-of-freedom behavior.
    x = np.arange(20.0)
    assert functions['head'](np.column_stack([x, x*x]), x, x, np.column_stack([x, x*x]), x, x) == 1.0
    z = np.array([1.0, 2.0])
    invalid = functions['head'](np.column_stack([x, x*x]), x, x, np.column_stack([z, z*z]), z, z)
    assert np.isnan(invalid)
    return {'numpy': np.__version__, 'scipy': scipy.__version__, 'sklearn': sklearn.__version__, 'exact_small_scale': exact, 'noisy_comparisons': len(comparisons), 'max_absolute_pvalue_difference': max(comparisons), 'both_perfect': 1.0, 'invalid_degrees_of_freedom': 'NaN'}


def check_plane():
    import boto3
    import botocore
    from botocore.client import Config
    out = {}
    # Empty AWS shared files and environment: never load user credentials or contact metadata.
    with patch.dict(os.environ, {'AWS_EC2_METADATA_DISABLED': 'true', 'AWS_CONFIG_FILE': '/dev/null', 'AWS_SHARED_CREDENTIALS_FILE': '/dev/null'}, clear=True):
        for label in ('base', 'head'):
            tree = ast.parse((ROOT / f'plane-10431-0-{label}.py').read_text())
            fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'upload_to_s3')
            branch = next(n for n in ast.walk(fn) if isinstance(n, ast.If) and ast.unparse(n.test) == 'settings.AWS_S3_ENDPOINT_URL')
            call = next(n for n in ast.walk(branch.body[0]) if isinstance(n, ast.Call) and ast.unparse(n.func) == 'boto3.client')
            out[label] = {}
            for region in ('ap-southeast-1', 'eu-west-1', ''):
                config = SimpleNamespace(AWS_S3_ENDPOINT_URL='https://s3.ap-southeast-1.amazonaws.com', AWS_REGION=region, AWS_ACCESS_KEY_ID='EXAMPLE_ONLY', AWS_SECRET_ACCESS_KEY='EXAMPLE_ONLY_NOT_A_REAL_SECRET')
                client = eval(compile(ast.Expression(call), '<configured endpoint client>', 'eval'), {'settings': config, 'boto3': boto3, 'Config': Config})
                try:
                    url = client.generate_presigned_url('get_object', Params={'Bucket': 'example-only', 'Key': 'export.zip'}, ExpiresIn=604800)
                    credential = parse_qs(urlparse(url).query)['X-Amz-Credential'][0]
                    scope_region = credential.split('/')[2]
                    out[label][region or '(unset)'] = scope_region
                    assert scope_region == (region if label == 'head' and region else 'us-east-1')
                finally:
                    client.close()
    return {'boto3': boto3.__version__, 'botocore': botocore.__version__, 'signed_regions': out, 'network_requests': 0}


results = {'django': check_django(), 'dowhy': check_dowhy(), 'plane': check_plane()}
print(json.dumps(results, indent=2, ensure_ascii=False))
