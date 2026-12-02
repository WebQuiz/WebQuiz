#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Native LaTeX syntax test catalogue
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------

Expected diagnostics describe intended WebQuiz behaviour, not compiler log
snapshots. None means that target must succeed. Keep named fixtures as useful
standalone reproductions; short cases below supply only the document body.
"""
from dataclasses import dataclass
from pathlib import Path
import re

FIXTURE_DIRECTORY = Path(__file__).resolve().parent / 'fixtures' / 'latex'


@dataclass(frozen=True)
class LatexCase:
    name: str
    printable_error: str | None
    html_error: str | None
    fixture: str | None = None
    body: str | None = None
    options: str = ''
    preamble: str = ''
    engines: tuple[str, ...] = ('pdflatex', 'webquiz')


def invalid(name, body, error):
    return LatexCase(name, error, error, body=body)


LEGACY_CASES = (
    LatexCase('answer-choice', 'choice environments cannot contain an \\answer !', 'choice environments cannot contain an \\answer !',
              fixture='answer-choice.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('answer-two', 'Each question can contain only one \\answer command', 'Each question can contain only one \\answer command',
              fixture='answer-two.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('answer-tworights', 'Only one \\when right per question is allowed!', 'Only one \\when right per question is allowed!',
              fixture='answer-tworights.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('answer-twowrongs', 'Only one \\when wrong per question is allowed!', 'Only one \\when wrong per question is allowed!',
              fixture='answer-twowrongs.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('bad_language', None, 'kpsewhich is unable to find the language file "dothraki"',
              fixture='bad_language.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('choice-answer', 'You cannot have \\answer inside a choice environment', 'You cannot have \\answer inside a choice environment',
              fixture='choice-answer.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('choice-many', None, 'is single-choice but has 5 correct answers',
              fixture='choice-many.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('choice-nochoices', 'Choice environment with no choices!', 'Choice environment with no choices!',
              fixture='choice-nochoices.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('choice-tworesponses', 'Only one feedback per option is allowed!', 'Only one feedback per option is allowed!',
              fixture='choice-tworesponses.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('choice-whenright', 'missing \\answer ', 'missing \\answer ',
              fixture='choice-whenright.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('choice-whenwrong', 'missing \\answer ', 'missing \\answer ',
              fixture='choice-whenwrong.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('question-question', 'question environments cannot be nested!', 'question environments cannot be nested!',
              fixture='question-question.tex', engines=('latex', 'pdflatex', 'webquiz')),
    LatexCase('slowtitle', '\\title can only be used in the preamble', '\\title can only be used in the preamble',
              fixture='slowtitle.tex', engines=('latex', 'pdflatex', 'webquiz')),
)

# Exercise every forbidden pairing of the top-level WebQuiz environments.
# question/question remains a standalone legacy reproduction.
NESTING_CASES = (
    invalid('discussion-in-discussion',
            r'\begin{discussion}\begin{discussion}Nested.\end{discussion}\end{discussion}',
            'discussion environments cannot be nested'),
    invalid('index-in-index',
            r'\begin{quizindex}\begin{quizindex}\quiz{Nested}\end{quizindex}\end{quizindex}',
            'quizindex environments cannot be nested'),
    invalid('question-in-discussion',
            r'\begin{discussion}\begin{question}Nested.\answer{A}\end{question}\end{discussion}',
            'question environments cannot be inside a discussion environment'),
    invalid('question-in-index',
            r'\begin{quizindex}\begin{question}Nested.\answer{A}\end{question}\end{quizindex}',
            'question environments cannot be inside a quizindex environment'),
    invalid('discussion-in-question',
            r'\begin{question}\begin{discussion}Nested.\end{discussion}\answer{A}\end{question}',
            'discussion environments cannot be inside a question environment'),
    invalid('discussion-in-index',
            r'\begin{quizindex}\begin{discussion}Nested.\end{discussion}\end{quizindex}',
            'discussion environments cannot be inside a quizindex environment'),
    invalid('index-in-question',
            r'\begin{question}\begin{quizindex}\quiz{Nested}\end{quizindex}\answer{A}\end{question}',
            'quizindex cannot appear in a question environment'),
    invalid('index-in-discussion',
            r'\begin{discussion}\begin{quizindex}\quiz{Nested}\end{quizindex}\end{discussion}',
            'quizindex environments cannot be inside a discussion environment'),
    invalid('choice-in-choice',
            r'\begin{question}\begin{choice}\correct A.\begin{choice}\correct B.\end{choice}\end{choice}\end{question}',
            'choice environments cannot be nested'),
)

CONTEXT_CASES = (
    invalid('choice-outside-question', r'\begin{choice}\correct A.\end{choice}',
            'Choice environments must be contained in a question'),
    invalid('answer-outside-question', r'\answer{A}',
            r'\answer must be contained in a question'),
    invalid('answer-after-question', r'\begin{question}One.\answer{A}\end{question}\answer{B}',
            r'\answer must be contained in a question'),
    invalid('correct-outside-choice', r'\begin{question}\correct A.\answer{A}\end{question}',
            r'\correct and \incorrect must be inside a choice environment'),
    invalid('incorrect-outside-choice', r'\begin{question}\incorrect A.\answer{A}\end{question}',
            r'\correct and \incorrect must be inside a choice environment'),
    invalid('correct-after-choice', r'\begin{question}\begin{choice}\correct A.\end{choice}\correct B.\end{question}',
            r'\correct and \incorrect must be inside a choice environment'),
    invalid('quiz-outside-index', r'\quiz{Outside index}',
            r'\quiz must appear inside a quizindex environment'),
    invalid('feedback-outside-choice', r'\feedback Outside choice.',
            r'Missing \correct or \incorrect'),
    invalid('feedback-before-first-choice',
            r'\begin{question}\begin{choice}\feedback Too soon.\correct A.\end{choice}\end{question}',
            r'Missing \correct or \incorrect'),
    invalid('feedback-after-choice',
            r'\begin{question}\begin{choice}\correct A.\end{choice}\feedback Too late.\end{question}',
            r'Missing \correct or \incorrect'),
    invalid('feedback-after-question',
            r'\begin{question}\begin{choice}\correct A.\end{choice}\end{question}\feedback Too late.',
            r'Missing \correct or \incorrect'),
    invalid('right-before-answer', r'\begin{question}\whenRight Too soon.\answer{A}\end{question}',
            r'missing \answer'),
    invalid('wrong-before-answer', r'\begin{question}\whenWrong Too soon.\answer{A}\end{question}',
            r'missing \answer'),
    invalid('right-after-question', r'\begin{question}One.\answer{A}\end{question}\whenRight Too late.',
            r'missing \answer'),
    invalid('wrong-after-question', r'\begin{question}One.\answer{A}\end{question}\whenWrong Too late.',
            r'missing \answer'),
    invalid('choice-after-choice',
            r'\begin{question}\begin{choice}\correct A.\end{choice}\begin{choice}\correct B.\end{choice}\end{question}',
            'Each question can contain only one answer or choice environment'),
    invalid('answer-after-choice',
            r'\begin{question}\begin{choice}\correct A.\end{choice}\answer{A}\end{question}',
            'Each question can contain only one answer or choice environment'),
    invalid('question-without-answer', r'\begin{question}No answer or choices.\end{question}',
            r'Each question must contain a choice environment or an \answer'),
)

PARAMETER_CASES = (
    invalid('unknown-answer-comparison', r'\begin{question}One.\answer[unknown]{A}\end{question}',
            'Invalid answer comparison'),
    invalid('unknown-choice-option', r'\begin{question}\begin{choice}[unknown]\correct A.\end{choice}\end{question}',
            'Invalid choice option'),
    *(invalid('invalid-columns-' + name,
              r'\begin{question}\begin{choice}[columns=' + value + r']\correct A.\end{choice}\end{question}',
              'columns must be a positive integer')
      for name, value in [('zero', '0'), ('negative', '-1'), ('fraction', '1.5'), ('text', 'two')]),
)

CASES = LEGACY_CASES + NESTING_CASES + CONTEXT_CASES + PARAMETER_CASES


def validate_catalog():
    """Fail discovery if a fixture is dropped or a case would hide another one."""
    names = [case.name for case in CASES]
    if len(names) != len(set(names)):
        raise ValueError('Duplicate LaTeX case names')
    test_names = [case.name.replace('-', '_') for case in CASES]
    if len(test_names) != len(set(test_names)):
        raise ValueError('LaTeX case names collide after test-name normalisation')
    for case in CASES:
        if not re.fullmatch(r'[a-z][a-z0-9_-]*', case.name):
            raise ValueError('Invalid LaTeX case name: ' + case.name)
        if (case.fixture is None) == (case.body is None):
            raise ValueError(case.name + ' needs exactly one fixture or inline body')
        if case.fixture and Path(case.fixture).stem != case.name:
            raise ValueError(case.name + ' must use a matching fixture job name')
        for diagnostic in (case.printable_error, case.html_error):
            if diagnostic is not None and (not isinstance(diagnostic, str) or not diagnostic.strip()):
                raise ValueError('An expected failure needs a specific diagnostic: ' + case.name)
        if (not case.engines or len(case.engines) != len(set(case.engines)) or
                set(case.engines) - {'latex', 'pdflatex', 'webquiz'}):
            raise ValueError('Invalid targets for ' + case.name)
    declared = {case.fixture for case in CASES if case.fixture is not None}
    existing = {path.name for path in FIXTURE_DIRECTORY.glob('*.tex')}
    if declared != existing:
        raise ValueError('Fixture catalogue mismatch: missing=' + str(sorted(declared - existing)) +
                         ', unregistered=' + str(sorted(existing - declared)))
    if len(declared) != sum(case.fixture is not None for case in CASES):
        raise ValueError('A standalone fixture is registered more than once')


validate_catalog()
