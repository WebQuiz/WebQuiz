#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "selenium", "Pillow"]
# ///

# ------------------------------------------------------------------------------
#     check_images.py | Build and compare manual screenshots
# ------------------------------------------------------------------------------
#     Copyright (C) Andrew Mathas, University of Sydney
#
#     Distributed under the terms of the GNU General Public License (GPL)
#     version 3 or later: https://www.gnu.org/licenses/gpl-3.0.html
#
#     This file is part of the WebQuiz system.
#
#     <andrew.mathas@gmail.com>
# ------------------------------------------------------------------------------

"""Build manual screenshots and compare them with *-good.png reference images.

Requires WebQuiz, TeX and ImageMagick (magick). A temporary localhost server
serves captures automatically; --url selects an existing server instead.
--initialise creates missing references; --update explicitly accepts
new renderings. Ordinary runs never overwrite references. Legacy *-test.png
references are also supported. Cached captures carry input/settings fingerprints
in .check-images-cache; --check-only fails when these are missing or stale.
Regenerate with --force after checkout changes; reference images remain untouched.
--diff writes and opens the aTableau-style comparison: current rendering,
red differences over the reference, reference labelled "good". --no-open saves
comparisons without launching the platform image viewer.

Copyright (C) Andrew Mathas, University of Sydney. Distributed under the GPL.
"""

import argparse
from contextlib import ExitStack, contextmanager, nullcontext
import copy
import fnmatch
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from urllib.parse import quote, unquote, urljoin, urlsplit

import numpy
from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.webquiz_process import interrupt_handlers, run_tasks

EXAMPLES_DIR = ROOT / 'doc/examples'
sys.path.insert(0, str(ROOT / 'webquiz'))
EXAMPLES_URL = "http://localhost/WebQuiz/doc/examples"
PIXEL_TOLERANCE = 8
DEFAULT_WORKERS = 8


@contextmanager
def capture_server(directory):
    """Serve public capture files and checkout assets, never compiler inputs."""
    routes = {'/doc/examples/': Path(directory).resolve(),
              '/javascript/': (ROOT / 'javascript').resolve(),
              '/css/': (ROOT / 'css').resolve()}
    extensions = {'.html', '.js', '.css', '.map', '.svg', '.png', '.jpg', '.jpeg',
                  '.gif', '.webp', '.ico', '.woff', '.woff2', '.ttf', '.otf'}

    class Handler(SimpleHTTPRequestHandler):
        def send_head(self):
            requested = unquote(urlsplit(self.path).path)
            for prefix, root in routes.items():
                if requested.startswith(prefix):
                    try:
                        path = (root / requested[len(prefix):]).resolve()
                    except (OSError, ValueError):
                        break
                    if (path.is_relative_to(root) and path.is_file()
                            and path.suffix.lower() in extensions):
                        self.public_file = path
                        return super().send_head()
                    break
            self.send_error(404)
            return None

        def translate_path(self, path):
            return str(self.public_file)

        def end_headers(self):
            self.send_header('Cache-Control', 'no-store')
            super().end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={'poll_interval': 0.05}, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}/doc/examples'
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

# Navigation deliberately focuses the new card for keyboard/screen-reader use.
# Automated answer filling should capture the resting page, without that
# incidental card outline; author-requested input/button focus remains visible.
RESTING_CARD_FOCUS = """
const active = document.activeElement;
if (active?.matches('.question[tabindex="-1"]') && /^question-?\\d+$/.test(active.id)) {
    active.blur();
}
"""

# Adapted from tests/test_atableau.py. Each clone is padded to a common size
# so that ImageMagick also handles references whose dimensions have changed.
COMPARE_IMAGES = [
    "magick", "{image}", "{good}",
    "(", "-clone", "0", "-fuzz", "10%", "-trim", "+repage",
    "-bordercolor", "white", "-border", "20", "-background", "white",
    "-gravity", "northwest", "-extent", "{size}", ")",
    "(", "-clone", "1", "-fuzz", "10%", "-trim", "+repage",
    "-bordercolor", "white", "-border", "20", "-background", "white",
    "-gravity", "northwest", "-extent", "{size}", ")",
    "(", "-clone", "2", "-clone", "3", "-compose", "difference",
    "-composite", "-threshold", "5%", "-fill", "red", "-opaque", "white",
    "-transparent", "black", ")",
    "(", "-clone", "3", "-clone", "4", "-compose", "over", "-composite", ")",
    "-delete", "0,1,4", "-swap", "1,2", "-background", "white",
    "-gravity", "north", "-splice", "0x40", "+gravity",
    "-bordercolor", "white", "-border", "10", "-bordercolor", "blue",
    "-border", "5", "+smush", "+10", "{image_diff}",
]

# Avoid ImageMagick's platform-dependent default font. Pillow has a bundled
# fallback, so the label remains available on minimal and headless machines.
LABEL_FONTS = (
    '/System/Library/Fonts/Helvetica.ttc',
    '/System/Library/Fonts/Supplemental/Arial.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    '/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf',
    '/usr/share/fonts/TTF/DejaVuSans.ttf',
    'C:/Windows/Fonts/arial.ttf',
)


class ImageResult(tuple):
    """A compatible three-item result with optional fresh-comparison metadata."""
    def __new__(cls, name, passed, issue, diff_path=None):
        result = super().__new__(cls, (name, passed, issue))
        result.diff_path = str(diff_path) if diff_path is not None else None
        return result

    def __reduce__(self):
        return type(self), (*self, self.diff_path)


def run_command(command):
    """Stop on command failures and retain diagnostics for the caller."""
    return subprocess.run(command, check=True, capture_output=True, text=True,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0)


def report_image(name, passed, issue='', quiet=False, stream=None):
    """Print a compact result, with wrapped details and independent line colours."""
    if quiet and passed:
        return
    stream = sys.stdout if stream is None else stream
    terminal = getattr(stream, 'isatty', lambda: False)()
    symbol = '✓' if passed else '✗'
    try:
        symbol.encode(getattr(stream, 'encoding', None) or 'utf-8')
    except (LookupError, UnicodeEncodeError):
        symbol = '+' if passed else 'x'
    colour = ('\033[1;38;2;34;139;34m' if passed else '\033[1;31m') if terminal else ''
    reset = '\033[0m\033[39m\033[49m' if terminal else ''

    def plain(value):
        # Remove terminal titles/hyperlinks as well as nested colour sequences.
        value = re.sub(r'\x1b\].*?(?:\x07|\x1b\\|$)', '', str(value), flags=re.DOTALL)
        value = re.sub(r'(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]', '', value)
        return ' '.join(value.split())

    name, issue = plain(name), plain(issue)
    width = max(1, shutil.get_terminal_size(fallback=(80, 24)).columns - 1)
    indent = ' ' * min(4, max(0, width - 1))
    compact = f'{symbol} {name}' + (': ' + issue if issue else '')
    if len(compact) <= width:
        lines = [compact]
    else:
        prefix = symbol + ' '
        if len(prefix) >= width:
            lines = [symbol]
            lines.extend(textwrap.wrap(name, width=width, initial_indent=indent,
                                       subsequent_indent=indent, break_on_hyphens=False))
        else:
            lines = textwrap.wrap(name, width=width, initial_indent=prefix,
                                  subsequent_indent=indent, break_on_hyphens=False) or [symbol]
        if issue:
            lines.extend(textwrap.wrap(issue, width=width, initial_indent=indent,
                                       subsequent_indent=indent, break_on_hyphens=False))
    for number, line in enumerate(lines):
        if number == 0:
            line = colour + symbol + reset + line[len(symbol):]
        print(reset + line + reset, file=stream, flush=True)


def rgb_image(path):
    with Image.open(path) as image:
        rgba = image.convert('RGBA')
        background = Image.new('RGBA', rgba.size, 'white')
        return Image.alpha_composite(background, rgba).convert('RGB')


def image_difference(image, good):
    """Percentage of pixels differing by >8 in any colour channel.

    As in test_atableau.py, a dimension change is always a regression.
    """
    current, reference = rgb_image(image), rgb_image(good)
    if current.size != reference.size:
        return math.inf
    diff = numpy.asarray(ImageChops.difference(current, reference))
    per_pixel = diff.max(axis=-1)
    return 100.0 * numpy.count_nonzero(per_pixel > PIXEL_TOLERANCE) / per_pixel.size


def make_image_diff(image, good, output):
    output = Path(output)
    with Image.open(image) as current, Image.open(good) as reference:
        width = max(current.width, reference.width)
        size = f'{width + 40}x{max(current.height, reference.height) + 40}'
    font = None
    for candidate in LABEL_FONTS:
        try:
            font = ImageFont.truetype(candidate, 30)
            break
        except OSError:
            continue
    if font is None:
        try:
            font = ImageFont.load_default(size=30)
        except TypeError:
            font = ImageFont.load_default()
    with tempfile.NamedTemporaryFile(dir=output.parent, prefix='.' + output.stem + '-',
                                     suffix='.png', delete=False) as file:
        temporary = Path(file.name)
    try:
        values = dict(image=str(Path(image).resolve()), good=str(Path(good).resolve()),
                      size=size, image_diff=str(temporary))
        run_command([argument.format(**values) for argument in COMPARE_IMAGES])
        with Image.open(temporary) as generated:
            comparison = generated.convert('RGB')
        try:
            # The common canvas includes 40px padding and two borders (30px).
            # Each panel has a 40px header outside the screenshot's pixels.
            panel_width = width + 70
            x = 2 * (panel_width + 10) + panel_width / 2
            ImageDraw.Draw(comparison).text((x, 35), 'good', font=font, fill='blue', anchor='mm')
            comparison.save(temporary)
        finally:
            comparison.close()
        temporary.chmod((output.stat().st_mode & 0o777) if output.exists() else 0o644)
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)


def open_image_diff(path):
    """Ask the native viewer to open one completed comparison, without a shell."""
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise OSError('Comparison is not a regular file')
    if sys.platform == 'win32':
        os.startfile(str(path))
    else:
        command = 'open' if sys.platform == 'darwin' else 'xdg-open'
        subprocess.run([command, str(path)], check=True, capture_output=True,
                       text=True, timeout=5)


def atomic_copy(source, destination):
    """Replace a reference only after a complete copy has succeeded."""
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.png', delete=False) as file:
        temporary = Path(file.name)
    try:
        shutil.copyfile(source, temporary)
        shutil.copymode(destination if destination.exists() else source, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def wait_for(driver, script, timeout, stage='page readiness'):
    deadline = time.monotonic() + timeout
    while not driver.execute_script(script):
        if time.monotonic() >= deadline:
            details = driver.execute_script("""return JSON.stringify({url: location.href,
                ready: document.readyState, quiz: document.documentElement.dataset.webquizStatus || window.status,
                runtime: typeof webQuizInit, mathjax: !!(window.MathJax?.startup || window.MathJax?.Hub),
                warnings: Array.from(document.querySelectorAll('.warning'), n => n.textContent)});""")
            raise TimeoutError(f'Timed out waiting for {stage} after {timeout:g} seconds: {details}')
        time.sleep(0.05)


def wait_for_rendering(driver, timeout):
    """Wait for MathJax rendering, fonts, images, and the next browser paint."""
    wait_for(driver, """return !document.getElementById('webquiz-mathjax') ||
        !!(window.MathJax?.startup?.promise || window.MathJax?.Hub?.Queue);""", timeout, "MathJax to load")
    wait_for(driver, """return Array.from(document.querySelectorAll('object[type="image/svg+xml"]'))
        .every(node => node.contentDocument && node.contentDocument.documentElement.localName === 'svg');""",
        timeout, 'SVG objects to load')
    result = driver.execute_async_script("""
        const done = arguments[arguments.length - 1];
        const finish = () => {
            const images = Array.from(document.images, image => new Promise((resolve, reject) => {
                if (image.complete) {
                    image.naturalWidth ? resolve() : reject(new Error('Image failed: ' + image.src));
                } else {
                    image.addEventListener('load', resolve, {once: true});
                    image.addEventListener('error', () => reject(new Error('Image failed: ' + image.src)), {once: true});
                }
            }));
            // MathJax registers web-font faces after startup. Force the body
            // faces to load before using fonts.ready, which also resolves when
            // a requested font failed and the browser selected a fallback.
            const fonts = document.fonts ? document.fonts.load(
                getComputedStyle(document.body).font, document.body.innerText)
                .then(() => document.fonts.ready) : Promise.resolve();
            Promise.all([fonts, ...images])
                .then(() => requestAnimationFrame(() => requestAnimationFrame(() => done(null))))
                .catch(error => done(String(error)));
        };
        Promise.resolve(window.webQuizWhenIdle?.()).then(() => {
            if (window.MathJax?.startup?.promise) {
                return MathJax.startup.promise.then(() => MathJax.typesetPromise()).then(finish);
            } else if (window.MathJax?.Hub) MathJax.Hub.Queue(finish);
            else finish();
        }).catch(error => done(String(error)));
    """)
    if result:
        raise RuntimeError(result)
    errors = driver.execute_script("""return Array.from(document.querySelectorAll(
        '.MathJax_Error, mjx-merror'), node => node.textContent.trim());""")
    if errors:
        raise RuntimeError('MathJax rendering failed: ' + '; '.join(errors))


class Convert:
    """One manual image; Question/question/js retain their existing meanings.

    delay is an additional settling time in milliseconds, applied to every page.
    A trailing colon in Question/question suppresses checking that response.
    """
    def __init__(self, page, **args):
        defaults = dict(delay=2000, js='', js_end='', page_out=page, quiet=False,
                        Question=None, question=None, src='html', webquiz='', width=800, start=True)
        if unknown := set(args) - set(defaults):
            raise TypeError(f'unknown options for {page}: {unknown}')
        self.page = page
        for key, value in (defaults | args).items():
            setattr(self, key, value)
        if self.Question is not None:
            for entry in self.Question.split('|'):
                number, value = entry.split(':', 1)
                check = not value.endswith(':')
                if not check:
                    value = value[:-1]
                qnum = int(number)
                self.js += f'document.forms["Q{qnum}Form"].elements.response.value={json.dumps(value)};'
                if check:
                    self.js += (f'gotoQuestion({qnum});await Promise.resolve(checkAnswer({qnum}));'
                                'await Promise.resolve(window.webQuizWhenIdle?.());')
        if self.question is not None:
            for entry in self.question.split('|'):
                number, choices = entry.split(':', 1)
                check = not choices.endswith(':')
                if not check:
                    choices = choices[:-1]
                qnum = int(number)
                for choice in choices.split(','):
                    self.js += f'document.forms["Q{qnum}Form"].querySelectorAll("input[type=radio],input[type=checkbox]")[{int(choice)-1}].checked=true;'
                if check:
                    self.js += (f'gotoQuestion({qnum});await Promise.resolve(checkAnswer({qnum}));'
                                'await Promise.resolve(window.webQuizWhenIdle?.());')
        self.js += self.js_end

    def cache_path(self, options):
        return Path(options.examples_dir) / '.check-images-cache' / (self.page_out + '.json')

    def capture_fingerprint(self, options):
        """Hash checkout inputs and visual settings, independently of mtimes.

        The cache is local evidence of a completed render, not an approved
        reference. Reference approval never makes an old capture current.
        """
        directory = Path(options.examples_dir).resolve()
        dependencies = {directory / (self.page + '.tex')}
        for folder, patterns in [('javascript', ('*.js',)),
                                 ('css', ('*.css', '*.scss')),
                                 ('webquiz', ('*.py', '*.js')), ('latex', ('webquiz*',))]:
            for pattern in patterns:
                dependencies.update((ROOT / folder).glob(pattern))
        # These are shared local inputs copied into each isolated compilation.
        # Include other TeX files conservatively: \input may be constructed by
        # macros, so searching only for literal \input{...} can miss a source.
        dependencies.update(author_inputs(directory, [self]))
        if options.fast and self.src == 'html':
            # A fast capture reuses generated HTML; it cannot certify that a
            # fresh source compilation still produces that HTML.
            dependencies.add(directory / (self.page + '.html'))
            resources = directory / self.page
            if resources.is_dir():
                dependencies.update(path for path in resources.rglob('*') if path.is_file())
        files = {'capture-script': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
        for path in sorted(dependencies):
            if not path.is_file():
                continue
            try:
                name = 'examples/' + path.relative_to(directory).as_posix()
            except ValueError:
                name = 'package/' + path.relative_to(ROOT).as_posix()
            files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        command = shlex.split(options.webquiz_command)
        if command == [sys.executable, str(ROOT / 'webquiz/webquiz.py')]:
            command = ['checkout converter']
        settings = dict(page=self.page, output=self.page_out, source=self.src,
            width=self.width, scale=options.scale, delay=self.delay, js=self.js,
            start=self.start, webquiz=self.webquiz, command=command,
            url=(getattr(options, 'capture_url', options.url) or 'checkout server').rstrip('/'), fast=options.fast)
        payload = dict(version=1, files=files, settings=settings)
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode('utf-8')).hexdigest()

    def freshness_issue(self, options):
        image = Path(options.examples_dir) / (self.page_out + '.png')
        try:
            record = json.loads(self.cache_path(options).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return 'unverified cached image; rebuild with ./check_release --images'
        if not isinstance(record, dict):
            return 'unverified cached image; rebuild with ./check_release --images'
        if record.get('fingerprint') != self.capture_fingerprint(options):
            return 'stale image: inputs or capture settings changed; rebuild with ./check_release --images'
        if not image.is_file() or record.get('image_sha256') != hashlib.sha256(image.read_bytes()).hexdigest():
            return 'cached image changed since capture; rebuild with ./check_release --images'
        return ''

    def record_capture(self, options, fingerprint):
        image = Path(options.examples_dir) / (self.page_out + '.png')
        record = dict(fingerprint=fingerprint, image_sha256=hashlib.sha256(image.read_bytes()).hexdigest())
        destination = self.cache_path(options)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.' + destination.name,
                                         suffix='.tmp', mode='w', encoding='utf-8', delete=False) as file:
            temporary = Path(file.name)
            json.dump(record, file, sort_keys=True)
        try:
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)

    def modified(self, options):
        return bool(self.freshness_issue(options))

    def selenium(self, output, options, driver):
        driver.set_script_timeout(options.timeout)
        driver.set_page_load_timeout(options.timeout)
        driver.set_window_size(self.width, 900)
        driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
            'width': self.width, 'height': 900, 'deviceScaleFactor': options.scale, 'mobile': False})
        # A fresh screenshot must not inherit attempts or a timer from another
        # rendering of the same quiz in this browser session.
        key = json.dumps(self.page)
        reset = driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {'source':
            f'try {{ for (const key of [{key}, location.pathname + ":" + {key}]) {{ '
            'localStorage.removeItem(key); sessionStorage.removeItem(key); } } catch (error) {}' + """
            // Reproducible shuffles, feedback selection, and timer text.
            { let seed = 123456789;
              Math.random = () => ((seed = (1664525 * seed + 1013904223) >>> 0) / 4294967296); }
            { const OriginalDate = Date, now = OriginalDate.now();
              function CaptureDate(...args) {
                  if (new.target) return new OriginalDate(...(args.length ? args : [now]));
                  return new OriginalDate(now).toString();
              }
              CaptureDate.prototype = OriginalDate.prototype;
              CaptureDate.now = () => now;
              CaptureDate.parse = OriginalDate.parse;
              CaptureDate.UTC = OriginalDate.UTC;
              window.Date = CaptureDate; }
            """})
        failed = False
        try:
            driver.get((options.url or EXAMPLES_URL).rstrip('/') + '/' + quote(self.page) + '.html')
            wait_for(driver, """
                const state = document.documentElement.dataset.webquizStatus || window.status;
                if (state === 'webquiz_failed') {
                    throw new Error(document.querySelector('.warning')?.textContent || 'Unable to load quiz');
                }
                return state === 'webquiz_initialised';
            """, options.timeout, 'quiz initialisation')
            # The index is optional for user quizzes. These examples copy an
            # authored index into their capture directory; wait for that input
            # rather than photographing an empty, not-yet-populated menu.
            index = Path(getattr(options, 'capture_directory', Path.cwd())) / 'quizindex.js'
            if index.is_file():
                wait_for(driver, """
                    const index = document.getElementById('webquiz-quizindex');
                    if (index?.dataset.webquizLoad === 'failed') {
                        throw new Error('Quiz index failed to load: ' + index.src);
                    }
                    return index?.dataset.webquizLoad === 'loaded';
                """, options.timeout, 'quiz index to load')
            wait_for_rendering(driver, options.timeout)
            if self.start:
                driver.execute_script("""
                    const start = document.getElementById('starting-page');
                    if (start && getComputedStyle(start).display !== 'none') {
                        start.querySelector('input[type="text"]').value = 'Example';
                        startQuiz('Please enter a name');
                    }
                """)
            if self.js:
                if self.Question is not None or self.question is not None:
                    result = driver.execute_async_script(
                        'const done = arguments[arguments.length - 1];\n'
                        '(async () => {\n' + self.js + '\n})().then(() => done(null), '
                        'error => done(String(error)));')
                    if result:
                        raise RuntimeError('Capture actions failed: ' + str(result))
                else:
                    driver.execute_script(self.js)
            driver.execute_script(RESTING_CARD_FOCUS)
            wait_for_rendering(driver, options.timeout)
            if self.delay:
                time.sleep(self.delay / 1000)
            # Capture the full rendered document, including content below the
            # viewport. Chrome's ordinary save_screenshot captures only a viewport.
            metrics = driver.execute_cdp_cmd('Page.getLayoutMetrics', {})
            size = metrics['cssContentSize']
            import base64
            screenshot = driver.execute_cdp_cmd('Page.captureScreenshot', {
                'format': 'png', 'captureBeyondViewport': True, 'fromSurface': True,
                'clip': dict(x=0, y=0, width=size['width'], height=size['height'], scale=1),
            })
            output.write_bytes(base64.b64decode(screenshot['data'], validate=True))
        except Exception as error:
            failed = True
            # A loading failure can precede quiz readiness. Retain browser
            # state and console messages without replacing the original error
            # when the browser itself is unavailable or has already crashed.
            diagnostics = {}
            try:
                diagnostics['state'] = driver.execute_script("""return {
                    url: location.href, ready: document.readyState,
                    quiz: document.documentElement.dataset.webquizStatus || window.status,
                    runtime: typeof window.webQuizInit,
                    scripts: Array.from(document.scripts, node => node.src).filter(Boolean),
                    resources: performance.getEntriesByType('resource').map(entry => ({
                        url: entry.name, status: entry.responseStatus, duration: entry.duration}))
                };""")
            except Exception:
                pass
            try:
                diagnostics['console'] = driver.get_log('browser')
            except Exception:
                pass
            if diagnostics:
                try:
                    error.webquiz_browser_diagnostics = diagnostics
                except Exception:
                    pass
            raise
        finally:
            try:
                driver.execute_cdp_cmd('Page.removeScriptToEvaluateOnNewDocument',
                                       {'identifier': reset['identifier']})
            except Exception:
                if not failed:
                    raise

    def pdf2png(self, output):
        run_command(['pdflatex', '-halt-on-error', '-interaction=nonstopmode', self.page + '.tex'])
        run_command(['magick', '-density', str(72 * self.capture_scale), self.page + '.pdf[0]', str(output)])

    def ps2png(self, output):
        run_command(['latex', '-halt-on-error', '-interaction=nonstopmode', self.page + '.tex'])
        run_command(['dvips', self.page + '.dvi', '-o', self.page + '.ps'])
        run_command(['magick', '-density', str(72 * self.capture_scale), self.page + '.ps[0]', str(output)])

    def write_image(self, options, get_driver):
        self.issue = ''
        self.diff_path = None
        self.output_dir = Path(options.examples_dir).expanduser().resolve()
        self.capture_scale = options.scale
        source = self.output_dir / (self.page + '.tex')
        if not source.is_file():
            raise FileNotFoundError(source)
        if self.src not in ('html', 'pdf', 'ps'):
            raise ValueError(f'unknown src={self.src} for {self.page}')
        image = self.output_dir / (self.page_out + '.png')
        reference_dir = Path(options.examples_dir).expanduser().resolve()
        good = reference_dir / (self.page_out + '-good.png')
        legacy = reference_dir / (self.page_out + '-test.png')
        if options.initialise and (good.exists() or legacy.exists()):
            rgb_image(good if good.exists() else legacy)  # validate retained references
            if not good.exists():
                atomic_copy(legacy, good)
            return True
        if options.check_only and not image.is_file():
            self.issue = 'missing image; regenerate it first'
            return False
        if options.check_only and (issue := self.freshness_issue(options)):
            self.issue = issue
            return False
        rebuild = not options.check_only and (options.force or options.initialise or options.update or self.modified(options))
        if rebuild:
            fingerprint = self.capture_fingerprint(options)
            if self.src == 'html' and not options.fast:
                keys = (nullcontext(options.private_keys) if hasattr(options, 'private_keys')
                        else tempfile.TemporaryDirectory(prefix='webquiz-image-keys-'))
                with keys as private_keys:
                    run_command(shlex.split(options.webquiz_command) + shlex.split(self.webquiz)
                                + (['--debugging'] if options.debugging else ['-qq']) +
                                ['--latex', '--rcfile', 'capture.webquizrc', '--webquiz-layout', 'webquiz_layout',
                                 '--web-directory', str(getattr(options, 'capture_directory', Path.cwd())),
                                 '--api-directory', str(private_keys), '--make4ht', '', source.name])
            # Keep intermediate PNGs outside the input asset scan. Parallel
            # workers must never fingerprint one another's unfinished captures.
            temporary_dir = self.cache_path(options).parent
            temporary_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=temporary_dir, prefix='.' + image.stem + '-',
                                             suffix='.png', delete=False) as file:
                temporary = Path(file.name)
            try:
                if self.src == 'html':
                    self.selenium(temporary, options, get_driver())
                else:
                    getattr(self, self.src + '2png')(temporary)
                with Image.open(temporary) as generated:
                    generated.verify()
                run_command(['magick', 'mogrify', '-strip', '-define',
                             'png:exclude-chunk=date,time', '-trim', '+repage', str(temporary)])
                with Image.open(temporary) as generated:
                    generated.verify()
                temporary.chmod((image.stat().st_mode & 0o777) if image.exists() else 0o644)
                # Source-only changes can require a fresh render without
                # changing its pixels. Keep identical PNGs (and their mtimes)
                # so unchanged screenshots do not force manual rebuilds.
                if not image.is_file() or temporary.read_bytes() != image.read_bytes():
                    os.replace(temporary, image)
                self.record_capture(options, fingerprint)
            finally:
                temporary.unlink(missing_ok=True)
            if options.cleaning:
                # These are compiler artifacts, never reference or diff images.
                for extension in ('.log', '.xml'):
                    Path(self.page + extension).unlink(missing_ok=True)
        reference = good if good.exists() else legacy
        if options.initialise or options.update:
            atomic_copy(image, good)
            return True
        if not reference.exists():
            self.issue = 'missing good reference; use --initialise'
            return False
        difference = image_difference(image, reference)
        changed = math.isinf(difference) or difference > options.threshold
        if changed:
            if math.isinf(difference):
                with Image.open(reference) as old, Image.open(image) as new:
                    detail = f'dimensions changed: {old.width}x{old.height} -> {new.width}x{new.height}'
            else:
                detail = f'{difference:.3f}% pixels changed'
            self.issue = detail
            if options.diff:
                diff = self.output_dir / (self.page_out + '-diff.png')
                make_image_diff(image, reference, diff)
                self.diff_path = str(diff.resolve())
        else:
            if not options.check_only:
                (self.output_dir / (self.page_out + '-diff.png')).unlink(missing_ok=True)
        return not changed


# Specify the pages to construct using the Convert class:
pages = [
    Convert("answer",           Question="1:canberra"),
    Convert("answer-complex",   Question="1:7+i|2:i+7"),
    Convert("answer-integer",   Question="1:18"),
    Convert("answer-lowercase", Question="1:long|2:LONG"),
    Convert("answer-number",    Question="1:0.75|2:3/4"),
    Convert("answer-star",      Question="1:Canberra|2:canberra"),
    Convert("answer-string",    Question="1:canberra"),
    Convert("breadcrumbs"),
    Convert("breadcrumbs",      page_out="breadcrumbs-dropdown", js='toggleQuizIndexMenu();'),
    Convert("choice-multiple"),
    Convert("choice-single"),
    Convert("ctanLion"),
    Convert("discussion"),
    Convert("discussion-Qref"),
    Convert("discussion-ref"),
    Convert("display-as-image", Question='1:ammonia'),
    Convert("external-marking", js='gotoSourceQuestion(1);document.forms.Q1Form.elements.response.value="42";checkAnswer(1);'),
    Convert("french",           question='1:1'),
    Convert("index-cz"),
    Convert("index-en"),
    Convert("montypython"),
    Convert("nounits"),
    Convert("number-significant", Question="2:1204|1:0.3004"),
    Convert("onepage",          Question="1:3"),
    Convert("pst2pdf",          width=800),
    Convert("pstricks-ex",      delay=3000, width=1100),  # show both wide formula columns
    # The manual's opening overview needs room for its title beside progress.
    Convert("quiz-page",        width=900, question="1:4|1:5|3:3|2:3"),
    Convert("random",           js="WQ.setQuestionOrder([4,3,2,1]);", Question='1:1:', js_end="gotoQuestion(4);checkAnswer(1);"),
    Convert("shuffle-all"),
    Convert("shuffle-questions"),
    Convert("shuffle-parts"),
    Convert("simple",           page_out='simple-html', question='1:1'),
    Convert("simple",           src='pdf',  page_out='simple-pdf'),
    Convert("theme-default",    page_out="quizindex-dropdown", js='toggleQuizIndexMenu();'),
    Convert("theme-*",          width=800, question="1:1,7|3:1|3:1,7|6:4", js_end='toggleQuizIndexMenu();', delay=3000),
    Convert("solutions",        Question="1:5050", js='document.getElementById("solution1").open=true;'),
    Convert("tikz-ex"),
    Convert("start-page",       start=False),
    Convert("timed",            start=False),
]

def expand_pages(definitions, directory=None):
    """Expand source wildcards before matching requested output names."""
    directory = Path.cwd() if directory is None else Path(directory)
    result = []
    for definition in definitions:
        if glob_pattern(definition.page):
            sources = sorted(path.relative_to(directory) for path in directory.glob(definition.page + '.tex'))
        else:
            sources = [Path(definition.page + '.tex')]
        for source in sources:
            job = copy.copy(definition)
            job.page = str(source.with_suffix(''))
            if glob_pattern(definition.page_out):
                job.page_out = job.page
            result.append(job)
    return sorted(result, key=lambda page: page.page_out)


def glob_pattern(value):
    return any(character in value for character in '*?[')


def selected_page(page, patterns):
    for pattern in patterns:
        for extension in ('.png', '.tex', '.pdf'):
            if pattern.endswith(extension):
                pattern = pattern[:-len(extension)]
                break
        if fnmatch.fnmatchcase(page.page_out, pattern) or re.search(pattern, page.page_out):
            return True
    return not patterns


def resolve_driver():
    # Resolve once in the parent: concurrent Selenium Managers race on their
    # shared cache metadata, even when the driver is already installed.
    from selenium.webdriver.common.selenium_manager import SeleniumManager
    return SeleniumManager().binary_paths(["--browser", "chrome"])


def create_driver(paths=None):
    # Keep --help, --list, image checks and PDF conversion independent of Chrome.
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    options = Options()
    options.add_argument('--headless')
    options.add_argument('--disable-gpu')
    options.add_argument('--force-device-scale-factor=1')
    options.add_argument('--force-color-profile=srgb')
    options.set_capability('goog:loggingPrefs', {'browser': 'ALL'})
    if paths:
        from selenium.webdriver.chrome.service import Service
        options.binary_location = paths["browser_path"]
        return webdriver.Chrome(service=Service(paths["driver_path"]), options=options)
    return webdriver.Chrome(options=options)


def make_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', nargs='*', help='output names or patterns (default: all)')
    parser.add_argument('-c', '--nocleaning', dest='cleaning', action='store_false', default=True)
    parser.add_argument('-d', '--debugging', action='store_true')
    parser.add_argument('--check-only', action='store_true', help='verify fresh cached PNGs and compare references without rebuilding or starting Chrome')
    parser.add_argument('--fast', action='store_true', help='capture existing HTML without running WebQuiz')
    parser.add_argument('-f', '--force', action='store_true', help='regenerate even when PNGs are current')
    parser.add_argument('-l', '--list', action='store_true', help='list selected output names')
    parser.add_argument('--summary', action='store_true', help='print only total image pass/failure counts')
    parser.add_argument('-q', '--quiet', action='store_true', help='only report discrepancies and errors; with --summary also print totals')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('-i', '--initialise', action='store_true', help='create missing good images; retain existing references')
    action.add_argument('-u', '--update', action='store_true', help='accept new renderings as the selected good images')
    parser.add_argument('--diff', action='store_true', help='write and open current/difference/good PNGs for changed images')
    parser.add_argument('--no-open', action='store_true', help='save comparison PNGs without opening a viewer (requires --diff)')
    parser.add_argument('-t', '--threshold', type=float, default=0.05,
                        help='percentage of pixels allowed to change (default: 0.05)')
    parser.add_argument('-w', '--workers', type=int, default=DEFAULT_WORKERS, help='parallel source groups (default: 8)')
    parser.add_argument('--scale', type=float, default=2, help='fixed output pixels per CSS pixel (default: 2)')
    parser.add_argument('--timeout', type=float, default=30, help='page and rendering timeout in seconds')
    parser.add_argument('--examples-dir', type=Path, default=EXAMPLES_DIR)
    parser.add_argument('--url', help='use an existing examples server (default: a temporary localhost server)')
    parser.add_argument('--webquiz-command', default=shlex.join([sys.executable, str(ROOT / 'webquiz/webquiz.py')]), help='WebQuiz executable and optional arguments')
    return parser


def needs_render(page, options):
    if options.check_only:
        return False
    if options.initialise and any((options.examples_dir / (page.page_out + suffix)).exists()
                                  for suffix in ('-good.png', '-test.png')):
        return False
    page.output_dir = options.examples_dir
    return options.force or options.initialise or options.update or page.modified(options)


def group_pages(jobs):
    # Aliases such as simple-html/simple-pdf and theme-default/dropdown share
    # compiler products. Keep these together, while independent sources run in parallel.
    groups = {}
    for page in jobs:
        groups.setdefault(page.page, []).append(page)
    return list(groups.values())


def author_inputs(examples, selected=()):
    """Shared TeX, graphics and other authored inputs, with their relative paths.

    Never copy generated quizzes, private keys, compiler products or capture
    workspaces. The same input set drives capture freshness checks.
    """
    examples = Path(examples)
    definitions = [*expand_pages(pages, examples), *selected]
    images = {page.page_out + '.png' for page in definitions}
    source_names = {path.stem for path in examples.glob('*.tex')}
    generated = {'.aux', '.log', '.out', '.toc', '.fls', '.fdb_latexmk', '.synctex',
                 '.dvi', '.idv', '.xdv', '.ps', '.4ct', '.4tc', '.lg', '.xref', '.tmp',
                 '.html', '.htm', '.xml', '.json', '.csv', '.orig', '.bak', '.pyc', '.pyo', '.md', '.rst'}
    for folder, directories, filenames in os.walk(examples):
        folder = Path(folder)
        directories[:] = [name for name in directories
                          if not name.startswith(('.', 'wq-capture-')) and name != '__pycache__'
                          and not (folder / name).is_symlink()]
        for name in sorted(filenames):
            path = folder / name
            relative = path.relative_to(examples)
            if (name.startswith('.') or name.endswith('.synctex.gz') or path.suffix.lower() in generated
                    or re.search(r'-(?:good|test|diff)\.png$', name)
                    or re.match(r'wq-.*\.js$', name) or name == 'wq-version.txt'
                    or re.fullmatch(r'image-[0-9a-f]{64}\.(?:png|svg|jpe?g|gif|webp)', name, re.I)
                    or re.search(r'-fig-\d+(?:\.|$)', name)
                    or any(re.fullmatch(re.escape(stem) + r'\d+x\.(?:svg|png)', name)
                           for stem in source_names)
                    or (folder == examples and name in images)
                    or (folder == examples and path.stem in source_names and path.suffix.lower() == '.pdf')
                    or (len(relative.parts) == 2 and relative.parts[0] in source_names
                        and name in {relative.parts[0] + '.css', 'quizindex.js'})
                    or (folder == examples and name == 'capture.webquizrc')
                    or (folder == examples and name == 'quizindex.js'
                        and (examples / 'quizindex-example.js').is_file())
                    or not path.is_file()):
                continue
            yield path


def seed_workspace(directory, pages, options, private_keys):
    examples = options.examples_dir
    for source in author_inputs(examples, pages):
        destination = directory / source.relative_to(examples)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    # Keep the reviewed example index separate from quizindex.js, which normal
    # index conversion regenerates. A clean checkout must capture the same menu.
    fixture = examples / 'quizindex-example.js'
    if fixture.is_file():
        shutil.copy2(fixture, directory / 'quizindex.js')
    for page in pages:
        if options.fast and page.src == 'html':
            html = examples / (page.page + '.html')
            if not html.is_file():
                raise FileNotFoundError(f'{html.name}: existing HTML missing; omit --fast')
            shutil.copy2(html, directory / html.name)
            resources = examples / page.page
            if resources.is_dir():
                shutil.copytree(resources, directory / page.page, dirs_exist_ok=True)
    assets_url = getattr(options, 'assets_url', None) or urljoin(
        (options.url or EXAMPLES_URL).rstrip('/') + '/', '../../').rstrip('/')
    (directory / 'capture.webquizrc').write_text(
        'language = english\nwebquiz-url = ' + assets_url + '\nmarking-api = \n'
        + 'api-directory = ' + json.dumps(str(private_keys)) + '\n', encoding='utf-8')


def read_specifications(path, html_path=None):
    """Read the current format using the key in its matching HTML page."""
    from webquiz_codec import read_specifications as read_quiz_specifications
    return read_quiz_specifications(path, html_path=html_path)


def check_external_destination(resources, destination, name):
    """Keep earlier browser answer files out of an external quiz's directory."""
    source = resources / ('wq-' + name + '.js')
    if not source.is_file():
        return
    current = read_specifications(source)
    if current.get('markingMode') != 'grade':
        return
    for path in destination.glob('wq-*.js'):
        try:
            data = read_specifications(path)
            questions = data.get('questions')
            if (data.get('markingMode') != 'grade' or data.get('feedback') is not False or
                    not isinstance(questions, list) or not questions or questions[0] is not None or
                    any(not isinstance(q, dict) or q.get('type') not in ('input','single','multiple') or
                        set(q) - {'type','choices','columns'} for q in questions[1:])):
                raise ValueError('Existing public data may contain browser answers')
        except (OSError, ValueError, UnicodeError, AttributeError, TypeError) as error:
            raise ValueError('markingmode=grade requires a clean public quiz directory: ' + str(path)) from error


def publish_quiz(page, directory, examples):
    html = directory / (page.page + '.html')
    if page.src != 'html' or not html.is_file():
        return
    resources = directory / page.page
    if resources.is_dir():
        check_external_destination(resources, examples / page.page, Path(page.page).name)
        shutil.copytree(resources, examples / page.page, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('wq-version.txt'))
    # Each rendered quiz retains its own index, avoiding shared quizindex.js races.
    index = directory / 'quizindex.js'
    text = html.read_text(encoding='utf-8')
    if index.is_file():
        destination = examples / page.page / 'quizindex.js'
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(index, destination)
        text = text.replace("index.src = 'quizindex.js'", 'index.src = ' + json.dumps(page.page + '/quizindex.js'))
    def publish(destination, contents):
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.' + destination.name,
                                         delete=False) as output:
            temporary = Path(output.name)
            output.write(contents)
        try:
            temporary.chmod(0o644)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    publish(examples / html.name, text.encode('utf-8'))
    data = resources / ('wq-' + Path(page.page).name + '.js')
    if data.is_file():
        from webquiz_codec import obsolete_specifications
        current = 'wq-' + hashlib.sha256(data.read_bytes()).hexdigest() + '.js'
        for obsolete in obsolete_specifications(examples / page.page, current):
            if obsolete.name != data.name:
                obsolete.unlink()


def failure_issue(page, error, options):
    output = str(error) + '\n' + (getattr(error, 'stdout', '') or '') + (getattr(error, 'stderr', '') or '')
    if diagnostics := getattr(error, 'webquiz_browser_diagnostics', None):
        output += '\nBrowser diagnostics:\n' + json.dumps(diagnostics, ensure_ascii=False, default=str, indent=2)
    logs = options.examples_dir / '.check-images-logs'
    logs.mkdir(exist_ok=True)
    (logs / (page.page_out + '.log')).write_text(output, encoding='utf-8')
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    diagnostic = next((line.lstrip('! ') for line in lines
                       if line.startswith(('makequiz:', 'xml:', '! '))), lines[0] if lines else type(error).__name__)
    return diagnostic[:220] + f'; details: .check-images-logs/{page.page_out}.log'


def run_group(pages, options):
    """One process owns its workspace and browser; no shared compiler files."""
    options = copy.copy(options)
    options.capture_url = options.url
    servers = ExitStack()
    driver = None
    directory = None
    build_directory = None
    private_keys = None
    previous = Path.cwd()
    original_env = os.environ.copy()
    results = []
    def get_driver():
        nonlocal driver
        if driver is None:
            driver = create_driver(getattr(options, "driver_paths", None))
        return driver
    try:
        if any(needs_render(page, options) for page in pages):
            # Only browser outputs enter the served directory. TeX sources and
            # intermediates can contain model answers, so compile elsewhere.
            directory = Path(tempfile.mkdtemp(prefix='wq-capture-',
                                              dir=options.examples_dir if options.url else None))
            build_directory = Path(tempfile.mkdtemp(prefix='webquiz-image-build-'))
            private_keys = tempfile.TemporaryDirectory(prefix='webquiz-image-keys-')
            if any(path.resolve().is_relative_to(options.examples_dir.resolve())
                   for path in (build_directory, Path(private_keys.name))):
                raise ValueError('Temporary compiler files and answer keys must be outside the served examples directory')
            if not options.url:
                # Relative assets work both on our temporary origin and in
                # the published examples. No transient port enters the HTML.
                options.assets_url = '../..'
                if any(page.src == 'html' for page in pages):
                    options.url = servers.enter_context(capture_server(directory))
            else:
                # --url names the examples root, not the temporary child.
                options.assets_url = urljoin(
                    options.url.rstrip('/') + '/', '../../').rstrip('/')
                options.url = options.url.rstrip('/') + '/' + quote(directory.name)
            seed_workspace(build_directory, pages, options, Path(private_keys.name))
            # The authored index is a browser input. Conversion publishes the
            # quiz HTML separately, so make its relative index URL available
            # before Selenium loads the page, then retain it with final assets.
            index = build_directory / 'quizindex.js'
            if index.is_file():
                shutil.copy2(index, directory / index.name)
            options.capture_directory = directory
            options.private_keys = Path(private_keys.name)
            if options.fast:
                for page in pages:
                    publish_quiz(page, build_directory, directory)
            os.chdir(build_directory)
            os.environ.update(TEXINPUTS=str(ROOT / 'latex') + os.pathsep + original_env.get('TEXINPUTS', '') + os.pathsep,
                              TEXMFVAR=str(build_directory / 'texmf-var'), TEXMFCONFIG=str(build_directory / 'texmf-config'),
                              VARTEXFONTS=str(build_directory / 'fonts'))
        for page in pages:
            page.diff_path = None
            try:
                ok = page.write_image(options, get_driver)
                if directory is not None and not options.fast:
                    publish_quiz(page, directory, options.examples_dir)
                results.append(ImageResult(page.page_out, ok, getattr(page, "issue", ""), page.diff_path))
                if progress := getattr(options, "report_progress", None):
                    progress([results[-1]])
            except Exception as error:
                results.append((page.page_out, False, failure_issue(page, error, options)))
                if progress := getattr(options, "report_progress", None):
                    progress([results[-1]])
    except KeyboardInterrupt as error:
        # Preserve results already checked within a multi-image source group.
        # KeyboardInterrupt remains cancellation, rather than an image failure.
        error.webquiz_image_results = results
        raise
    except Exception as error:
        results = [(page.page_out, False, failure_issue(page, error, options)) for page in pages]
    finally:
        try:
            if driver is not None:
                try:
                    driver.quit()
                except Exception:
                    pass  # A crashed browser must not discard completed results.
        finally:
            try:
                servers.close()
            finally:
                os.chdir(previous)
                os.environ.clear()
                os.environ.update(original_env)
                if private_keys is not None:
                    private_keys.cleanup()
                if directory is not None and options.cleaning:
                    shutil.rmtree(directory)
                if build_directory is not None and options.cleaning:
                    shutil.rmtree(build_directory)
    return results


def _run_group_task(task, progress):
    group, options = task
    options = copy.copy(options)
    options.report_progress = progress
    return run_group(group, options)


def collect_groups(groups, options, show):
    """Dispatch source groups without preloading work or private executor APIs."""
    def failed(index, detail):
        show([(page.page_out, False, detail) for page in groups[index]])
    run_tasks(_run_group_task, [(group, options) for group in groups], options.workers,
              lambda index, result: show(result),
              on_progress=lambda index, result: show(result), on_error=failed)


def _main(argv=None):
    parser = make_parser()
    options = parser.parse_args(argv)
    explicit_quiet = options.quiet
    if options.summary:
        options.quiet = True
    options.examples_dir = options.examples_dir.expanduser().resolve()
    if not 0 <= options.threshold <= 100 or not math.isfinite(options.timeout) or options.timeout <= 0 or not math.isfinite(options.scale) or options.scale <= 0 or options.workers < 1:
        parser.error('threshold must be 0..100; timeout, scale and workers must be positive')
    if options.check_only and (options.initialise or options.update or options.force):
        parser.error('--check-only cannot be combined with --initialise, --update or --force')
    if options.no_open and not options.diff:
        parser.error('--no-open requires --diff')
    if options.debugging:
        options.cleaning = False
    try:
        jobs = [page for page in expand_pages(pages, options.examples_dir) if selected_page(page, options.images)]
    except re.error as error:
        parser.error(f'invalid image pattern: {error}')
    if not jobs:
        parser.error('no examples match the requested names; extract the manual examples first')
    if options.list:
        for page in jobs:
            print(page.page_out)
        return 0
    failed = False
    failures = 0
    completed = set()
    def show(results):
        nonlocal failed, failures
        for result in results:
            name, ok, issue = result
            if name in completed:
                continue
            completed.add(name)
            diff_path = getattr(result, 'diff_path', None)
            if diff_path:
                issue += '; comparison saved: ' + diff_path
            if not options.summary or explicit_quiet:
                report_image(name, ok, issue, options.quiet)
            failures += not ok
            failed |= not ok
            if options.diff and not options.no_open and not ok and diff_path:
                try:
                    open_image_diff(diff_path)
                except Exception as error:
                    print(f'Warning: could not open comparison {diff_path}: {error}; open this PNG manually.',
                          file=sys.stderr, flush=True)
    try:
        if any(page.src == "html" and needs_render(page, options) for page in jobs):
            try:
                options.driver_paths = resolve_driver()
            except Exception as error:
                show([(page.page_out, False, f'Chrome driver setup failed: {error}') for page in jobs])
                if options.summary:
                    report_image('Manual images', False, f'{len(jobs)} failures (Chrome driver setup failed)')
                return 1
        collect_groups(group_pages(jobs), options, show)
    except KeyboardInterrupt as error:
        show(getattr(error, 'webquiz_image_results', ()))
        unfinished = len(jobs) - len(completed)
        report_image('Manual images', False,
            f'interrupted: {len(completed)} completed ({failures} failed); {unfinished} unfinished')
        return 130
    if options.summary:
        report_image('Manual images', not failed, f'{failures} of {len(jobs)} failed' if failed else f'all {len(jobs)} passed')
    return 1 if failed else 0


def main(argv=None):
    # Windows console breaks are cancellation during setup as well as dispatch.
    with interrupt_handlers():
        try:
            return _main(argv)
        except KeyboardInterrupt:
            report_image('Manual images', False, 'interrupted before image dispatch completed')
            return 130


if __name__ == '__main__':
    sys.exit(main())
