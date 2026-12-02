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

# WebQuiz: a LaTeX package for writing online quizzes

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
