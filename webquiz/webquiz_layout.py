r'''
-----------------------------------------------------------------------------
    webquiz_layout | default layout of WebQuiz quiz pages.
-----------------------------------------------------------------------------

    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL)
                  http://www.gnu.org/licenses/

    This file is part of the WebQuiz system.

    <Andrew.Mathas@sydney.edu.au>
-----------------------------------------------------------------------------
'''

# -*- encoding: utf-8 -*-

from html import escape
from webquiz_templates import no_script
from webquiz_util import html_direction

# If you want to create a new version of this file to change the
# quiz web page layout then the following "dictionary" of code variables
# is likely to be useful:
#   quiz.breadcrumbs    = HTML for breadcrunbs
#   quiz.css            = css includes for quisz
#   quiz.department     = department from \UnitDepartment
#   quiz.department_url = unit url from \UnitURL
#   quiz.header         = header links for quiz
#   quiz.institution    = institution from \Institution
#   quiz.institution_url= unit url from \InstitutionURL
#   quiz.javascript     = javascript includes for quiz
#   quiz.language       = dictionary of language translations including the html language tag
#   quiz.quiz_header    = HTML for quiz title and navigation arrows
#   quiz.quiz_questions = html for quiz
#   quiz.side_menu      = HTML for side menu, including navigation buttons
#   quiz.title          = web page title from \title{...} command
#   quiz.unit_code      = unit code from \UnitCode
#   quiz.unit_name      = unit name from \UnitName
#   quiz.unit_url       = unit url from \UnitURL
#   quiz.webquiz_init   = javascript for initialising quiz page this MUST appear towards the
#                         end of the HTML body

def write_web_page(quiz):
  return quiz_page.format(
    menustyle=escape(getattr(quiz.quiz,"menu_style","auto"),quote=True),
    layout=escape(getattr(quiz.quiz, "layout", "wide"), quote=True),
    skip_question=escape(quiz.language.get("skip_question", "Skip to question")),
    loading=escape(quiz.language.get("loading", "Loading quiz…")),
    breadcrumbs=quiz.breadcrumbs,      # bread crumb constructed above
    direction=html_direction(quiz.language),
    lang=escape(quiz.language['html_lang'], quote=True),   # sets the HTML langauge tag
    no_script=no_script,               # error when javascript is not enabled
    preamble=quiz.header+quiz.css,     # header material
    quiz_header=quiz.quiz_header,      # quiz title + navigation arrows
    quiz_questions=quiz.quiz_questions,# html for quiz
    side_menu=quiz.side_menu,          # navigation menu for quiz
    title=escape(quiz.quiz.title, quote=False),             # page title
    webquiz_init=quiz.webquiz_init     # initialising webquiz javascript by calling WebQuizInt
  )


quiz_page = r'''<!DOCTYPE HTML>
<html lang="{lang}" dir="{direction}" data-webquiz-layout="{layout}" data-webquiz-menu="{menustyle}">
<head>
  <title> {title} </title>
  {preamble}
</head>
<body>
  <a class="skip-link" href="#quiz-main">{skip_question}</a>
  {no_script}{breadcrumbs}
  <div class="quiz-page">
    {side_menu}
    <main id="quiz-main" class="quiz-questions" tabindex="-1">
      <p id="webquiz-loading" role="status">{loading}</p>
      {quiz_header}
      {quiz_questions}
    </main>
  </div>
  {webquiz_init}
</body>
</html>
'''
