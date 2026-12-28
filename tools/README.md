<!--
============================================================================
  WebQuiz | Maintainer tool documentation
============================================================================
  Copyright (C) Andrew Mathas, University of Sydney

  Distributed under the terms of the GNU General Public License (GPL),
  version 3 or later. https://www.gnu.org/licenses/

  This file is part of the WebQuiz system.
  <andrew.mathas@gmail.com>
============================================================================
-->

# Maintainer tools

`webquiz_build.py` implements documentation and theme builds and coordinates
screenshots through `check_images.py`. They serve `./check_release docs ...`,
`./check_release images ...` and the corresponding `setup.py` commands.
`check_images.py` builds screenshots in `doc/examples/`, compares reviewed
references and writes image diffs; its cache and logs also stay there.
`webquiz_cdn.py` verifies published assets and
exercises them in Chrome; it runs as a uv script with its own dependencies.
`check_tests.py` discovers all tests and reports thematic groups, saving full
failure logs under `tests/.check-test-logs/`.
`webquiz_process.py` owns browser/image worker processes and stops active and
queued work with bounded child-process cleanup on supported Python versions.
Browser runs retain completed `results.json` rows plus an explicit interrupted
`summary.json`. The `--images` and `--check-images`
shortcuts print comparison counts; the image namespace exposes per-image results
and all backend reporting
options. Theme builds require Dart Sass 1.79 or newer.
Screenshot captures start their own temporary localhost server; `--url` selects
an existing server when needed. Only public quiz files and web assets are served.
Use `./check_release -h` for generated option help and the supported entry points.
At the package root, `-t` means `--themes`; run regression tests with `--tests`,
for example `-i --tests` or `-m --tests`.

## Documentation and image commands

Use `./check_release docs --help` for individual documentation builds, and
`./check_release images --help` for the full screenshot interface. Both namespaces
forward all following arguments to the shared builders. For example:

```sh
./check_release docs --generated
./check_release docs --pdf
./check_release docs --check-examples
./check_release images --force --diff --workers 2 --threshold 0.05 --scale 2 answer-integer
```

The image namespace supports backend options such as `--threshold`, `--scale`,
`--url` and `--examples-dir`. Root `--workers` (`-w`) sets the worker limit for
images, regression groups and the real Chrome suite together, with a default
of eight. `--image-workers` overrides only
the image stage when a different limit is needed. Options after
the `images` namespace retain their backend names, including `--update`,
`--diff` and `--workers`.
`python3 setup.py docs ...` and `python3 setup.py images ...` use the same
builders.

The release shortcuts cover the common screenshot workflow:

```sh
./check_release --list-images 'answer-*'
./check_release --diff-images --workers 8 answer-integer
# Inspect the generated screenshot and diff before accepting an intentional change.
./check_release --update-images answer-integer
./check_release --check-images answer-integer
```

Trailing names or patterns select the listed output names; quote shell patterns.
`--diff-images` (`-d`) selects image checking on its own, reuses fresh captures
and rebuilds only missing or stale ones. It opens changed comparisons in the
default image viewer. `--images --diff-images` also reuses fresh captures; plain `--images`
(`-i`) forces regeneration and saves comparison PNGs without opening a viewer.
With no filter, all outputs are selected.
`--check-images` compares existing PNGs and verifies capture provenance without
TeX or a browser. Missing or stale captures fail. `--list-images` only lists names
and does not build or compare images. `--check-images --diff-images` opens changed
comparisons without rebuilding stale captures. ImageMagick produces three
panels in `*-diff.png`: the current image, red differences over the reference,
and the reference labelled "good". Passing images and missing
references do not open viewers. Use `--no-open` to save without display in CI
or a terminal without a desktop; viewer-launch errors print the saved path and
do not abort the remaining comparisons. Mismatches still fail the image check.

Independent sources use up to eight image workers by default. Set `--workers N`
(`-w N`) at the root to choose the same limit for images and all regression
groups. `--image-workers N` overrides only the image stage, including in
`--manual`. The image namespace keeps its backend `--workers N` option.
Aliases of one source share a worker.

`--update-images NAME` (or `-u NAME`) selects image mode, regenerates and
accepts the selected references. Use `--initialise-images NAME` after reviewing
an example whose reference is missing; existing references are retained. Ordinary
checks never accept new references. Review individual changes before accepting
them, and avoid updating every reference simply to clear failures.

`--initialise-images` also selects image mode itself. Unambiguous long-option
prefixes work, including `--upd` or `--update` for `--update-images`,
`--initialise` for `--initialise-images`, and `--diff` for `--diff-images`.
In release shortcuts, `--diff-images` is an image action on its own;
`--no-open` requires an image comparison action or `--manual` and cannot be
used with listing. In the image namespace,
pair `--no-open` with `--diff`. The release flag `--check-only` still runs full
release validation and cannot be combined with image actions; cached screenshot
checks use `--check-images` (or the backend form `images --check-only`).
Plain `-mi` builds images once because the manual build already includes them.
Manual builds save comparison PNGs without opening viewers; add `--diff-images`
explicitly to display them.
Run image filters, updates, initialisation, cached checks and listing
separately from `--manual`. `-i --tests` runs both stages and returns failure if image
comparisons or tests fail. These maintenance actions do not create a release
archive.

Every regression group uses up to eight worker processes by default. Each worker
loads its tests afresh and keeps its own captured output.
`./check_release --tests --workers 1` runs each group with one worker for debugging;
`--workers N` (`-w N`) also applies to image stages, the real Chrome suite
(`--browsers`) and full release checks.
Cold LaTeX runs still compile real fixtures. For cached screenshot comparisons
without regression tests, use `--check-images`, or `--diff-images` to rebuild
only stale captures and display changes. To run just the native group:

```sh
python3 -B tools/check_tests.py --group "LaTeX and TeX4ht" --jobs 8 --report /tmp/webquiz-tex-tests.json
```

Workers take independent methods or whole classes from a dynamic queue;
shared class fixtures stay together. Previous unit durations in the ignored
`tests/.check-test-logs/timings.json` file guide longest-first ordering on later
runs. Every selected test still runs. The JSON report includes group elapsed
times, worker counts, skipped tests, unit durations and worker active totals.
Console output remains grouped, and failure logs include output from all
workers and their child processes.
Ctrl-C stops dispatch and cleans up the runner's workers and owned compiler
children. Interrupted runs return 130; their JSON reports identify unfinished
tests and retain completed results and partial failure logs.

`webquiz_pages.py` builds the interactive manual in `build/pages`, using
fresh TeX4ht output and copies of the matching JavaScript source, minified runtime, source map and compiled themes.
It uses factory settings, keeps compiler products outside the published tree,
checks local resource links, and preserves the previous site if a rebuild
fails. It needs no Python dependencies beyond the standard library.
`.github/workflows/manual-pages.yml` publishes this output through GitHub
Pages on a published release or a manual workflow run. The workflow's copy
on the default branch must be kept in sync when the workflow changes.

These helpers are included in Python source distributions, but are excluded
from the installed Python package and the CTAN runtime archive. `build/` is
reserved for generated packaging output.

## Release tags and archives

`webquiz_release.py` checks the release tags for `./check_release`, which never
changes the version. Normal validation requires a stable `X.Y.Z` version, with
its latest tag `vX.Y.Z` at clean HEAD. Finalise version/date metadata before
rebuilding the runtime, screenshots and manuals. If a version helper tags
immediately, changed tracked build outputs require a commit and a refresh of
the owned, still-unpublished local tag before validation or pushing.
See [Preparing a CTAN release](../README.md#preparing-a-ctan-release) for the
build order and the checked/unchecked ZIP commands. Neither path uploads files.
Online checks also require the same tag on `origin`;
`--check-only --skip-cdn` retains local tag checks while skipping the online
tag comparison, CDN and dependency-freshness checks.

`tests/test_release_tags.py` checks this against temporary local repositories
and bare remotes. Tests never push to GitHub.

## JavaScript release assets

`webquiz_assets.py` keeps `webquiz.js` readable and builds `webquiz.min.js` plus
`webquiz.min.js.map` with UglifyJS 3.19.3. The builder uses `npm exec` and caches
the pinned maintainer tool; it adds no Python runtime dependency. Source maps
use relative filenames and include the original source and licence notice.

Normal release builds generate these assets before running checks. Use
`./check_release --minify` to rebuild them while developing, optionally followed
by `--tests`. Commit the source, bundle and map together before creating a tag.
`--check-only` never rebuilds them. Content hashes detect stale or modified
assets independently of checkout timestamps.

The release gate exercises the actual minified file in Chrome on localhost,
including Web Crypto, Unicode grading and feedback-list layout, without a
published CDN tag or external marking endpoint. Detailed failures are saved in
`tests/.check-test-logs/local-web-assets.log`. CDN verification separately
compares the published source, bundle, source map and themes with the checkout.
The Node regression suite also exercises precision, shuffling, feedback and
saved progress against the minified runtime.

## Browser dependencies

The default MathJax and mathjs URLs are pinned in
`webquiz/webquiz_config.py`. Their URLs can be overridden through the
`mathjax` and `mathjs` rc settings. MathJax 4.1.3 and its matching New Computer
Modern fonts are pinned online and in local bundles, as is mathjs 15.3.0.
The runtime waits for modern
MathJax startup and queues promise-based typesetting; custom MathJax 2 URLs retain
their legacy interface support.

Run `./check_release --check-dependencies` to compare the exact renderer, font
and mathjs pins with npm's latest stable tags. Full online release checks include this gate;
`--check-only --skip-cdn` skips it. A newer release is a prompt to review and test
an upgrade, and does not change runtime URLs. Registry failures are reported
separately from stale pins. Existing `--force` can override failed packaging checks.
Keep configuration URLs, offline versions and verified checksums in step.

When updating either dependency, run `python3 -m unittest discover -s tests`,
then the real Chrome checks using the checkout:

```sh
uv run --script tests/browser_interface.py --output /tmp/webquiz-interface
uv run --script tests/browser_encryption.py --output /tmp/webquiz-encryption
uv run --script tests/browser_reload.py --output /tmp/webquiz-reload
uv run --script tests/browser_dependencies.py --output /tmp/webquiz-dependencies
uv run --script tests/browser_mathjax.py --output /tmp/webquiz-mathjax
uv run --script tests/browser_mathjs.py --output /tmp/webquiz-mathjs
uv run --script tests/browser_start_page.py --output /tmp/webquiz-start-page
uv run --script tests/browser_external.py --output /tmp/webquiz-external
./check_release --images
```

The encryption check exercises native Web Crypto, a separate script origin,
moved quiz pages and rejected tampering. It also checks the message shown on an
insecure HTTP page.

The mathjs check uses the verified browser bundle with external requests blocked.
It exercises all four numerical comparisons, rejects expressions that change
mathjs configuration, and checks that subsequent grading still works. The Node
runtime tests use a controlled evaluator, so they cannot establish compatibility
with a new upstream library by themselves. Also navigate between discussion
headings containing mathematics and review screenshots before replacing references.

## Recording larger cohorts

The sample CGI receiver uses SQLite transactions and indexed attempt identifiers,
with Unix `fcntl` locks coordinating recoverable CSV exports. Submissions no longer
read or rewrite the entire attempt history. Each configured version has its own
export stream, so retained versions may have different question counts.

Stop old receiver processes before upgrading. The first upgraded request imports
the historical CSV and JSON attempt journal, retains the original files, and
keeps old attempt IDs reserved. Back up, move or reset the entire private results
directory while the receiver is stopped; the database, recovery marker and CSV
exports belong together. Benchmark the deployment at the expected class size,
and provide institutional authentication, request quotas and attempt/deadline
policies as needed.

## Automated platform and browser checks

`./check_release --browsers` runs the real Chrome interface, start-page,
revision-reload, external-marking, numerical-dependency, real mathjs, offline MathJax,
author-workflow and SCORM checks. Full release checks run this group
automatically; `--tests` selects the ordinary regression suite.
The browser scripts run in parallel with up to eight workers by default.
Root `--workers N` (`-w N`) sets their limit too; use one worker to run them
serially while debugging:

```sh
./check_release --browsers --workers 2
./check_release --browsers --workers 1
```

The helper also accepts `--jobs N` (`-j N`) and repeated `--only` filters for
targeted checks, for example:

```sh
python3 -B tools/check_browsers.py --jobs 2 --only interface --only start-page
```

Detailed browser reports are retained in `tests/.check-test-logs/browsers/`.
The additional author check verifies local bundles with external requests
blocked and watched previews through successful and failed edits.

`.github/workflows/checks.yml` runs compact CLI and Chrome checks on Windows,
macOS and Linux for pushes and pull requests. XML fixtures use the checkout's
translations without requiring TeX on the portable runners. A separate cached
TeX Live job checks native LaTeX conversion on macOS and Linux. These workflows
start once the changes are pushed; a local run cannot verify the hosted Windows
runner. The sample result receiver remains a Unix CGI service using `fcntl`.

Release theme verification recompiles Sass into a temporary directory and
compares the shipped CSS bytes. Timestamps no longer certify matching output.

Windows quiz generation applies a private inherited NTFS ACL to the selected
API directory using the built-in PowerShell, since Windows chmod cannot
enforce POSIX privacy bits. This needs no extra Python package. The sample
receiver itself remains Unix-only.
