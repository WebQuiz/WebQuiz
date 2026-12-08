#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    webquiz_author | Local previews, upload bundles and author-facing reports
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL)
                  https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
"""
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
from urllib.parse import quote, unquote, urlsplit
import webbrowser
import zipfile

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


CSS_LINKS = re.compile(r'''url\(\s*["']?([^\s"')]+)["']?\s*\)|@import\s+["']([^"']+)["']''', re.I)


def public_files(build, *, preview_assets=False):
    """Collect this build and its local HTML/CSS dependencies, never a directory.

    Only known public extensions under the HTML's directory are allowed. Resolve
    symlinks before reading, so neither a link nor ../ can import a private file.
    Custom JavaScript that fetches additional files must arrange those separately.
    """
    root = build.html_path.parent.resolve()
    files = {}

    def add(path, contents=None):
        relative = Path(os.path.abspath(path)).relative_to(root)
        resolved = path.resolve()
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
    if preview_assets:
        # Use the matching bundled runtime when available (a checkout or CTAN
        # installation). Rewrite only the in-memory preview, never exported HTML.
        here = Path(__file__).resolve().parent
        asset_root = next((candidate for candidate in (here.parent, here / 'www')
            if (candidate / 'javascript/webquiz.min.js').is_file()
            and (candidate / ('css/webquiz-' + build.quiz.theme + '.css')).is_file()), None)
        if asset_root:
            page = files[build.html_path.name].decode('utf-8')
            for folder in ('javascript', 'css'):
                page = page.replace(build.webquiz_url + '/' + folder + '/',
                                    '__webquiz_assets__/' + folder + '/')
                name = 'webquiz.min.js' if folder == 'javascript' else 'webquiz-' + build.quiz.theme + '.css'
                files['__webquiz_assets__/' + folder + '/' + name] = (asset_root / folder / name).read_bytes()
            files[build.html_path.name] = page.encode('utf-8')
    inspected = set()
    while pending := set(files) - inspected:
        for name in sorted(pending):
            inspected.add(name)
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
            links.extend(a or b for a, b in CSS_LINKS.findall(css))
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


def write_bundle(build, files):
    """Atomically replace a compact, public-only ZIP alongside the built page."""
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
        self.page = page
        super().__init__(('127.0.0.1', 0), PreviewHandler)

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
        if path not in self.server.files:
            self.send_error(404)
            return
        contents = self.server.files[path]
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


def preview(build, files):
    """Run until interrupted; the exported HTML keeps its original asset URLs."""
    with PreviewServer(files, build.html_path.name) as server:
        print('Preview: ' + server.url, flush=True)
        print('Keep this command running; press Ctrl+C to stop the preview.', flush=True)
        try:
            if not webbrowser.open(server.url):
                print('Open the preview URL in your browser.', flush=True)
        except webbrowser.Error:
            print('Open the preview URL in your browser.', flush=True)
        try:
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
