#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    webquiz_console.py | Python-package console launcher
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL)
    version 3 or later: https://www.gnu.org/licenses/gpl-3.0.html

    This file is part of the WebQuiz system.

    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------

Python-package console launcher for webquiz.py.

TeX installations and checkout links run webquiz.py directly. This adapter
launches the same program through the Python package's console entry point.
"""

from pathlib import Path
import runpy
import sys


def main():
    # The standalone TeX script imports its sibling modules by their filenames.
    original_path = sys.path[:]
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        runpy.run_path(str(Path(__file__).with_name('webquiz.py')), run_name='__main__')
    finally:
        sys.path[:] = original_path
