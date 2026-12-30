<!-- BEGIN WEBQUIZ BADGES -->
[![version](https://img.shields.io/github/v/tag/WebQuiz/WebQuiz?color=success&label=WebQuiz)](https://github.com/WebQuiz/WebQuiz)
[![CTAN](https://img.shields.io/ctan/v/webquiz?color=blue)](https://ctan.org/pkg/webquiz)
[![LaTeX](https://img.shields.io/badge/LaTeX-008080?logo=latex&logoColor=white)](https://www.latex-project.org/)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-important?logo=python&logoColor=white)](https://www.python.org/)
[![GPL-3.0-or-later](https://img.shields.io/badge/license-GPLv3%2B-blueviolet)](https://www.gnu.org/licenses/gpl-3.0.en.html)
![GitHub Release Date](https://img.shields.io/github/release-date/WebQuiz/WebQuiz?label=released&color=red)
<!-- END WEBQUIZ BADGES -->

# WebQuiz [<img align="right" alt="Online manual" src="https://img.shields.io/badge/Online%20manual-blue?style=for-the-badge">](https://webquiz.github.io/WebQuiz/webquiz-online-manual.html)

_This is the development version of_ [WebQuiz](https://www.ctan.org/pkg/webquiz/). _Most users should use_ [WebQuiz](https://www.ctan.org/pkg/webquiz/)
_as a standard_ [LaTeX](https://www.latex-project.org/) _package by downloading and installing the_ [WebQuiz](https://www.ctan.org/pkg/webquiz/)
_package from_ [ctan](https://www.ctan.org/).

This README file explains how the different components of the development
version of [WebQuiz](https://www.ctan.org/pkg/webquiz/) are organised.

For checkout maintenance, start with [Running checks](#running-checks) or
[Preparing a CTAN release](#preparing-a-ctan-release).

[WebQuiz](https://www.ctan.org/pkg/webquiz/) makes it possible to use [LaTeX](https://www.latex-project.org/) to write interactive web based
quizzes. The quizzes are first written in [LaTeX](https://www.latex-project.org/) and then converted into
HTML files using [WebQuiz](https://www.ctan.org/pkg/webquiz/), which is written in [Python3](https://www.python.org/). The conversion
from [LaTeX](https://www.latex-project.org/) to HTML is done behind the scenes using [TeX4ht](http://www.tug.org/tex4ht/).

Readers can open the gear beside **WebQuiz** in the quiz sidebar to choose
colours, 125% or 150% text, more generous line spacing and a spacious reading
layout. The browser remembers these choices across quizzes on the same website.
**Quiz default** restores the authored value for each control. Authors can hide
only the colour control with `thememenu=false`; the reading aids remain available.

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

The `tools/check_images.py` script has several Python dependencies, however, [uv](https://astral.sh/blog/uv)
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

For temporary work, you can use the package executable without installing links:

```bash
/path/to/WebQuiz/webquiz/webquiz.py quiz.tex
```

I recommend creating a symbolic link to the package executable.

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
local copies of MathJax and mathjs as needed (both have URL settings in the
rc-file). The default CDN setup requires internet
access and permits those third parties to serve scripts on the quiz page.

MathJax and its fonts use exact tested version pins, currently 4.1.3; mathjs is
pinned to 15.3.0. Mathjs evaluates browser-marked `number`, `significant`,
`complex` and `expression` answers; MathJax displays mathematical notation.
Upstream updates do not change published quizzes automatically. Run
`./check_release --check-dependencies` to compare the pins with npm's latest
stable releases; full online release checks include this check and require an
upgrade review when a pin is stale. The offline bundle uses the same renderer
and fonts, and the same mathjs version.

Numerical marking runs in a background Web Worker with a deadline, keeping
expensive calculations away from the page's interface. Numeric quizzes include
a small content-addressed `math-worker-*.js` resource beside their data file;
upload it with the other generated resources. Offline bundles and SCORM include
it automatically. A timeout leaves the answer editable and shows a grading
warning. Custom mathjs URLs must provide a classic browser script that works
inside a worker.

To follow source edits in a local preview, use `webquiz --preview --watch quiz.tex`.
For a self-contained upload, use `webquiz --bundle --local-assets quiz.tex`;
the mathematics assets are downloaded and verified once, then cached. Both
features use only Python's standard library. To put a quiz in Moodle, Canvas or
another learning management system, upload the SCORM 1.2 package made by
`webquiz --scorm quiz.tex`. The manual describes alternative
model answers with `\accept` and the expanded per-quiz diagnostics.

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

### Running checks

Run these from the repository root; none creates a release archive:

```sh
./check_release --tests -w 8           # Python, JavaScript and real LaTeX/TeX4ht regressions
./check_release --browsers -w 8        # Real Chrome integration suite
./check_release --tests --browsers -w 8
./check_release --check-images        # Compare fresh cached screenshots
./check_release --diff-images NAME    # Rebuild stale captures and open changed comparisons
```

These checks work on prereleases. `-w N` sets the common worker limit; the
default is eight. Cold TeX tests still compile real documents. `--images`
forces screenshot regeneration; `--update-images NAME` accepts the selected
references after review. See [Screenshot testing](#screenshot-testing) and
[Tests](#tests) for details. `./check_release -h` lists option descriptions
alphabetically by long name.

### Preparing a CTAN release

| Command                        | Result                                                                                                  |
| ------------------------------ | ------------------------------------------------------------------------------------------------------- |
| `./check_release`              | Validate, then create `webquiz-<version>.zip` and `webquiz.ctan`                                        |
| `./check_release --check-only` | Validate without packaging or rebuilding release assets                                                 |
| `python3 setup.py ctan`        | Package existing manuals/examples and ensure minified JavaScript is current, without release validation |

Neither packaging command uploads anything. Review the ZIP and configuration
before explicitly uploading with `ctanupload -F webquiz.ctan`.

Normal validation requires a stable `X.Y.Z` version. A prerelease such as
`6.0.0-r7` fails that gate; the maintenance checks above remain available.
`setup.py ctan` can create an unchecked prerelease archive for local review.

`./check_release` never changes the version: use `git bump` to do that. To
make a release:

1.  Prepare [CHANGES.md](CHANGES.md) for the intended stable version and commit
    the source changes.
2.  Run `git bump` (`-p`, `-m` or `-M` for a patch, minor or major release).
    It sets the version and release date in `latex/webquiz.ini`, updates the
    version in `pyproject.toml` (marked with `@bump@`), commits these changes
    and tags the commit `vX.Y.Z`. Keep this local tag unpublished until the
    metadata-dependent builds below are complete.
3.  Rebuild with the final version and date already set:

    ```sh
    ./check_release --minify
    ./check_release --manual
    ```

    This order keeps the minified runtime, generated help, screenshots and
    manuals consistent with the release metadata. An image mismatch stops the
    build before the PDF stages. Review the differences, accept only intentional
    changes with `--update-images NAME`, then rerun `./check_release --manual`
    to complete both manuals. Commit any changed tracked outputs
    and refresh only your owned, still-unpublished local tag if HEAD changed.
    The final tag must point to the clean commit that contains those outputs.

4.  Run the local checks, which require HEAD to be this final tag:

    ```sh
    ./check_release --check-only --skip-cdn
    ```

5.  Push the branch and the tag, for example with
    `git push origin develop vX.Y.Z`.
6.  Verify the published files and build the CTAN archive:

    ```sh
    ./check_release
    ```

    This also checks that the tag on `origin` matches the local tag.

If a check fails after the tag is published, fix the problem and tag a new
release with `git bump`: a published tag should never be moved. To check only the published
web assets and a generated quiz, run:

    ./check_release --check-cdn

This compares the JavaScript and all CSS themes with the checkout byte for
byte. It then compiles a temporary quiz and checks loading, Unicode feedback,
integer/numeric/multiple-choice grading, saved progress, CSS and MathJax in
headless Chrome. The probe uses factory settings and never submits results.
Online checking requires `uv`, Chrome, TeX and internet access; Selenium is
managed by uv. The checks never create tags, push commits or upload files.

To check a pushed preview commit before making a release tag:

    ./check_release --check-cdn --cdn-url https://cdn.jsdelivr.net/gh/WebQuiz/WebQuiz@<commit-sha>/

Normal `./check_release` and `./check_release --check-only` include the online
check using the exact version from `latex/webquiz.ini`. A mismatch blocks normal
packaging. `--skip-cdn` is limited to `--check-only`; `--force` remains the explicit
escape hatch for packaging despite failed checks. Development conversions,
`--tests`, documentation and image builds do not run the CDN or dependency
freshness checks. `--check-only --skip-cdn` also skips the online dependency
check, so those validation runs can stay offline.

Checks cover the ini metadata, stable `X.Y.Z` release version, release date,
copyright year, changelog, Python package metadata, clean Git tree, release tag, required
archive files, Python and JavaScript syntax, compiled themes, generated
README/language/theme lists, manuals and LaTeX logs, existing screenshot
comparisons, CDN assets/browser compatibility, and the regression tests. Node.js, Poppler's `pdfinfo`,
NumPy, Pillow and LaTeX (including TeX4ht/make4ht) are needed for the checks.
Screenshot checking uses existing PNGs and does not start Chrome or rebuild
quizzes. It also checks a capture fingerprint against the current sources and
settings. Missing or stale capture evidence fails even when a PNG still matches
its reference; run `./check_release --images` to rebuild it.

The author and package-contact addresses are set separately in `latex/webquiz.ini`.
`author_email` supplies author attribution; `email` supplies the CTAN contact
and Python-package maintainer address. Python author and maintainer metadata
are generated from these fields.

The ini and `pyproject.toml` versions must agree. The first [CHANGES.md](CHANGES.md)
heading must name that version (`Version 6.0` also matches `6.0.0`). Release
dates must be valid and not in the future, and the copyright end years in the
ini file and the README files must match the release year. Tag the release with
`git bump` before running the checks: the tag `vX.Y.Z` for the ini version must
be the latest release tag, HEAD must be its commit and there must be no
uncommitted changes. The same tag must be on `origin`; `--skip-cdn` skips this
online comparison but not the local tag checks.

Release builds retain the readable `javascript/webquiz.js` and generate
`webquiz.min.js` and its source map, `webquiz.min.js.map`. Generated quiz pages
load only the minified file. The readable file makes inspection and modification
easier; the map lets browser debugging tools show original source locations
rather than positions in the minified code. The map includes the original
source and is optional for running a quiz. The CTAN archive includes all three
for use, maintenance and debugging.

Rebuild these assets after changing the runtime
with `./check_release --minify`; commit all three files before publishing the
final release tag, since the CDN serves the files in the repository.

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
    ./check_release -i --tests

`check_release` provides release shortcuts and two namespaces for the complete
builder interfaces: `./check_release images ...` and `./check_release docs ...`.
They forward to `setup.py` and use the shared helper in `tools/webquiz_build.py`.
`python3 setup.py images ...` and `python3 setup.py docs ...` also use these
shared builders.
Reports use green ticks and red crosses in a terminal. `--images` and
`--check-images` print comparison counts; the image namespace supports detailed
per-image results and the backend's full comparison options. Regression tests are
grouped under
thematic headings, with one result per group; failure details go into
`tests/.check-test-logs/`. CDN assets and the browser probe each receive a
one-line result; detailed CDN diagnostics are saved in the same log directory.
A final **Test outcome** section separates the overall result from the checks.
PDF builds announce when compilation starts.

| Shortcut                                   | Action                                                                   |
| ------------------------------------------ | ------------------------------------------------------------------------ |
| `./check_release -m`                       | Rebuild generated sources, CSS themes, images and both manuals           |
| `./check_release -p`                       | Build the main PDF with existing supporting files                        |
| `./check_release -g`                       | Regenerate badges, CTAN README, man page, lists, usage and defaults      |
| `./check_release -t`                       | Rebuild CSS themes and theme example sources                             |
| `./check_release --minify`                 | Build the minified JavaScript and matching source map                    |
| `./check_release -i [names]`               | Rebuild and compare all or selected manual images                        |
| `./check_release -d [names]`               | Reuse fresh screenshots, rebuild stale ones and open changed comparisons |
| `./check_release -u [names]`               | Rebuild selected screenshots and accept them as references               |
| `./check_release --check-images [names]`   | Compare fresh cached screenshots without a browser or TeX                |
| `./check_release --list-images [patterns]` | List matching output names without building                              |
| `./check_release --tests`                  | Run all regression tests                                                 |
| `./check_release --tests -w N`             | Run regression groups with at most N workers                             |
| `./check_release --browsers -w N`          | Run the real Chrome suite with at most N workers                         |
| `./check_release -i --tests -w N`          | Rebuild images and run tests with the same worker limit                  |

`-m` includes the image build, so plain `-mi` rebuilds images once. Image
filters, `--update-images`, `--initialise-images`, cached checks and listing
must be run separately from `--manual`. `-i --tests` runs both image comparisons
and regression tests, returning failure if either stage fails. Maintenance options do not
create a release archive and cannot be combined with release-check or packaging
flags. `--check-only` still means full release validation; use `--check-images`
for a cached screenshot comparison.

Use `./check_release -h` for the generated option help. `-t` means `--themes`;
regression tests use `--tests`, for example `-m --tests` after a manual rebuild.

Use `./check_release docs --help` for individual documentation steps, or
`./check_release images --help` for all image options. For example:

```bash
./check_release docs --generated
./check_release docs --pdf
./check_release --diff-images answer-integer
./check_release --list-images 'theme-*'
./check_release images --force --diff --workers 2 french theme-blue
```

Image commands preserve the uv-managed dependencies and isolated parallel builds.
`--diff-images` (`-d`) selects image checking by itself. It reuses fresh captures
and opens changed comparisons in the default image viewer; add `--no-open` to save
them without launching a viewer. Plain `--images` rebuilds captures and saves
comparison PNGs without opening them. `--workers N` (`-w N`) sets the worker
limit for image stages, regression groups and the real Chrome suite; the default
is eight.
Use `--image-workers N` only when the image stage needs a different limit.
Rebuilding captures needs Chrome, ImageMagick and the TeX toolchain; a temporary
local server starts automatically. Cached checks and
listing do not rebuild examples or start Chrome. Ordinary comparisons preserve
good references and fail on missing or changed images. After inspecting an
intentional change, accept only the reviewed output names with
`./check_release --update-images answer-integer` (`-u` is the short form).
Use `--initialise-images answer-integer` to create a reviewed missing reference
while retaining existing ones. Neither operation happens during ordinary checks.
Both options select image mode themselves. Unambiguous long-option prefixes
also work, including `--upd` and `--update` for `--update-images`, `--initialise`
for `--initialise-images`, and `--diff` for `--diff-images`.
The `-g` action needs Pandoc; `-p` needs LaTeX and latexmk. `-m` needs the full
toolchain and starts its screenshot server automatically. Generated default
settings are taken from the code,
without publishing personal rc-file values.

For checked and unchecked CTAN packaging, see
[Preparing a CTAN release](#preparing-a-ctan-release).

## Python code

The `webquiz/` directory contains **16 Python files**. The CTAN archive installs
14 standalone runtime files together under `scripts/`. The two additional files,
`__init__.py` and `webquiz_console.py`, support Python-package installation and
are not included in that standalone CTAN runtime.

| File                                                   | Role                                                                                                                                        |
| ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------- |
| [`__init__.py`](webquiz/__init__.py)                   | Marks the directory as a Python package; it does not launch the converter.                                                                  |
| [`webquiz.py`](webquiz/webquiz.py)                     | Main standalone command-line program: processes options and settings, then starts conversion or the requested author tools.                 |
| [`webquiz_aes.py`](webquiz/webquiz_aes.py)             | Bundled AES implementation used by the specification codec; retains the upstream pyaes MIT licence.                                         |
| [`webquiz_author.py`](webquiz/webquiz_author.py)       | Local previews and watching, upload bundles and SCORM packages, effective-settings reports and build diagnostics.                           |
| [`webquiz_codec.py`](webquiz/webquiz_codec.py)         | Reads and writes quiz specifications, including encrypted browser-marked data and the answer-free public grade-mode format.                 |
| [`webquiz_config.py`](webquiz/webquiz_config.py)       | Shared configuration discovery, rc-file parsing, typed setting validation, theme names and mathematics-library version pins.                |
| [`webquiz_console.py`](webquiz/webquiz_console.py)     | Python-package console-entry adapter: runs the sibling `webquiz.py` with its standalone module imports.                                     |
| [`webquiz_grading.py`](webquiz/webquiz_grading.py)     | Validates private answer keys and submitted responses, and compares answers for server-side grading, including bounded numeric expressions. |
| [`webquiz_layout.py`](webquiz/webquiz_layout.py)       | Default formatter that assembles the final quiz page from templates and generated quiz content.                                             |
| [`webquiz_makequiz.py`](webquiz/webquiz_makequiz.py)   | Coordinates TeX/TeX4ht conversion and XML processing, then generates HTML, specification files and quiz resources.                          |
| [`webquiz_offline.py`](webquiz/webquiz_offline.py)     | Downloads, verifies and caches optional MathJax, font and mathjs assets for local upload bundles.                                           |
| [`webquiz_record.py`](webquiz/webquiz_record.py)       | Optional POSIX CGI results receiver: records attempts in SQLite with CSV exports and can grade responses against private answer keys.       |
| [`webquiz_resources.py`](webquiz/webquiz_resources.py) | Relocates public diagrams, stylesheets and their dependencies, rewrites relative links and assigns versioned resource filenames.            |
| [`webquiz_templates.py`](webquiz/webquiz_templates.py) | Shared HTML templates, browser bootstrap fragments and command-line messages.                                                               |
| [`webquiz_util.py`](webquiz/webquiz_util.py)           | Shared metadata, command execution, TeX-file lookup, formatter loading, diagnostics and HTML helpers.                                       |
| [`webquiz_xml.py`](webquiz/webquiz_xml.py)             | Reads the TeX4ht-generated XML into quiz objects and resolves document settings.                                                            |

Checkout links and TeX installations run `webquiz.py` directly. From the
repository root, for example, run `python3 webquiz/webquiz.py --help`.
Python-package installations expose the same program through the
`webquiz_console.py` adapter; they still need the external TeX tools for LaTeX conversion.

The converter needs no third-party Python packages: it uses the standard
library and the bundled AES implementation. Converting LaTeX source additionally
requires a TeX engine, TeX4ht and make4ht. The optional results receiver is a
separate server deployment and uses POSIX `fcntl` locking and Python's SQLite
support.

### Maintainer Python helpers

The top-level [`setup.py`](setup.py) implements the maintainer commands behind
`check_release`. The `tools/` directory contains their build and verification
helpers, separate from the installed quiz converter. Detailed commands and
workflows are described in [tools/README.md](tools/README.md).

| File                                                       | Role                                                                                                                 |
| ---------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| [`__init__.py`](tools/__init__.py)                         | Marks the maintainer helpers as a Python package.                                                                    |
| [`check_browsers.py`](tools/check_browsers.py)             | Runs the real Chrome checks with a shared worker limit and separate logs.                                            |
| [`webquiz_process.py`](tools/webquiz_process.py)           | Coordinates owned browser/image workers, cancellation, deadlines and child-process cleanup using public Python APIs. |
| [`check_images.py`](tools/check_images.py)                 | Builds manual screenshots, compares reviewed references and writes image diffs.                                      |
| [`check_tests.py`](tools/check_tests.py)                   | Discovers regression tests, groups them and schedules units using saved timing hints.                                |
| [`webquiz_assets.py`](tools/webquiz_assets.py)             | Builds and validates the minified JavaScript and matching source map.                                                |
| [`webquiz_build.py`](tools/webquiz_build.py)               | Generates documentation, themes and examples, coordinates screenshots and builds the PDF manuals.                    |
| [`webquiz_cdn.py`](tools/webquiz_cdn.py)                   | Compares published assets with the checkout and exercises a generated quiz against them in Chrome.                   |
| [`webquiz_dependencies.py`](tools/webquiz_dependencies.py) | Compares the pinned mathematics packages with upstream stable releases without changing their versions.              |
| [`webquiz_pages.py`](tools/webquiz_pages.py)               | Builds and validates the static interactive manual and its assets for GitHub Pages.                                  |
| [`webquiz_release.py`](tools/webquiz_release.py)           | Checks local and published release tags; it does not bump versions, create tags or push.                             |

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

    ./check_release docs --themes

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

Number, expression, complex and significant-figures answers require the numerical grading
library. If it fails to load or stops working, WebQuiz reports that grading is
unavailable and preserves the previous grade. Integer and text comparisons do
not require this library. Quiz-data and result requests have a 30-second deadline,
including response-body reads, so a stalled submission can be retried.

Timed quizzes retain input as it is entered before the deadline. Expiry grades
that saved snapshot and restores the displayed responses; edits arriving after
the deadline do not count, even when a background tab delays the timer callback.

Each attempt has a stable `attempt_id`, reused on retries and reloads. The sample
CGI recorder stores attempts in a private SQLite database and recovers partial
CSV exports. Each configured quiz version has its own export stream, so changing
the question count does not block submissions from retained older pages. For
browser-calculated scores, the CSV columns remain `Student`, `Q1`, ..., `Total`.
Back up, move or reset the complete private results directory while the receiver
is stopped. The first upgraded request imports an existing CSV and attempt
journal without discarding them. Stop old receiver processes before upgrading;
do not run old and new receivers against the same results directory.
A custom receiver should also deduplicate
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

From a source checkout, build the package documentation with:

    ./check_release --manual

This rebuilds the CSS, generated supporting files, screenshots and both manual
PDFs. It requires the full documentation toolchain, including
[ImageMagick](https://imagemagick.org/).

The main files in the documentation directory are:

webquiz.tex  
LaTeX source for the [WebQuiz](https://www.ctan.org/pkg/webquiz/) manual

webquiz-online-manual.tex  
LaTeX source for the online [WebQuiz](https://www.ctan.org/pkg/webquiz/) manual

credits.tex  
LaTeX source for the credits file

examples  
directory of [WebQuiz](https://www.ctan.org/pkg/webquiz/) code snippets that are included in the manual

examples/\*.tex  
LaTeX source files for manual. Use `./check_release --images` to automatically
generate the corresponding `png` files that are required for the manual

### Building the manual from the checkout

`setup.py develop` installs user-wide links, which is useful when all quizzes
should use the development version. It is not required to build the manual.
From the repository root, build the main PDF with existing screenshots and
lists using:

    ./check_release --pdf

Or, from `doc`, run `latexmk -pdf webquiz.tex`. The local `.latexmkrc`
selects this checkout's `latex` directory. The shared documentation builder sets `TEXINPUTS`
for all its child commands and uses the checkout's Python CLI. Both preserve
existing search paths and TeX's default packages, without changing installed
files. `latexmk` runs the necessary LaTeX/index passes automatically.
`./check_release docs --all` additionally rebuilds the supporting files, images and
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

[`tools/check_images.py`](tools/check_images.py) compares each manual image with its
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
pass `--url http://localhost/WebQuiz/doc/examples` through the
`./check_release images ...` namespace.
The menu uses the checked-in `doc/examples/quizindex-example.js`, so rebuilding
an unrelated quiz index cannot change the screenshots.

    ./check_release --diff-images
    ./check_release -d -w 8 answer-integer
    ./check_release --list-images 'theme-*'
    ./check_release --check-images --diff-images answer-integer
    ./check_release --diff-images --no-open 'theme-*'

Trailing arguments match the output names listed by `--list-images`; one source
can supply several named views. Quote shell patterns such as `'theme-*'`.
Listing does not build anything. `--check-images` checks existing PNGs and capture provenance
without rebuilding or opening Chrome; stale or missing capture evidence fails.
`--diff-images` (`-d`) alone selects image checking. It reuses captures whose
provenance is fresh and rebuilds only missing or stale captures.
`--images --diff-images` has the same reuse behaviour; plain `--images` forces
regeneration and saves comparison PNGs without opening a viewer.
`--check-images --diff-images` stays cache-only: missing or stale captures fail
rather than being rebuilt.

For each changed pair, `--diff-images` writes and opens `*-diff.png` in the
default image viewer. The three panels show the current rendering, red differences over the
reference, and the approved reference labelled "good". Limit names or patterns to
review a subset. `--no-open` saves the comparison PNGs without opening them,
which is useful in CI or a terminal without a desktop. If a viewer cannot be
launched, the command prints a warning and the saved comparison path; it keeps
checking the other images. Passing comparisons and missing references do not
open a viewer. A size
change always fails comparison; otherwise the default allows 0.05 percent of
pixels to differ by more than 8 levels in any RGB channel. Use
`./check_release images --threshold PERCENT ...` to change the percentage.

A checking run exits with status 1 for changed or missing reference images,
rendering errors, or failed commands. The previous manual PNG is preserved if
generation fails. The full `./check_release images ...` interface also accepts
`--fast` to skip the WebQuiz build, `--list` for expanded output names, and
`--url`/`--examples-dir` for a different development server or examples directory.
ImageMagick's `magick` command handles generated image processing and optional diffs;
Chrome is started only when an HTML image actually needs regenerating.
Independent sources run in parallel (up to eight workers by default). The root
`--workers` (`-w`) sets the limit for image builds, every regression group and
the real Chrome suite (`--browsers`), including combined commands such as
`-i --tests`. `--image-workers` overrides only the
image stage; the image namespace also accepts its backend `--workers` option.
Aliases of the same source share a worker. Each build uses an isolated directory
and the checkout's LaTeX files.
`--scale` sets the pixel
scale (default 2); changing it requires reviewing and updating references.
Question and choice permutations use a fixed seed during capture, saved progress
is cleared, and the clock is frozen. Ordinary quizzes retain their normal random
behaviour.
`*-good.png` files belong in Git: they record the previously reviewed result,
so a rendering change remains visible in the diff. Generated screenshots,
comparison images and worker directories are not reference sources.

For a deliberate layout change, first rebuild and compare, inspect
the new screenshot and its diff, then accept only the reviewed image names:

```bash
./check_release --diff-images breadcrumbs breadcrumbs-dropdown
# Inspect both screenshots and their diffs before accepting them.
./check_release --update-images breadcrumbs breadcrumbs-dropdown
./check_release --check-images breadcrumbs breadcrumbs-dropdown
```

With release shortcuts, `--update-images` (or `-u`) selects image mode,
regenerates the selected screenshots and accepts them as references. For a
reviewed example with no reference, use
`./check_release --initialise-images NAME`; this selects image mode, creates
missing references and retains existing ones. Do not combine reference updates or image filters
with `--manual`; run these image commands separately. `--diff-images` is an image action
on its own and can also be combined with `--images` or `--check-images`.

Do not update every reference just to make a failing run green. A missing
navigation control, for example, can be either an intended layout change or a
regression; check what the page actually does before accepting the image.

`-i` and `-i --tests` print image pass/failure counts. The quiet image stage of `-m`
reports discrepancies and saves diffs without launching viewers; request
`--manual --diff-images` explicitly to open them. `./check_release images ...` runs show every result by
default; add `--quiet` to get failures only. The pause after the image
stage in `-i --tests` is the regression suite, including real TeX builds; in `-m`, the
next stages compile the online and main manuals. Progress messages announce
these stages before waiting for their captured output.
The image namespace prints a compact tick or cross for each result; detailed
build failures are saved
in `doc/examples/.check-images-logs/`.
`./check_release --check-images` compares existing PNGs without rebuilding or
opening Chrome. The image namespace also retains the backend's
`./check_release images --check-only` form. The release-level
`./check_release --check-only` runs full release validation and cannot be
combined with image actions.
The readiness marker is independent of MathJax's use of `window.status`;
timeouts include the stage and page diagnostics. Quizzes are started before
filling example answers, while the timed example retains its Start page.
`CHANGED` means the PNG was generated and differs from its reference; it is
not a browser failure. Use `--diff-images` to review it before accepting a new
reference with `--update-images`. A missing reference can be created with
`--initialise-images` after reviewing the generated example.

## Tests

Run the regression suite from the repository root:

```sh
./check_release --tests -w 8
```

This discovers `tests/test_*.py` and reports the following groups. The
“Browser behaviour” group exercises JavaScript with Node.js and a simulated DOM;
real Chrome checks are a separate action.

| Group                        | Main coverage                                                                                                          |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| Browser behaviour            | Encoding, grading, feedback, saved progress, timers, navigation, MathJax startup and source/minified JavaScript parity |
| LaTeX and TeX4ht             | Native syntax, constructs, languages, formatting, graphics, XML/DTD validation and compiler failure handling           |
| Settings and results         | CLI/configuration precedence, author tools, recording, retries and results storage                                     |
| Conversion and publication   | File handling, output directories, cleanup and preservation of working output after failure                            |
| Appearance and documentation | Themes and contrast, translations, generated documentation, manual compilation and screenshot tooling                  |
| Packaging and release        | Metadata, release gates, CTAN archives, published-asset verification fixtures and dependency-version checks            |
| Other checks                 | Remaining modules, including platform-workflow and real-browser-runner orchestration regressions                       |

The suite needs Python 3.12 or later, NumPy, Pillow and setuptools in the
Python environment used to run it. Install Node.js for JavaScript checks,
Pandoc for Markdown/man-page generation, and `xmllint` (libxml2) for DTD tests.
Native tests need a TeX distribution providing `latex`, `pdflatex`, `make4ht`
and `kpsewhich`; manual tests also need `latexmk`. Missing required tools fail
explicitly. Dart Sass enables theme compilation/contrast tests; ImageMagick
(`magick`) enables image-diff integration tests. Optional integrations, including
some PSTricks checks, are skipped when their tools are unavailable.

Each group uses up to eight worker processes by default. `--workers N` (`-w N`)
sets the limit for every selected regression group, image stage and real Chrome
suite in the same command. Groups and stages run in sequence. Use fewer workers
on a busy machine, or one for serial debugging:

```sh
./check_release --tests --workers 2
./check_release --tests --workers 1
./check_release --tests --browsers -w 8
```

Every selected test runs on each invocation. Saved durations in the ignored
`tests/.check-test-logs/timings.json` guide the dynamic worker queue; they do not
cache test results. Cold native runs still compile real fixtures. Failures retain
the group's detailed output under `tests/.check-test-logs/`.
Ctrl-C stops queued work and terminates the runner's active worker processes
and their compiler children. Interrupted runs return status 130 and retain
partial diagnostics; they are never reported as a successful check.

For a smaller development loop, select a module with unittest:

```sh
python3 -B -m unittest discover -s tests -p test_settings_recovery.py -v
python3 -B -m unittest discover -s tests -p test_setup.py -v
python3 -B -m unittest discover -s tests -p test_encoding.py -v
python3 -B -m unittest discover -s tests -p test_themes.py -v
```

The first three use isolated fixtures without compiling TeX or opening Chrome;
`test_setup.py` still needs Pandoc and setuptools, and `test_encoding.py` needs
Node.js. `test_themes.py` compiles temporary CSS with Dart Sass. Screenshot-tool
regressions in `test_check_images.py` mostly simulate Chrome and conversion, but
also include real ImageMagick tests and a native shared-input conversion check
when those tools are installed.

To select a thematic group and retain its JSON timing report, use the grouped
runner directly. `--group` is repeatable; `--jobs` (`-j`) sets its worker limit:

```sh
python3 -B tools/check_tests.py --group "LaTeX and TeX4ht" --jobs 8 --report /tmp/webquiz-tex-tests.json
```

The report records group, worker and scheduling-unit timings and skipped tests.
The release wrapper uses a temporary JSON report; use the direct runner when
you want to keep one.

Native LaTeX cases are defined in `tests/latex_cases.py` and the
`tests/fixtures/latex/` reproductions, with additional construct and language
matrices in `test_latex*.py`. Expected printable and HTML outcomes are separate:
a successful printable document can intentionally fail HTML conversion. Tests
require the intended diagnostic and exit status, so an unrelated compiler failure
cannot satisfy a negative case. Builds use the checkout's LaTeX files and keep
their output and font caches in temporary directories. The convenience runner
works from any directory and selects every `test_latex*.py` module:

```sh
/path/to/WebQuiz/tests/tester -v
```

Review changes to the Python expectations; there are no separate `.expected`
files to regenerate. See [tests/README](tests/README) for the construct coverage
map and individual test details.

Run the grouped real Chrome checks separately, or combine them with `--tests`
as shown above:

```sh
./check_release --browsers -w 8
python3 -B tools/check_browsers.py --jobs 2 --only interface --only start-page
uv run --script tests/browser_mathjax.py --output /tmp/webquiz-mathjax
```

These checks use XML fixtures and require `uv` and Chrome, without native
TeX compilation. `uv` manages each script's Selenium dependency. Initial dependency,
driver and verified asset downloads may need internet access. The grouped suite
covers interface/accessibility, start pages, reloads, external marking, numerical
dependency failures, real mathjs grading, offline MathJax, author workflows and
SCORM. Its logs, screenshots
and JSON reports live under `tests/.check-test-logs/browsers/` unless the direct
helper's `--output` selects another directory. Live CDN and upstream-version
verification are separate release checks, independent of `--tests`.

The default browser suite also scans every colour theme and French/Arabic pages
with checksum-pinned axe-core. Native Firefox, Edge and Safari checks are
available explicitly:

```sh
python3 -B tools/check_browsers.py --only firefox --only edge --jobs 2
python3 -B tools/check_browsers.py --only safari --jobs 1
```

Selected browsers must be installed; Safari needs macOS and remote automation
enabled. See [browser and screen-reader checks](tests/ACCESSIBILITY.md) for native
browser setup, public fixtures and human VoiceOver/NVDA test steps. Automated
checks retain violations and items needing human review; they do not certify
screen-reader usability.

[Continuous integration (CI)](.github/workflows/checks.yml) runs selected CLI and Chrome checks on
Windows, macOS and Linux, and native `test_latex_additions.py` checks on macOS and
Linux. It does not replace the complete local regression run.
The macOS CLI and LaTeX jobs use `macos-26-intel`; native Safari uses
`macos-15-intel`, with the image's preinstalled browser and matching driver.
It also runs the fast grouped-runner/maintenance tests on Python 3.12, including
a native Windows console cancellation fixture, and selects Firefox on Linux,
Edge on Windows, Safari on macOS and the full Chrome accessibility scan.

Manual screenshots are rebuilt and compared separately with
`./check_release --images`. `--diff-images` reuses fresh captures and rebuilds
stale ones; `--check-images` checks cached capture provenance and compares PNGs
without TeX or Chrome. For generation, review and reference updates, see
[Screenshot testing](#screenshot-testing). To check missing and unused manual
images without starting a browser, run:

```sh
./check_release docs --check-examples
```

## README sources

The repository README file is maintained by hand; documentation generation only
refreshes its marked badge block. `doc/README.md`, used as the CTAN archive's
single top-level README, is generated from `doc/README-top.md`, the CLI help,
and `doc/README-bottom.md`. Edit those fragments for the CTAN README, then run
`./check_release -g` to regenerate it and the man page.

## Authors

See [CONTRIBUTORS.md](CONTRIBUTORS.md) for individual contributions.

The [LaTeX](https://www.latex-project.org/) component of [WebQuiz](https://www.ctan.org/pkg/webquiz/) was written by Andrew Mathas and the python,
`CSS` and `javascript` code was written by Andrew Mathas (and Don Taylor), based on
an initial prototype of Don Taylor's from 2001. Since 2004 the program has been
maintained and developed by Andrew Mathas. Although the program has changed
substantially since 2004 Don's idea of using TeX 4ht, and some of his code, is
still very much in use. The code was written "by hand" up until a preliminary draft
of v6.0.0, after which ChaptGPT and Claude were used to improve and extend the code.

Copyright (C) 2004-2026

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
