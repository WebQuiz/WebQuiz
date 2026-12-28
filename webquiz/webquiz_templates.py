r'''
-----------------------------------------------------------------------
    webquiz_templates | html template file
-----------------------------------------------------------------------

    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL)
              http://www.gnu.org/licenses/

    This file is part of the WebQuiz system.

    <andrew.mathas@gmail.com>
----------------------------------------------------------------------
'''

# -*- encoding: utf-8 -*-

from webquiz_config import DEFAULT_MATHJS_URL
from webquiz_grading import MAX_TEXT, MAX_REQUEST_BYTES

## The quiz web pages are built using the following "template" strings

# html meta statements
html_meta = r'''<meta http-equiv="Content-Type" content="text/html; charset=utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1.0">
  <meta name="generator" content="WebQuiz {version} (https://webquiz.github.io/WebQuiz/webquiz-online-manual.html)">
  <meta name="description" content="{description}">
  <meta name="authors" content="WebQuiz: {authors}">
  <meta name="organization" content="{department}, {institution}">
  <meta name="Copyright" content="WebQuiz: {copyright}">
  <meta name="keywords" content="WebQuiz, TeX4ht, make4ht, latex, python, quiz, mathematics">
  <meta name="webquiz-max-answer-chars" content="__MAX_ANSWER_CHARS__">
  <meta name="webquiz-max-request-bytes" content="__MAX_REQUEST_BYTES__">
  <link rel="icon" href="https://avatars.githubusercontent.com/u/66367670?s=96&v=4">
  {theme_script}
  {reader_script}
  <link href="{webquiz_url}/css/webquiz-{theme}.css" type="text/css" rel="stylesheet">
  {quiz_stylesheet}
  <script id="webquiz-runtime" async src="{webquiz_url}/javascript/webquiz.min.js" onload="this.dataset.webquizLoad='loaded'" onerror="this.dataset.webquizLoad='failed'"></script>
  {mathjax_config}
  <script id="webquiz-mathjax" async src="{mathjax}" onload="this.dataset.webquizLoad='loaded'" onerror="this.dataset.webquizLoad='failed'"></script>
'''
html_meta = html_meta.replace('__MAX_ANSWER_CHARS__', str(MAX_TEXT)).replace('__MAX_REQUEST_BYTES__', str(MAX_REQUEST_BYTES))

# Version 4 loads font data and web fonts separately from its main component.
# Pin their root too, so CDN pages and offline bundles use matching assets.
mathjax_config = '''<script id="webquiz-mathjax-config">
    window.MathJax = {{output: {{font: 'mathjax-newcm', fontPath: {font_url}}}}};
  </script>'''

# Apply a saved theme before the stylesheets load, so that the page is never
# drawn in the wrong colours first. webquiz.js looks after the menu itself.
theme_script = r'''<script>
    try {
      const theme = localStorage.getItem('webquiz-theme');
      if (/^(auto|light|dark|contrast)$/.test(theme)) document.documentElement.dataset.webquizTheme = theme;
    } catch (error) { /* Without browser storage the quiz keeps its own theme. */ }
  </script>'''

# Reader preferences apply to every quiz, even when its colour menu is hidden.
# Fixed keys and allowlists keep arbitrary saved values out of the page styles.
reader_script = r'''<script>
    for (const [key, attribute, allowed] of [
      ['webquiz-text-size', 'webquizTextSize', ['large', 'larger']],
      ['webquiz-line-spacing', 'webquizLineSpacing', ['relaxed', 'spacious']],
      ['webquiz-reading-layout', 'webquizReadingLayout', ['spacious']]
    ]) {
      try {
        const value = localStorage.getItem(key);
        if (allowed.includes(value)) document.documentElement.dataset[attribute] = value;
      } catch (error) { /* Without storage, retain the quiz author's styles. */ }
    }
  </script>'''

# javascript for setting up the questions
mathjs=r'''  <script id="webquiz-mathjs" type="application/x-webquiz-mathjs" src="{url}"></script>'''
mathjs_template = mathjs
mathjs = mathjs_template.format(url=DEFAULT_MATHJS_URL)

webquiz_init = r'''<script type="module">
  (async () => {{
  const loadMessages = {load_messages_json};
  const ready = async id => {{
    const script = document.getElementById?.(id);
    if (!script || script.dataset.webquizLoad === 'loaded') return;
    if (script.dataset.webquizLoad === 'failed') throw new Error('Script load failed');
    await new Promise((resolve, reject) => {{
      const cleanup = () => {{clearTimeout(timer); script.removeEventListener('load', loaded); script.removeEventListener('error', failed);}};
      const loaded = () => {{cleanup(); resolve();}};
      const failed = () => {{cleanup(); reject(new Error('Script load failed'));}};
      const timer = setTimeout(failed, 30000);
      script.addEventListener('load', loaded, {{once:true}});
      script.addEventListener('error', failed, {{once:true}});
    }});
  }};
  try {{
    if (typeof window.webQuizInit !== 'function') await ready('webquiz-runtime');
    const maths = document.getElementById?.('webquiz-mathjax');
    if (maths && maths.dataset.webquizLoad !== 'loaded') await ready('webquiz-mathjax');
    if (window.MathJax?.startup?.promise) {{
      let timer;
      try {{
        await Promise.race([window.MathJax.startup.promise,
          new Promise((resolve, reject) => {{ timer = setTimeout(() => reject(new Error('MathJax startup timed out')), 30000); }})]);
      }} finally {{ clearTimeout(timer); }}
    }}
  }} catch (error) {{ /* The capability check below shows a translated failure. */
    window.webQuizInit = undefined;
  }}
  const quizKey = document.querySelector('meta[name="webquiz-data-key"]')?.content || null;
  if (typeof window.webQuizInit === 'function' &&
      window.webQuizInit.encryptionVersion === 1 &&
      window.webQuizInit.revisionVersion === 2 &&
      window.webQuizInit.interfaceVersion === 2 &&
      (!document.querySelector('meta[name="webquiz-math-worker"]') || window.webQuizInit.mathWorkerVersion === 1) &&
      (!loadMessages.externalMarking || window.webQuizInit.externalMarkingVersion === 1) &&
      (!loadMessages.startPage || window.webQuizInit.startPageVersion === 1) &&
      (!loadMessages.markingMode || window.webQuizInit.markingModeVersion === 2)) {{
    // The optional index assigns WQ.quizIndex, so load it only after the
    // asynchronous runtime has created WQ. Expose its completion to captures.
    const index = document.createElement('script');
    index.id = 'webquiz-quizindex';
    index.src = 'quizindex.js'
    index.type = 'application/javascript';
    index.onload = () => {{ index.dataset.webquizLoad = 'loaded'; }};
    index.onerror = () => {{ index.dataset.webquizLoad = 'failed'; }};
    document.head.appendChild(index);
    webQuizInit({number_questions}, {number_discussions}, {quiz_name_json}, loadMessages, {specifications_url_json}, quizKey);
  }} else {{
    document.documentElement.dataset.webquizStatus = 'webquiz_failed';
    const loading = document.getElementById?.('webquiz-loading');
    if (loading) loading.hidden = true;
    const warning = document.createElement('div');
    warning.className = 'warning';
    warning.setAttribute('role', 'alert');
    warning.textContent = loadMessages.runtimeLoadFailed;
    (document.querySelector?.('.quiz-header') || document.body).appendChild(warning);
  }}
  }})();
</script>
'''

# Bread crumbs including a drop down menu for all of the quizzes for the unit.
# The drop-down-menu is added by createQuizIndexMenu() in webquiz.js
breadcrumb_line_text = '            <li>{text}</li>\n'
breadcrumb_line_url  = '            <li><a href="{url}">{text}</a></li>\n'
breadcrumb_quizindex  = r'''              <li><a href="{quizzes_url}">{quizzes}</a>
                  <button type="button" aria-label="{quizzes}" aria-expanded="false" aria-controls="quiz-index-menu" onclick="toggleQuizIndexMenu();" id="quizzes-menu-icon"></button>
                  <ul id="quiz-index-menu" onclick="toggleQuizIndexMenu();"></ul>
              </li>
'''

breadcrumbs = r'''<div class="breadcrumbs">
    <nav>
        <div class="navleft">
            <ul>{crumbs}            </ul>
        </div>
    </nav>
  </div>
'''


# question buttons
button = r'        <button type="button" disabled id="button{b}" class="button {cls}" {attempt_control} content=" " onClick="gotoQuestion({b})">{b}</button>'
discuss = r'        <li class="discussion"><button type="button" disabled id="button-{b}" class="discussion-button" {attempt_control} onClick="gotoQuestion(-{b})">{title}</button></li>'
side_menu = r'''<div id="menu-icon">
      <button type="button" disabled id="side-label-closed" class="question-label" aria-label="{questions}" onclick="toggleSideMenu();">&#9776;</button>
      <button type="button" disabled id="side-label-open" class="question-label" aria-label="{questions}" onclick="toggleSideMenu();">&#10006;&nbsp;{side_questions}
      </button>
    </div>
    <div id="side-menu" class="side-menu" role="navigation" aria-label="{questions}" style="--wq-question-columns:{question_columns};">{discussion_list}{question_buttons}
      <div class="school">
        {department}<br>
        {institution}
      </div>
      <div class="copyright">
        {reader_settings}
        <span class="copyright-text">&copy; {copyright_label}<br><span dir="ltr" style="overflow: visible;">{copyright_years}</span></span>
      </div>
    </div>'''

# The colour control is optional; the other reading controls always remain.
reader_settings = r'''<div id="quiz-settings" class="reader-settings">
        <div class="branding-row">
          <a href="https://www.ctan.org/pkg/webquiz"><span class="webquizlogo">WebQuiz</span></a>
          <button type="button" disabled id="quiz-settings-toggle" aria-label="{settings}" title="{settings}" aria-controls="quiz-settings-panel" aria-expanded="false">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true" focusable="false">
            <path d="M10 3h4l.6 2.4 1.6.9 2.4-.7 2 3.4-1.8 1.7v1.8l1.8 1.7-2 3.4-2.4-.7-1.6.9L14 21h-4l-.6-2.4-1.6-.9-2.4.7-2-3.4 1.8-1.7v-1.8L3.4 9.8l2-3.4 2.4.7 1.6-.9Z"/>
            <circle cx="12" cy="12" r="3"/>
          </svg>
          </button>
        </div>
        <div id="quiz-settings-panel" class="settings-panel" hidden>
          {theme_control}
          <label for="text-size-menu">{text_size}</label>
          <select disabled id="text-size-menu">
            <option value="">{reader_default}</option>
            <option value="large">125%</option>
            <option value="larger">150%</option>
          </select>
          <label for="line-spacing-menu">{line_spacing}</label>
          <select disabled id="line-spacing-menu">
            <option value="">{reader_default}</option>
            <option value="relaxed">{spacing_relaxed}</option>
            <option value="spacious">{spacing_spacious}</option>
          </select>
          <label for="reading-layout-menu">{reading_layout}</label>
          <select disabled id="reading-layout-menu">
            <option value="">{reader_default}</option>
            <option value="spacious">{layout_spacious}</option>
          </select>
        </div>
      </div>'''

# The values match the data-webquiz-theme selectors in css/webquiz.scss.
theme_menu = r'''<label for="theme-menu">{theme_menu}</label>
          <select disabled id="theme-menu">
            <option value="">{theme_default}</option>
            <option value="auto">{theme_automatic}</option>
            <option value="light">{theme_light}</option>
            <option value="dark">{theme_dark}</option>
            <option value="contrast">{theme_contrast}</option>
          </select>'''

question_buttons = r'''
      <div class="buttons">
        <br>{buttons}
      </div>
'''

# Add an input field for the student ID and a start button, to start the
# quiz.
starting_page = '''
  <div id="starting-page" >
     <div class="assessment-notice" role="note">{assessment_notice}</div>
     <form onSubmit="return startQuiz({your_name_js});">
        <label>{student_id} <input disabled data-webquiz-pending type="text" size="30" maxlength="__MAX_INPUT_UNITS__" autocomplete="name" dir="auto"></label>
     <div class="start-button"><input disabled data-webquiz-pending type="submit" value="{start_quiz}"  title="{start_quiz}" name="next"> <a href="about:blank">{leave_quiz}</a></div>
     </form>
  </div>
'''
starting_page = starting_page.replace('__MAX_INPUT_UNITS__', str(MAX_TEXT * 2))

marking_key = '''
      <table id="marking-key">
         <tr><td class="star">&starf;</td><td style="width: 14ex;">{side_menu_star}</td></tr>
         <tr><td class="tick">&check;</td><td>{side_menu_tick}</td></tr>
         <tr><td class="cross">&cross;</td><td>{side_menu_cross}</td></tr>
      </table>
'''

# quiz title and navigation arrows
quiz_header = r'''<div class="quiz-header">
       <div class="quiz-heading">
         <h1 class="quiz-title">
           {title}
         </h1>
         <p id="quiz-progress" role="status" hidden></p>
       </div>
       {quiztimer}
       {arrows}
      </div>'''

# show quiz time remaining
quiz_timer = '''<div id="quiz-timer-submit" style="{row_display}">
         <div class="quiz-timer" style="{timer_display}">{time_remaining}<span id="quiz-timer"></span></div>
         <div id="submit-button" style="display:none;">
            <input disabled data-webquiz-pending type="button" value="{submit}" class="submit-button" title="{submit}" name="next" onClick="submitQuiz({more_time_js});"/>
         </div>
       </div>'''

navigation_arrows = r'''
       <div id="question-navigation" style="display:{navigation_display};">
       <span id="question-label" class="question-label">{question}</span>
       <span id="question-number" class="question-label">{question_number}</span>
       <span id="arrows" class="arrows">
          <button disabled type="button" onClick="nextQuestion(-1);" title="{previous_question}" aria-label="{previous_question}">&#x25c4;</button>
          <span class="question-label">{questions}</span>
          <button disabled type="button" onClick="nextQuestion(1);"  title="{next_question}" aria-label="{next_question}">&#x25ba;</button>
       </span>
       </div>'''

# discussion item
discussion = r'''<div id="question-{dnum}" class="question" style="display:{display};" {attempt_state}>
        {heading}{discussion.text}
      </div>
'''
discussion_heading = r'''<h2 class="question-label">{}</h2>
        '''

#quiz index
quiz_index_div = r'''     <div class="quiz-index">
        <ul>
          {quiz_index}
        </ul>
      </div>'''
index_item = r'''<li><a href="{url}">{title}</a></li>'''

# now we come to the question wrappers
question_wrapper = r'''<div id="question{qnum}" class="question" style="display:{display};" {attempt_state}>
      <h2 id="question{qnum}-heading" class="{number_class}">{question_number}</h2>{question}
      <div id="feedback{qnum}" class="answer" aria-live="polite"></div>{solution}
      </div>
'''

question_solution = r'''
      <details id="solution{qnum}" class="solution" hidden><summary>{solution}</summary></details>'''

question_text = r'''  <div id="question{qnum}-text" class="question-text">{question_text}</div>
      <form id="Q{qnum}Form" onSubmit="return submitAnswer({qnum});">
        <fieldset disabled data-webquiz-pending aria-describedby="question{qnum}-text"><legend class="visually-hidden">{question} {qnum}</legend>
        {question_options}</fieldset>
        <p>
          {checkanswer}
          {nextquestion}
        </p>
      </form>
'''
next_question='<input disabled data-webquiz-pending data-webquiz-next data-next-question="{next_question}" data-next-unanswered="{next_unanswered}" type="button" value="{next_label}" class="input-button" title="{next_label}" name="next" onClick="nextQuestion(1);"/>'
check_answer='<input disabled data-webquiz-pending type="button" value="{check_answer}" name="answer" class="input-button" onClick="checkAnswer({qnum});">'

# Questions and feedback:
input_answer = '{answer}&nbsp;<input type="text" name="response" aria-label="{answer_label}" dir="{answer_direction}" size="{size}" maxlength="__MAX_INPUT_UNITS__">{after_text}'
# HTML measures UTF-16 units; leave room for MAX_TEXT astral code points.
# The runtime enforces the exact code-point and UTF-8 body limits before submit.
input_answer = input_answer.replace('__MAX_INPUT_UNITS__', str(MAX_TEXT * 2))
choice_answer = '<table class="question-choices" role="presentation">{choices}</table>{after_text}'
input_single = '\n<input type="hidden" name="Q{qnum}hidden">'

single_item = '''<td><input type="radio" id="Q{qnum}option{part}" aria-labelledby="Q{qnum}option{part}-label" name="Q{qnum}option"></td>
<td class="brown" dir="ltr"><label for="Q{qnum}option{part}">{choice}</label></td><td><div id="Q{qnum}option{part}-label" class="question-choices">{text}</div></td>
'''
multiple_item = '''<td><input type="checkbox" id="Q{qnum}option{part}" aria-labelledby="Q{qnum}option{part}-label" name="Q{qnum}option{optnum}"></td>
<td class="brown" dir="ltr"><label for="Q{qnum}option{part}">{choice}</label></td><td><div id="Q{qnum}option{part}-label" class="question-choices">{text}</div></td>
'''

tf_feedback_text = r'''
        <div id="q{choice}{feedback}" class="feedback"><em class="dazzle">{correct_answer}</em> <em class="try-again">{answer2}</em>
           <div>{text}</div>
        </div>'''
single_feedback = r'''
        <div id="q{qnum}feedback{part}" class="feedback">
              <em>{alpha_choice} <span class="dazzle">{correct_answer}</span></em>
              <div>{feedback}</div>
        </div>'''

multiple_feedback = r'''
        <div id="q{qnum}feedback{part}" class="feedback">
            <em>{one_mistake}</em><br>{multiple_choice_opener} <span class="dazzle">{correct_answer}</span>.
            <div>{feedback}</div>
        </div>'''
multiple_feedback_correct = r'''
        <div id="q{qnum}feedback0" class="feedback"><em class="dazzle">{correct}</em>
            <ol data-webquiz-parts>
{feedback}
            </ol>
        </div>'''
multiple_feedback_answer = '              <li data-webquiz-part="{part}">{alpha_choice} <em>{correct_answer}</em> {reason}</li>'

# no script error when javascript is not enabled
no_script = r'''<noscript>
    <div class="warning">
      If you are reading this message either your browser does not support
      JavaScript or because JavaScript is not enabled. You will need to enable
      JavaScript and then reload this page in order to use this quiz.
     </div>
  </noscript>'''

######################################################################
# Settings prompts
######################################################################


rc_permission_error = r'''
Attempting to write the rcfile to {rcfile}
resulted in the error:
  {error}

To write the WebQuiz rcfile into this directory you may need to quit
and run webquiz again, either using an administrator account, or using
sudo on linux/macosx.

Press the key 1-2, followed by RETURN, to:
    1. Try to save to {rcfile} again
    2. Save to the user rcfile {user_rcfile}
    3. Give a different location for the rcfile
Press any other key to exit without saving.
'''

permission_error = r'''
You do not have permission to write to {}.

To install WebQuiz files into this directory you may need to quit and
run webquiz using either an administrator account, or using sudo on
linux/macosx.

Alternatively, please give a different directory.
'''

insufficient_permissions = r'''
Insufficient permissions. Try using sudo or using an administrator account.
{}
'''


advanced_settings = r'''
** The remaining settings are advanced settings that you probably **
** do not want to change at this time. Incorrect values for these **
** settings will break WebQuiz so accept the defaults unless you  **
** know what you are doing.                                       **
'''
