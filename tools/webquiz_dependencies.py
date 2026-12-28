#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     WebQuiz | Check pinned mathematics assets against upstream stable releases
#     Copyright (C) Andrew Mathas, University of Sydney.
#     Distributed under the GNU General Public License, version 3 or later.
#     https://www.gnu.org/licenses/ This file is part of the WebQuiz system.
# ------------------------------------------------------------------------------
"""Check dependency pins without changing them or loading checkout Python code.

Only maintainer release checks contact npm. Quiz conversion, bundle creation and
the ordinary regression suite continue to use exact, reviewed version pins.
"""
import argparse
import ast
import json
from pathlib import Path
import re
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = 'https://registry.npmjs.org'
MAX_METADATA = 64 * 1024
TIMEOUT = 15
STABLE_VERSION = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z')


def _constant(tree, name, known=None):
    """Read the small literal/f-string constant syntax used for asset pins."""
    known = {} if known is None else dict(known)
    assignments = {target.id: node.value for node in tree.body if isinstance(node, ast.Assign)
                   for target in node.targets if isinstance(target, ast.Name)}
    active = set()

    def value(node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, (ast.Tuple, ast.List)):
            items = [value(item) for item in node.elts]
            return tuple(items) if isinstance(node, ast.Tuple) else items
        if isinstance(node, ast.Dict):
            return {value(key): value(item) for key, item in zip(node.keys, node.values)}
        if isinstance(node, ast.Name):
            if node.id in known:
                return known[node.id]
            if node.id in active or node.id not in assignments:
                raise ValueError('Unsupported dependency constant: ' + node.id)
            active.add(node.id)
            try:
                return value(assignments[node.id])
            finally:
                active.remove(node.id)
        if isinstance(node, ast.JoinedStr):
            return ''.join(value(item) for item in node.values)
        if isinstance(node, ast.FormattedValue) and node.conversion == -1 and node.format_spec is None:
            result = value(node.value)
            if isinstance(result, str):
                return result
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = value(node.left), value(node.right)
            if isinstance(left, str) and isinstance(right, str):
                return left + right
        raise ValueError('Unsupported syntax in dependency constant ' + name)

    if name not in assignments:
        raise ValueError('Missing dependency constant: ' + name)
    return value(assignments[name])


def _version(value, source):
    if not isinstance(value, str) or not STABLE_VERSION.fullmatch(value):
        raise ValueError(source + ' must specify an exact stable X.Y.Z release, got ' + repr(value))
    return value


def pinned_versions(root=ROOT):
    """Require online URLs and the verified offline packages to use the same pins."""
    root = Path(root)
    config = ast.parse((root / 'webquiz/webquiz_config.py').read_text(encoding='utf-8'))
    offline = ast.parse((root / 'webquiz/webquiz_offline.py').read_text(encoding='utf-8'))
    pins = {'mathjax': _version(_constant(config, 'MATHJAX_VERSION'), 'MATHJAX_VERSION')}
    font_version = _version(_constant(config, 'MATHJAX_FONT_VERSION'), 'MATHJAX_FONT_VERSION')
    pins['@mathjax/mathjax-newcm-font'] = font_version
    pins['mathjs'] = _version(_constant(config, 'MATHJS_VERSION'), 'MATHJS_VERSION')
    urls = [('mathjax', 'DEFAULT_MATHJAX_URL', '/mathjax@'),
            ('@mathjax/mathjax-newcm-font', 'DEFAULT_MATHJAX_FONT_URL', '/@mathjax/mathjax-newcm-font@'),
            ('mathjs', 'DEFAULT_MATHJS_URL', '/mathjs@')]
    for package, name, marker in urls:
        url = _constant(config, name)
        if not isinstance(url, str):
            raise ValueError(name + ' must be an HTTPS URL with an exact version')
        parts = urlsplit(url)
        tail = parts.path.partition(marker)[2]
        if (parts.scheme != 'https' or not parts.netloc or parts.username or parts.password
                or parts.query or parts.fragment or parts.path.count(marker) != 1
                or tail.split('/')[0] != pins[package] or '..' in parts.path.split('/')):
            raise ValueError(name + ' must use the exact ' + package + ' ' + pins[package] + ' HTTPS URL')
    packages = _constant(offline, 'PACKAGES', {
        'MATHJAX_VERSION': pins['mathjax'], 'MATHJAX_FONT_VERSION': font_version,
        'MATHJS_VERSION': pins['mathjs']})
    if not isinstance(packages, dict):
        raise ValueError('Offline PACKAGES must be a mapping')
    for package, version in pins.items():
        item = packages.get(package)
        if not isinstance(item, (tuple, list)) or len(item) != 2 or item[0] != version:
            raise ValueError('Offline ' + package + ' version differs from the configured pin ' + version)
    return pins


def latest_version(package, timeout=TIMEOUT):
    """Read npm's stable latest tag; ignore beta/next tags and bound the response."""
    url = REGISTRY + '/-/package/' + quote(package, safe='@') + '/dist-tags'
    request = Request(url, headers={'User-Agent': 'WebQuiz-release-check',
                                    'Accept': 'application/json', 'Accept-Encoding': 'identity'})
    try:
        with urlopen(request, timeout=timeout) as response:
            data = response.read(MAX_METADATA + 1)
    except OSError as error:
        if callable(getattr(error, 'close', None)):
            error.close()
        raise ValueError('Cannot verify latest ' + package + ' release: npm registry unavailable (' + str(error) + ')') from error
    if len(data) > MAX_METADATA:
        raise ValueError('Cannot verify latest ' + package + ' release: npm metadata exceeds the size limit')
    try:
        tags = json.loads(data.decode('utf-8'))
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ValueError('Cannot verify latest ' + package + ' release: invalid npm metadata') from error
    if not isinstance(tags, dict):
        raise ValueError('Cannot verify latest ' + package + ' release: invalid npm dist-tags')
    return _version(tags.get('latest'), 'npm ' + package + ' latest tag')


def check_versions(root=ROOT, timeout=TIMEOUT):
    pins = pinned_versions(root)
    mismatches, summaries = [], []
    for package, pinned in pins.items():
        latest = latest_version(package, timeout=timeout)
        if pinned != latest:
            newer = tuple(map(int, latest.split('.'))) > tuple(map(int, pinned.split('.')))
            detail = 'newer stable release available' if newer else 'pin differs from the upstream latest tag'
            mismatches.append(f'{package}: pinned {pinned}, latest {latest} ({detail})')
        summaries.append(package + ' ' + pinned)
    if mismatches:
        raise ValueError('; '.join(mismatches) + '. Review and test the upgrade, then update the exact online/offline pins; '
                         'this check never changes published quizzes or dependency versions.')
    return '; '.join(summaries) + ' match npm latest stable releases'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    options = parser.parse_args(argv)
    try:
        print(check_versions(options.root))
    except (OSError, ValueError, SyntaxError, TypeError, RecursionError) as error:
        parser.exit(1, str(error) + '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
