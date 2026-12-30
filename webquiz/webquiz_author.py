#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    webquiz_author | Local previews, upload bundles and author-facing reports
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL)
                  https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <andrew.mathas@gmail.com>
------------------------------------------------------------------------------
"""
import hashlib
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import socketserver
import subprocess
import tempfile
from urllib.parse import quote, unquote, urlsplit
from html import escape
import webbrowser
import zipfile

from webquiz_resources import css_urls

# An upload/preview must never collect a source, answer key, result or build log.
PUBLIC_SUFFIXES = frozenset(('.html', '.htm', '.js', '.css', '.svg', '.png', '.jpg',
    '.jpeg', '.gif', '.webp', '.ico', '.woff', '.woff2', '.ttf', '.otf', '.mp3',
    '.ogg', '.wav', '.mp4', '.webm', '.vtt'))
CONTENT_TYPES = {'.html': 'text/html; charset=utf-8', '.htm': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
    '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp',
    '.ico': 'image/x-icon', '.woff': 'font/woff', '.woff2': 'font/woff2',
    '.ttf': 'font/ttf', '.otf': 'font/otf', '.mp3': 'audio/mpeg', '.ogg': 'audio/ogg',
    '.wav': 'audio/wav', '.mp4': 'video/mp4', '.webm': 'video/webm', '.vtt': 'text/vtt'}


class ResourceLinks(HTMLParser):
    """Collect browser resources, leaving ordinary hyperlinks as hyperlinks."""
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.styles = []
        self.in_style = False
        self.feed(text)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if attributes.get('style'):
            self.styles.append(attributes['style'])
        if tag == 'style':
            self.in_style = True
        names = {'img': ('src',), 'script': ('src',), 'object': ('data',),
                 'source': ('src',), 'audio': ('src',), 'video': ('src', 'poster'),
                 'track': ('src',), 'image': ('href', 'xlink:href'),
                 'use': ('href', 'xlink:href')}.get(tag, ())
        if tag == 'link' and set(attributes.get('rel', '').lower().split()) & {
                'stylesheet', 'icon', 'preload', 'modulepreload'}:
            names = ('href',)
        self.links.extend(attributes[name] for name in names if attributes.get(name))
        # The converter emits src, but support ordinary authored srcsets too.
        if tag in ('img', 'source') and attributes.get('srcset'):
            if not attributes['srcset'].lstrip().startswith('data:'):
                self.links.extend(item.strip().split()[0]
                    for item in attributes['srcset'].split(',') if item.strip())

    def handle_endtag(self, tag):
        if tag == 'style':
            self.in_style = False

    def handle_data(self, text):
        if self.in_style:
            self.styles.append(text)


PUBLIC_MANIFEST = '.webquiz-public'


def public_manifest_path(html_path):
    return Path(html_path).with_suffix('') / PUBLIC_MANIFEST


def publication_manifest(html_path, outputs):
    """Describe only this transaction's public files, never a directory listing."""
    html_path = Path(html_path)
    root = Path(os.path.abspath(html_path.parent))
    files = {Path(os.path.abspath(path)).relative_to(root).as_posix():
             hashlib.sha256(contents).hexdigest()
             for path, contents in outputs.items() if path.suffix.lower() in PUBLIC_SUFFIXES}
    return json.dumps(dict(format='webquiz-public-files', version=1,
                           page=html_path.name, files=files), sort_keys=True).encode('utf-8')


def read_public_manifest(build, page, revision):
    """Load the exact fresh public snapshot, retaining the preview allowlist."""
    root = build.html_path.parent.resolve()
    manifest_path = public_manifest_path(build.html_path)
    if not manifest_path.resolve().is_relative_to(root):
        raise ValueError('Public resource manifest is outside the quiz directory')
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise ValueError('Cannot read the rebuilt public resource manifest') from error
    if (not isinstance(manifest, dict) or
            set(manifest) != {'format', 'version', 'page', 'files'} or
            manifest['format'] != 'webquiz-public-files' or type(manifest['version']) is not int or
            manifest['version'] != 1 or manifest['page'] != build.html_path.name or
            not isinstance(manifest['files'], dict)):
        raise ValueError('Invalid public resource manifest')
    declared = manifest['files']
    data_name = build.html_path.stem + '/wq-' + revision + '.js'
    if build.html_path.name not in declared or data_name not in declared:
        raise ValueError('Public resource manifest does not match the rebuilt page')
    outputs = {}
    for name, digest in declared.items():
        if not isinstance(name, str) or not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('Invalid public resource manifest entry')
        relative = PurePosixPath(name)
        if (relative.is_absolute() or relative.as_posix() != name or '\\' in name or
                any(part.startswith('.') for part in relative.parts)):
            raise ValueError('Non-public path in public resource manifest: ' + repr(name))
        path = root / name
        resolved = path.resolve()
        if not resolved.is_relative_to(root) or resolved.suffix.lower() not in PUBLIC_SUFFIXES:
            raise ValueError('Non-public resource in public resource manifest: ' + repr(name))
        contents = page if path == build.html_path else path.read_bytes()
        if hashlib.sha256(contents).hexdigest() != digest:
            raise ValueError('Public resource changed after the rebuilt manifest: ' + name)
        outputs[path] = contents
    return outputs


def public_files(build, *, preview_assets=False, local_assets=False):
    """Collect this build and its local HTML/CSS dependencies, never a directory.

    Only known public extensions under the HTML's directory are allowed. Resolve
    symlinks before reading, so neither a link nor ../ can import a private file.
    Custom JavaScript that fetches additional files must arrange those separately.
    """
    root = build.html_path.parent.resolve()
    files = {}

    def add(path, contents=None):
        path = Path(path)
        resolved = path.resolve()
        logical = Path(os.path.abspath(path))
        relative = logical.relative_to(root) if logical.is_relative_to(root) else resolved.relative_to(root)
        if (not resolved.is_relative_to(root) or any(part.startswith('.') for part in relative.parts)
                or resolved.suffix.lower() not in PUBLIC_SUFFIXES):
            raise ValueError('Cannot include non-public resource ' + str(path))
        name = relative.as_posix()
        if name not in files:
            files[name] = contents if contents is not None else path.read_bytes()
        return name

    for path, contents in build.public_outputs.items():
        if path.suffix.lower() in PUBLIC_SUFFIXES:
            add(path, contents)
    add(build.html_path)
    if preview_assets or local_assets:
        # Use the matching bundled runtime when available (a checkout or CTAN
        # installation). Rewrite only the in-memory preview, never exported HTML.
        here = Path(__file__).resolve().parent
        asset_root = next((candidate for candidate in (here.parent, here / 'www')
            if (candidate / 'javascript/webquiz.min.js').is_file()
            and (candidate / ('css/webquiz-' + build.quiz.theme + '.css')).is_file()), None)
        if local_assets and asset_root is None:
            raise ValueError('Matching local WebQuiz assets were not found; install the complete WebQuiz package')
        if asset_root:
            page = files[build.html_path.name].decode('utf-8')
            for folder in ('javascript', 'css'):
                page = page.replace(build.webquiz_url + '/' + folder + '/',
                                    '__webquiz_assets__/' + folder + '/')
                name = 'webquiz.min.js' if folder == 'javascript' else 'webquiz-' + build.quiz.theme + '.css'
                files['__webquiz_assets__/' + folder + '/' + name] = (asset_root / folder / name).read_bytes()
            files[build.html_path.name] = page.encode('utf-8')
    if local_assets:
        import webquiz_offline
        from webquiz_config import DEFAULT_MATHJAX_URL, DEFAULT_MATHJAX_FONT_URL, DEFAULT_MATHJS_URL
        page_name = build.html_path.name
        page = files[page_name].decode('utf-8')
        for name, default, local in (
                ('mathjax', DEFAULT_MATHJAX_URL, '__webquiz_assets__/mathjax/mml-chtml.js'),
                ('mathjs', DEFAULT_MATHJS_URL, '__webquiz_assets__/mathjs/math.min.js')):
            script_id = 'webquiz-' + name
            pattern = r'(<script\b[^>]*id="' + script_id + r'"[^>]*src=")([^"?]+)'
            match = re.search(pattern, page)
            if not match:
                continue
            if match[2] != escape(default, quote=True):
                raise ValueError('--local-assets supports the pinned ' + name +
                    ' distribution; remove its custom URL setting for this bundle')
            files.update(webquiz_offline.library_files(name))
            page = page[:match.start(2)] + local + page[match.end(2):]
            if name == 'mathjax':
                page = page.replace(DEFAULT_MATHJAX_FONT_URL, '__webquiz_assets__/mathjax-newcm-font')
        # A remote favicon must not make an otherwise local bundle contact GitHub.
        page = re.sub(r'<link\b[^>]*rel="icon"[^>]*>', '<link rel="icon" href="data:,">', page)
        files[page_name] = page.encode('utf-8')
    inspected = set()
    while pending := set(files) - inspected:
        for name in sorted(pending):
            inspected.add(name)
            if name.startswith(('__webquiz_assets__/mathjax/', '__webquiz_assets__/mathjax-newcm-font/',
                                '__webquiz_assets__/mathjs/')):
                continue
            suffix = Path(name).suffix.lower()
            if suffix not in ('.html', '.htm', '.css', '.svg'):
                continue
            text = files[name].decode('utf-8', errors='replace')
            if suffix in ('.html', '.htm', '.svg'):
                resources = ResourceLinks(text)
                links, css = resources.links, '\n'.join(resources.styles)
            else:
                links, css = [], text
            # Parse styles, not question text or script strings containing url().
            links.extend(css_urls(css))
            for url in links:
                parts = urlsplit(url.strip())
                if parts.scheme or parts.netloc or not parts.path:
                    continue
                if parts.path.startswith('/'):
                    raise ValueError('Server-root resource ' + repr(url)
                        + ' cannot be bundled or previewed; use a relative or HTTPS URL')
                candidate = root / Path(name).parent / unquote(parts.path)
                relative = Path(os.path.abspath(candidate)).relative_to(root).as_posix()
                if relative not in files:
                    add(candidate)
    # The built-in menu loader requests this optional script dynamically.
    index = root / 'quizindex.js'
    if "index.src = 'quizindex.js'" in files[build.html_path.name].decode('utf-8', errors='replace') and index.is_file():
        add(index)
    return files


def scorm_files(build, *, local_assets=False):
    """Turn one build into a SCORM 1.2 package for a learning management system.

    The package carries its own copy of the matching WebQuiz script and style.
    Nothing is published: only the in-memory page is marked as a SCORM page.
    """
    files = public_files(build, preview_assets=True, local_assets=local_assets)
    if not any(name.startswith('__webquiz_assets__/javascript/') for name in files):
        raise ValueError('Matching local WebQuiz assets were not found; install the complete WebQuiz package')
    page = build.html_path.name
    text = files[page].decode('utf-8')
    if '</head>' not in text:
        raise ValueError('The quiz page has no </head> tag')
    files[page] = text.replace('</head>', '  <meta name="webquiz-scorm" content="1.2">\n</head>', 1).encode('utf-8')
    files.pop('quizindex.js', None)
    files.pop('imsmanifest.xml', None)
    title = escape(' '.join(build.quiz.title.split()) or build.html_path.stem)
    identifier = 'webquiz-' + hashlib.sha256(build.html_path.stem.encode('utf-8')).hexdigest()[:16]
    resources = '\n'.join('      <file href="' + escape(quote(name)) + '"/>' for name in sorted(files))
    files['imsmanifest.xml'] = f'''<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="{identifier}" version="1.0"
    xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2"
    xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2">
  <metadata>
    <schema>ADL SCORM</schema>
    <schemaversion>1.2</schemaversion>
  </metadata>
  <organizations default="webquiz">
    <organization identifier="webquiz">
      <title>{title}</title>
      <item identifier="quiz" identifierref="quiz-page" isvisible="true">
        <title>{title}</title>
      </item>
    </organization>
  </organizations>
  <resources>
    <resource identifier="quiz-page" type="webcontent" adlcp:scormtype="sco" href="{escape(quote(page))}">
{resources}
    </resource>
  </resources>
</manifest>
'''.encode('utf-8')
    return files


def write_bundle(build, files, destination=None):
    """Atomically replace a compact, public-only ZIP alongside the built page."""
    if destination is None:
        destination = build.html_path.with_name(build.html_path.stem + '-upload.zip')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.webquiz-upload-',
                                         delete=False) as stream:
            temporary = Path(stream.name)
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, contents in sorted(files.items()):
                entry = zipfile.ZipInfo(name)
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                entry.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(entry, contents)
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination


class PreviewServer(ThreadingHTTPServer):
    """A loopback-only snapshot server with no directory or source-file access."""
    daemon_threads = True
    block_on_close = False

    def __init__(self, files, page):
        self.files = dict(files)
        self.revision = 0
        self.page = page
        super().__init__(('127.0.0.1', 0), PreviewHandler)

    def server_bind(self):
        # The fixed numeric loopback address needs no reverse-DNS lookup.
        # HTTPServer.server_bind normally resolves a hostname after binding.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def replace_snapshot(self, files):
        self.files = dict(files)
        self.revision += 1

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server_port}/' + quote(self.page)


class PreviewHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.respond()

    def do_HEAD(self):
        self.respond(head=True)

    def respond(self, head=False):
        # Reject DNS-rebinding hosts and encoded traversal; serve memory only.
        if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
            self.send_error(403)
            return
        path = unquote(urlsplit(self.path).path).lstrip('/') or self.server.page
        files = self.server.files
        if path == '__webquiz_preview_version__':
            contents = str(self.server.revision).encode('ascii')
        elif path not in files:
            self.send_error(404)
            return
        else:
            contents = files[path]
        self.send_response(200)
        self.send_header('Content-Type', CONTENT_TYPES.get(Path(path).suffix.lower(), 'application/octet-stream'))
        self.send_header('Content-Length', str(len(contents)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        if not head:
            self.wfile.write(contents)

    def log_message(self, format, *arguments):
        pass


def preview_files(build):
    """Read the current complete publication after a successful watched build."""
    from types import SimpleNamespace
    page = build.html_path.read_bytes()
    text = page.decode('utf-8')
    version = re.search(r'<meta name="webquiz-data-version" content="([0-9a-f]{64})">', text)
    if version is None:
        raise ValueError('Rebuilt quiz has no data revision')
    runtime = re.search(r'<script id="webquiz-runtime"[^>]*src="([^"]+)/javascript/webquiz.min.js"', text)
    theme = re.search(r'href="[^"]*/css/webquiz-([^"/]+)\.css"', text)
    current = SimpleNamespace(**vars(build))
    current.quiz = SimpleNamespace(**vars(build.quiz))
    if runtime:
        from html import unescape
        current.webquiz_url = unescape(runtime[1])
    if theme:
        current.quiz.theme = theme[1]
    current.public_outputs = read_public_manifest(build, page, version[1])
    files = public_files(current, preview_assets=True)
    # Keep known generated paths across index additions/removals in this session.
    generated = set(getattr(build, 'generated_outputs', build.public_outputs))
    build.generated_outputs = generated | set(current.public_outputs) | {public_manifest_path(build.html_path)}
    build.public_outputs = current.public_outputs
    build.webquiz_url = current.webquiz_url
    build.quiz = current.quiz
    return files


def watch_inputs(build, command):
    """Conservatively watch author inputs, excluding published/build products."""
    root = build.source_path.parent
    paths = {build.source_path}
    generated = {Path(path).absolute() for path in getattr(
        build, 'generated_outputs', getattr(build, 'public_outputs', {}))}
    extensions = PUBLIC_SUFFIXES | {'.tex', '.xml', '.sty', '.cls', '.cfg', '.bib', '.rc'}
    for path in root.rglob('*'):
        relative = path.relative_to(root)
        if (path.absolute() in generated or
                build.html_path.parent != root and path.resolve().is_relative_to(build.html_path.parent.resolve()) or
                any(part.startswith('.') for part in relative.parts) or
                relative.parts[0] in (build.quiz_name, '__webquiz_assets__', 'build') or
                path.suffix.lower() not in extensions or
                path == build.html_path or path.name.endswith(('-upload.zip', '-scorm.zip', '-good.png', '-test.png', '-diff.png'))):
            continue
        if path.is_file():
            paths.add(path)
    # Follow literal includes outside the main folder as well.
    pending = [path for path in paths if path.suffix.lower() == '.tex']
    visited = set()
    while pending:
        path = pending.pop()
        if path in visited: continue
        visited.add(path)
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except FileNotFoundError:
            continue
        for kind, value in re.findall(r'\\(input|include|bibliography)\s*\{([^}]+)\}', text):
            candidate = (path.parent / value).resolve()
            if not candidate.suffix: candidate = candidate.with_suffix('.bib' if kind == 'bibliography' else '.tex')
            if candidate.is_file() and candidate not in paths:
                paths.add(candidate)
                if candidate.suffix == '.tex': pending.append(candidate)
    selected = getattr(getattr(build, 'settings', None), 'rcfile', None)
    if selected and Path(selected).is_file(): paths.add(Path(selected))
    # A selected settings or formatter file may be outside the source folder.
    for index, value in enumerate(command):
        flag, separator, argument = value.partition('=')
        if flag in ('--rcfile', '-r', '--webquiz-layout') and (separator or index + 1 < len(command)):
            path = Path(argument if separator else command[index + 1]).expanduser().absolute()
            if path.is_file(): paths.add(path)
    stamps = {}
    for path in paths:
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        stamps[str(path)] = (info.st_mtime_ns, info.st_size)
    return stamps


def run_watcher(server, build, command):
    import time
    import signal
    previous = watch_inputs(build, command)
    print('Watching quiz sources; successful saves update this preview.', flush=True)
    while True:
        time.sleep(0.5)
        current = watch_inputs(build, command)
        if current == previous:
            continue
        time.sleep(0.3)  # Coalesce the rename/write sequence used by editors.
        previous = watch_inputs(build, command)
        print('Rebuilding ' + build.source_path.name + '…', flush=True)
        process = subprocess.Popen(command, cwd=build.invocation_directory,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding='utf-8', errors='replace', start_new_session=os.name != 'nt')
        try:
            output, _ = process.communicate(timeout=180)
        except BaseException as error:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate()
            if isinstance(error, subprocess.TimeoutExpired):
                output += '\nThe watched build exceeded its 180-second limit.'
            else:
                raise
        if process.returncode:
            print('Rebuild failed; the previous preview is still available.\n' + output.strip(), flush=True)
            continue
        try:
            files = build.preview_snapshot(build)
        except (OSError, ValueError) as error:
            print('Preview update failed; retaining the previous preview: ' + str(error), flush=True)
            continue
        server.replace_snapshot(files)
        print('Preview updated.', flush=True)


def preview(build, files, *, watch_command=None):
    """Run until interrupted; the exported HTML keeps its original asset URLs."""
    if watch_command:
        files = dict(files)
        # This script belongs only to the localhost preview, never exported HTML.
        poll = b"<script>let previewRevision='0';setInterval(async()=>{try{const r=await fetch('__webquiz_preview_version__',{cache:'no-store'}),v=await r.text();if(v!==previewRevision)location.reload();previewRevision=v;}catch(e){}},1000);</script>"
        files[build.html_path.name] = files[build.html_path.name].replace(b'</body>', poll + b'</body>')
        # The replacement snapshots need the same preview-only poller.
        original_preview_files = preview_files
        def watched_files(current):
            result = original_preview_files(current)
            current_poll = poll.replace(b"previewRevision='0'", ("previewRevision='" + str(server.revision + 1) + "'").encode())
            result[current.html_path.name] = result[current.html_path.name].replace(b'</body>', current_poll + b'</body>')
            return result
        build.preview_snapshot = watched_files
    with PreviewServer(files, build.html_path.name) as server:
        print('Preview: ' + server.url, flush=True)
        print('Keep this command running; press Ctrl+C to stop the preview.', flush=True)
        try:
            if not webbrowser.open(server.url):
                print('Open the preview URL in your browser.', flush=True)
        except webbrowser.Error:
            print('Open the preview URL in your browser.', flush=True)
        try:
            if watch_command:
                import threading
                worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.2}, daemon=True)
                worker.start()
                try:
                    run_watcher(server, build, watch_command)
                finally:
                    server.shutdown()
                    worker.join(timeout=3)
            else:
                server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            pass
    print('Preview stopped.')


def print_build_summary(build, bundle=None):
    count = len(build.quiz.question_list)
    print(f'Created {build.html_path} ({count} question' + ('' if count == 1 else 's') + ').')
    print('Upload: ' + build.html_path.name + ' and ' + build.quiz_name + '/ from ' + str(build.html_path.parent))
    if bundle:
        print('Upload bundle: ' + str(bundle) + ' (extract on the web server).')
    if getattr(build.quiz, 'marking_api', ''):
        print('Private API files: ' + str(build.api_directory.resolve()) + ' (keep off the public server).')
    command = ['webquiz', '--preview', str(build.source_path)]
    print('Preview locally: ' + (subprocess.list2cmdline(command) if os.name == 'nt' else shlex.join(command)))


def print_effective_settings(build):
    settings = build.settings
    print('Effective settings for ' + str(build.source_path))
    print('Precedence: command line > document > rc-file > default')
    if getattr(build.quiz, 'marking_mode', 'store') == 'grade':
        print('At publication, grade mode also disables feedback and enables the Start/Submit page.')
    for key in settings.keys():
        value = settings[key]
        origin = getattr(settings, 'origins', {}).get(key, 'default')
        if key in build.quiz.document_overrides:
            value = build.quiz.document_overrides[key]
            origin = 'document'
        if key in settings.cli_overrides:
            value = settings.cli_overrides[key]
            origin = 'command line'
        print('  ' + key.replace('_', '-') + ' = ' + json.dumps(value, ensure_ascii=False)
              + '  [' + origin + ']')


def run_compiler(command):
    """Capture ordered output for a concise CLI and its retained full build log."""
    return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def save_build_log(source, transcript, tex_log):
    """Retain compiler details privately, including when the workspace is removed."""
    directory = Path(source).absolute().parent / '.webquiz-logs'
    # Reject author symlinks rather than writing through them to another tree.
    if directory.is_symlink():
        raise OSError('Build log directory must not be a symlink: ' + str(directory))
    directory.mkdir(mode=0o700, exist_ok=True)
    if os.name != 'nt' and directory.stat().st_mode & 0o077:
        directory.chmod(0o700)
    destination = directory / (Path(source).stem + '.log')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, mode='w', encoding='utf-8',
                                         delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(str(transcript) + '\n\n--- TeX log ---\n' + tex_log)
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination


def tex_error(source, text, log_path):
    error = re.search(r'^! (.+)', text, re.M)
    # TeX reports the line of its current input; a parenthesised file stack is
    # not safe to infer from arbitrary log wrapping. Preserve it in the log.
    line = re.search(r'^l\.(\d+)\s*(.*)', text[error.end():], re.M) if error else None
    detail = 'TeX could not compile this document'
    if error:
        block = re.match(r'.+?(?=\n\s*\n|\Z)', text[error.start() + 2:], re.S)[0]
        parts = []
        for part in block.splitlines():
            if re.match(r'^(?:l\.\d+|See the |Type |<)', part):
                break
            parts.append(part.strip())
        detail = ' '.join(parts)
    where = str(Path(source).absolute())
    message = where + ': ' + detail
    if line:
        message += '\n  TeX input line ' + line[1] + ': ' + line[2].strip()
    if 'Undefined control sequence' in detail:
        message += '\n  Check the command spelling and whether its package is loaded.'
    elif 'not found' in detail:
        message += '\n  Check the input filename or install the missing TeX package.'
    message += '\n  Full log: ' + str(log_path)
    return message


def diagnostic_build(cli_path, quiz_file, *, arguments=(), timeout=120):
    """Test the author's complete quiz in its normal build workspace, without publication."""
    source = Path(quiz_file).expanduser().absolute()
    if not source.suffix and source.name:
        source = source.with_name(source.name + '.tex')
    if not source.is_file():
        print('FAIL: cannot read file ' + str(source))
        return False
    print('Test-building ' + str(source) + ' (this can take up to two minutes)...', flush=True)
    try:
        import sys
        # Use the author's configuration, included inputs and formatter.
        # The child performs conversion/formatting but never publishes files.
        process = subprocess.Popen([sys.executable, str(cli_path.resolve()),
            '-qq', '--check-build', *arguments, str(source)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding='utf-8', errors='replace', start_new_session=os.name != 'nt')
        try:
            transcript, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Stop TeX children too, so a broken installation cannot leave
            # an unattended diagnostic compilation running indefinitely.
            import signal
            try:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                else:
                    os.killpg(process.pid, signal.SIGKILL)
            except (OSError, subprocess.SubprocessError):
                process.kill()
            transcript, _ = process.communicate(timeout=5)
            transcript += '\nTest conversion exceeded its time limit.\n'
        if process.returncode == 0:
            print('OK: ' + source.name + ' built successfully (no files published)')
            if transcript.strip():
                print(transcript.strip())
            return True
        # Retain one report containing the child diagnostic and compiler log.
    except (OSError, subprocess.TimeoutExpired) as error:
        transcript = str(error)
    with tempfile.NamedTemporaryFile(prefix='webquiz-diagnostics-', suffix='.log',
                                     mode='w', encoding='utf-8', delete=False) as stream:
        stream.write(transcript)
        for name in (source.stem, source.stem + '-pdf-fixed'):
            log = source.parent / '.webquiz-logs' / (name + '.log')
            if log.is_file():
                stream.write('\n' + log.read_text(encoding='utf-8', errors='replace'))
        log_path = stream.name
    print('FAIL: ' + source.name + ' did not build; see ' + log_path)
    if transcript.strip():
        print('\n'.join('  ' + line for line in transcript.strip().splitlines()[:12]))
    print('Check that log, correct the quiz or installation, and rerun this command.')
    return False
