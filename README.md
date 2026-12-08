<!--
============================================================================
  WebQuiz | Repository overview and maintainer documentation
============================================================================
  Copyright (C) Andrew Mathas, University of Sydney

  Distributed under the terms of the GNU General Public License (GPL),
  version 3 or later. https://www.gnu.org/licenses/

  This file is part of the WebQuiz system.
  <Andrew.Mathas@sydney.edu.au>
============================================================================
-->

<!-- BEGIN WEBQUIZ BADGES -->
[![Checkout version](https://img.shields.io/badge/version-6.0.0--r4-success)](https://github.com/WebQuiz/WebQuiz)
[![CTAN](https://img.shields.io/ctan/v/webquiz?color=blue)](https://ctan.org/pkg/webquiz)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-important?logo=python&logoColor=white)](https://www.python.org/)
[![LaTeX](https://img.shields.io/badge/LaTeX-008080?logo=latex&logoColor=white)](https://www.latex-project.org/)
[![GPL-3.0-or-later](https://img.shields.io/badge/license-GPLv3%2B-blueviolet)](https://www.gnu.org/licenses/gpl-3.0.en.html)
<!-- END WEBQUIZ BADGES -->

# WebQuiz

**[Read the interactive online manual](https://webquiz.github.io/WebQuiz/webquiz-online-manual.html)**
— try worked quiz examples directly in your browser.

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
[Node.js/npm](https://nodejs.org/)
and
[uv](https://astral.sh/blog/uv)
. On a mac, these dependencies can be installed with:

    brew install imagemagick pandoc uv node
    pnpm add -g sass

Release builds run a pinned version of UglifyJS through `npm exec`; the first
build downloads it into npm's cache. This is a maintainer dependency. Normal
quiz conversion still uses Python's standard library and TeX.

The `check_images.py` script has several Python dependencies, however, [uv](https://astral.sh/blog/uv)
automatically installs these in a virtual environment the first time that the
script is run.

## Checkout development

First clone or download the [WebQuiz github repository](https://github.com/WebQuiz/WebQuiz). On a unix-like system,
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
Use `webquiz --settings quiz.tex` to report the settings actually used by that
quiz, including document overrides and the origin of each value. This reads
the quiz without publishing it.

For shared previews, push a commit containing matching JavaScript and compiled
CSS, then use `https://cdn.jsdelivr.net/gh/WebQuiz/WebQuiz@<commit-sha>/` as the
asset URL. A commit URL fixes the preview to that snapshot without creating or
changing a release tag.

The structure of the files in the [WebQuiz github repository](https://github.com/WebQuiz/WebQuiz) is not suitable
for uploading to [ctan](https://www.ctan.org/). [WebQuiz](https://www.ctan.org/pkg/webquiz/) is not distributed as a [Python3](https://www.python.org/) package
because it fits more naturally into the [LaTeX](https://www.latex-project.org/) ecosystem, since [LaTeX](https://www.latex-project.org/) is a hard
dependency for the program (and [LaTeX](https://www.latex-project.org/) cannot be installed with `pip`!).

The CDN supplies shared JavaScript and styles. Upload the generated HTML **and**
its matching quiz subdirectory (plus any shared `quizindex.js` and authored
images). Browser-marked quizzes require HTTPS, or a localhost server for local
previews; opening the HTML directly with a
`file://` URL cannot fetch the encoded quiz specification in normal browsers.

Browser-marked quiz specifications, including answers and feedback, use
AES-256-GCM with a fresh random key for each build. The key stays in the
matching HTML page, separately from the `wq-*.js` ciphertext. Copying the data
file alone is insufficient to decrypt it. Someone with the complete page can
still recover the key and answers; use `markingmode=grade` for private server
marking. Grade-mode public data contains no model answers or feedback and is
readable so publication checks can verify its contents.

Quiz generation needs only Python's standard library. WebQuiz bundles the AES
block implementation from [pyaes 1.6.1](https://github.com/ricmoo/pyaes/tree/v1.6.1)
under its MIT licence, with a GCM wrapper checked against test vectors and native
Web Crypto. No extra Python package or encryption executable is needed. The
bundled implementation is intended for public quiz data, not general-purpose
secret storage; pure Python does not provide constant-time execution.

Existing unreleased quiz data uses a different format and must be rebuilt.
Successful rebuilds remove obsolete generated `wq-<SHA256>.js` files from the
local quiz directory. Remove obsolete copies from the web server too when
uploading manually. The new runtime rejects the previous data format.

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

The [interactive online manual](https://webquiz.github.io/WebQuiz/webquiz-online-manual.html)
is hosted on GitHub Pages. To build a local copy with the checkout's matching
JavaScript and CSS, run:

```sh
python3 tools/webquiz_pages.py
python3 -m http.server --directory build/pages
```

Open `http://localhost:8000/` to try the manual. The build requires TeX4ht,
make4ht and dvisvgm, and reads the checkout's class files and factory settings.
It leaves the source directory's generated HTML and PDFs alone. MathJax and
mathjs still load from their usual public CDN URLs.

The **Publish online manual** GitHub Actions workflow rebuilds and publishes
the manual when a GitHub release is published. It can also be run manually
from the Actions tab with a branch, tag or commit; the initial default is
`develop`. GitHub Pages must use **GitHub Actions** as its publishing source.
The workflow also lives on the repository's default branch so that release
events and the manual Run workflow button are available there.

The commands in this section require the source checkout. The CTAN archive
contains the installed package layout and does not include `setup.py`,
`check_release` or the `tools/` helpers. Run maintenance commands from the
repository root unless a different directory is shown.

### Preparing a release

First commit your source changes and check out the branch to publish. For a
major release, preview the workflow and then run it with:

```bash
./check_release --release -M --dry-run
./check_release --release -M
```

With `--release`, `-m` selects a minor release, `-M` a major release and `-p` a
patch release (the default). These flags are passed to `git bump`, which decides
the next version, including how to finalise a prerelease. Without `--release`,
`-m` and `-p` retain their manual/PDF build meanings. The version flags are
mutually exclusive. `--release-version X.Y.Z` can check that GitBump selects the
version you expect; it does not override GitBump's version rules.

GitBump supplies the commit and tag messages. No message argument is needed;
use `--message TEXT` only when you want to override its default. The workflow
requires an installed `git bump`, but needs no personal `amend` alias. It keeps
the Python package version in sync and retains the INI file's public header.

GitBump creates the initial local release commit and annotated tag. The workflow
then rebuilds the minified JavaScript, generated documentation, themes,
screenshots and both manuals, and runs all local release checks and tests.
`--jobs N` controls the parallel LaTeX tests. The changelog must already describe
the target release, and screenshot references must already be reviewed.

After validation succeeds, it includes the rebuilt files in the local release
commit and updates the local tag, retaining GitBump's messages. Signed tags are
signed again when their target changes. It then pushes the current branch and
that tag to `origin` in one atomic push, verifies the published CDN files and a
browser quiz, and creates the CTAN ZIP and upload configuration. It does not
upload to CTAN, create a GitHub Release or merge branches.

The workflow starts from a clean checkout and refuses to replace a pre-existing
release tag. Published tags are never moved. Screenshot references are never
approved automatically. `--dry-run` uses GitBump's debug mode to print the plan
without builds, edits, commits, tags or pushes.

If a build, test or push fails, the local commit, tag and generated files remain
for review. Correct the problem and commit any reviewed source or reference
changes, then continue the same unpublished release with:

```bash
./check_release --release --resume
```

`--resume` keeps the existing version and messages, so omit bump flags and
`--message`. Generated files may remain uncommitted; unrelated changes must be
committed first. It checks everything again before publishing. If the tag was
already pushed but CDN checks failed, allow time for the CDN to see it and rerun
plain `./check_release` to verify and package that same release.

The individual steps remain available when you prefer to prepare the release
manually. Before tagging, run the offline checks:

    ./check_release --check-only --skip-cdn

Once the final source and compiled CSS are committed, tag and push that version.
Verify its published assets and a generated quiz with:

    ./check_release --check-cdn

This compares the JavaScript and all CSS themes with the checkout byte for
byte. It then compiles a temporary quiz and checks loading, Unicode feedback,
integer/numeric/multiple-choice grading, saved progress, CSS and MathJax in
headless Chrome. The probe uses factory settings and never submits results.
Online checking requires `uv`, Chrome, TeX and internet access; Selenium is
managed by uv. The standalone checks do not create tags, push commits or upload files;
only the explicit `--release` workflow publishes Git refs.

To check a pushed preview commit before making a release tag:

    ./check_release --check-cdn --cdn-url https://cdn.jsdelivr.net/gh/WebQuiz/WebQuiz@<commit-sha>/

Normal `./check_release` and `./check_release --check-only` include the online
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
quizzes. It also checks a capture fingerprint against the current sources and
settings. Missing or stale capture evidence fails even when a PNG still matches
its reference; run `./check_release --images` to rebuild it.

The ini and `pyproject.toml` versions must agree. The first [CHANGES.md](CHANGES.md)
heading must name that version (`Version 6.0` also matches `6.0.0`). Release
dates must be valid and not in the future, and the copyright end year must
match the release year.

Build the checked CTAN ZIP and upload configuration with:

    ./check_release

Release builds generate `javascript/webquiz.min.js` and its source map,
`webquiz.min.js.map`, while retaining the readable `webquiz.js`. Generated quiz
pages load the minified file. Rebuild these assets after changing the runtime
with `./check_release --minify`; commit all three files before tagging a release,
since the CDN serves the files in the repository.

Release checks verify the source and bundle hashes, their matching source map
and a real Chrome quiz using the exact minified file. This local browser check
works before a CDN tag is published. `--check-only` validates existing assets
without rebuilding them. A stale bundle reports the rebuild command.

`--skip-tests` skips only the regression suite. `--force` permits packaging after
failed checks, but required files must still exist. Failed packaging retains the
previous archive. Reference and diff images are excluded from the archive.

These maintenance actions can be run separately:

    ./check_release --tests
    ./check_release --manual
    ./check_release --images
    ./check_release -it
    python3 setup.py ctan

`check_release` forwards its options to
`python3 setup.py release`. All build commands use the shared Python helper in
`tools/webquiz_build.py`; `doc/makedoc` remains a compatible standalone entry point.
Reports use green ticks and red crosses in a terminal. Release commands print
only whether all images pass or how many fail. Run the screenshot tool directly
for individual failures and optional diffs. Regression tests are grouped under
thematic headings, with one result per group; failure details go into
`tests/.check-test-logs/`. CDN assets and the browser probe each receive a
one-line result; detailed CDN diagnostics are saved in the same log directory.
A final **Test outcome** section separates the overall result from the checks.
PDF builds announce when compilation starts.

| Shortcut | Action |
| --- | --- |
| `./check_release --release` | Rebuild, validate, commit, tag, push and package a stable release |
| `./check_release --release --dry-run` | Preview the release version, branch and steps without changes |
| `./check_release -m` | Rebuild generated sources, CSS themes, images and both manuals |
| `./check_release -p` | Build the main PDF with existing supporting files |
| `./check_release -g` | Regenerate badges, CTAN README, man page, lists, usage and defaults |
| `./check_release -b` | Rebuild CSS themes and theme example sources |
| `./check_release --minify` | Build the minified JavaScript and matching source map |
| `./check_release -i` | Rebuild and compare all manual images |
| `./check_release -t` | Run all regression tests |
| `./check_release -t -j N` | Run tests with at most N parallel LaTeX workers |
| `./check_release -it` | Rebuild images and run tests, returning failure if either fails |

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
language support files. These are used by `webquiz_makequiz.py` when writing
the quiz web pages but we find them by putting them in the LaTeX search
path

## Cascading style sheets

The `CSS` files for [WebQuiz](https://www.ctan.org/pkg/webquiz/) are written using [sass](https://sass-lang.com/). The main files are:

- `webquiz.scss`
- `webquiz-THEME.scss`

The theme files set their palettes using Dart Sass modules and load
`webquiz.scss` with `@use ... with (...)`. Ruby Sass is no longer supported.
See `css/README` for custom themes and CSS custom properties.
Use the documentation command:

    doc/makedoc -t

to generate all of the `CSS` files, together with manual entries for the
themes.

## Javascript

There is one javascript file, `webquiz.js`, in the javascript directory. In
addition, the `quizindex` environment generates the javascript file
`quizindex.js`, that specifies the drop-down menu of quiz titles for the
quizzes in the current directory. If it exists, this file is automatically
loaded at the end of each quiz HTML file. For each quiz,
[WebQuiz](https://www.ctan.org/pkg/webquiz/) writes encoded data describing its
questions and answers, which the quiz page loads automatically.

Each generated page references its own `wq-<SHA256>.js` answer file and embeds
its quiz revision in HTML metadata. WebQuiz publishes resources before the HTML,
then removes older generated hashed data files. The stable `wq-file.js` copy
remains for inspection and capture tools. No separate version file is needed;
old unreleased `wq-version.txt` files are removed on rebuilding. Local images
and private API configuration versions are retained separately.

An open quiz checks its HTML every minute while visible and when returning to
its tab. It compares the quiz revision, independently of the WebQuiz software
version, and reloads if a new build is available. Where the host supplies strong
ETags, HTTP cache revalidation avoids downloading unchanged HTML again. Other
hosts get fresh checks, since Last-Modified timestamps alone can miss two builds
in the same second. The checker parses only the revision metadata, without
loading page images or executing scripts.

A cache-busting URL parameter prevents reusing stale HTML, and a guard prevents
repeated reloads. A cached page whose data has been removed uses the same
recovery path. Failed checks leave an already loaded quiz running and retry
later. Saved progress is restored only if the quiz specification is unchanged;
a changed quiz starts a new attempt.

For a manual upload, copy the new resources before the HTML, then delete obsolete
hashed data files from the server. Deploy the matching `javascript/webquiz.js`, `webquiz.min.js` and `webquiz.min.js.map` when upgrading. A failed conversion,
formatter or publication preserves the previous HTML and answer data. Existing printable PDFs and TeX sidecars are
preserved. Debugging retains TeX4ht diagnostics in the printed build-directory
location.

Numeric, complex and significant-figures answers require the numerical grading
library. If it fails to load or stops working, WebQuiz reports that grading is
unavailable and preserves the previous grade. Integer and text comparisons do
not require this library. Quiz-data and result requests have a 30-second deadline,
including response-body reads, so a stalled submission can be retried.

Timed quizzes retain input as it is entered before the deadline. Expiry grades
that saved snapshot and restores the displayed responses; edits arriving after
the deadline do not count, even when a background tab delays the timer callback.

Each attempt has a stable `attempt_id`, reused on retries and reloads. The sample
CGI recorder deduplicates it under a file lock, with a private write-ahead journal
that recovers partial writes. For browser-calculated scores, the CSV columns
remain `Student`, `Q1`,
..., `Total`. Keep `results/quiz.attempts.json` with `results/quiz.csv` when backing
up, moving or resetting results. A custom receiver should also deduplicate
`attempt_id`; older requests without it retain the legacy append behaviour.
Attempt IDs distinguish retries from separate attempts, and do not authenticate
students or enforce a single-attempt policy.

### Marking modes and private server files

`markingmode=store` is the default: the browser marks the quiz, and an optional
`markingapi={URL}` records its scores. Use `markingmode=grade` to keep correct
answers, comparison rules and feedback out of public quiz data and send responses
for server marking instead:

```latex
\documentclass[markingmode=grade,
  markingapi={/cgi-bin/webquiz_record.py}]{webquiz}
```

Grade mode enables the identifier Start page and Submit button, disables browser
grading and requires a working server endpoint. Static hosting alone cannot run
the supplied receiver. Invalid marking modes fail; the former `external marking`
class option is retired and must be replaced. Grade mode rejects `--debugging`,
whose retained compiler output could expose answers.

Choose separate public and private build destinations with:

```sh
webquiz --marking-mode grade --marking-api /cgi-bin/webquiz_record.py \
  --web-directory /srv/www/quizzes --api-directory /srv/quiz-private quiz.tex
```

The public directory receives `quiz.html` and `quiz/`. The private directory
receives `quiz.json` and immutable `quiz-VERSION.json` files, containing the
mode and, in grade mode, the correct answers. Versioned files keep cached quiz
pages paired with their original marking data: retain them while those pages
may still submit. Store mode with a marking API also generates private
configuration, without model answers. Ordinary self-study quizzes need none.

These flags can be saved as `marking-mode`, `marking-api`, `web-directory` and
`api-directory` in `webquizrc`. The corresponding class keys are `markingmode`,
`markingapi`, `webdirectory` and `apidirectory`. Command-line flags override
class options, which override rc defaults. The converter reads the class options
during conversion, just as it reads command-line settings. Relative build
directories are relative to the source quiz. Without a web directory the public files stay beside the
source; the default API directory is `.webquiz-private` beside it.

The private directory name does not prevent HTTP access. Keep it outside the
public web tree; never upload private JSON, source TeX, XML or answer-containing
PDFs. The converter rejects an API directory inside an explicitly selected public
web directory. When converting a browser-marked quiz to grade mode, use a fresh
quiz name/URL or explicitly remove its old published assets first: previously
published answers cannot be withdrawn from downloaded files.

Install `webquiz_record.py`, `webquiz_grading.py` and `webquiz_config.py` together
on the server. Deploy the private JSON before the matching public quiz, and
launch the receiver with trusted server configuration, for example in a CGI
wrapper:

```sh
#!/bin/sh
exec python3 /opt/webquiz/webquiz_record.py --rcfile /srv/quiz-private/webquizrc
```

The receiver's rc-file might contain:

```ini
api-directory = /srv/quiz-private
results-directory = results
```

It also accepts `--api-directory`, `--results-directory` and
`--marking-mode store|grade`. The mode flag restricts which quiz configurations
that endpoint accepts; it cannot override a grade quiz into trusting browser
scores. The receiver uses each quiz's private JSON to select its mode. A relative
receiver API directory is relative to an explicitly selected `--rcfile`;
otherwise it uses the working directory.

The marking API chooses where results are stored. For the sample receiver,
`--results-directory` overrides `results-directory` in its server rc-file; the
default is `results`. Relative results directories are relative to its API
directory. Quiz conversion does not set this destination. Keep results private too.
Store mode writes per-question marks and a total; grade mode writes responses, per-question marks
and a total. Use separate result directories when changing mode: the CSV columns
differ. The acknowledgement exposes no marks or answers. Numerical server marking
uses a restricted arithmetic parser; consult the manual for supported expressions.

Start pages explain browser storage and any submission to the marking endpoint.
These factual notices do not replace an institution's assessment privacy notice.
Institutions remain responsible for retention, authentication and any
single-attempt policy. Grade mode hides the answer key and recomputes marks on
the server; browser storage and self-entered IDs still do not provide student
authentication or trusted deadlines.

An explicit `--rcfile` must name an existing file and replaces personal defaults
for that run. Missing explicit files fail without updating another file. Saved
text values are quoted, so values such as `Laboratory #1` round-trip. Help and
diagnostics remain available when personal settings or TeX tools are broken.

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

`examples/check_images.py`

Python script for rebuilding manual screenshots and comparing them with reviewed
references. It uses Chrome, Pillow and NumPy; ImageMagick is needed for optional
`--diff` output. Run `check_images.py -h` for its command-line options.

examples/\*.tex  
LaTeX source files for manual. Use `python3 setup.py images --force` to automatically
generate the corresponding `png` files that are required for the manual

### Building the manual from the checkout

`setup.py develop` installs user-wide links, which is useful when all quizzes
should use the development version. It is not required to build the manual.
From the repository root, build the main PDF with existing screenshots and
lists using:

    ./check_release --pdf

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

`doc/examples/check_images.py` compares each manual image with its
`*-good.png` reference. Existing `*-test.png` references are also accepted.
The good images are reviewed renderings at a fixed scale of two pixels per CSS
pixel; ordinary checking never replaces them. Missing references are reported as
failures rather than silently accepting the current output. Successful source
builds record local provenance in `doc/examples/.check-images-cache/`, including
source and asset hashes, capture settings and the resulting PNG hash. These
ignored cache files are separate from the reviewed references; after a clean
checkout or source changes, rebuild with `./check_release --images`. A `--fast`
capture reuses HTML and cannot certify a normal source build for release checks.

Run these commands from the repository root. Captures use a temporary localhost
server for the checkout's JavaScript, CSS and generated pages, so no web-server
installation or development symlinks are needed. TeX sources and private marking
keys stay outside its public files. To use an existing examples server instead,
add `--url http://localhost/WebQuiz/doc/examples`.
The menu uses the checked-in `doc/examples/quizindex-example.js`, so rebuilding
an unrelated quiz index cannot change the screenshots.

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
Question and choice permutations use a fixed seed during capture, saved progress
is cleared, and the clock is frozen. Ordinary quizzes retain their normal random
behaviour.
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
report the failing names and reasons. Direct `check_images.py` runs show every
result by default; add `--quiet` to get failures only. The pause after the image
stage in `-it` is the regression suite, including real TeX builds; in `-m`, the
next stages compile the online and main manuals. Progress messages announce
these stages before waiting for their captured output.
Each image prints a compact tick or cross; detailed build failures are saved
in `doc/examples/.check-images-logs/`.
`--check-only` compares existing PNGs without rebuilding or opening Chrome.
The readiness marker is independent of MathJax's use of `window.status`;
timeouts include the stage and page diagnostics. Quizzes are started before
filling example answers, while the timed example retains its Start page.
`CHANGED` means the PNG was generated and differs from its reference; it is
not a browser failure. Use `--diff` to review it before accepting a new
reference with `--update`. A missing reference can be created with
`--initialise` after reviewing the generated example.

## Tests

`./check_release --tests` (or `-t`) runs Python unittest discovery over
`tests/test_*.py` in this checkout. These regression tests cover:

- `test_encoding.py`: Unicode encoding, feedback, grading, timers,
  navigation and result submission. It also runs `encoding_runtime.cjs` in
  Node.js with a simulated DOM.
- `test_build_docs.py`: deterministic Markdown/man-page generation, metadata badges,
  default settings, failed-build preservation and build ordering.
- `test_manual.py`: manual compilation with Unicode listings, checkout precedence
  and preservation of existing TeX search paths.
- `test_pst2pdf.py`: failed/incomplete PSTricks conversion and safe filenames.
- `test_check_images.py`: screenshot orchestration, reference preservation,
  comparisons and ImageMagick diffs. Chrome and TeX are simulated.
- `test_setup.py`: release checks, archive contents, maintenance commands and
  development links, using isolated fixtures.
- `test_latex.py`: named syntax cases from `tests/latex_cases.py`, including
  the original 13 TeX reproductions under `tests/fixtures/latex/`, checked with
  real LaTeX and TeX4ht in temporary directories.
- `test_latex_constructs.py` and `test_latex_languages.py`: native matrices for
  answers, choices, references, metadata, class options and all interface
  languages, checking XML, quiz data and HTML. See the coverage map in
  [tests/README](tests/README).
- `test_tex_pipeline.py`: failed compiler runs and stale-output handling.

`--tests` includes the older syntax tests automatically. It needs
`latex`, `pdflatex`, `latexmk`, `make4ht`, `kpsewhich` and Pandoc; missing required
tools are reported as failures. Some optional integrations are skipped when
their tools are unavailable. Manual screenshots are rebuilt separately with
`./check_release --images`. Run the standalone Chrome checks separately as
described in [tools/README.md](tools/README.md).

The LaTeX and TeX4ht group runs in up to four separate worker processes.
Choose a smaller worker count on a busy machine, or use one worker when
debugging a failure:

```sh
./check_release --tests --jobs 2
./check_release --tests --jobs 1
```

Full release checks accept the same `--jobs` option. Each group still reports
one summary, with detailed failure output saved under `tests/.check-test-logs/`.

Expected printable and HTML outcomes are defined together in the Python case
catalogue. A successful printable document may still have an intentional HTML
error, such as an unknown interface language or multiple correct single-choice
answers. Tests check exit codes and a specific diagnostic, so an unrelated
compiler failure cannot count as a passing negative test.

`tests/tester` discovers all native `test_latex*.py` modules and works from any
directory. The standalone `.tex` inputs remain useful reproductions; separate
`.expected` files are no longer needed. Update the reviewed Python expectations
when intended behaviour changes.

The main sets of tests for [WebQuiz](https://www.ctan.org/pkg/webquiz/) check that all of the [WebQuiz](https://www.ctan.org/pkg/webquiz/) quizzes in
the doc/examples directory compile properly *and* that they produce appropriate images in
the manual, for example using:

    ./check_release --images

`check_images.py` rebuilds the quizzes, captures them in Chrome and compares the
images against reviewed `*-good.png` references. It also checks capture freshness.
Passing images need no manual inspection. To write a comparison image for each
mismatch, run:

```sh
uv run --script doc/examples/check_images.py --force --diff
```

Review a changed image before accepting it with `--update`; use `--initialise`
for a reviewed example that has no reference. Regenerating references without
review would hide regressions. In addition:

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
`./check_release -g` to regenerate it and the man page.
