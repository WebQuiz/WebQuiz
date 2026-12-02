## Installation

Install WebQuiz with your TeX distribution's package manager. You need Python
@PYTHON@ and a LaTeX distribution including TeX4ht and
[make4ht](https://ctan.org/pkg/make4ht).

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

- [Package documentation on CTAN](https://ctan.org/pkg/webquiz)
- [Development repository](https://github.com/webquiz/release)
- [Issue tracker](https://github.com/webquiz/release/issues)

The [repository README](https://github.com/webquiz/release#maintainer-commands)
describes maintainer commands, screenshot testing and checkout development.
These tools require the source checkout rather than the installed CTAN layout. Quizzes run in the browser; no quiz-marking server is required.
Answers and feedback are obfuscated to discourage casual inspection. Browser-side
quiz data remains accessible to anyone who examines the page's code.

## Authors and licence

Andrew Mathas maintains WebQuiz, based on the original prototype by Donald Taylor.

Copyright (C) @COPYRIGHT@.

WebQuiz is free software under the
[GNU General Public License, version 3 or later](https://www.gnu.org/licenses/gpl-3.0.en.html).
It comes without any warranty, including implied warranties of merchantability
or fitness for a particular purpose.
