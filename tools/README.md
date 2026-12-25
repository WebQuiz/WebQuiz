<!--
============================================================================
  WebQuiz | Maintainer tool documentation
============================================================================
  Copyright (C) Andrew Mathas, University of Sydney

  Distributed under the terms of the GNU General Public License (GPL),
  version 3 or later. https://www.gnu.org/licenses/

  This file is part of the WebQuiz system.
  <Andrew.Mathas@sydney.edu.au>
============================================================================
-->

# Maintainer tools

`webquiz_build.py` implements documentation, theme and screenshot builds shared
by `setup.py` and `doc/makedoc`. `webquiz_cdn.py` verifies published assets and
exercises them in Chrome; it runs as a uv script with its own dependencies.
`check_tests.py` discovers all tests and reports thematic groups, saving full
failure logs under `tests/.check-test-logs/`. Image checks invoked through
`check_release` print only a pass/failure count; run `check_images.py` directly
for individual discrepancies. Theme builds require Dart Sass 1.79 or newer.
Screenshot captures start their own temporary localhost server; `--url` selects
an existing server when needed. Only public quiz files and web assets are served.
Use `./check_release --help` for the supported entry points.

The LaTeX and TeX4ht group uses up to four separate worker processes. Each
worker loads its tests afresh and keeps its own working directory and captured
output. `./check_release --tests --jobs 1` runs that group serially for debugging;
`--jobs N` also works with full release checks. To run just the native group:

```sh
python3 -B tools/check_tests.py --group "LaTeX and TeX4ht" --jobs 4 --report /tmp/webquiz-tex-tests.json
```

The JSON report includes each group's elapsed time, worker count and skipped
tests. Console output remains grouped, and failure logs include output from
all workers and their child processes.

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

## Release tags

`webquiz_release.py` checks the release tags for `./check_release`, which never
changes the version: tag each release with `git bump` first. The tag `vX.Y.Z`
for the INI version must be the latest release tag and HEAD must be its commit,
with nothing committed or changed after it. Online checks also require the same
tag on `origin`; `--skip-cdn` skips only that comparison.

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
Modern fonts are pinned online and in local bundles. The runtime waits for modern
MathJax startup and queues promise-based typesetting; custom MathJax 2 URLs retain
their legacy interface support.

Run `./check_release --check-dependencies` to compare the exact renderer/font pins
with npm's latest stable tags. Full online release checks include this gate;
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
uv run --script tests/browser_start_page.py --output /tmp/webquiz-start-page
uv run --script tests/browser_external.py --output /tmp/webquiz-external
./check_release --images
```

The encryption check exercises native Web Crypto, a separate script origin,
moved quiz pages and rejected tampering. It also checks the message shown on an
insecure HTTP page.

Also check a live numeric quiz using the candidate mathjs script and navigate
between discussion headings containing mathematics. The offline runtime tests
use a controlled evaluator, so they cannot establish compatibility with a new
upstream library by themselves. Review screenshots before replacing references.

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
revision-reload, external-marking dependency, offline MathJax and author-workflow checks. Full release checks
run this group automatically; `--tests` retains the ordinary regression suite.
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
