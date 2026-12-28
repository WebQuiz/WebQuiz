#!/usr/bin/env python3
r"""WebQuiz | Verified, optional mathematics assets for local upload bundles.

Copyright (C) Andrew Mathas, University of Sydney.
Distributed under the GNU General Public License (GPL), version 3 or later.
https://www.gnu.org/licenses/ This file is part of the WebQuiz system.
<andrew.mathas@gmail.com>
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
# Versions and SHA-512 values are from the upstream npm registry metadata.
PACKAGES = {
    'mathjax': ('4.1.3', 'BN/8Pkgn7G1pIDYJqd9md+JHsE/jydSYbyOZnSdSA0WziuVO8mRxdYiWFumkVVly/8U+hm9DpIIoWuvySverzw=='),
    '@mathjax/mathjax-newcm-font': ('4.1.3', 'gzAB3dFHilHX1l5x2xUqRL+1jDQt3Fyza1DkEMVXWC4E8SvsGdlgEza47HYi2WhVcgfkvf4zgUGzuhbq3Pjlew=='),
    'mathjs': ('15.3.0', 'btNnlM9hAaxg02qO6om/PxVHLHmI9r3xGoORaUQmMIxJ6JbmG54UFnZYh//ThofM/pHvbqDA+f5LaA6QSNO1hg=='),
}
MAX_DOWNLOAD = 128 * 1024 * 1024
MAX_UNPACKED = 256 * 1024 * 1024


def cache_directory():
    return Path.home() / '.cache/webquiz/assets'


def package_bytes(name, cache=None):
    version, checksum = PACKAGES[name]
    cache = Path(cache) if cache is not None else cache_directory()
    basename = name.rsplit('/', 1)[-1]
    destination = cache / (basename + '-' + version + '.tgz')
    def verified(data):
        return len(data) <= MAX_DOWNLOAD and base64.b64encode(hashlib.sha512(data).digest()).decode() == checksum
    if destination.is_file():
        data = destination.read_bytes()
        if verified(data):
            return data
    url = f'https://registry.npmjs.org/{name}/-/{basename}-{version}.tgz'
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
            license_file = relative.name.lower().startswith(('license', 'licence'))
            if name == 'mathjax':
                # Components include dynamically loaded MathML entities,
                # accessibility workers and their local speech-rule maps.
                include = relative.suffix in ('.js', '.json') or license_file
                target = '__webquiz_assets__/mathjax/' + relative.as_posix()
            elif name == '@mathjax/mathjax-newcm-font':
                include = (str(relative) == 'chtml.js' or relative.parts[0] == 'chtml'
                           or license_file)
                target = '__webquiz_assets__/mathjax-newcm-font/' + relative.as_posix()
            else:
                include = str(relative) in ('lib/browser/math.js',
                    'lib/browser/math.js.LICENSE.txt', 'LICENSE', 'NOTICE')
                filename = 'math.min.js' if str(relative) == 'lib/browser/math.js' else relative.name
                target = '__webquiz_assets__/mathjs/' + filename
            if not include:
                continue
            total += member.size
            if total > MAX_UNPACKED or member.size > MAX_DOWNLOAD:
                raise ValueError('Library archive exceeds its size limit')
            source = archive.extractfile(member)
            if source is None:
                raise ValueError('Missing library archive member')
            result[target] = source.read()
    required = {
        'mathjax': '__webquiz_assets__/mathjax/mml-chtml.js',
        '@mathjax/mathjax-newcm-font': '__webquiz_assets__/mathjax-newcm-font/chtml.js',
        'mathjs': '__webquiz_assets__/mathjs/math.min.js',
    }[name]
    if required not in result:
        raise ValueError('Library archive lacks ' + required)
    if name == 'mathjax':
        result.update(library_files('@mathjax/mathjax-newcm-font', cache))
    return result
