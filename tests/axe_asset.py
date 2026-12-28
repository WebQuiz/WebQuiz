"""Checksum-pinned axe-core test asset; never loaded by published quizzes.

Copyright (C) Andrew Mathas. GPL-3.0-or-later. <andrew.mathas@gmail.com>
"""
import base64
import hashlib
import io
import os
from pathlib import Path
import tarfile
import tempfile
import urllib.request

VERSION = '4.14.1'
INTEGRITY = 'FHfa+lmNjQZfJz1q8wKqIDwC6DExcHt/pkjNQb09a3NPjCKg2rhu5qb2S4r76ASyFNNtuFooJpZe37OgudVGtQ=='

def source(cache=None):
    cache = Path(cache) if cache else Path.home() / '.cache/webquiz/browser-checks'
    path = cache / ('axe-core-' + VERSION + '.tgz')
    if path.is_file():
        contents = path.read_bytes()
    else:
        with urllib.request.urlopen('https://registry.npmjs.org/axe-core/-/axe-core-' + VERSION + '.tgz', timeout=45) as response:
            contents = response.read()
    if base64.b64encode(hashlib.sha512(contents).digest()).decode('ascii') != INTEGRITY:
        raise ValueError('axe-core archive checksum mismatch; remove the cached archive and retry')
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        # Multiple browser checks may populate this cache concurrently.
        with tempfile.NamedTemporaryFile(prefix='.axe-', dir=cache, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(contents)
        try:
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    with tarfile.open(fileobj=io.BytesIO(contents)) as archive:
        return archive.extractfile('package/axe.min.js').read().decode('utf-8')
