#!/usr/bin/env python3
r'''
------------------------------------------------------------------------------
    webquiz_util | utility functions
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL)
                  http://www.gnu.org/licenses/

    This file is part of the WebQuiz system.

    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
'''

import os
import re
import json
import shlex
import subprocess
import shutil
import stat
import sys
import traceback
import hashlib
import importlib
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

# ---------------------------------------------------------------------------------------
# Return the full path for a file in the webquiz directory
webquiz_file = lambda file: os.path.join(os.path.dirname(os.path.realpath(__file__)), file)

def shell_command(cmd):
    r'''
    Short-cut for shell commands
    '''
    return os.fsdecode(subprocess.check_output(
        shlex.split(cmd) if isinstance(cmd, str) else cmd, stderr=subprocess.STDOUT)).strip()

def kpsewhich(search):
    r'''
    Short-cut to access kpsewhich output.

    usage: kpsewhich('-var-value=TEXMFLOCAL')
    '''
    arguments = shlex.split(search) if search.startswith('-') else [search]
    return os.fsdecode(subprocess.check_output(['kpsewhich', *arguments])).strip()

def script_json(value):
    """A JSON literal safe inside an HTML script element."""
    return json.dumps(value, ensure_ascii=True).replace('<', r'\u003c').replace('&', r'\u0026')


# ---------------------------------------------------------------------------------------
def html_direction(language):
    """Arabic interface variants use an explicit right-to-left document base."""
    return 'rtl' if language.get('html_lang', '').lower().split('-')[0] == 'ar' else 'ltr'


def isolate_math(fragment):
    """Keep ordinary LaTeX mathematics LTR in RTL pages and deferred feedback.

    Preserve authored direction attributes, including deliberately RTL math.
    Quoted attribute values may contain > and must not truncate the tag.
    """
    tag = re.compile(r"<math\b((?:\"[^\"]*\"|'[^']*'|[^'\">])*)>", re.IGNORECASE)
    def replace(match):
        if re.search(r'(?:^|\s)dir\s*=', match[1], re.IGNORECASE):
            return match[0]
        return '<math dir="ltr"' + match[1] + '>'
    return tag.sub(replace, fragment)


class MetaData(dict):
    r"""
    A dummy class for reading, accessing and storing key-value pairs from
    a file. Any internal spaces in the key name are replaced with underscores
    and lines without a key-value pair are ignored.

    The key-value pairs are available as both attributes and items

    Usage: MetaData(filename) or MetaData(filename, key-value pairs)
    """

    def __init__(self, filename, **args):
        dict.__init__(self)
        # add attributes from **args
        for key in args:
            setattr(self, key, args[key])
        with open(filename, 'r', encoding='utf-8') as meta:
            for line in meta:
                if '=' in line:
                    key, val = line.strip().split('=', 1)
                    if key.strip() != '':
                        self.__setitem__(key.strip().lower().replace(' ', '_'),
                                         val.strip())
                        setattr(self,
                                key.strip().lower().replace(' ', '_'),
                                val.strip())


#################################################################################
def webquiz_debug(debugging, *arg):
    if debugging:
        sys.stderr.write(' '.join('{}'.format(a) for a in arg)+'\n')


#################################################################################
def webquiz_error(debugging, msg, err=None):
    r'''
    Consistent handling of errors in magthquiz: print the message `msg` and
    exist with error code `err.errno` if it is available.abs
    '''
    dash='-'*40+'\n'
    print(f'{dash}WebQuiz error:\n  {msg}\n{dash}')

    if err is not None:
        trace = traceback.extract_tb(sys.exc_info()[2])
        if trace:
            filename, lineno, fn, text = trace[-1]
            print(f'File: {filename}, line number: {lineno}\nError {err} in {fn}: {text}')
        else:
            print(f'Error: {err}')

    if debugging and err is not None:
        raise err

    if isinstance(getattr(err, 'errno', None), int) and err.errno != 0:
        sys.exit(err.errno)

    sys.exit(1)


###############################################################################
def copytree(src, dst, symlinks=False, ignore=None):
    r''' Recursively copy directory tree, fixing shutil.copytree
         from https://stackoverflow.com/questions/1868714
    '''
    if not os.path.exists(dst):
        os.makedirs(dst)
        shutil.copystat(src, dst)
    lst = os.listdir(src)
    if ignore:
        excl = ignore(src, lst)
        lst = [x for x in lst if x not in excl]
    for item in lst:
        s = os.path.join(src, item)
        d = os.path.join(dst, item)
        if symlinks and os.path.islink(s):
            if os.path.lexists(d):
                os.remove(d)
            os.symlink(os.readlink(s), d)
            try:
                st = os.lstat(s)
                mode = stat.S_IMODE(st.st_mode)
                os.lchmod(d, mode)
            except OSError:
                pass  # lchmod not available
        elif os.path.isdir(s):
            copytree(s, d, symlinks, ignore)
        else:
            shutil.copy2(s, d)

###############################################################################
## shortcuts for running commands
def normalise_formatter_name(name):
    """Expand a formatter path without stripping its meaningful extension."""
    return os.path.expanduser(name.strip())


def load_formatter(name):
    """Load an importable module or a Python file, with or without .py."""
    name = normalise_formatter_name(name)
    if not name:
        raise ValueError('formatter name must not be empty')
    path = Path(name)
    if path.is_file() or path.suffix == '.py' or '/' in name or '\\' in name:
        if not path.is_file() and path.suffix != '.py':
            path = Path(str(path) + '.py')
        path = path.resolve(strict=True)
        module_name = '_webquiz_formatter_' + hashlib.sha256(os.fsencode(path)).hexdigest()[:16]
        spec = spec_from_loader(module_name, SourceFileLoader(module_name, str(path)))
        module = module_from_spec(spec)
        old_path = sys.path[:]
        previous = sys.modules.get(module_name)
        try:
            sys.modules[module_name] = module
            sys.path.insert(0, str(path.parent))
            spec.loader.exec_module(module)
        except BaseException:
            if previous is None:
                sys.modules.pop(module_name, None)
            else:
                sys.modules[module_name] = previous
            raise
        finally:
            sys.path[:] = old_path
    else:
        module = importlib.import_module(name)
    formatter = getattr(module, 'write_web_page', None)
    if not callable(formatter):
        raise ValueError(f'{name!r} must define a callable write_web_page')
    return formatter


def _arguments(cmd, shell):
    return shlex.split(cmd) if isinstance(cmd, str) and not shell else cmd


def run(cmd, shell=False):
    """Display tool output in ordinary mode and retain it for diagnostics."""
    result = subprocess.run(_arguments(cmd, shell), shell=shell, stdout=subprocess.PIPE)
    _show_command_output(result.stdout)
    return result


def quiet_run(cmd, shell=False):
    """Suppress successful tool chatter, retaining stdout on failure."""
    result = subprocess.run(_arguments(cmd, shell), shell=shell, stdout=subprocess.PIPE)
    if result.returncode:
        _show_command_output(result.stdout)
    return result


def _show_command_output(output):
    if output:
        print(output.decode(errors='replace') if isinstance(output, bytes) else output,
              end='', flush=True)


def silent_run(cmd, shell=False):
    """Run a command without output."""
    return subprocess.run(_arguments(cmd, shell), shell=shell, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)

###############################################################################
## coloured text
# Group of Different functions for different styles
class ColouredText():
    r'''
    Prints text in various colours. Supposed this is system independent....

    Inspired partly by:
        https://stackoverflow.com/questions/287871/how-to-print-colored-text-in-python 
    '''
    colours = {
        'black': 30,
        'red': 31,
        'green': 32,
        'yellow': 33,
        'blue': 34,
        'magenta': 35,
        'cyan': 36,
        'white': 37,
        'underline': 4,
    }
    def __init__(self):
        # aparentlty this is needed to enmable colour print on windows
        if sys.platform.lower() == "win32":
            os.system('')

    def textcolour(self, colour, text):
        return f'\033[{self.colours[colour.lower()]}m{text}\033[0m'

###############################################################################
def webquiz_diagnostics(metadata, settings=None):
    """Report this installation without requiring a webserver or network access."""
    import platform

    def version(command):
        try:
            result = subprocess.run(command, capture_output=True, text=True,
                                    errors='replace', timeout=10)
            lines = (result.stdout or result.stderr).strip().splitlines()
            return lines[0] if lines else f'command exited with status {result.returncode}'
        except (OSError, subprocess.TimeoutExpired) as error:
            return f'unavailable ({error})'

    print('WebQuiz diagnostics\n-------------------')
    print(f'System:  {platform.system()} {platform.release()}')
    print(f'WebQuiz: {metadata.version}')
    print(f'Python:  {platform.python_version()} ({sys.executable})')
    print(f'Kpsewhich: {version(["kpsewhich", "--version"])}')
    print(f'Make4ht: {version(["make4ht", "--version"])}')
    print(f'TeX:     {version(["pdflatex", "--version"])}')
    if settings is not None:
        print()
        settings.list_settings()
