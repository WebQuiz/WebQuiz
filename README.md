<!-- BEGIN WEBQUIZ BADGES -->
[![Checkout version](https://img.shields.io/badge/version-6.0.0--r1-success)](https://github.com/WebQuiz/release)
[![CTAN](https://img.shields.io/ctan/v/webquiz?color=blue)](https://ctan.org/pkg/webquiz)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-important?logo=python&logoColor=white)](https://www.python.org/)
[![LaTeX](https://img.shields.io/badge/LaTeX-008080?logo=latex&logoColor=white)](https://www.latex-project.org/)
[![GPL-3.0-or-later](https://img.shields.io/badge/license-GPLv3%2B-blueviolet)](https://www.gnu.org/licenses/gpl-3.0.en.html)
<!-- END WEBQUIZ BADGES -->

# WebQuiz

*This is the development version of* [WebQuiz](https://www.ctan.org/pkg/webquiz/). *Most users should use* [WebQuiz](https://www.ctan.org/pkg/webquiz/)
*as a standard* [LaTeX](https://www.latex-project.org/) *package by downloading and installing the* [WebQuiz](https://www.ctan.org/pkg/webquiz/)
*package from* [ctan](https://www.ctan.org/).

This README file explains how the different components of the development
version of [WebQuiz](https://www.ctan.org/pkg/webquiz/) are organised.

[WebQuiz](https://www.ctan.org/pkg/webquiz/) makes it possible to use [LaTeX](https://www.latex-project.org/) to write interactive web based
quizzes. The quizzes are first written in [LaTeX](https://www.latex-project.org/) and then converted into
HTML files using [WebQuiz](https://www.ctan.org/pkg/webquiz/), which is written in [Python3](https://www.python.org/). The conversion
from [LaTeX](https://www.latex-project.org/) to HTML is done behind the scenes using [TeX4ht](http://www.tug.org/tex4ht/).

[WebQuiz](https://www.ctan.org/pkg/webquiz/) has the following components:

- [LaTeX](https://www.latex-project.org/) code that uses [TeX4ht](http://www.tug.org/tex4ht/) to generate an XML file
- [Python3](https://www.python.org/) code that reads the XML file and outputs an HTML file
- `(S)CSS` for styling the web pages (using [sass](https://sass-lang.com/))
- `javascript` for controlling the web pages
- documentation
- regression tests

[WebQuiz](https://www.ctan.org/pkg/webquiz/) relies on having the following programs installed: [Python3](https://www.python.org/) and
[LaTeX](https://www.latex-project.org/) (including [TeX4ht](http://www.tug.org/tex4ht/), [make4ht](https://ctan.org/pkg/make4ht), [ctanupload](https://ctan.org/pkg/ctanupload), and [kpsewhich](https://linux.die.net/man/1/kpsewhich), which are standard
components of [LaTeX](https://www.latex-project.org/) distributions such as [TeXLive](https://www.tug.org/texlive/)). To use the development
version, particularly, for building the manual and uploading to [ctan](https://www.ctan.org/), you will
also need
[mogrify](https://imagemagick.org/script/mogrify.php),
[pandoc](https://pandoc.org/),
[sass](https://sass-lang.com/),
[uglifyjs](https://www.npmjs.com/package/uglify-js)
and
[uv](https://astral.sh/blog/uv)
. On a mac, these dependencies can be installed with:

    brew install imagemagick pandoc uv
    pnpm install -g uglify sass

The `makeimages` script has several Python dependencies, however, [uv](https://astral.sh/blog/uv)
automatically installs these in a virtual environment the first time that the
script is run.

## Checkout development

First clone or download the [WebQuiz github repository](https://github.com/webquiz/release). On a unix-like system,
such as linux or macosx, to set up links for the latex and web files for the
development version run:

    python3 setup.py develop

The default installs into your user TeX tree (`TEXMFHOME`) and asks where
to put the executable link. To choose the paths explicitly, run:

    python3 setup.py develop --texmf /path/to/texmf --bindir /path/to/bin

Use `--web-dir /path/on/local/server/WebQuiz` to create an optional link
from your local web server to this checkout. Existing correct links are
retained. Replacing another file or directory requires confirmation and
preserves a uniquely named backup. `kpsewhich` and `mktexlsr` are required.

For temporary work, you can use the checkout without installing links:

```bash
python3 /path/to/WebQuiz/webquiz/webquiz.py quiz.tex
```

The checkout CLI selects its adjacent `latex/` directory ahead of an installed
WebQuiz class. This affects that invocation and its child TeX processes. It
preserves the existing TeX search path and the distribution's default packages.
Use `setup.py develop` when you want other TeX commands to use the checkout too.
To check what a plain TeX invocation will find, run `kpsewhich webquiz.cls`.

For local JavaScript and Sass development, select the checkout for one run:

    webquiz --webquiz-url http://localhost/WebQuiz/ quiz.tex

This overrides personal and explicit rc-file settings without saving the URL.
The local web server must serve this checkout at that address. Build the CSS
with `python3 setup.py docs --themes`. Persistent defaults can still be changed
with `webquiz --edit-settings`.

Query or change an individual persistent setting with:

```sh
webquiz --settings theme
webquiz --settings theme=blue
webquiz --settings marking-api=
```

The last command clears a text setting. Updates save without prompting;
combine with `--rcfile PATH` to select a particular existing settings file.
`--settings` alone lists all values; `--settings help` describes them.

For shared previews, push a commit containing matching JavaScript and compiled
CSS, then use `https://cdn.jsdelivr.net/gh/webquiz/release@<commit-sha>/` as the
asset URL. A commit URL fixes the preview to that snapshot without creating or
changing a release tag.

The structure of the files in the [WebQuiz github repository](https://github.com/webquiz/release) is not suitable
for uploading to [ctan](https://www.ctan.org/). [WebQuiz](https://www.ctan.org/pkg/webquiz/) is not distributed as a [Python3](https://www.python.org/) package
because it fits more naturally into the [LaTeX](https://www.latex-project.org/) ecosystem, since [LaTeX](https://www.latex-project.org/) is a hard
dependency for the program (and [LaTeX](https://www.latex-project.org/) cannot be installed with `pip`!).

The CDN supplies shared JavaScript and styles. Upload the generated HTML **and**
its matching quiz subdirectory (plus any shared `quizindex.js` and authored
images). Serve these through HTTP or HTTPS; opening the HTML directly with a
`file://` URL cannot fetch the encoded quiz specification in normal browsers.

Keep the exact WebQuiz release version in CDN URLs, and publish matching CSS
and JavaScript under a fresh release tag whenever the runtime changes. Never
reuse a published tag for incompatible assets: CDN caches can retain its old
contents. The generator and browser runtime must support the same quiz data
format. For development, use an explicit `webquiz-url` pointing at the checkout;
for an offline or restricted network, host the assets locally and also provide
local copies of MathJax and mathjs as needed (MathJax has a URL setting;
mathjs currently uses a fixed CDN URL). The default CDN setup requires internet
access and permits those third parties to serve scripts on the quiz page.

## Maintainer commands

The commands in this section require the source checkout. The CTAN archive
contains the installed package layout and does not include `setup.py`,
`make_release` or the `tools/` helpers. Run maintenance commands from the
repository root unless a different directory is shown.

### Preparing a release

Before tagging, run the offline release checks without changing release files:

    ./make_release --check-only --skip-cdn

Once the final source and compiled CSS are committed, tag and push that version.
Verify its published assets and a generated quiz with:

    ./make_release --check-cdn

This compares the JavaScript and all CSS themes with the checkout byte for
byte. It then compiles a temporary quiz and checks loading, Unicode feedback,
integer/numeric/multiple-choice grading, saved progress, CSS and MathJax in
headless Chrome. The probe uses factory settings and never submits results.
Online checking requires `uv`, Chrome, TeX and internet access; Selenium is
managed by uv. No tags, pushes or uploads are performed by the checker.

To check a pushed preview commit before making a release tag:

    ./make_release --check-cdn --cdn-url https://cdn.jsdelivr.net/gh/webquiz/release@<commit-sha>/

Normal `./make_release` and `./make_release --check-only` include the online
check using the exact version from `latex/webquiz.ini`. A mismatch blocks normal
packaging. `--skip-cdn` is limited to `--check-only`; `--force` remains the explicit
escape hatch for packaging despite failed checks. Development conversions,
`--tests`, documentation and image builds do not run the CDN check.

Checks cover the ini metadata, stable `X.Y.Z` release version, release date,
copyright year, changelog, Python package metadata, clean Git tree, required
archive files, Python and JavaScript syntax, compiled themes, generated
README/language/theme lists, manuals and LaTeX logs, existing screenshot
comparisons, CDN assets/browser compatibility, and the regression tests. Node.js, Poppler's `pdfinfo`,
NumPy, Pillow and LaTeX (including TeX4ht/make4ht) are needed for the checks.
Screenshot checking uses existing PNGs and does not start Chrome or rebuild
quizzes.

The ini and `pyproject.toml` versions must agree. The first [CHANGES.md](CHANGES.md)
heading must name that version (`Version 6.0` also matches `6.0.0`). Release
dates must be valid and not in the future, and the copyright end year must
match the release year.

Build the checked CTAN ZIP and upload configuration with:

    ./make_release

`--skip-tests` skips only the test suite. `--force` permits packaging after
failed checks, but required files must still exist. `--minify` optionally
uses `uglifyjs`; otherwise the current JavaScript source is packaged.
Failed packaging retains the previous archive. Reference and diff images are
excluded from the archive.

These maintenance actions can be run separately:

    ./make_release --tests
    ./make_release --manual
    ./make_release --images
    ./make_release -it
    python3 setup.py ctan

`make_release` forwards its options to
`python3 setup.py release`. All build commands use the shared Python helper in
`tools/webquiz_build.py`; `doc/makedoc` remains a compatible standalone entry point.
Reports use green ticks and red crosses in a terminal. Release commands print
only failing image comparisons, followed by a summary. Messages announce the
regression tests, CDN checks and PDF builds before those slower stages begin.

| Shortcut | Action |
| --- | --- |
| `./make_release -m` | Rebuild generated sources, CSS themes, images and both manuals |
| `./make_release -p` | Build the main PDF with existing supporting files |
| `./make_release -g` | Regenerate badges, CTAN README, man page, lists, usage and defaults |
| `./make_release -b` | Rebuild CSS themes and theme example sources |
| `./make_release -i` | Rebuild and compare all manual images |
| `./make_release -t` | Run all regression tests |
| `./make_release -it` | Rebuild images and run tests, returning failure if either fails |

`-m` includes the image build, so combining `-mi` rebuilds images once.
Maintenance options can be combined and do not create a release archive.
They cannot be combined with release-check or packaging flags.

Use `python3 setup.py docs --help` for individual documentation steps, or
`python3 setup.py images --help` for image options. For example:

```bash
python3 setup.py docs --generated
python3 setup.py docs --pdf
python3 setup.py images --force --diff --workers 2 french theme-blue
```

Image commands preserve the uv-managed dependencies and isolated parallel builds.
They need Chrome, ImageMagick, the TeX toolchain and the local examples server.
Ordinary comparisons preserve good references and fail on missing or changed
images. `--initialise` and `--update` remain explicit image-tool operations.
The `-g` action needs Pandoc; `-p` needs LaTeX and latexmk. `-m` needs the full
toolchain and local server. Generated default settings are taken from the code,
without publishing personal rc-file values.

`ctan` packages existing files without running release checks. Both packaging
commands create `webquiz-<version>.zip` and `webquiz.ctan`. They do not upload;
review the results before running `ctanupload -F webquiz.ctan` yourself.

## Python code

There are six python source files:

webquiz.py  
processes command-line options and settings

webquiz_layout.py  
determines the final layout of the quiz web pages

webquiz_makequiz.py  
converts the XML into HTML

webquiz_templates.py  
template strings for HTML

webquiz_util.py  
utility functions

webquiz_xml.py  
read and interpret the [WebQuiz](https://www.ctan.org/pkg/webquiz/) XML file

## LaTeX code

The [WebQuiz](https://www.ctan.org/pkg/webquiz/) [LaTeX](https://www.latex-project.org/) code is in the latex directory. The main components are:

webquiz.cfg  
[WebQuiz](https://www.ctan.org/pkg/webquiz/) TeX4ht configuration file =\> generates XML

webquiz.cls  
[WebQuiz](https://www.ctan.org/pkg/webquiz/) document class file

webquiz.ini  
[WebQuiz](https://www.ctan.org/pkg/webquiz/) initialisation data. This is used by the [LaTeX](https://www.latex-project.org/) and python components of [WebQuiz](https://www.ctan.org/pkg/webquiz/)

webquiz-doc.code.tex  
macros used in the two [WebQuiz](https://www.ctan.org/pkg/webquiz/) manuals

webquiz-ini.code.tex  
code for reading and accessing the ini fle in latex

webquiz-\*.lang  
language support files. These are used by `webquiz_main.py` when writing
the quiz web pages but we find them by putting them in the LaTeX search
path

## Cascading style sheets

The `CSS` files for [WebQuiz](https://www.ctan.org/pkg/webquiz/) are written using [sass](https://sass-lang.com/). The main files are:

- `webquiz.scss`
- `webquiz-THEME.scss`

The theme files all set the colours and then load the main sass file `webquiz.scss`.
Use the documentation command:

    doc/makedoc -t

to generate all of the `CSS` files, together with manual entries for the
themes.

## Javascript

There is one javascript file, `webquiz.js`, in the javascript directory. In
addition, the `quizindex` environment generates the javascript file
`quizindex.js`, that specifies the drop-down menu of quiz titles for the
quizzes in the current directory. If it exits, This file is automatically
loaded at the end of each quiz HTML file, For each quiz, [WebQuiz](https://www.ctan.org/pkg/webquiz/) writes
another javascript file, `wq-file.js`, that describes the questions in the
quiz. This file is automatically loaded by the quiz page.

JavaScript behaviour is exercised by `tests/encoding_runtime.cjs`, invoked by the
Python regression suite.

## Documentation

Once [WebQuiz](https://www.ctan.org/pkg/webquiz/) is installed you can build the documentation for the package
using the Python command:

    doc/makedoc

This generates the [WebQuiz](https://www.ctan.org/pkg/webquiz/) `CSS` files and all of the screen shots in the
manual. It requires [mogrify](https://imagemagick.org/script/mogrify.php).

The main files in the documentation directory are:

webquiz.tex  
LaTeX source for the [WebQuiz](https://www.ctan.org/pkg/webquiz/) manual

webquiz-online-manual.tex  
LaTeX source for the online [WebQuiz](https://www.ctan.org/pkg/webquiz/) manual

credits.tex  
LaTeX source for the credits file

makedoc  
Python wrapper that automatically generates the many different
components of the manual. There are various options; use `makedoc -h` to see
a summary

examples  
directory of [WebQuiz](https://www.ctan.org/pkg/webquiz/) code snippets that are included in the manual

examples/makeimages.py  
python script for generating the images used in the manual. Requires
[mogrify](https://imagemagick.org/script/mogrify.php). As with `makedoc`, `makeimages -h` prints a
summary of the command-line options

examples/\*.tex  
LaTeX source files for manual. Use `python3 setup.py images --force` to automatically
generate the corresponding `png` files that are required for the manual

### Building the manual from the checkout

`setup.py develop` installs user-wide links, which is useful when all quizzes
should use the development version. It is not required to build the manual.
From the repository root, build the main PDF with existing screenshots and
lists using:

    ./make_release --pdf

Or, from `doc`, run `latexmk -pdf webquiz.tex`. The local `.latexmkrc`
selects this checkout's `latex` directory. `makedoc` also sets `TEXINPUTS`
for all its child commands and uses the checkout's Python CLI. Both preserve
existing search paths and TeX's default packages, without changing installed
files. `latexmk` runs the necessary LaTeX/index passes automatically.
`doc/makedoc --all` additionally rebuilds the supporting files, images and
online manual.

The online manual now uses TikZ and builds directly with pdfLaTeX. Its PDF
build runs in an isolated directory, so TeX4ht's HTML auxiliary files cannot
poison the printable build. The completed PDF and log are copied back to `doc/`;
a failed build preserves the previous PDF. When switching between direct TeX
and HTML commands yourself, use separate build directories or remove the
generated `.aux` and `.out` files before changing formats.

For a direct single LaTeX pass from `doc`, use:

    TEXINPUTS="../latex:${TEXINPUTS}:" pdflatex -halt-on-error webquiz.tex

### Screenshot testing

`doc/examples/makeimages.py` compares each manual image with its
`*-good.png` reference. Existing `*-test.png` references are also accepted.
The good images are reviewed renderings at a fixed scale of two pixels per CSS
pixel; ordinary checking never replaces them. Missing references are reported as
failures rather than silently accepting the current output.

Run these commands from the repository root, with the examples available at
`http://localhost/WebQuiz/doc/examples`:

    python3 setup.py images --force --diff
    python3 setup.py images --force --diff french theme-blue
    python3 setup.py images --initialise
    python3 setup.py images --update french

`--initialise` creates only missing references. `--update` regenerates
and accepts the selected images as the new references; use it after reviewing
a deliberate change. `--diff` writes `*-diff.png` with the new image,
red differences over the reference, and the reference side by side. A size
change always fails comparison; otherwise the default allows 0.05 percent of
pixels to differ by more than 8 levels in any RGB channel. Use
`--threshold` to change the percentage.

A checking run exits with status 1 for changed or missing reference images,
rendering errors, or failed commands. The previous manual PNG is preserved if
generation fails. `--fast` skips the WebQuiz build, `--list` lists expanded
output names, and `--url`/`--examples-dir` select a different development
server or examples directory. ImageMagick's `magick` command is required;
Chrome is started only when an HTML image actually needs regenerating.
Independent sources run in parallel (up to four workers); `--workers` (`-w`)
sets the limit. Aliases of the same source share a worker. Each build uses an
isolated directory and the checkout's LaTeX files. `--scale` sets the pixel
scale (default 2); changing it requires reviewing and updating references.
Random choices and the clock are fixed during capture for repeatable images.
`*-good.png` files belong in Git: they record the previously reviewed result,
so a rendering change remains visible in the diff. Generated screenshots,
comparison images and worker directories are not reference sources.

For a deliberate layout change, first rebuild with `--force --diff`, inspect
the new screenshot and its diff, then accept only the reviewed image names:

```bash
python3 setup.py images --update breadcrumbs breadcrumbs-dropdown
```

Do not update every reference just to make a failing run green. A missing
navigation control, for example, can be either an intended layout change or a
regression; check what the page actually does before accepting the image.

Release shortcuts (`-i`, `-m`, and `-it`) suppress passing image results and
report the failing names and reasons. Direct `makeimages.py` runs show every
result by default; add `--quiet` to get failures only. The pause after the image
stage in `-it` is the regression suite, including real TeX builds; in `-m`, the
next stages compile the online and main manuals. Progress messages announce
these stages before waiting for their captured output.
Each image prints a compact tick or cross; detailed build failures are saved
in `doc/examples/.makeimages-logs/`.
`--check-only` compares existing PNGs without rebuilding or opening Chrome.
The readiness marker is independent of MathJax's use of `window.status`;
timeouts include the stage and page diagnostics. Quizzes are started before
filling example answers, while the timed example retains its Start page.
`CHANGED` means the PNG was generated and differs from its reference; it is
not a browser failure. Use `--diff` to review it before accepting a new
reference with `--update`. A missing reference can be created with
`--initialise` after reviewing the generated example.

## Tests

`./make_release --tests` (or `-t`) runs Python unittest discovery over
`tests/test_*.py` in this checkout. These regression tests cover:

- `test_encoding.py`: Unicode encoding, feedback, grading, timers,
  navigation and result submission. It also runs `encoding_runtime.cjs` in
  Node.js with a simulated DOM.
- `test_build_docs.py`: deterministic Markdown/man-page generation, metadata badges,
  default settings, failed-build preservation and build ordering.
- `test_manual.py`: manual compilation with Unicode listings, checkout precedence
  and preservation of existing TeX search paths.
- `test_pst2pdf.py`: failed/incomplete PSTricks conversion and safe filenames.
- `test_makeimages.py`: screenshot orchestration, reference preservation,
  comparisons and ImageMagick diffs. Chrome and TeX are simulated.
- `test_setup.py`: release checks, archive contents, maintenance commands and
  development links, using isolated fixtures.
- `test_latex.py`: the 13 legacy TeX fixtures, each checked with `latex`,
  `pdflatex` and the WebQuiz HTML converter. It also checks valid quizzes
  and release-date handling. These use real TeX in temporary directories,
  with the checkout's class, configuration and ini files.
- `test_tex_pipeline.py`: failed compiler runs and stale-output handling.

`--tests` now includes the older syntax tests automatically. It needs
`latex`, `pdflatex`, `latexmk`, `make4ht`, `kpsewhich` and Pandoc; missing tools are reported
as failures. It does not need Chrome or a local web server. Manual screenshots
are rebuilt separately with `./make_release --images`.

Each `*.expected` file records the first intended compiler error, ignoring
line wrapping. A blank file means printable compilation must succeed.
`choice-many` and `bad_language` are valid printable documents, but HTML
conversion must reject them for multiple correct single-choice answers and an
unknown language respectively; their `*.web.expected` files record those
errors. Tests check exit codes and the expected diagnostic, so an unrelated
compiler failure cannot count as a passing negative test.

`tests/tester` remains available as a shortcut for just these TeX/HTML tests.
It delegates to `test_latex.py`, works from any directory, and no longer
requires `ag` or writes build artifacts into `tests/`. Expected diagnostics
should be reviewed when behaviour changes, rather than regenerated blindly.

The main sets of tests for [WebQuiz](https://www.ctan.org/pkg/webquiz/) check that all of the [WebQuiz](https://www.ctan.org/pkg/webquiz/) quizzes in
the doc/examples directory compile properly *and* that they produce appropriate images in
the manual, for example using:

    ./make_release --images

Unfortunately, this test is not completely automatic because it is not
sufficient to only check that these files compile. In addition, it is
necessary to eyeball all of the images in the manual and make sure that
every one of them is correct. In addition:

    doc/makedoc --check-examples

prints missing and unused manual images without requiring a graphical diff tool.

##### Authors

See [CONTRIBUTORS.md](CONTRIBUTORS.md) for individual contributions.

The [LaTeX](https://www.latex-project.org/) component of [WebQuiz](https://www.ctan.org/pkg/webquiz/) was written by Andrew Mathas and the python,
`CSS` and `javascript` code was written by Andrew Mathas (and Don Taylor), based on
an initial prototype of Don Taylor's from 2001. Since 2004 the program has been
maintained and developed by Andrew Mathas. Although the program has changed
substantially since 2004 Don's idea of using TeX 4ht, and some of his code, is
still very much in use.

Copyright (C) 2004-2025

## License

GNU General Public License, Version 3, 29 June 2007

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU_General Public License ([GPL](https://www.gnu.org/licenses/gpl-3.0.en.html)) as published by the Free
Software Foundation, either version 3 of the License, or (at your option) any
later version.

This program is distributed in the hope that it will be useful, but
WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General
Public License for more details.

## README sources

This repository README is maintained by hand; documentation generation only
refreshes its marked badge block. `doc/README.md`, used as the CTAN archive's
single top-level README, is generated from `doc/README-top.md`, the CLI help,
and `doc/README-bottom.md`. Edit those fragments for the CTAN README, then run
`./make_release -g` to regenerate it and the man page.
