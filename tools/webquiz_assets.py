#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     WebQuiz | Reproducible JavaScript release assets
#     Copyright (C) Andrew Mathas, University of Sydney
#     Distributed under the GNU General Public License, version 3 or later.
#     https://www.gnu.org/licenses/
#     This file is part of the WebQuiz system.
#     <Andrew.Mathas@sydney.edu.au>
# ------------------------------------------------------------------------------
"""Keep readable source, a minified browser runtime and its source map together."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from tools.webquiz_build import atomic_write

ROOT = Path(__file__).resolve().parents[1]
MINIFIER = 'uglify-js@3.19.3'
SOURCE = 'webquiz.js'
BUNDLE = 'webquiz.min.js'
MAP = BUNDLE + '.map'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def notice(source):
    match = re.match(r'\s*(/\*![\s\S]*?\*/)', source)
    if not match:
        raise ValueError('JavaScript source is missing its public licence notice')
    return match[1]


def validate_assets(root=ROOT):
    """Check content rather than timestamps; check-only never rebuilds files."""
    directory = Path(root) / 'javascript'
    source = (directory / SOURCE).read_bytes()
    bundle = (directory / BUNDLE).read_bytes()
    mapping = json.loads((directory / MAP).read_text(encoding='utf-8'))
    expected = {'source': digest(source), 'bundle': digest(bundle), 'minifier': MINIFIER}
    if mapping.get('x_webquiz') != expected:
        raise ValueError('Minified JavaScript is stale; run ./check_release --minify')
    if (mapping.get('version') != 3 or mapping.get('file') != BUNDLE
            or mapping.get('sources') != [SOURCE]
            or mapping.get('sourcesContent') != [source.decode('utf-8')]
            or not isinstance(mapping.get('mappings'), str)):
        raise ValueError('Invalid or mismatched JavaScript source map')
    text = bundle.decode('utf-8')
    header = notice(source.decode('utf-8'))
    if not text.startswith(header) or text.count(header) != 1:
        raise ValueError('Minified JavaScript must retain one public licence notice')
    if not text.rstrip().endswith('//# sourceMappingURL=' + MAP):
        raise ValueError('Minified JavaScript is missing its source-map link')
    return f'{len(source):,} source bytes; {len(bundle):,} minified bytes'


def build_assets(root=ROOT):
    """Build with a pinned maintainer tool; normal quiz conversion needs no npm."""
    root = Path(root).resolve()
    try:
        return validate_assets(root)
    except (OSError, ValueError, KeyError, UnicodeError):
        pass
    if shutil.which('npm') is None:
        raise RuntimeError('Building JavaScript release assets requires npm (Node.js)')
    source = (root / 'javascript' / SOURCE).read_bytes()
    notice(source.decode('utf-8'))
    with tempfile.TemporaryDirectory(prefix='webquiz-minify-') as temporary:
        work = Path(temporary)
        (work / SOURCE).write_bytes(source)
        command = ['npm', 'exec', '--yes', '--package=' + MINIFIER, '--', 'uglifyjs', SOURCE,
                   '--compress', '--mangle', '--no-module', '--comments', '/^!/',
                   '--source-map', "filename='" + BUNDLE + "',url='" + MAP + "',includeSources",
                   '--output', BUNDLE]
        try:
            result = subprocess.run(command, cwd=work, text=True, capture_output=True, timeout=180)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError('JavaScript minification exceeded three minutes') from error
        if result.returncode:
            raise RuntimeError('JavaScript minification failed:\n' + result.stdout + result.stderr)
        bundle = (work / BUNDLE).read_bytes()
        mapping = json.loads((work / MAP).read_text(encoding='utf-8'))
        mapping['x_webquiz'] = {'source': digest(source), 'bundle': digest(bundle), 'minifier': MINIFIER}
        (work / MAP).write_text(json.dumps(mapping, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
        # Validate the complete candidate before replacing either public file.
        candidate = work / 'candidate/javascript'
        candidate.mkdir(parents=True)
        for filename in (SOURCE, BUNDLE, MAP):
            shutil.copyfile(work / filename, candidate / filename)
        validate_assets(work / 'candidate')
        syntax = subprocess.run(['node', '--check', str(work / BUNDLE)],
                                capture_output=True, text=True, timeout=20)
        if syntax.returncode:
            raise RuntimeError('Minified JavaScript is invalid:\n' + syntax.stdout + syntax.stderr)
        if (root / 'javascript' / SOURCE).read_bytes() != source:
            raise RuntimeError('JavaScript source changed during minification; retry the build')
        atomic_write(root / 'javascript' / MAP, (work / MAP).read_text(encoding='utf-8'))
        atomic_write(root / 'javascript' / BUNDLE, bundle.decode('utf-8'))
    return validate_assets(root)
