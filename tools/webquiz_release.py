#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     WebQuiz | Coordinate checked releases and immutable publication
#     Copyright (C) Andrew Mathas, University of Sydney
#     Distributed under the GNU General Public License (GPL), version 3 or later.
#     https://www.gnu.org/licenses/
#     This file is part of the WebQuiz system.
#     <Andrew.Mathas@sydney.edu.au>
# ------------------------------------------------------------------------------
"""Prepare, validate, commit and publish a release; never upload to CTAN."""
import datetime
import hashlib
from pathlib import Path
import re
import subprocess
import tomllib

from tools import webquiz_assets as assets
from tools import webquiz_build as docs


def git(root, *arguments, allowed=(0,)):
    result = subprocess.run(['git', *arguments], cwd=root, capture_output=True,
                            text=True, errors='replace', timeout=120)
    if result.returncode not in allowed:
        raise RuntimeError('git ' + arguments[0] + ' failed:\n' +
                           (result.stderr or result.stdout).strip())
    return result


def changed_paths(root):
    tracked = git(root, 'diff', '--name-only', '-z', 'HEAD', '--').stdout
    untracked = git(root, 'ls-files', '--others', '--exclude-standard', '-z').stdout
    return sorted(set(filter(None, (tracked + untracked).split('\0'))))


def generated_path(name):
    """Only release metadata and documented build products may be committed."""
    if name in {'latex/webquiz.ini', 'pyproject.toml', 'README.md', 'doc/README.md',
                'doc/webquiz.1', 'doc/webquiz.languages', 'doc/webquiz.themes',
                'doc/webquiz.settings', 'doc/webquiz.usage', 'doc/webquiz.pdf',
                'doc/webquiz-online-manual.pdf', 'javascript/webquiz.min.js',
                'javascript/webquiz.min.js.map'}:
        return True
    return bool(re.fullmatch(r'css/webquiz-[^/]+\.css', name) or
                (re.fullmatch(r'doc/examples/[^/]+\.(?:tex|png)', name) and
                 not re.search(r'-(?:good|test|diff)\.png$', name)))


def source_snapshot(root):
    paths = git(root, 'ls-files', '-z').stdout.split('\0')
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in paths if name and not generated_path(name)}


def release_version(current, requested=None):
    match = re.fullmatch(r'((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))(?:-[A-Za-z0-9.]+)?', current)
    if not match:
        raise ValueError('Invalid current version: ' + repr(current))
    version = requested if requested is not None else match[1]
    if not re.fullmatch(r'(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)', version):
        raise ValueError('--release-version must be a stable X.Y.Z version')
    if tuple(map(int, version.split('.'))) < tuple(map(int, match[1].split('.'))):
        raise ValueError('The release version cannot precede the checkout version')
    return version


def metadata_updates(root, version):
    """Validate both edits before writing either file, preserving formatting."""
    ini = root / 'latex/webquiz.ini'
    project = root / 'pyproject.toml'
    source = ini.read_text(encoding='utf-8')
    values = docs.metadata(root)
    now = datetime.datetime.now().astimezone()
    copyright = values['copyright']
    years = list(re.finditer(r'\b\d{4}\b', copyright))
    if not years:
        raise ValueError('The INI copyright needs a year')
    last = years[-1]
    copyright = copyright[:last.start()] + str(now.year) + copyright[last.end():]
    for key, value in {'version': version, 'release[ _-]date': f'{now.day} {now:%B %Y %Z}',
                       'copyright': copyright}.items():
        source, count = re.subn(r'(?m)^([ \t]*' + key + r'[ \t]*=[ \t]*)[^\r\n]*',
                               lambda match: match[1] + value, source)
        if count != 1:
            raise ValueError('Expected exactly one INI setting: ' + key)
    text = project.read_text(encoding='utf-8')
    tomllib.loads(text)['project']['version']
    # Restrict the substitution to [project], not similarly named tool settings.
    section = re.search(r'(?m)^\[project\][ \t]*(?:#[^\n]*)?\r?\n', text)
    if not section:
        raise ValueError('pyproject.toml needs a [project] section')
    following = re.search(r'(?m)^\[', text[section.end():])
    end = section.end() + following.start() if following else len(text)
    body, count = re.subn(r'(?m)^([ \t]*version[ \t]*=[ \t]*)([\"\x27])[^\"\x27\r\n]*\2',
                         lambda match: match[1] + match[2] + version + match[2],
                         text[section.end():end])
    if count != 1:
        raise ValueError('pyproject.toml needs exactly one literal project version')
    text = text[:section.end()] + body + text[end:]
    if tomllib.loads(text)['project']['version'] != version:
        raise ValueError('Could not update the Python package version')
    return {ini: source, project: text}


def publish(root, *, checks, cdn_checks, package, report, version=None,
            message=None, jobs=None, dry_run=False):
    root = Path(root).resolve()
    current = docs.metadata(root)['version']
    version = release_version(current, version)
    tag = 'v' + version
    message = message if message is not None else 'Release WebQuiz ' + version
    if not message.strip():
        raise ValueError('The release message must not be empty')
    branch = git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', allowed=(0, 1)).stdout.strip()
    if not branch:
        raise ValueError('Check out the branch to publish; HEAD is detached')
    head = git(root, 'rev-parse', 'HEAD').stdout.strip()
    report('heading', 'WebQuiz release ' + version)
    report('success', f'Release target: origin/{branch}, tag {tag}')
    if dry_run:
        for title, detail in (
                ('Prepare release metadata', f'{current} becomes {version}; refresh the release date'),
                ('Rebuild release files', 'Minified JavaScript, documentation, themes, screenshots and manuals'),
                ('Run local checks', 'All release checks and regression tests'),
                ('Commit and tag', 'Commit generated files and create an annotated tag'),
                ('Publish branch and tag', 'One atomic push to origin; no force'),
                ('Verify CDN and package', 'Check published assets and browser; build the CTAN ZIP')):
            report('progress', title, details=detail)
        if changes := changed_paths(root):
            report('warning', f'{len(changes)} uncommitted files must be committed or removed before releasing')
        return 'Release plan only; no files or remote refs changed.'

    if changes := changed_paths(root):
        raise ValueError(f'Commit or remove {len(changes)} uncommitted files before --release; '
                         'the workflow starts from a clean checkout')
    if git(root, 'show-ref', '--verify', '--quiet', 'refs/tags/' + tag, allowed=(0, 1)).returncode == 0:
        raise ValueError(tag + ' already exists locally; release tags are never overwritten')
    if git(root, 'ls-remote', '--refs', 'origin', 'refs/tags/' + tag).stdout.strip():
        raise ValueError(tag + ' already exists on origin; release tags are never overwritten')
    git(root, 'var', 'GIT_AUTHOR_IDENT')
    git(root, 'var', 'GIT_COMMITTER_IDENT')
    updates = metadata_updates(root, version)
    before = source_snapshot(root)
    committed = False
    tagged = False
    pushed = False

    def unchanged_source():
        if (git(root, 'rev-parse', 'HEAD').stdout.strip() != head or
                git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', allowed=(0, 1)).stdout.strip() != branch):
            raise RuntimeError('The checkout branch or HEAD changed during the release')
        if source_snapshot(root) != before:
            raise RuntimeError('Author source files changed during the release; review them before retrying')
        unexpected = [name for name in changed_paths(root) if not generated_path(name)]
        if unexpected:
            raise RuntimeError(f'{len(unexpected)} unexpected changed files; nothing will be published')
        if any(path.read_text(encoding='utf-8') != text for path, text in updates.items()):
            raise RuntimeError('Release metadata changed during the build')

    try:
        for path, text in updates.items():
            docs.atomic_write(path, text)
        report('success', 'Release metadata prepared')
        report('success', 'JavaScript release assets', details=assets.build_assets(root))
        report('progress', 'Rebuilding manuals and screenshots',
               details='TeX builds and browser captures may take a few minutes…')
        if docs.main(['--all', '--quiet'], root=root):
            raise RuntimeError('Documentation or screenshot build failed; review image differences before accepting references')
        unchanged_source()
        if checks(root, skip_cdn=True, skip_git=True, **({'jobs': jobs} if jobs is not None else {})):
            raise RuntimeError('Local release checks failed')
        unchanged_source()
        changes = changed_paths(root)
        if changes:
            git(root, 'add', '--', *changes)
            git(root, 'commit', '-m', message)
            committed = True
            head = git(root, 'rev-parse', 'HEAD').stdout.strip()
        unchanged_source()
        if changed_paths(root):
            raise RuntimeError('The checkout changed after committing; nothing will be published')
        git(root, 'tag', '-a', tag, '-m', message)
        tagged = True
        report('success', 'Release commit and annotated tag ready')
        report('progress', f'Publishing origin/{branch} and {tag}')
        git(root, 'push', '--atomic', 'origin', head + ':refs/heads/' + branch,
            'refs/tags/' + tag + ':refs/tags/' + tag)
        pushed = True
        report('success', 'Release branch and tag published')
        if cdn_checks(root):
            raise RuntimeError('CDN verification failed; allow time for the new tag to become available, '
                               'then rerun ./check_release to verify and package the published release')
        unchanged_source()
        if changed_paths(root):
            raise RuntimeError('The checkout changed after publication; do not package modified files')
        archive = package(root)
        return f'Release {tag} published; {Path(archive).name} created. No CTAN upload performed.'
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        if pushed:
            state = f'{tag} has been published and is unchanged. '
        elif tagged:
            state = f'The local commit and {tag} are retained. No forced push was attempted; '
        elif committed:
            state = 'The local release commit is retained; '
        else:
            state = 'No release commit or tag was published. Generated files remain for review; '
        raise RuntimeError(state + str(error)) from error
