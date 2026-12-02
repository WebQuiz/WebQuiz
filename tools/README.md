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
Use `./check_release --help` for the supported entry points.

`webquiz_pages.py` builds the interactive manual in `build/pages`, using
fresh TeX4ht output and copies of the matching JavaScript and compiled themes.
It uses factory settings, keeps compiler products outside the published tree,
checks local resource links, and preserves the previous site if a rebuild
fails. It needs no Python dependencies beyond the standard library.
`.github/workflows/manual-pages.yml` publishes this output through GitHub
Pages on a published release or a manual workflow run. The workflow's copy
on the default branch must be kept in sync when the workflow changes.

These helpers are included in Python source distributions, but are excluded
from the installed Python package and the CTAN runtime archive. `build/` is
reserved for generated packaging output.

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
