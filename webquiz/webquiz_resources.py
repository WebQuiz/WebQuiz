#!/usr/bin/env python3
r"""WebQuiz | Relocate public resources while preserving their dependencies.

Copyright (C) Andrew Mathas, University of Sydney.
Distributed under the GNU General Public License (GPL), version 3 or later.
https://www.gnu.org/licenses/ This file is part of the WebQuiz system.
<andrew.mathas@gmail.com>
"""
import hashlib
from html import escape, unescape
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit, urlunsplit

# Match URL syntax without mistaking ordinary question text for a resource.
CSS_URL = re.compile(r'''url\(\s*(?:"([^"]*)"|'([^']*)'|([^)]*?))\s*\)|@import\s+(["'])(.*?)\4''', re.I)
SVG_TAG = re.compile(r'<(?:[\w.-]+:)?(?:image|use|script|link)\b[^>]*>', re.I)
HREF = re.compile(r'''(?<![\w:-])((?:xlink:)?href|src)\s*=\s*(["'])(.*?)\2''', re.I)
PUBLIC_EXTENSIONS = {'.svg', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.css', '.js',
                     '.woff', '.woff2', '.ttf', '.otf', '.ico'}


def css_url(match):
    return match[5] if match[4] else next((value for value in match.groups()[:3]
                                         if value is not None), '')


def css_urls(text):
    """Collect the same quoted/unquoted CSS URLs that relocation rewrites."""
    return [css_url(match) for match in CSS_URL.finditer(text)]


def rewrite_css(text, replace):
    def change(match):
        url = css_url(match)
        rewritten = replace(url)
        if rewritten == url:
            return match[0]
        return ('@import "' + rewritten + '"' if match[4] else 'url("' + rewritten + '")')
    return CSS_URL.sub(change, text)


def relocate(path, folder, outputs, immutable, graph, stack=()):
    """Version a file together with the public resources it references.

    Dependencies use sibling URLs, so moving a diagram or stylesheet does not
    change the meaning of its relative links. Ordinary self-contained diagrams
    retain their exact bytes. Cyclic external references receive a diagnostic.
    """
    path = Path(path).resolve(strict=True)
    if path in stack:
        raise ValueError('Cyclic resource dependency: ' + str(path))
    if path.suffix.lower() not in PUBLIC_EXTENSIONS:
        raise ValueError('Cannot publish non-public resource: ' + str(path))
    contents = path.read_bytes()
    dependencies = set()
    if path.suffix.lower() in ('.svg', '.css'):
        text = contents.decode('utf-8')
        def link(value):
            parts = urlsplit(unescape(value))
            if parts.scheme or parts.netloc or not parts.path or parts.path.startswith('/'):
                return value
            source = (path.parent / unquote(parts.path)).resolve()
            if source == path and parts.fragment:
                return '#' + parts.fragment
            target = relocate(source, folder, outputs, immutable, graph, (*stack, path))
            dependencies.add(target)
            return urlunsplit(('', '', target.name, parts.query, parts.fragment))
        if path.suffix.lower() == '.css':
            rewritten = rewrite_css(text, link)
        else:
            def tag(match):
                def attribute(attr):
                    value = link(attr[3])
                    return attr[0] if value == attr[3] else attr[1] + '=' + attr[2] + escape(value, quote=True) + attr[2]
                return HREF.sub(attribute, match[0])
            rewritten = SVG_TAG.sub(tag, text)
            # SVG style declarations can themselves reference fonts or images.
            rewritten = re.sub(r'(<style\b[^>]*>)(.*?)(</style>)',
                lambda m: m[1] + rewrite_css(m[2], link) + m[3], rewritten, flags=re.I | re.S)
            def style(match):
                before = unescape(match[2])
                after = rewrite_css(before, link)
                return match[0] if before == after else 'style=' + match[1] + escape(after, quote=True) + match[1]
            rewritten = re.sub(r'''\bstyle\s*=\s*(["'])(.*?)\1''', style, rewritten, flags=re.I | re.S)
        if rewritten != text:
            contents = rewritten.encode('utf-8')
    digest = hashlib.sha256(contents).hexdigest()
    target = Path(folder) / ('image-' + digest + path.suffix.lower())
    outputs[target] = contents
    immutable.add(target)
    graph[target] = dependencies
    return target
