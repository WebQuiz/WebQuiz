#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     WebQuiz | Check that a release is tagged and published
#     Copyright (C) Andrew Mathas, University of Sydney
#     Distributed under the GNU General Public License (GPL), version 3 or later.
#     https://www.gnu.org/licenses/
#     This file is part of the WebQuiz system.
#     <Andrew.Mathas@sydney.edu.au>
# ------------------------------------------------------------------------------
"""Release tag checks for ./check_release, which never changes the version.

Tag releases with git bump before running ./check_release.
"""
from pathlib import Path
import re
import subprocess


def git(root, *arguments, allowed=(0,)):
    result = subprocess.run(['git', *arguments], cwd=root, capture_output=True,
                            text=True, errors='replace', timeout=120)
    if result.returncode not in allowed:
        raise RuntimeError('git ' + arguments[0] + ' failed:\n' +
                           (result.stderr or result.stdout).strip())
    return result


RELEASE_TAG = re.compile(r'v((?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){1,2})(?:-([0-9A-Za-z.]+))?')


def tag_key(tag):
    """Order vX.Y[.Z][-pre] tags by version, with prereleases before releases."""
    match = RELEASE_TAG.fullmatch(tag)
    if not match:
        return None
    numbers = tuple(map(int, match[1].split('.')))
    numbers += (0,) * (3 - len(numbers))
    if match[2] is None:
        return numbers, 1, ()
    # Natural order, so that r10 follows r9.
    parts = re.findall(r'\d+|[^\d.]+', match[2])
    return numbers, 0, tuple((0, int(part), '') if part.isdigit() else (1, 0, part) for part in parts)


def release_tags(root):
    names = git(root, 'tag', '--list', 'v*').stdout.split()
    return sorted((name for name in names if tag_key(name)), key=tag_key)


def tag_exists(root, tag):
    return git(root, 'show-ref', '--verify', '--quiet', 'refs/tags/' + tag,
               allowed=(0, 1)).returncode == 0


def commits_after(root, tag, head='HEAD'):
    if git(root, 'merge-base', '--is-ancestor', tag + '^{}', head, allowed=(0, 1)).returncode:
        raise ValueError(tag + ' is not an ancestor of this branch')
    return int(git(root, 'rev-list', '--count', tag + '^{}..' + head).stdout.strip())


def plural(count, word):
    return f'{count} {word}' + ('' if count == 1 else 's')


def check_release_tag(root, version, *, online=True):
    """Check that HEAD is the latest release tag; raise ValueError on failure.

    Run git bump first: it commits the new version and tags it vVERSION. That
    tag must be the newest release tag and HEAD must be its commit, so nothing
    has been committed after it; the Git working tree check covers uncommitted
    changes. Online, the tag must also be on origin, unchanged.
    """
    root = Path(root)
    tag = 'v' + version
    if tag_key(tag) is None:
        raise ValueError('Invalid release version: ' + repr(version))
    tags = release_tags(root)
    latest = tags[-1] if tags else None
    if latest is not None and tag_key(latest) > tag_key(tag):
        raise ValueError(f'the latest tag {latest} is newer than version {version} in latex/webquiz.ini')
    if not tag_exists(root, tag):
        raise ValueError(f'{tag} does not exist; tag the release with git bump '
                         f'(latest tag: {latest or "none"})')
    count = commits_after(root, tag)
    if count:
        raise ValueError(f'{plural(count, "commit")} after {tag}; '
                         'tag a new release with git bump, or check out ' + tag)
    if not online:
        return f'HEAD is the latest release tag {tag} (origin not checked)'
    remote = git(root, 'ls-remote', '--tags', 'origin', 'refs/tags/' + tag).stdout.split()
    if not remote:
        raise ValueError(f'{tag} has not been pushed to origin; run git push origin {tag}')
    if remote[0] != git(root, 'rev-parse', 'refs/tags/' + tag).stdout.strip():
        raise ValueError(f'{tag} on origin differs from the local tag')
    return f'HEAD is the latest release tag {tag}, also on origin'
