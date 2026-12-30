<!--
============================================================================
# WebQuiz | Package change history
============================================================================

Copyright (C) Andrew Mathas, University of Sydney

Distributed under the terms of the GNU General Public License (GPL),
version 3 or later. https://www.gnu.org/licenses/

This file is part of the WebQuiz system.
<andrew.mathas@gmail.com>
============================================================================
-->

# WebQuiz Changes

## Unreleased

- avoids hostname lookup when starting the loopback-only preview server

- pins macOS CI to supported Intel images and retains Safari session-start logs
- keeps CI runner-cancellation fixtures independent of documentation build tools
- keeps Windows maintenance wrappers responsive to console interrupts and retains
  cancellation diagnostics
- uses high-resolution worker timings and platform-native test paths and worker
  identities
- waits for native answer selection in browser checks and records failure phases,
  screenshots and control state

## Version 6.0.0-rc.9:

- runs numerical marking in a same-origin background worker with bounded
  evaluation, editable timeout recovery and stale-answer protection; includes
  the worker in standalone, offline, Python and SCORM distributions
- makes browser/image cancellation and child-process cleanup consistent across
  supported Python versions, retaining partial results and status 130
- adds fast runner/maintenance checks to platform CI, a real Windows console
  cancellation fixture, native Firefox/Edge/Safari probes, pinned axe-core scans
  and reproducible human VoiceOver/NVDA exercises
- updates mathjs to 15.3.0 in online pages and verified local assets, checks its
  latest stable release alongside MathJax and fonts, and adds real-library grading
  checks; numerical evaluation uses an isolated instance with configuration-changing
  functions disabled
- prevents concurrent tabs from overwriting locally saved attempts and adds
  translated recovery notices in every supported language
- keeps long quiz menus within the viewport, supports Escape to close them, and
  restores keyboard focus after starting a quiz or navigating browser history
- preserves feedback-only images during watched rebuilds, avoids rebuild loops
  from generated quiz indexes, and includes quoted CSS resource paths with spaces
- stops queued regression work and owned compiler processes promptly on Ctrl-C,
  retains partial diagnostics, and reports interruption as status 130
- runs screenshot helpers in their declared uv environment, including cached checks
- aligns browser and receiver response limits and outer-whitespace handling,
  checks submission size before completion, and returns structured errors for
  malformed historical result files

## Version 6.0.0-r8:

- adds `mulberry` (stone, rose and burgundy), `apricot` (dark petrol and apricot)
  and `charcoal` (dark grey with lime outlines) from supplied colour references;
  old documents and settings using `earthy` now warn and select `default`
- brightens the default canvas to a custom pale cream inspired by paperbark,
  retaining its brown text, ivory panel and filled brown actions
- refines the darkred theme and maintains matching browser-selected palettes
- separates personal author attribution from the package contact address
- moves screenshot maintenance into `tools/` and retires the obsolete
  documentation wrapper and cached example lists
- updates developer documentation for all Python modules, maintainer tools,
  tests, image comparisons and CTAN preparation
- orders CTAN ZIP entries by path and corrects the web-assets README location
- schedules native regression work using saved timing hints while running every test

## Version 6.0.0-r7:

- rejects compiler-unsafe filename characters and unsafe pst2pdf source paths
- records attempts in SQLite with recoverable per-version CSV exports and imports
  existing results, avoiding whole-history journal rewrites and version conflicts
- updates the pinned MathJax renderer and offline fonts to 4.1.3 and checks for
  newer stable releases during release validation
- adds Portuguese, Dutch, Polish and Turkish translations, plus Arabic with a right-to-left layout
- adds Start pages with student identifiers and quiz submission
- adds `\WebQuizSetup` for setting quiz options in the LaTeX preamble
- adds controls for feedback, automatic answer checking and page layout
- adds compact reader settings for colours, text size, line spacing and spacious
  layouts, remembered across quizzes; `thememenu=false` hides only the colour control
- adds the `contrast` and `darkcontrast` themes
- refines six colour themes using published Radix palettes, retaining distinct
  hue families and readable action controls
- provides direct image comparison and update commands, opens labelled visual
  diffs, and reuses fresh captures instead of rebuilding every example
- shares a configurable worker limit across image and regression checks
- fixes Windows MathJax test setup and reports interrupted image checks clearly
- accepts alternative model answers with `\accept`
- rebuilds local previews after source edits and bundles local mathematics assets
- shows feedback when a timed or submitted quiz is complete
- reports unknown class options and themes, and model answers that cannot be marked
- ignores spaces around answers
- `number`, `significant` and `complex` no longer do students' calculations: the
  answer must be a number, or a fraction if the model answer is a fraction. Use the
  new `expression` comparison to accept calculations such as `pi/2`
- adds a `solutions` environment for worked solutions, and the `solutionafter` option
- adds `webquiz --scorm`, which makes packages for Moodle, Canvas and other learning
  management systems and records marks in their gradebooks
- adds a Start again button to quizzes that do not send results to a server
- adds effective per-quiz settings reports and installation diagnostics
- adds direct setting queries and updates with `webquiz --settings`
- adds a JSON marking API with private answer keys and CSV result recording
- adds `significant` and Unicode-normalised answer comparisons
- adds the `time` option for timed quizzes
- adds the `--bundle` option to bundle the public quiz files as a ZIP archive
- adds the `--preview` to preview the quiz in a local web browser
- automates release, CDN and screenshot checks and expands regression testing
- encrypts quiz answers and feedback to make them harder for students to read
- improves colour themes, mobile layouts and keyboard navigation
- preserves existing files and working quizzes when conversion fails
- raises minimum requirements to Python 3.12 and LaTeX 2020-10-01
- reloads open quiz pages when an updated quiz is published
- requires HTTPS for published browser-marked quizzes
- saves quiz progress between visits or within a browser tab
- serves shared JavaScript and CSS from a versioned GitHub CDN
- shuffles questions and multiple-choice parts independently
- updates the manuals and expands the quiz examples

## Version 5.2:

- compatibility with both MikTeX and TeXLive under windows

## Version 5.1:

- code reorganised in zip file for TeXLive inclusion
- `\dref`, `\qref` and `\Qref` commands
- error and debugging code reorganised
- javascript session history following Hendrik Suess
- unix man page

## Version 5.0:

- added button for hiding/showing question buttons
- added colour theme support
- added language support
- added support for colour and listings in the quiz files
- added lualatex and xelatex engine support
- added displayasimage
- added more comparison options for inputted answers
- all files converted to utf8 using codecs
- bash script wrapper replaced with python, using argparser, making it more portable and more flexible
- better installation support
- changed name from mathquiz to webquiz
- drop-down menu for quiz index file
- export to ctan in setup.py
- images for buttons etc replaced by css
- implemented a suggestion of Michal Hoftich to workaround tikz/pgf bugs
- implemented a suggestion to Herbert Voss to fix a pstricks issue using pst2pdf
- made compatible with setup tools, together with option to export to ctan
- many more document class options
- new (off-line) manual with automatically generated images via makeimages script
- now using make4ht
- option for pst2pdf preprocessing for quizzes using pstricks/postscript
- option for tikz that fixes a few bugs of pgf/tikz
- program packaged for uploading to ctan and texlive
- programmable breadcrumbs
- python and javascript streamlined and largely rewritten
- onepage option added
- replaced Choice environment with smarter choice environment
- rewrote xml parser
- side menu and breadcrumbs automatically disappear on small screens
- system webquizrc configuration file added wiith optional user .webquizrc file
- thechoice controls the labels for multiple choice options
- updated to use html5, mathjax and mathml
- using git and bitbucket for version management control
- using pgfkeys for processing document class and environment options
- using sass to generate css for different themes
- various webquiz defaults can be stored in the rc-file
- windows batch file

## Version 4.6:

- Updated to use MathML

## Version 4.5:

- Updated and streamlined many aspects of the code

## Version 4.0:

- separated allowed default and localised versions for the quiz page payout
  with the SMS versiion calling Bob Howlett's update programs to generate
  the quiz web pages

## Version 3:

- code taken over by Andrew Mathas
- latex class file, mathquiz.cls, written and integrated with tex4ht code
- documentation written
- SMS quizzes converted to mathquiz format

## Versions 1 and 2:

2001-03-21 Don Taylor - initial prototype by Don Taylor

## To do

Rather than a to-do list, here are some possible future improvements:

- (?) use <https://www.jsdelivr.com/?docs=gh> to link to java and css files via github  
  =\> works out of the box without the need to install local javascript and css files
  =\> no need to upgrade javascript when upgrading
  =\> could track usage

- (?) improve quiz "security" (would be a side-effect of moving to vue...)

- (?) allow variables in questions (hardest part is finding a good syntax)

- (?) rewrite javascript to use vue to render and control quiz pages

- (?) allow vertical/horizontal/none customisations of question buttons

- (?) record marks of students...would need an interface for login details etc

- (?) add timer and/or time limits to quiz

- (?) responsive columns to replace columns=? in choice environments

- (?) dynamic themes (easy)

- (?) dynamic languages (harder)
