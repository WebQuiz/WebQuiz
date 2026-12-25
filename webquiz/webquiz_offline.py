#!/usr/bin/env python3
r"""WebQuiz | Verified, optional mathematics assets for local upload bundles.

Copyright (C) Andrew Mathas, University of Sydney.
Distributed under the GNU General Public License (GPL), version 3 or later.
https://www.gnu.org/licenses/ This file is part of the WebQuiz system.
<Andrew.Mathas@sydney.edu.au>
"""
import base64
import hashlib
import io
from pathlib import Path, PurePosixPath
import os
import tarfile
import tempfile
from urllib.request import urlopen

# Pinned upstream npm distributions, verified before opening their archives.
# https://registry.npmjs.org/mathjax/2.7.1 and /mathjs/5.4.0
PACKAGES = {
    'mathjax': ('2.7.1', 'zHrO6dTaHXquznvmSKVQhla1A2iQl/jhzOf8hqV7cEhYXcvNHyHf0aFJNFeqwY1oVk3WQGziQOa2t4K/aZCNMQ=='),
    'mathjs': ('5.4.0', 'dhoFsi9SUR5IwUlDRq1KyP/2MhYo5yL8nROx7w0wlHF/yc7h5gAR4P7GRVt5mBBPliRYTLc63wsFVOigJ3YSEg=='),
}
MAX_DOWNLOAD = 128 * 1024 * 1024
MAX_UNPACKED = 256 * 1024 * 1024


def cache_directory():
    return Path.home() / '.cache/webquiz/assets'


def package_bytes(name, cache=None):
    version, checksum = PACKAGES[name]
    cache = Path(cache) if cache is not None else cache_directory()
    destination = cache / (name + '-' + version + '.tgz')
    def verified(data):
        return len(data) <= MAX_DOWNLOAD and base64.b64encode(hashlib.sha512(data).digest()).decode() == checksum
    if destination.is_file():
        data = destination.read_bytes()
        if verified(data):
            return data
    url = f'https://registry.npmjs.org/{name}/-/{name}-{version}.tgz'
    with urlopen(url, timeout=30) as response:
        data = response.read(MAX_DOWNLOAD + 1)
    if not verified(data):
        raise ValueError('Downloaded ' + name + ' assets do not match the pinned distribution')
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(data)
            output.close()
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    return data


def library_files(name, cache=None):
    """Read public library assets without extracting an archive onto disk."""
    result, total = {}, 0
    with tarfile.open(fileobj=io.BytesIO(package_bytes(name, cache)), mode='r:gz') as archive:
        for member in archive:
            path = PurePosixPath(member.name)
            if (path.is_absolute() or '..' in path.parts or not path.parts or
                    path.parts[0] != 'package' or '\\' in member.name):
                raise ValueError('Unsafe library archive path')
            if not member.isfile():
                continue
            relative = PurePosixPath(*path.parts[1:])
            if name == 'mathjax':
                include = (str(relative) == 'MathJax.js' or relative.parts[0] in
                    ('config', 'extensions', 'jax', 'fonts', 'localization') or
                    relative.name.lower().startswith(('license', 'licence')))
                target = '__webquiz_assets__/mathjax/' + relative.as_posix()
            else:
                include = str(relative) == 'dist/math.min.js' or relative.name.lower().startswith(('license', 'licence'))
                target = '__webquiz_assets__/mathjs/' + relative.name
            if not include:
                continue
            total += member.size
            if total > MAX_UNPACKED or member.size > MAX_DOWNLOAD:
                raise ValueError('Library archive exceeds its size limit')
            source = archive.extractfile(member)
            if source is None:
                raise ValueError('Missing library archive member')
            result[target] = source.read()
    required = '__webquiz_assets__/' + name + ('/MathJax.js' if name == 'mathjax' else '/math.min.js')
    if required not in result:
        raise ValueError('Library archive lacks ' + required)
    return result
