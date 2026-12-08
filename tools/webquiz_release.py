#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     WebQuiz | Coordinate checked releases and immutable publication
#     Copyright (C) Andrew Mathas, University of Sydney
#     Distributed under the GNU General Public License (GPL), version 3 or later.
#     https://www.gnu.org/licenses/
#     This file is part of the WebQuiz system.
#     <Andrew.Mathas@sydney.edu.au>
# ------------------------------------------------------------------------------
"""Prepare releases with GitBump, validate and publish; never upload to CTAN."""
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib

from tools import webquiz_assets as assets
from tools import webquiz_build as docs

BUMP_FLAGS = {'minor': '-m', 'major': '-M', 'patch': '-p'}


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
        raise ValueError('The release version must be a stable X.Y.Z version')
    if tuple(map(int, version.split('.'))) < tuple(map(int, match[1].split('.'))):
        raise ValueError('The release version cannot precede the checkout version')
    return version


def bump_command(level=None, message=None, *, debug=False):
    level = 'patch' if level is None else level
    if level not in BUMP_FLAGS:
        raise ValueError('Unknown release level: ' + str(level))
    command = ['bump', BUMP_FLAGS[level], '--inifile', 'latex/webquiz.ini']
    if debug:
        command.append('--debug')
    if message is not None:
        if not message.strip():
            raise ValueError('The release message must not be empty')
        command += ['--', message]
    return command


def preview_bump(root, level, message):
    """GitBump is authoritative for version rules, including prereleases."""
    output = git(root, *bump_command(level, message, debug=True)).stdout
    match = re.search(r'(?m)^Git tag\s*=\s*v(\S+)\s*$', output)
    if not match:
        raise ValueError('Could not read the release tag from git bump --debug')
    return release_version(docs.metadata(root)['version'], match[1])


def project_metadata(root, version):
    """Keep Python metadata in sync, including files without GitBump markers."""
    text = (root / 'pyproject.toml').read_text(encoding='utf-8')
    tomllib.loads(text)['project']['version']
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
    return text


def restore_ini_comments(original, values):
    """Retain the public header and formatting around GitBump's new values."""
    def replace(match):
        key = match[1].split('=', 1)[0].strip().replace(' ', '_')
        if key not in values:
            raise ValueError('GitBump removed an INI setting: ' + key)
        return match[1] + values[key]
    return re.sub(r'(?m)^([ \t]*[^#%;\s][^=\r\n]*=[ \t]*)[^\r\n]*', replace, original)


def tag_message(root, tag):
    reference = 'refs/tags/' + tag
    if git(root, 'cat-file', '-t', reference).stdout.strip() != 'tag':
        raise ValueError('The release needs an annotated tag: ' + tag)
    body = git(root, 'cat-file', 'tag', reference).stdout.split('\n\n', 1)[1]
    signature = git(root, 'for-each-ref', '--format=%(contents:signature)', reference).stdout.strip()
    if signature:
        if not body.rstrip('\n').endswith(signature):
            raise ValueError('Could not separate the tag annotation from its signature')
        body = body.rstrip('\n')[:-len(signature)]
    return body, bool(signature)


def retag(root, tag, head, annotation, signed):
    # Recreate only our unpublished local tag. Re-sign signed tags; never copy
    # a signature from an earlier commit onto a different tag object.
    with tempfile.TemporaryDirectory(prefix='webquiz-tag-message-') as directory:
        path = Path(directory) / 'message'
        path.write_text(annotation, encoding='utf-8')
        command = ['tag', '--force', '--annotate', '--cleanup=verbatim', '--file', str(path)]
        if signed:
            command.append('--sign')
        git(root, *command, tag, head)


def publish(root, *, checks, cdn_checks, package, report, version=None,
            message=None, jobs=None, dry_run=False, bump=None, resume=False):
    root = Path(root).resolve()
    current = docs.metadata(root)['version']
    if resume and (bump is not None or message is not None):
        raise ValueError('--resume preserves the existing version and messages; omit bump flags and --message')
    planned = release_version(current) if resume else preview_bump(root, bump, message)
    if resume and planned != current:
        raise ValueError('--resume needs an already bumped stable version')
    if version is not None and version != planned:
        raise ValueError(f'Expected release {version}, but GitBump selects {planned}; choose -m, -M or -p')
    version = planned
    tag = 'v' + version
    reference = 'refs/tags/' + tag
    branch = git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', allowed=(0, 1)).stdout.strip()
    if not branch:
        raise ValueError('Check out the branch to publish; HEAD is detached')
    head = git(root, 'rev-parse', 'HEAD').stdout.strip()
    report('heading', 'WebQuiz release ' + version)
    report('success', f'Release target: origin/{branch}, tag {tag}')
    if dry_run:
        if resume:
            bump_step = ('Resume local release', 'Keep the existing local release tag')
        else:
            command = 'git ' + ' '.join(bump_command(bump))
            detail = '; use GitBump messages' if message is None else '; use the supplied message'
            bump_step = ('Run GitBump', command + detail)
        for title, detail in (
                bump_step,
                ('Rebuild release files', 'Minified JavaScript, documentation, themes, screenshots and manuals'),
                ('Run local checks', 'All release checks and regression tests'),
                ('Finalise local release', 'Include rebuilt files and retain the commit and tag messages'),
                ('Publish branch and tag', 'One atomic push to origin; no force'),
                ('Verify CDN and package', 'Check published assets and browser; build the CTAN ZIP')):
            report('progress', title, details=detail)
        if changes := changed_paths(root):
            report('warning', f'{len(changes)} uncommitted files must be reviewed before releasing')
        return 'Release plan only; no files or remote refs changed.'

    changes = changed_paths(root)
    if changes and (not resume or any(not generated_path(name) for name in changes)):
        raise ValueError(f'Commit or remove {len(changes)} uncommitted files before --release; '
                         'start from a clean checkout, or --resume with only generated changes')
    exists = git(root, 'show-ref', '--verify', '--quiet', reference, allowed=(0, 1)).returncode == 0
    if exists != resume:
        raise ValueError(tag + (' is missing locally; cannot resume' if resume else
                         ' already exists locally; release tags are never overwritten (use --resume to continue an unpublished release)'))

    def remote_tag_absent():
        if git(root, 'ls-remote', '--refs', 'origin', reference).stdout.strip():
            raise ValueError(tag + ' already exists on origin; published release tags are never overwritten')

    remote_tag_absent()
    git(root, 'var', 'GIT_AUTHOR_IDENT')
    git(root, 'var', 'GIT_COMMITTER_IDENT')
    python_text = project_metadata(root, version)  # validate before GitBump writes
    original_ini = (root / 'latex/webquiz.ini').read_text(encoding='utf-8')
    tagged = False
    pushed = False
    try:
        if not resume:
            git(root, *bump_command(bump, message))
            bumped_head = git(root, 'rev-parse', 'HEAD').stdout.strip()
            if git(root, 'rev-parse', bumped_head + '^').stdout.strip() != head:
                raise RuntimeError('GitBump did not create one release commit from the checked-out HEAD')
            head = bumped_head
        if docs.metadata(root)['version'] != version:
            raise RuntimeError('GitBump produced a different version from its preview')
        if git(root, 'merge-base', '--is-ancestor', tag + '^{}', head, allowed=(0, 1)).returncode:
            raise ValueError('The local release tag is not an ancestor of this branch')
        tagged = True
        annotation, signed = tag_message(root, tag)
        release_commit = git(root, 'rev-parse', tag + '^{}').stdout.strip()
        if not resume and release_commit != head:
            raise RuntimeError('GitBump did not tag its release commit')
        commit_message = git(root, 'log', '-1', '--format=%B', release_commit).stdout
        tag_object = git(root, 'rev-parse', reference).stdout.strip()
        before = source_snapshot(root)
        updates = {root / 'latex/webquiz.ini': restore_ini_comments(original_ini, docs.metadata(root)),
                   root / 'pyproject.toml': python_text}

        def unchanged_source():
            if (git(root, 'rev-parse', 'HEAD').stdout.strip() != head or
                    git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', allowed=(0, 1)).stdout.strip() != branch or
                    git(root, 'rev-parse', reference).stdout.strip() != tag_object):
                raise RuntimeError('The checkout branch, HEAD or release tag changed during the release')
            if source_snapshot(root) != before:
                raise RuntimeError('Author source files changed during the release; review them before retrying')
            unexpected = [name for name in changed_paths(root) if not generated_path(name)]
            if unexpected:
                raise RuntimeError(f'{len(unexpected)} unexpected changed files; nothing will be published')
            if any(path.read_text(encoding='utf-8') != text for path, text in updates.items()):
                raise RuntimeError('Release metadata changed during the build')

        for path, text in updates.items():
            docs.atomic_write(path, text)
        report('success', 'Release metadata prepared by GitBump')
        report('success', 'JavaScript release assets', details=assets.build_assets(root))
        report('progress', 'Rebuilding manuals and screenshots',
               details='TeX builds and browser captures may take a few minutes…')
        if docs.main(['--all', '--quiet'], root=root):
            raise RuntimeError('Documentation or screenshot build failed; review image differences before accepting references')
        unchanged_source()
        if checks(root, skip_cdn=True, skip_git=True, **({'jobs': jobs} if jobs is not None else {})):
            raise RuntimeError('Local release checks failed')
        unchanged_source()
        remote_tag_absent()  # never amend a tag published while checks ran
        changes = changed_paths(root)
        if changes:
            git(root, 'add', '--', *changes)
            if head == release_commit:
                git(root, 'commit', '--amend', '--no-edit')
            else:
                # A resumed release may include separately committed fixes.
                # Retain those commits rather than amending an author's work.
                git(root, 'commit', '-m', commit_message)
            head = git(root, 'rev-parse', 'HEAD').stdout.strip()
        unchanged_source()
        if changed_paths(root):
            raise RuntimeError('The checkout changed after committing; nothing will be published')
        if head != release_commit:
            retag(root, tag, head, annotation, signed)
            tag_object = git(root, 'rev-parse', reference).stdout.strip()
        report('success', 'Release commit and annotated tag ready')
        report('progress', f'Publishing origin/{branch} and {tag}')
        git(root, 'push', '--atomic', 'origin', head + ':refs/heads/' + branch,
            reference + ':' + reference)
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
            state = f'The local commit and {tag} are retained. This workflow did not push; '
            state += 'review any changes, then continue with ./check_release --release --resume. '
        else:
            state = 'Nothing was pushed; any local GitBump changes remain for review. '
        raise RuntimeError(state + str(error)) from error
