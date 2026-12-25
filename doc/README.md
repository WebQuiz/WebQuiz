<!--
============================================================================
  WebQuiz | Package README overview
============================================================================
  Copyright (C) Andrew Mathas, University of Sydney

  Distributed under the terms of the GNU General Public License (GPL),
  version 3 or later. https://www.gnu.org/licenses/

  This file is part of the WebQuiz system.
  <Andrew.Mathas@sydney.edu.au>
============================================================================
-->

<!-- BEGIN WEBQUIZ BADGES -->
[![version](https://img.shields.io/github/v/tag/WebQuiz/WebQuiz?color=success&label=WebQuiz)](https://github.com/WebQuiz/WebQuiz)
[![CTAN](https://img.shields.io/ctan/v/webquiz?color=blue)](https://ctan.org/pkg/webquiz)
[![LaTeX](https://img.shields.io/badge/LaTeX-008080?logo=latex&logoColor=white)](https://www.latex-project.org/)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-important?logo=python&logoColor=white)](https://www.python.org/)
[![GPL-3.0-or-later](https://img.shields.io/badge/license-GPLv3%2B-blueviolet)](https://www.gnu.org/licenses/gpl-3.0.en.html)
![GitHub Release Date](https://img.shields.io/github/release-date/WebQuiz/WebQuiz?label=released&color=red)
<!-- END WEBQUIZ BADGES -->

# WebQuiz: a LaTeX package for writing online quizzes [<img align="right" alt="Online manual" src="https://img.shields.io/badge/Online%20manual-blue?style=for-the-badge">](https://webquiz.github.io/WebQuiz/webquiz-online-manual.html)

WebQuiz converts LaTeX quiz files into interactive HTML pages using Python and
[TeX4ht](https://www.tug.org/tex4ht/). Authors can create quizzes using familiar
LaTeX commands, without writing HTML or JavaScript.

For a quiz saved as `quiz1.tex`:

| Command | Output |
| --- | --- |
| `latex quiz1` | Printable DVI |
| `pdflatex quiz1` | Printable PDF |
| `webquiz quiz1` | Interactive quiz at `quiz1.html` |

The converter runs from the command line and can also be configured as an editor
command; the manual includes an example for TeXShop.

## Usage

```text
usage: webquiz [-h] [-q] [-d] [--shell-escape] [-l | -x] [-r RCFILE]
                  [--webquiz-url URL] [--marking-mode {store,grade}]
                  [--marking-api URL] [--web-directory DIRECTORY]
                  [--api-directory DIRECTORY] [--preview] [--bundle] [--scorm]
                  [--watch] [--local-assets] [--check-marking] [-e |
                  -s [NAME[=VALUE]|FILE]] [--diagnostics]
                  [quiz_file ...]

A LaTeX package for writing online quizzes

positional arguments:
  quiz_file             latex quiz files

options:
  -h, --help            show this help message and exit
  -q, --quiet           Hide progress (-q), or progress and build summaries
                        (-qq)
  -d, --draft           Use make4ht draft mode
  --shell-escape        Shell escape for tex4ht/make4ht
  -l, --lua             Use lualatex to compile the quiz
  -x, --xelatex         Use xelatex to compile the quiz
  -r, --rcfile RCFILE   Specify location of the webquiz rc-file
  --webquiz-url URL     Use this JavaScript/CSS base URL for this run,
                        overriding rc-file settings
  --marking-mode {store,grade}
                        Mark in the browser (store) or privately at the API
                        (grade) for this run
  --marking-api URL     Result receiver URL for this run
  --web-directory DIRECTORY
                        Write public quiz files to this directory for this run
  --api-directory DIRECTORY
                        Write private API configuration and answer files here
                        for this run
  --preview             Build one quiz and open a localhost preview (no web
                        server setup)
  --bundle              Create QUIZ-upload.zip containing the public quiz
                        files
  --scorm               Create QUIZ-scorm.zip for Moodle, Canvas and other
                        learning management systems
  --watch               Rebuild on source changes while --preview is running
  --local-assets        Include matching web and mathematics assets in
                        --bundle or --scorm (downloads once)
  --check-marking       With --diagnostics QUIZ, validate private models for
                        the bundled marking API
  -e, --edit-settings   Edit default settings for webquiz
  -s, --settings [NAME[=VALUE]|FILE]
                        List defaults, query NAME, save NAME=VALUE, or report
                        effective settings for FILE
  --diagnostics         Report the installation; with a quiz file, also test-
                        build it without publishing
```

## Installation

Install WebQuiz with your TeX distribution's package manager. You need Python
3.12+ and LaTeX 2020-10-01 or later, including TeX4ht and
[make4ht](https://ctan.org/pkg/make4ht).

The converter uses only Python's standard library. Its AES implementation is
bundled with WebQuiz, so no additional Python packages or encryption tools need
to be installed.

Generated quizzes use the WebQuiz CSS and JavaScript from a CDN by default.
Upload the generated HTML and its resource directory together to your web host.
For local web assets, select the URL for one invocation:

    webquiz --webquiz-url http://localhost/WebQuiz/ quiz.tex

Serve the corresponding CSS and JavaScript at that location. This overrides
rc-file settings without saving the URL. Use `webquiz --edit-settings` to change
a persistent default. The manual describes
the settings and page layout options in more detail.

Query or change an individual persistent setting with:

```sh
webquiz --settings theme
webquiz --settings theme=blue
webquiz --settings marking-api=
```

The last command clears a text setting. Updates save without prompting;
combine with `--rcfile PATH` to select a particular existing settings file.
`--settings` alone lists all values; `--settings help` describes them.

### Installing a CTAN ZIP manually

Download the [WebQuiz package](https://ctan.org/pkg/webquiz), unzip it, and run
`webquiz --tex-install` from its `scripts` directory (or use `webquiz.bat` on
Windows). This installs the package into your TeX tree and may require
administrator permissions. MiKTeX users may need to refresh the filename database.
Prefer your TeX distribution's package manager when available.

## Graphics

Quizzes containing PSTricks or TikZ drawings need a working
[dvisvgm](https://ctan.org/pkg/dvisvgm) installation and its graphics dependencies.
PSTricks support may also require [Ghostscript](https://www.ghostscript.com/).
The optional `pst2pdf` path additionally needs `pst2pdf`, `dvips`, Ghostscript and
`pdf2svg`. See the manual's graphics section for details.

## Documentation and development

- [Interactive online manual](https://webquiz.github.io/WebQuiz/webquiz-online-manual.html)
- [Package documentation on CTAN](https://ctan.org/pkg/webquiz)
- [Development repository](https://github.com/WebQuiz/WebQuiz)
- [Issue tracker](https://github.com/WebQuiz/WebQuiz/issues)

The [repository README](https://github.com/WebQuiz/WebQuiz#maintainer-commands)
describes maintainer commands, screenshot testing and checkout development.
These tools require the source checkout rather than the installed CTAN layout.
Ordinary quizzes run in the browser without a marking server.
Browser-marked answers and feedback are encrypted with AES-256-GCM. Each build
has a fresh random key in its matching HTML page, separately from the
`wq-*.js` data file. The data file alone cannot be decrypted without that key;
the complete working page still allows its answers to be recovered. These
quizzes require HTTPS and Web Crypto support, with localhost allowed for local
previews. The page can be moved to another directory without changing its key.
The new runtime rejects older unreleased data files: rebuild those quizzes.
Successful builds remove obsolete generated hashed data files locally. Open
pages check their HTML every minute while visible and when returning to the
tab, and reload if its embedded quiz revision has changed. This is independent
of the WebQuiz software version and needs no separate version file. Failed
checks leave a loaded quiz running. For a manual upload, copy resources before
HTML, then remove obsolete hashed data from the web server. Saved progress is restored only if the quiz
specification is unchanged.

For server marking, use `markingmode=grade` and `markingapi={URL}` class
options. This omits answers from public data and writes private `QUIZ.json`
and versioned `QUIZ-VERSION.json` files for the receiver. Keep these outside
publicly accessible directories. `--web-directory` and `--api-directory`
select public and private destinations; corresponding rc settings and class
options are described in the manual. Install the sample receiver with
`webquiz_grading.py` and `webquiz_config.py`, and configure it using `--rcfile`,
`--api-directory`, `--results-directory` and, optionally, `--marking-mode`.
The receiver chooses the results destination using its own CLI or rc settings;
quiz conversion does not set it. The sample CGI receiver uses Unix file locking
(`fcntl`) and needs a Unix-like server; this requirement does not apply to the
computer used to create quizzes. Static hosting alone cannot run the receiver. Neither mode authenticates
students or enforces a single attempt per person.

## Authors and licence

Andrew Mathas maintains WebQuiz, based on the original prototype by Donald Taylor.

Copyright (C) 2004-2026 Andrew Mathas.

WebQuiz is free software under the
[GNU General Public License, version 3 or later](https://www.gnu.org/licenses/gpl-3.0.en.html).
It comes without any warranty, including implied warranties of merchantability
or fitness for a particular purpose.
