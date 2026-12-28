#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    webquiz_config.py | Read shared WebQuiz configuration
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL)
    version 3 or later: https://www.gnu.org/licenses/gpl-3.0.html

    This file is part of the WebQuiz system.

    <andrew.mathas@gmail.com>
------------------------------------------------------------------------------

Read WebQuiz configuration without loading TeX or conversion modules.
"""
import json
import os
from difflib import get_close_matches
from pathlib import Path
import re
import warnings


# Keep dependency versions explicit. Upgrade with the browser/numerical checks
# described in tools/README.md; changing the major version changes its API.
MATHJAX_VERSION = '4.1.3'
MATHJAX_FONT_VERSION = '4.1.3'
MATHJS_VERSION = '15.3.0'
DEFAULT_MATHJAX_URL = f'https://cdn.jsdelivr.net/npm/mathjax@{MATHJAX_VERSION}/mml-chtml.js'
DEFAULT_MATHJAX_FONT_URL = f'https://cdn.jsdelivr.net/npm/@mathjax/mathjax-newcm-font@{MATHJAX_FONT_VERSION}'
DEFAULT_MATHJS_URL = f'https://cdn.jsdelivr.net/npm/mathjs@{MATHJS_VERSION}/lib/browser/math.js'


# The compiled css/webquiz-*.css files; tests/test_themes.py keeps these in step.
THEMES = ('apricot', 'blue', 'charcoal', 'contrast', 'darkblue', 'darkcontrast',
          'darkred', 'default', 'fresh', 'light', 'lively', 'mulberry', 'muted',
          'sleek', 'spring', 'vibrant')


def suggestion(value, choices):
    """Return ' Did you mean ...?' when a misspelling has an obvious correction."""
    matches = get_close_matches(value.lower(), choices, n=1, cutoff=0.6)
    return f' Did you mean {matches[0]}?' if matches else ''


def find_user_rcfile():
    """Return the personal rc-file path using WebQuiz's standard discovery."""
    home = Path(os.path.expanduser('~'))
    candidates = (home / '.dotfiles/config/webquizrc', home / '.config/webquizrc', home / '.webquizrc')
    for path in candidates:
        if path.is_file():
            return path
    # Choose a creation location only after looking for every existing file.
    return next((p for p in candidates if p.parent.is_dir()), candidates[-1])


def user_rcfile():
    """Compatibility name for the shared personal configuration discovery."""
    return find_user_rcfile()


def validate_marking_mode(value):
    """Accept only the two public marking modes; never infer a fallback."""
    if value not in ('store', 'grade'):
        raise ValueError(f"marking mode must be store or grade, got {value!r}")
    return value


def validate_setting(key, value, definition):
    """Apply the same typed rules to CLI, rc-file and document settings."""
    default = definition.get('default')
    if isinstance(default, bool):
        if isinstance(value, str) and value.strip().lower() in ('true', 'false'):
            value = value.strip().lower() == 'true'
        if not isinstance(value, bool):
            raise ValueError(f'{key} must be true or false')
    elif type(default) is int:
        if not (type(value) is int or
                isinstance(value, str) and re.fullmatch(r'[+-]?[0-9]+', value.strip())):
            raise ValueError(f'{key} must be an integer')
        value = int(value)
        if value < 0:
            raise ValueError(f'{key} must not be negative')
    choices = {'check_on': ('button','change'), 'menu_style': ('auto','sidebar','drawer'),
               'layout': ('wide','reading')}
    if key in choices and value not in choices[key]:
        raise ValueError(key.replace('_','-') + ' must be one of ' + ', '.join(choices[key]))
    if key == 'answer_width' and not 1 <= value <= 120:
        raise ValueError('answer-width must be between 1 and 120')
    if key == 'solution_after' and not 0 <= value <= 99:
        raise ValueError('solution-after must be between 0 and 99')
    if key == 'store':
        aliases = {'local': 'local', 'localstorage': 'local',
                   'session': 'session', 'sessionstorage': 'session'}
        normalised = str(value).strip().lower()
        if normalised not in aliases:
            raise ValueError('store must be local or session')
        value = aliases[normalised]
    if key == 'theme' and value == 'earthy':
        warnings.warn('theme earthy is deprecated; use default', UserWarning, stacklevel=2)
        value = 'default'
    if key == 'marking_mode':
        value = validate_marking_mode(value)
    if key == 'api_directory' and not str(value).strip():
        raise ValueError('api-directory must not be empty')
    if key == 'engine' and value not in definition['values']:
        raise ValueError(f'unknown TeX engine {value}')
    return value


def read_settings_file(path):
    """Read rc settings as strings, retaining quoted text and URL fragments.

    Keys use underscores internally. Historical settings are migrated with a
    warning to preserve published quiz configuration and private answer keys.
    File, syntax and migration errors are deliberately reported to the caller.
    """
    values = {}
    with open(path, 'r', encoding='utf8', errors='replace') as source:
        for number, line in enumerate(source, 1):
            if line.lstrip().startswith('#') or '=' not in line:
                continue
            key, raw = line.split('=', 1)
            key = key.strip().lower().replace('-', '_')
            if not key:
                continue
            raw = raw.strip()
            try:
                if raw.startswith('"'):
                    value, end = json.JSONDecoder().raw_decode(raw)
                    trailing = raw[end:].strip()
                    if not isinstance(value, str) or (trailing and not trailing.startswith('#')):
                        raise ValueError('expected a quoted text setting followed only by a comment')
                else:
                    value = re.split(r'(?<!\S)#', raw, maxsplit=1)[0].strip()
                values[key] = value
            except ValueError as error:
                raise ValueError(f'{path}:{number}: {error}') from error

    if 'random_order' in values:
        old = values.pop('random_order').lower()
        if old not in ('true', 'false'):
            raise ValueError('random-order must be true or false')
        if 'shuffle_questions' in values:
            current = values['shuffle_questions'].lower()
            if current not in ('true', 'false'):
                raise ValueError('shuffle-questions must be true or false')
            if current != old:
                raise ValueError('conflicting random-order and shuffle-questions settings; remove random-order')
        values['shuffle_questions'] = old
        warnings.warn('random-order is deprecated; use shuffle-questions = ' + old,
                      UserWarning, stacklevel=2)
    if 'external_marking' in values:
        old = values.pop('external_marking')
        if old.lower() not in ('true', 'false'):
            raise ValueError('retired external-marking setting must be true or false')
        converted = 'grade' if old.lower() == 'true' else 'store'
        if 'marking_mode' in values and values['marking_mode'] != converted:
            raise ValueError('conflicting external-marking and marking-mode settings; remove external-marking')
        values.setdefault('marking_mode', converted)
        warnings.warn('external-marking is retired; use marking-mode = ' + converted,
                      UserWarning, stacklevel=2)
    if 'answer_key_directory' in values:
        old = values.pop('answer_key_directory')
        if 'api_directory' in values and values['api_directory'] != old:
            raise ValueError('conflicting answer-key-directory and api-directory settings; remove answer-key-directory')
        values.setdefault('api_directory', old)
        warnings.warn('answer-key-directory is retired; use api-directory', UserWarning, stacklevel=2)
    if 'marking_mode' in values:
        validate_marking_mode(values['marking_mode'])
    return values
