#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     setup.py | WebQuiz maintainer commands and CTAN packaging
# ------------------------------------------------------------------------------
#     Copyright (C) Andrew Mathas, University of Sydney
#
#     Distributed under the terms of the GNU General Public License (GPL),
#     version 3 or any later version.
#                   https://www.gnu.org/licenses/
#
#     This file is part of the WebQuiz system.
#
#     <andrew.mathas@gmail.com>
# ------------------------------------------------------------------------------
#

"""WebQuiz maintainer commands: docs, images, develop, release, and ctan.

release runs prerelease checks before packaging. ctan packages existing files
without uploading them. Other commands retain the setuptools interface.
Copyright (C) Andrew Mathas, University of Sydney. Distributed under the GPL.
"""

import argparse
import ast
import datetime
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import zipfile
from contextlib import chdir

# PEP 517 executes setup.py without necessarily adding its directory to sys.path.
ROOT = Path(__file__).resolve().parent
DEFAULT_WORKERS = 8
sys.path.insert(0, str(ROOT))
from tools import webquiz_build as docs
from tools import webquiz_assets as assets
from tools.webquiz_process import run_foreground
METADATA_KEYS = {'program', 'version', 'authors', 'author_email', 'email', 'description',
                 'license', 'url', 'copyright', 'release_date'}


class AlphabeticalHelpFormatter(argparse.HelpFormatter):
    """List option descriptions by long name, retaining argparse's usage groups."""

    def add_arguments(self, actions):
        def option_name(action):
            names = [name for name in action.option_strings if name.startswith('--')]
            return (names[0].removeprefix('--') if names else action.dest).casefold()

        super().add_arguments(sorted(actions, key=option_name))


# The CTAN runtime is standalone; Python-package launchers and experiments
# must not enter the upload merely because their filenames share a prefix.
RUNTIME_SCRIPTS = (
    'webquiz.py', 'webquiz_util.py', 'webquiz_xml.py', 'webquiz_makequiz.py',
    'webquiz_templates.py', 'webquiz_layout.py', 'webquiz_record.py', 'webquiz_grading.py',
    'webquiz_config.py', 'webquiz_codec.py', 'webquiz_aes.py', 'webquiz_author.py', 'webquiz_resources.py', 'webquiz_offline.py',
)
STATIC_FILES = (
    ('doc/README.md', 'README.md'),
    ('CHANGES.md', 'CHANGES.md'),
    ('CONTRIBUTORS.md', 'CONTRIBUTORS.md'),
    ('LICENCE', 'LICENCE'),
    ('webquiz/README-scripts', 'scripts/README'),
    ('webquiz/webquiz.dtd', 'scripts/webquiz.dtd'),
    ('webquiz/webquiz.bat', 'scripts/webquiz.bat'),
    ('javascript/webquiz.js', 'scripts/www/javascript/webquiz.js'),
    ('javascript/webquiz.min.js', 'scripts/www/javascript/webquiz.min.js'),
    ('javascript/webquiz.min.js.map', 'scripts/www/javascript/webquiz.min.js.map'),
    ('webquiz/webquiz-math-worker.js', 'scripts/www/javascript/webquiz-math-worker.js'),
    ('doc/examples/README-www-examples', 'scripts/www/README'),
    ('doc/README-doc', 'doc/README'),
    ('doc/examples/README-examples', 'doc/examples/README'),
    ('doc/webquiz.tex', 'doc/webquiz.tex'),
    ('doc/webquiz.pdf', 'doc/webquiz.pdf'),
    ('doc/webquiz.1', 'doc/webquiz.1'),
    ('doc/webquiz-online-manual.pdf', 'doc/webquiz-online-manual.pdf'),
    ('doc/webquiz-online-manual.tex', 'doc/webquiz-online-manual.tex'),
    ('doc/webquiz.languages', 'doc/webquiz.languages'),
    ('doc/webquiz.settings', 'doc/webquiz.settings'),
    ('doc/webquiz.themes', 'doc/webquiz.themes'),
    ('doc/webquiz.usage', 'doc/webquiz.usage'),
) + tuple(('webquiz/' + name, 'scripts/' + name) for name in RUNTIME_SCRIPTS)
FILE_PATTERNS = (
    ('latex/webquiz.cls', 'latex'), ('latex/webquiz.cfg', 'latex'),
    ('latex/webquiz.ini', 'latex'),
    ('latex/webquiz-*.code.tex', 'latex'), ('latex/webquiz-*.lang', 'latex'),
    ('css/webquiz-*.css', 'scripts/www/css'),
    ('doc/examples/*.tex', 'doc/examples'), ('doc/examples/*.png', 'doc/examples'),
    ('doc/examples/*.jpg', 'doc/examples'),
)


def report(status, message, color_text=False, stream=None, *, details=None, single_line=False):
    """Print a compact result; isolate terminal styling on every physical line."""
    stream = sys.stdout if stream is None else stream
    terminal = getattr(stream, "isatty", lambda: False)()
    # Explicit default foreground/background also reset terminals that retain
    # a child's colour after SGR 0. Clear bold/dim before each independent line.
    reset = "\033[0m\033[39m\033[49m" if terminal else ""
    def plain(value):
        value = re.sub(r'\x1b\].*?(?:\x07|\x1b\\|$)', '', str(value), flags=re.DOTALL)
        value = re.sub(r'(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]', '', value)
        value = value.replace('\r\n', '\n').replace('\r', '\n').expandtabs(4)
        return textwrap.dedent(value).strip()

    body = plain(message)
    detail_lines = plain(details).splitlines() if details is not None else None
    width = max(12, shutil.get_terminal_size(fallback=(80, 24)).columns - 1)

    def write(line, style=""):
        print(reset + style + line + reset, file=stream, flush=True)

    if status == "heading":
        bold = "\033[1m" if terminal else ""
        write("")
        for line in textwrap.wrap(body, width=width, break_on_hyphens=False):
            write(line, bold)
        return
    symbol, color = {
        "success": ("✓", "\033[1;38;2;34;139;34m"),
        "failure": ("✗", "\033[1;31m"),
        "warning": ("!", "\033[1;33m"),
        "skip": ("-", "\033[1;33m"),
        "progress": ("…", ""),
    }[status]
    try:
        symbol.encode(getattr(stream, "encoding", None) or "utf-8")
    except (LookupError, UnicodeEncodeError):
        symbol = {"success": "+", "failure": "x", "warning": "!", "skip": "-", "progress": "..."}[status]
    if not terminal:
        color = ""
    prefix = '  ' + symbol + ' '
    if single_line:
        body = textwrap.shorten(' '.join(body.split()), width=width-len(prefix), placeholder='...')
        detail_lines = None
    paragraphs = body.splitlines() or ['']
    if detail_lines is not None:
        inline = body + (': ' + detail_lines[0] if len(detail_lines) == 1 else '')
        if len(detail_lines) == 1 and len(prefix + inline) <= width:
            title, details = inline, []
        else:
            title, details = body, detail_lines
    elif len(paragraphs) == 1 and len(prefix + body) <= width:
        title, details = body, []
    else:
        title, separator, first_detail = paragraphs[0].partition(': ')
        details = ([first_detail] if separator else []) + paragraphs[1:]
        if len(prefix + title) > width:
            # A long free-form diagnostic or filename needs a short heading.
            title = {"success": "Passed", "failure": "Check failed", "warning": "Warning",
                     "skip": "Skipped", "progress": "Working"}[status]
            details = paragraphs
    heading_lines = textwrap.wrap(title, width=width - len(prefix), break_on_hyphens=False) or ['']
    write('  ' + color + symbol + ('' if color_text else reset) + ' ' + heading_lines[0])
    for line in heading_lines[1:]:
        write('    ' + line, color if color_text else '')
    for paragraph in details:
        # Keep child results visually attached to their heading, including when
        # a long filename or diagnostic wraps onto another physical line.
        leading = len(paragraph) - len(paragraph.lstrip())
        indent = ' ' * min(4 + leading, width - 4)
        nested = re.match(r'[✓✗!…+\-]\s+', paragraph.lstrip())
        continuation = indent + ('  ' if nested else '')
        for line in textwrap.wrap(paragraph.strip(), width=width, initial_indent=indent,
                                  subsequent_indent=continuation, break_on_hyphens=False):
            write(line, color if color_text else '')


def read_metadata(directory=ROOT):
    metadata = {}
    for line in (Path(directory) / 'latex/webquiz.ini').read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.lstrip().startswith(('#', '%', ';')):
            continue
        if '=' not in line:
            raise ValueError('invalid ini line: ' + line)
        key, value = line.split('=', 1)
        key = key.strip().lower().replace(' ', '_')
        if key in metadata:
            raise ValueError('duplicate ini key: ' + key)
        metadata[key] = value.strip()
    missing = sorted(key for key in METADATA_KEYS if not metadata.get(key))
    if missing:
        raise ValueError('missing ini keys: ' + ', '.join(missing))
    if metadata['program'] != 'webquiz':
        raise ValueError('ini program must be webquiz')
    return metadata


def release_version(metadata):
    version = metadata['version']
    if not re.fullmatch(r'(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}', version):
        raise ValueError(f'expected a stable X.Y.Z release version, got {version!r}')
    return version


def release_date(metadata):
    value = metadata['release_date']
    value = ' '.join(value.split()[:3])
    for format in ('%d %B %Y', '%Y-%m-%d'):
        try:
            date = datetime.datetime.strptime(value, format).date()
            break
        except ValueError:
            continue
    else:
        raise ValueError('invalid release date: ' + repr(value))
    if date > datetime.date.today():
        raise ValueError('release date is in the future')
    return date


def distribution_files(directory=ROOT):
    """Resolve explicit archive paths; missing globs are errors, not omissions."""
    directory = Path(directory)
    required = ['webquiz/' + name for name in RUNTIME_SCRIPTS]
    required += ['latex/webquiz-ini.code.tex', 'latex/webquiz-english.lang']
    missing = [name for name in required if not (directory / name).is_file()]
    if missing:
        raise FileNotFoundError('missing runtime files: ' + ', '.join(missing))
    files = [(directory / source, 'webquiz/' + target) for source, target in STATIC_FILES]
    for pattern, target in FILE_PATTERNS:
        matches = sorted(path for path in directory.glob(pattern) if path.is_file()
                         and not re.search(r'-(?:good|test|diff)\.png$', path.name)
                         and not re.fullmatch(r'pst2pdf-fig-\d+\.tex', path.name))
        if not matches:
            raise FileNotFoundError('no release files match ' + pattern)
        files.extend((source, f'webquiz/{target}/{source.name}') for source in matches)
    missing = [str(source.relative_to(directory)) for source, _ in files if not source.is_file()]
    if missing:
        raise FileNotFoundError('missing release files: ' + ', '.join(missing))
    empty = [str(source.relative_to(directory)) for source, _ in files if source.stat().st_size == 0]
    if empty:
        raise ValueError('empty release files: ' + ', '.join(empty))
    if len({target for _, target in files}) != len(files):
        raise ValueError('duplicate archive member names')
    return files


def run_tests(directory=ROOT, jobs=None):
    directory = Path(directory)
    jobs = DEFAULT_WORKERS if jobs is None else jobs
    if not any((directory / 'tests').glob('test_*.py')):
        raise ValueError('no tests found')
    with tempfile.TemporaryDirectory(prefix='webquiz-test-report-') as temporary:
        report_path = Path(temporary)/'result.json'
        command = [sys.executable, str(ROOT/'tools/check_tests.py'),
                   '--root', str(directory), '--report', str(report_path)]
        command += ['--jobs', str(jobs)]
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
        with subprocess.Popen(command, cwd=directory, creationflags=creationflags,
                              env={**os.environ, 'PYTHONDONTWRITEBYTECODE':'1'}) as process:
            try:
                returncode = process.wait()
            except KeyboardInterrupt:
                # Keep the temporary report alive while the child stops its
                # owned workers. Also support an interrupt sent only to us.
                previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
                try:
                    if process.poll() is None:
                        try:
                            process.send_signal(signal.CTRL_BREAK_EVENT if os.name == 'nt' else signal.SIGINT)
                        except OSError:
                            pass
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            if os.name == 'nt':
                                taskkill = str(Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32/taskkill.exe')
                                try:
                                    subprocess.run([taskkill, '/PID', str(process.pid), '/T', '/F'],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
                                except (OSError, subprocess.TimeoutExpired):
                                    pass
                            process.terminate()
                            try:
                                process.wait(timeout=1)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                process.wait(timeout=1)
                finally:
                    signal.signal(signal.SIGINT, previous)
                raise
        if returncode in (130, -signal.SIGINT):
            raise KeyboardInterrupt
        if not report_path.is_file():
            raise ValueError('test runner did not produce a result')
        summary = __import__('json').loads(report_path.read_text())
    if summary.get('interrupted'):
        raise KeyboardInterrupt
    if not summary['tests']:
        raise ValueError('no tests discovered')
    if returncode:
        raise ValueError(f"{summary['failures']} failing tests; see groups above")
    return f"{summary['tests']} tests in {summary['groups']} groups; OK"


def run_checked(command, directory=ROOT):
    result = subprocess.run(command, cwd=directory, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise ValueError((result.stdout or '').strip() or f'{command[0]} failed')
    return result.stdout


def check_manual_images(directory=ROOT, jobs=None):
    jobs = DEFAULT_WORKERS if jobs is None else jobs
    command = docs.image_command(Path(directory).resolve(),
        ['--check-only', '--summary', '--workers', str(jobs)])
    try:
        result = run_foreground(command,
            cwd=directory, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except KeyboardInterrupt as error:
        if output := (getattr(error, 'stdout', '') or '').strip():
            report('warning', 'Manual images interrupted', details=output)
        raise
    if result.returncode in (130, -signal.SIGINT):
        raise KeyboardInterrupt
    output = (result.stdout or '').strip()
    summary = re.search(r'(all \d+ passed|\d+ of \d+ failed)', output)
    message = summary[0] if summary else output or 'image check did not produce a result'
    if result.returncode or not summary or not summary[0].startswith('all '):
        raise ValueError(message)
    return message


def check_local_assets(directory=ROOT):
    """Exercise the exact minified bundle on localhost, independently of a tag."""
    directory = Path(directory).resolve()
    detail = assets.validate_assets(directory)
    with tempfile.TemporaryDirectory(prefix='webquiz-local-assets-') as temporary:
        result_path = Path(temporary) / 'result.json'
        command = ['uv', 'run', '--script', str(directory / 'tools/webquiz_cdn.py'),
                   '--local', '--root', str(directory), '--report', str(result_path)]
        result = subprocess.run(command, cwd=directory, text=True, capture_output=True,
                                timeout=180, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        diagnostic = result.stdout + result.stderr
        rows = []
        if result_path.is_file():
            structured = result_path.read_text(encoding='utf-8')
            diagnostic += '\n' + structured
            try:
                rows = __import__('json').loads(structured)['results']
            except (ValueError, KeyError, TypeError):
                pass
        if (result.returncode or not isinstance(rows, list) or not rows
                or not all(isinstance(row, dict) and row.get('passed') is True for row in rows)):
            log = directory / 'tests/.check-test-logs/local-web-assets.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(diagnostic, encoding='utf-8')
            raise ValueError('Local browser check failed; details: tests/.check-test-logs/local-web-assets.log')
    return detail + '; Chrome loading, grading and feedback passed'


def check_browsers(directory=ROOT, jobs=None):
    from tools.check_browsers import run
    jobs = DEFAULT_WORKERS if jobs is None else jobs
    rows = run(directory, jobs=jobs)
    failed = sum(not row['passed'] for row in rows)
    if failed:
        raise ValueError(f'{failed} browser check(s) failed; see details above')
    return str(len(rows)) + ' browser checks passed'


class CdnCheckError(ValueError):
    """Keep concise result rows alongside the full saved CDN diagnostics."""
    def __init__(self, message, results):
        super().__init__(message)
        self.results = results


def check_cdn(directory=ROOT, url=None):
    """Run the online probe, retaining diagnostic details outside the console."""
    directory = Path(directory).resolve()
    with tempfile.TemporaryDirectory(prefix='webquiz-cdn-report-') as temporary:
        result_path = Path(temporary) / 'result.json'
        command = ['uv', 'run', '--script', str(directory / 'tools/webquiz_cdn.py'),
                   '--root', str(directory), '--report', str(result_path)]
        if url is not None:
            command += ['--url', url]
        try:
            result = subprocess.run(command, cwd=directory, text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=300,
                                    env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
            output = ((result.stdout or '') + (result.stderr or '')).strip()
        except (OSError, subprocess.TimeoutExpired) as error:
            result = None
            output = str(error)
        rows = []
        source_url = None
        if result_path.is_file():
            try:
                data = __import__('json').loads(result_path.read_text(encoding='utf-8'))
                rows = data['results']
                source_url = data.get('url')
                if not isinstance(rows, list) or any(not isinstance(row, dict) or
                    not isinstance(row.get('name'), str) or type(row.get('passed')) is not bool or
                    not isinstance(row.get('summary'), str) for row in rows):
                    rows = []
            except (OSError, ValueError, KeyError, TypeError):
                rows = []
    if not rows:
        rows = [dict(name='CDN verification', passed=False, summary='could not complete', detail=output),
                dict(name='CDN browser', passed=False, summary='not run (verification unavailable)', detail='')]
    failed = result is None or result.returncode or any(not row['passed'] for row in rows)
    if failed and all(row['passed'] for row in rows):
        rows.append(dict(name='CDN verification', passed=False, summary='process failed', detail=output))
    if failed:
        log = directory / 'tests/.check-test-logs/published-web-assets.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        detail = '\n\n'.join(row['name'] + ': ' + row.get('detail', row['summary']) for row in rows)
        context = 'CDN base URL: ' + source_url + '\n\n' if isinstance(source_url, str) else ''
        log.write_text(context + detail + '\n\n' + output + '\n', encoding='utf-8')
        raise CdnCheckError('CDN verification failed; details: tests/.check-test-logs/published-web-assets.log', rows)
    return rows


def report_cdn_results(result):
    # Accept a text summary from callers substituting a custom CDN check.
    rows = result if isinstance(result, list) else [dict(name='CDN assets and browser', passed=True, summary=str(result))]
    for row in rows:
        report('success' if row['passed'] else 'failure', row['name'] + ': ' + row['summary'], single_line=True)


def run_cdn_checks(directory=ROOT, url=None):
    try:
        result = check_cdn(directory, url) if url is not None else check_cdn(directory)
    except CdnCheckError as error:
        report_cdn_results(error.results)
        return str(error)
    except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        report_cdn_results([dict(name='CDN verification', passed=False, summary='could not complete'),
                            dict(name='CDN browser', passed=False, summary='not run (verification unavailable)')])
        return str(error)
    report_cdn_results(result)
    return None


def check_dependency_versions(directory=ROOT):
    """Flag newer stable mathematics assets while keeping runtime pins exact."""
    from tools.webquiz_dependencies import check_versions
    return check_versions(directory)


def manual_inputs(directory, name):
    """Local sources shown or read by a manual, including recorder dependencies.

    Keep a conservative fallback for clean checkouts and old PDFs without an
    .fls file. Recorder paths are relative to their recorded PWD, which can be
    an already removed private build directory. System TeX files are excluded:
    their timestamps on another installation do not describe this checkout.
    """
    directory = Path(directory).resolve()
    doc = directory / 'doc'
    sources = {doc / (name + '.tex'), directory / 'latex/webquiz.ini'}
    sources.update(directory.glob('latex/webquiz-*.code.tex'))
    sources.update(directory.glob('latex/webquiz-*.lang'))
    sources.update(directory.glob('latex/webquiz.cls'))
    if name == 'webquiz':
        sources.update(directory.glob('doc/webquiz.*'))
        sources.update(directory.glob('doc/examples/*.tex'))
        sources.update(path for path in directory.glob('doc/examples/*.png')
                       if not re.search(r'-(?:good|test|diff)\.png$', path.name))

    recorded_inputs = set()
    recorder = doc / (name + '.fls')
    if recorder.is_file():
        working = doc
        inputs, outputs = set(), set()
        for line in recorder.read_text(encoding='utf-8', errors='replace').splitlines():
            kind, separator, value = line.partition(' ')
            if not separator or kind not in ('PWD', 'INPUT', 'OUTPUT'):
                continue
            value = value.strip()
            if len(value) > 1 and value[0] == value[-1] == '"':
                value = value[1:-1]
            path = Path(value)
            path = (working / path).resolve() if not path.is_absolute() else path.resolve()
            if kind == 'PWD':
                working = path
            elif path.is_relative_to(directory):
                (inputs if kind == 'INPUT' else outputs).add(path)
        recorded_inputs.update(inputs - outputs)
    ignored = {'.pdf', '.log', '.aux', '.out', '.toc', '.idx', '.ind', '.ilg', '.bak',
               '.dvi', '.fls', '.fdb_latexmk', '.gz', '.ps'}
    fallback = {path for path in sources if path.is_file()
                and path.suffix not in ignored}
    # Recorded source PDFs, images and included text are genuine inputs even
    # when their extension also occurs among generated compiler artifacts.
    return fallback | {path for path in recorded_inputs if path.is_file()
                       and path != doc / (name + '.pdf')}


def check_release_tag(directory, version, online=True):
    """HEAD must be the latest release tag; offline checks skip origin."""
    from tools import webquiz_release as workflow
    return workflow.check_release_tag(directory, version, online=online)


def check_release(directory=ROOT, skip_tests=False, skip_cdn=False, jobs=None):
    """Report failures without changing release files; CDN checks use temporary files."""
    directory = Path(directory).resolve()
    jobs = DEFAULT_WORKERS if jobs is None else jobs
    failures = []
    report('heading', 'Running prerelease checks for WebQuiz')

    def check(label, operation):
        try:
            detail = operation()
        except (ImportError, KeyError, OSError, RuntimeError, ValueError, SyntaxError, subprocess.SubprocessError) as error:
            failures.append(label + ': ' + str(error))
            report('failure', label, details=str(error))
        else:
            report('success', label, details=str(detail) if detail else None)

    def require(condition, message):
        if not condition:
            raise ValueError(message)

    metadata = {}
    def ini():
        metadata.update(read_metadata(directory))
        return 'version ' + metadata['version']
    report('heading','Release metadata')
    check('INI metadata', ini)
    check('Release version', lambda: release_version(metadata) if metadata else
          require(False, 'valid ini metadata is needed'))
    date = None
    def date_check():
        nonlocal date
        require(bool(metadata), 'valid ini metadata is needed')
        date = release_date(metadata)
        return date.isoformat()
    check('Release date', date_check)

    def copyright_check():
        require(date is not None, 'a valid release date is needed')
        years = re.findall(r'\b\d{4}\b', metadata.get('copyright', ''))
        require(bool(years) and int(years[-1]) == date.year,
                'ini copyright end year differs from the release year')
        # The README notices are written by hand, so they are easy to forget.
        stale = [name for name in ('README.md', 'doc/README.md') if (directory / name).is_file()
                 for end in re.findall(r'(?im)^\s*Copyright \(C\) \d{4}-(\d{4})\b',
                                       (directory / name).read_text(encoding='utf-8'))
                 if int(end) != date.year]
        require(not stale, f'copyright end year in {", ".join(stale)} differs from the release year {date.year}')
    check('Copyright year', copyright_check)

    def changelog():
        require(bool(metadata), 'valid ini metadata is needed')
        source = (directory / 'CHANGES.md').read_text(encoding='utf-8')
        match = re.search(r'(?im)^##\s+Version\s+(\d+\.\d+(?:\.\d+)?(?:-[\w.]+)?)\s*:?\s*$', source)
        require(match is not None, 'no version heading found')
        version = match.group(1)
        if version.count('.') == 1:
            version += '.0'
        require(version == metadata['version'], 'first changelog version is ' + version +
                ', expected ' + metadata['version'])
    check('Changelog', changelog)

    def python_metadata():
        # Python 3.11+ ships tomllib. On older Python use the build environment's tomli.
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib
        project = tomllib.loads((directory / 'pyproject.toml').read_text(encoding='utf-8'))['project']
        require(project.get('version') == metadata.get('version'), 'pyproject version differs from ini')
        require('requires-python' in project and 'requires-pythonb' not in project,
                'pyproject must declare requires-python')
        require('license' in project and 'licence' not in project, 'pyproject must declare license')
        script = project.get('scripts', {}).get('webquiz', '')
        module, separator, function = script.partition(':')
        target = directory.joinpath(*module.split('.')).with_suffix('.py')
        require(bool(separator) and target.is_file(), 'console entry point does not exist: ' + script)
        tree = ast.parse(target.read_text(encoding='utf-8'))
        require(any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function
                    for node in tree.body), 'console entry point function does not exist: ' + script)
    check('Python package metadata', python_metadata)

    def git_check():
        output = run_checked(['git', 'status', '--porcelain', '--untracked-files=all'], directory)
        changes = output.splitlines()
        require(not changes, f'{len(changes)} uncommitted file' + ('s' if len(changes) != 1 else ''))
    def tag_check():
        require(bool(metadata), 'valid ini metadata is needed')
        return check_release_tag(directory, metadata['version'], online=not skip_cdn)
    check('Git working tree', git_check)
    check('Release tag', tag_check)
    report('heading','Package and source checks')
    check('Package files', lambda: f'{len(distribution_files(directory))} files')

    def python_syntax():
        sources = [directory / 'setup.py']
        sources.extend(sorted((directory / 'tools').glob('*.py')))
        sources.extend(sorted((directory / 'webquiz').glob('*.py')))
        for path in sources:
            ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        return f'{len(sources)} files'
    check('Python syntax', python_syntax)
    check('JavaScript syntax', lambda: run_checked(['node', '--check', 'javascript/webquiz.js'], directory))

    check('CSS themes', lambda: docs.validate_themes(directory))
    check('Minified JavaScript and browser', lambda: check_local_assets(directory))

    def generated_sources():
        doc = directory / 'doc'
        stale = [name for name, expected in docs.expected_sources(directory).items()
                 if not (doc / name).is_file() or (doc / name).read_text(encoding='utf-8') != expected]
        require(not stale, 'generated files need rebuilding (' + ', '.join(stale) +
                '); run ./check_release --generated')
        require(docs.badges(directory) in (directory / 'README.md').read_text(encoding='utf-8'),
                'README.md badges are stale; run python3 setup.py docs --readme')
    report('heading', 'Browser integration')
    check('Browser suite', lambda: check_browsers(directory, jobs=jobs))
    report('heading','Documentation and screenshots')
    check('Generated documentation', generated_sources)
    def manual(name):
        pdf = directory / 'doc' / (name + '.pdf')
        before = pdf.stat()
        sources = manual_inputs(directory, name)
        stale = any(path.stat().st_mtime_ns > before.st_mtime_ns for path in sources)
        require(not stale, 'PDF needs rebuilding; run ./check_release --manual')
        output = run_checked(['pdfinfo', str(pdf)], directory)
        fields = dict(line.split(':', 1) for line in output.splitlines() if ':' in line)
        require(int(fields.get('Pages', '0')) > 0, 'PDF has no pages')
        require('webquiz' in fields.get('Title', '').lower(), 'PDF title does not identify WebQuiz')
        after = pdf.stat()
        require((before.st_mtime_ns, before.st_size, before.st_ino) ==
                (after.st_mtime_ns, after.st_size, after.st_ino), 'PDF changed during validation')
        log = pdf.with_suffix('.log')
        require(log.stat().st_mtime_ns >= max(p.stat().st_mtime_ns for p in sources),
                'LaTeX log is older than its inputs; rebuild the manual')
        diagnostics = docs.latex_diagnostics(log)
        require(not diagnostics, 'unresolved LaTeX diagnostics:\n' + '\n'.join(diagnostics[:10]))
        return fields.get('Pages', '').strip() + ' pages'
    for name in ('webquiz-online-manual', 'webquiz'):
        check('Manual ' + name, lambda name=name: manual(name))
    check('Manual images', lambda: check_manual_images(directory, jobs=jobs))
    report('heading','Published web assets')
    if skip_cdn:
        report('skip', 'CDN check skipped (--skip-cdn)')
    else:
        if error := run_cdn_checks(directory):
            failures.append('Published CDN assets and browser: ' + error)

    report('heading', 'Dependency versions')
    if skip_cdn:
        report('skip', 'Online dependency version check skipped (--skip-cdn)')
    else:
        check('Pinned mathematics libraries', lambda: check_dependency_versions(directory))


    if skip_tests:
        report('skip', 'Test suite skipped (--skip-tests)')
    else:
        check('Test suite', lambda: run_tests(directory, **({'jobs': jobs} if jobs is not None else {})))
    return failures


def build_ctan_package(directory=ROOT, minify=False):
    """Build the ZIP and ctanupload configuration atomically; never upload."""
    directory = Path(directory).resolve()
    metadata = read_metadata(directory)
    version = metadata['version']
    if not re.fullmatch(r'\d+(?:\.\d+){1,2}(?:-[A-Za-z0-9.]+)?', version):
        raise ValueError('unsafe version in archive filename: ' + repr(version))
    if minify:
        assets.build_assets(directory)
    files = distribution_files(directory)
    archive_name = f'webquiz-{version}.zip'
    with tempfile.TemporaryDirectory(prefix='.ctan-', dir=directory) as temporary:
        temporary = Path(temporary)
        archive = temporary / archive_name
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as package:
            entries = [*files, (None, 'webquiz/scripts/webquiz')]
            for source, target in sorted(entries, key=lambda entry: entry[1]):
                if source is None:
                    link = zipfile.ZipInfo(target)
                    link.create_system = 3
                    link.external_attr = (stat.S_IFLNK | 0o755) << 16
                    package.writestr(link, 'webquiz.py')
                    continue
                before = source.stat()
                package.write(source, target)
                after = source.stat()
                if (before.st_mtime_ns, before.st_size, before.st_ino) != (after.st_mtime_ns, after.st_size, after.st_ino):
                    raise OSError(f'{source} changed while packaging; wait for its writer to finish')
        with zipfile.ZipFile(archive) as package:
            if package.testzip() is not None:
                raise ValueError('ZIP integrity check failed')
        configuration = temporary / 'webquiz.ctan'
        values = dict(contribution='webquiz', version=version, name=metadata['authors'],
                      email=metadata['email'], summary=metadata['description'],
                      directory='/macros/latex/contrib/webquiz', announce=metadata['description'],
                      notes='See README.md in webquiz', license='free', freeversion='gpl', file=archive_name)
        configuration.write_text(''.join(f'{key}={value}\n' for key, value in values.items()), encoding='utf-8')
        archive.replace(directory / archive_name)
        configuration.replace(directory / configuration.name)
    report('success', f'Created {archive_name} and webquiz.ctan')
    print('To upload, run: ctanupload -F webquiz.ctan')
    return directory / archive_name


def release(directory=ROOT, check_only=False, force=False, skip_tests=False, minify=False, skip_cdn=False, jobs=None):
    if not check_only:
        assets.build_assets(directory)
    failures = check_release(directory, skip_tests=skip_tests, skip_cdn=skip_cdn,
                             **({'jobs': jobs} if jobs is not None else {}))
    report('heading', 'Test outcome')
    report('failure' if failures else 'success',
           f'{len(failures)} release check(s) failed.' if failures else 'All release checks passed.',
           color_text=not failures)
    if check_only:
        return not failures
    if failures and not force:
        report('failure', 'Archive not created. Resolve the failures or use --force.')
        return False
    if failures:
        report('warning', 'Building despite failed checks (--force).')
    build_ctan_package(directory, minify=minify)
    return True


def install_link(source, destination, ask=input):
    """Repeated setup is harmless; replacing a file retains a unique backup."""
    source, destination = Path(source).resolve(), Path(destination).expanduser().absolute()
    if not source.exists():
        raise FileNotFoundError(source)
    if destination.is_symlink() and destination.resolve() == source:
        report('success', 'Link already installed: ' + str(destination))
        return
    if os.path.lexists(destination):
        reply = ask(f'{destination} exists. Back it up and replace it with a link? [y/N] ')
        if reply.strip().lower() not in ('y', 'yes'):
            report('skip', str(destination))
            return
        backup = destination.with_name(destination.name + '-orig')
        number = 2
        while os.path.lexists(backup):
            backup = destination.with_name(destination.name + f'-orig-{number}')
            number += 1
        destination.rename(backup)
    else:
        backup = None
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.symlink_to(source, target_is_directory=source.is_dir())
    except OSError:
        if backup is not None:
            backup.rename(destination)
        raise
    report('success', f'{destination} -> {source}')


def develop(directory=ROOT, texmf=None, bindir=None, web_dir=None):
    directory = Path(directory).resolve()
    if texmf is None:
        texmf = run_checked(['kpsewhich', '-var-value=TEXMFHOME'], directory).strip()
        if not texmf:
            raise ValueError('kpsewhich did not return TEXMFHOME; use --texmf')
    texmf = Path(texmf).expanduser().resolve()
    if bindir is None:
        default = str(Path.home() / 'bin')
        bindir = input(f'Directory for the webquiz executable [{default}]: ').strip() or default
    install_link(directory / 'latex', texmf / 'tex/latex/webquiz')
    install_link(directory / 'doc', texmf / 'doc/latex/webquiz')
    install_link(directory / 'webquiz/webquiz.py', Path(bindir) / 'webquiz')
    if web_dir:
        install_link(directory, web_dir)
    run_checked(['mktexlsr', str(texmf)], directory)
    print('For local assets, set webquiz-url with webquiz --edit-settings.\n'
          'Build themes with ./check_release --themes and manuals with ./check_release --manual.\n'
          'Use ./check_release docs --help for individual documentation builds.')


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    command = argv[0] if argv else ''
    if command == 'docs':
        return docs.main(argv[1:], root=ROOT)
    if command == 'images':
        return docs.build_images(ROOT, argv[1:])
    if command in ('release', 'ctan', 'develop'):
        parser = argparse.ArgumentParser(prog='check_release' if command == 'release' else f'{Path(__file__).name} {command}',
                                         description=__doc__, allow_abbrev=True,
                                         formatter_class=AlphabeticalHelpFormatter)
        if command == 'develop':
            parser.add_argument('--texmf', type=Path, help='TeX tree (default: TEXMFHOME)')
            parser.add_argument('--bindir', type=Path, help='directory for the executable link')
            parser.add_argument('--web-dir', type=Path, help='optional link to this checkout on a local web server')
        else:
            parser.add_argument('--minify', action='store_true', help='build webquiz.min.js and its source map (release builds do this automatically)')
            if command == 'release':
                parser.add_argument('-c', '--check-only', action='store_true', help='run checks without changing release files')
                parser.add_argument('-f', '--force', action='store_true', help='package despite failed checks')
                parser.add_argument('-s', '--skip-tests', action='store_true')
                parser.add_argument('--check-cdn', action='store_true', help='only verify published assets and run a Chrome quiz check; do not package')
                parser.add_argument('--check-dependencies', action='store_true', help='only check exact MathJax, font and mathjs pins against the latest stable upstream releases')
                parser.add_argument('--cdn-url', metavar='URL', help='preview assets from this URL (requires --check-cdn; accepts a commit URL)')
                parser.add_argument('--skip-cdn', action='store_true', help='skip online checks for an offline --check-only run')
                parser.add_argument('-m', '--manual', action='store_true',
                                    help='rebuild generated sources, themes, images and both manuals')
                parser.add_argument('-p', '--pdf', action='store_true',
                                    help='build only the main PDF with existing supporting files')
                parser.add_argument('-g', '--generated', action='store_true', help='regenerate README, man page, lists, usage and default settings')
                parser.add_argument('-t', '--themes', action='store_true', help='rebuild CSS themes and example sources')
                parser.add_argument('-b', dest='themes', action='store_true', help=argparse.SUPPRESS)
                image_modes = parser.add_mutually_exclusive_group()
                image_modes.add_argument('-i', '--images', action='store_true', help='rebuild and compare selected manual screenshots (default: all; includes differences)')
                image_modes.add_argument('--check-images', action='store_true', help='compare cached screenshots without rebuilding or capturing')
                image_modes.add_argument('--list-images', action='store_true', help='list selected screenshot names without rebuilding or comparing')
                image_updates = parser.add_mutually_exclusive_group()
                image_updates.add_argument('-u', '--update-images', dest='update', action='store_true', help='accept selected renderings as reference images (implies --images)')
                image_updates.add_argument('--initialise-images', dest='initialise', action='store_true', help='create missing reference images, retaining existing ones (implies --images)')
                parser.add_argument('-d', '--diff-images', dest='diff', action='store_true', help='check images and open changed comparisons; reuse fresh captures (implies --images)')
                parser.add_argument('--no-open', action='store_true', help='save comparison PNGs without opening a viewer')
                parser.add_argument('--image-workers', type=int, metavar='N',
                                    help='override the shared worker count for images (requires an image action or --manual)')
                parser.add_argument('image_patterns', nargs='*', metavar='IMAGE', help='image output names or patterns for the selected image mode')
                parser.add_argument('--browsers', action='store_true', help='run the real-browser regression group')
                parser.add_argument('--tests', action='store_true', help='run the test suite (with --manual, rebuild first)')
                parser.add_argument('-w', '--workers', dest='jobs', type=int, default=DEFAULT_WORKERS, metavar='N',
                                    help='parallel workers for images and all regression and real-browser checks (default: 8; 1 runs serially)')
                parser.add_argument('-j', '--jobs', dest='jobs', type=int, metavar='N', default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        options = parser.parse_args(argv[1:])
        maintenance_failed = False
        test_summary = None
        try:
            if command == 'develop':
                develop(texmf=options.texmf, bindir=options.bindir, web_dir=options.web_dir)
            elif command == 'ctan':
                assets.build_assets(ROOT)
                build_ctan_package()
            else:
                if (options.update or options.initialise) and (options.check_images or options.list_images):
                    parser.error('--update-images and --initialise-images cannot be combined with --check-images or --list-images')
                if options.update or options.initialise:
                    options.images = True
                if options.diff and not (options.check_images or options.list_images):
                    options.images = True
                image_mode = options.images or options.check_images or options.list_images
                maintenance = any((options.manual, options.pdf, options.generated, options.themes,
                                   options.tests, image_mode, options.browsers, options.minify))
                if options.image_patterns and not image_mode:
                    parser.error('image names or patterns require --images, --check-images or --list-images')
                if options.diff and options.list_images:
                    parser.error('--diff-images cannot be combined with --list-images')
                if options.no_open and not (options.manual or options.images or options.check_images):
                    parser.error('--no-open requires an image action or --manual')
                if options.image_workers is not None:
                    if options.image_workers < 1:
                        parser.error('--image-workers must be at least 1')
                    if not (options.manual or options.images or options.check_images):
                        parser.error('--image-workers requires an image action or --manual')
                image_workers = options.image_workers if options.image_workers is not None else options.jobs
                if options.manual and (options.image_patterns or options.update or options.initialise or
                                       options.check_images or options.list_images):
                    parser.error('filtered, updated, cached or listed images cannot be combined with --manual; run the image action separately')
                test_options = {'jobs': options.jobs}
                if options.jobs < 1:
                    parser.error('--workers must be at least 1')
                if options.minify and any((options.manual, options.pdf, options.generated, options.themes, image_mode)):
                    parser.error('--minify can be combined with --tests or --browsers; run other maintenance builds separately')
                if options.cdn_url is not None and not options.check_cdn:
                    parser.error('--cdn-url requires --check-cdn')
                if options.skip_cdn and not options.check_only:
                    parser.error('--skip-cdn requires --check-only; releases normally verify their published assets')
                if options.check_cdn:
                    if any((options.manual, options.pdf, options.generated, options.themes, options.tests,
                            image_mode, options.browsers, options.check_only, options.force, options.skip_tests,
                            options.minify, options.skip_cdn, options.check_dependencies)):
                        parser.error('--check-cdn cannot be combined with other release actions')
                    report('heading', 'Published web assets')
                    error = run_cdn_checks(ROOT, options.cdn_url)
                    report('heading', 'Test outcome')
                    report('failure' if error else 'success', 'CDN checks failed.' if error else 'All CDN checks passed.')
                    return 1 if error else 0
                if options.check_dependencies:
                    if any((options.manual, options.pdf, options.generated, options.themes, options.tests,
                            image_mode, options.browsers, options.check_only, options.force, options.skip_tests,
                            options.minify, options.skip_cdn)):
                        parser.error('--check-dependencies cannot be combined with other release actions')
                    report('heading', 'Dependency versions')
                    report('success', 'Pinned mathematics libraries', details=check_dependency_versions(ROOT))
                    return 0
                if maintenance and (options.check_only or options.force or options.skip_tests or options.skip_cdn):
                    parser.error('maintenance builds cannot be combined with release-check or packaging options')
                if options.minify:
                    report('success', 'JavaScript assets rebuilt', details=assets.build_assets(ROOT))
                if options.manual:
                    image_options = {}
                    if options.diff and not options.no_open:
                        image_options['show_diffs'] = True
                    image_options['image_workers'] = image_workers
                    manual_status = docs.main(['--all', '--quiet'], root=ROOT, **image_options)
                    if manual_status in (130, -2):
                        return 130
                    maintenance_failed = bool(manual_status)
                    report('failure' if maintenance_failed else 'success',
                           'Documentation build failed.' if maintenance_failed else 'Documentation rebuilt.')
                else:
                    if options.generated:
                        docs.generate_sources(ROOT)
                        report('success', 'Generated documentation rebuilt.')
                    if options.themes:
                        docs.build_themes(ROOT)
                        report('success', 'Themes rebuilt.')
                    if image_mode:
                        if options.images:
                            if options.diff:
                                report('progress', 'Checking manual images\nFresh captures are reused; stale examples will be rebuilt.')
                                image_arguments = ['--diff', '--quiet', '--summary']
                            else:
                                report('progress', 'Rebuilding manual images\nTeX builds and parallel browser captures may take a few minutes…')
                                image_arguments = ['--force', '--diff', '--quiet', '--summary']
                            if not options.diff or options.no_open:
                                image_arguments.append('--no-open')
                            if options.update:
                                image_arguments.append('--update')
                            elif options.initialise:
                                image_arguments.append('--initialise')
                        elif options.check_images:
                            image_arguments = ['--check-only']
                            if options.diff:
                                image_arguments.append('--diff')
                            image_arguments.extend(['--quiet', '--summary'])
                            if options.diff and options.no_open:
                                image_arguments.append('--no-open')
                        else:
                            image_arguments = ['--list']
                        if not options.list_images:
                            image_arguments += ['--workers', str(image_workers)]
                        if options.image_patterns:
                            image_arguments += ['--', *options.image_patterns]
                        result = docs.build_images(ROOT, image_arguments)
                        if result in (130, -2):
                            return 130
                        maintenance_failed |= bool(result)
                    if options.pdf:
                        docs.build_pdf(ROOT)
                        report('success', 'Main manual PDF rebuilt.')
                if options.browsers:
                    report('heading', 'Browser integration')
                    check_browsers(ROOT, jobs=options.jobs)
                if options.tests:
                    test_summary = run_tests(**test_options)
                if not maintenance:
                    return 0 if release(check_only=options.check_only, force=options.force,
                                        skip_tests=options.skip_tests, minify=options.minify,
                                        skip_cdn=options.skip_cdn, **test_options) else 1
        except KeyboardInterrupt:
            report('heading', 'Test outcome')
            report('warning', 'Interrupted; remaining checks were not run.')
            return 130
        except (ImportError, OSError, ValueError, RuntimeError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
            if command == 'release' and any((options.manual, options.pdf, options.generated, options.themes, options.tests,
                                           options.images, options.check_images, options.list_images, options.browsers,
                                           options.check_cdn, options.check_dependencies, options.minify)):
                report('heading', 'Test outcome')
            report('failure', f'{command} failed: {error}')
            return 1
        if command == 'release':
            report('heading', 'Test outcome')
            if test_summary:
                report('success', 'Test suite: ' + test_summary)
            report('failure' if maintenance_failed else 'success',
                   'Some checks failed.' if maintenance_failed else 'All selected checks passed.',
                   color_text=not maintenance_failed)
        return 1 if maintenance_failed else 0
    # setuptools is needed only for legacy Python package-building commands.
    from setuptools import setup, find_packages
    metadata = read_metadata()
    # Wheel manifests require paths relative to the project. Resolve them
    # from this checkout even when setup.py was invoked from another folder.
    with chdir(ROOT):
        setup(name=metadata['program'], version=metadata['version'],
              description=metadata['description'], long_description=(ROOT / 'README.md').read_text(encoding='utf-8'),
              long_description_content_type='text/markdown', author=metadata['authors'],
              author_email=metadata['author_email'],
              maintainer=metadata.get('name') or metadata['authors'], maintainer_email=metadata['email'],
              url=metadata['url'], license=metadata['license'],
              packages=find_packages(exclude=('tools', 'tools.*')), package_dir={'': '.'},
              include_package_data=True, python_requires='>=3.12')
    return 0


if __name__ == '__main__':
    sys.exit(main())
