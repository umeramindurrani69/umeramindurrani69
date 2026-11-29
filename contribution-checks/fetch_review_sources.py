"""Fetch public, commit-pinned source files for the Day 1 validation scripts.

Usage: python3 fetch_review_sources.py review-sources.json ./review-source
"""

import json
import sys
import urllib.request
from pathlib import Path

manifest = json.loads(Path(sys.argv[1]).read_text())
destination = Path(sys.argv[2])
destination.mkdir(parents=True, exist_ok=True)
for filename, url in manifest.items():
    if Path(filename).name != filename:
        raise ValueError('Source filenames must be plain basenames')
    if not url.startswith('https://raw.githubusercontent.com/'):
        raise ValueError('Only public GitHub raw source URLs are supported')
    with urllib.request.urlopen(url, timeout=30) as response:
        (destination / filename).write_bytes(response.read())
    print(filename)
