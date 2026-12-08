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

## Coordinated releases

`webquiz_release.py` implements `./check_release --release`. With `--release`,
`-m`, `-M` and `-p` are passed to `git bump` for minor, major and patch releases;
patch is the default. GitBump's debug mode determines the planned version before
any changes. It also supplies the default commit and tag messages; `--message`
is an optional override. `--release-version X.Y.Z` can assert the expected
version. Install GitBump before using this workflow.

The workflow retains INI comments, synchronises Python package metadata, builds
release outputs and runs checks, then includes those outputs in the local bump
commit and tag. It preserves the messages and re-signs signed tags when needed.
It pushes only the current branch and its release tag to `origin`, atomically
and without force, checks the published CDN and builds the CTAN archive. It does
not upload the archive. `--jobs N` selects native test workers.

Start from a clean checkout. `--dry-run` displays the GitBump command and release
plan without changing files or refs or contacting the remote. Failed builds
retain the local bump commit, tag and outputs. After reviewing any source or
reference changes, commit them and use `--release --resume` to continue without
bumping again; generated changes may remain uncommitted. Published tags are
never moved. CDN failures after a successful push can be retried with plain
`./check_release`.

`tests/test_release_workflow.py` uses a controlled GitBump fixture and temporary
local bare repositories to check option forwarding, default and multiline
messages, resumed builds, immutable published tags and rejected atomic pushes.
Tests never push to GitHub.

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
`webquiz/webquiz_config.py`. MathJax can also be overridden through the
`mathjax` rc setting. The runtime uses MathJax 2's `Hub.Queue` interface;
updating the URL to MathJax 3 or 4 requires an API migration.

When updating either dependency, run `python3 -m unittest discover -s tests`,
then the real Chrome checks using the checkout:

```sh
uv run --script tests/browser_interface.py --output /tmp/webquiz-interface
uv run --script tests/browser_encryption.py --output /tmp/webquiz-encryption
uv run --script tests/browser_reload.py --output /tmp/webquiz-reload
uv run --script tests/browser_dependencies.py --output /tmp/webquiz-dependencies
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

The sample CGI receiver uses Unix `fcntl` locks and a simple attempt journal
alongside CSV results. Benchmark it with the expected class size before using
it for a large assessment. If journal processing becomes a bottleneck, an
institutional receiver can use a database with unique attempt identifiers and
export CSV. Such a service should retain the receiver's retry and duplicate
submission guarantees.
