# Maintainer tools

`webquiz_build.py` implements documentation, theme and screenshot builds shared
by `setup.py` and `doc/makedoc`. `webquiz_cdn.py` verifies published assets and
exercises them in Chrome; it runs as a uv script with its own dependencies.
Use `./make_release --help` for the supported entry points.

These helpers are included in Python source distributions, but are excluded
from the installed Python package and the CTAN runtime archive. `build/` is
reserved for generated packaging output.
