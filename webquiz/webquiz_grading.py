#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    webquiz_grading.py | Grade responses using private WebQuiz answer keys
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL)
    version 3 or later: https://www.gnu.org/licenses/gpl-3.0.html

    This file is part of the WebQuiz system.

    <andrew.mathas@gmail.com>
------------------------------------------------------------------------------

Bounded, standard-library grading for private WebQuiz answer keys.

The numeric comparison supports finite decimal/scientific literals, parentheses,
+ - * / % ^ (or **), constants pi/e/tau, and the functions listed below. It is
not a complete mathjs interpreter: unsupported model expressions raise an error
before any results are recorded. Institutional markers can use other evaluators
or record responses without marking. No submitted expression is passed to eval.
"""
import ast
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import math
import io
import tokenize
import operator
import re
import unicodedata


VERSION = re.compile(r'[0-9a-f]{64}\Z')
INTEGER = re.compile(r'[+-]?[0-9]+\Z')
DECIMAL = r'(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?'
LITERAL = re.compile(r'([+-]?)(' + DECIMAL + r')\Z')
COMPLEX = re.compile(r'([+-]?' + DECIMAL + r')?([+-](?:' + DECIMAL + r')?)i\Z')
IMAGINARY_FIRST = re.compile(r'([+-]?(?:' + DECIMAL + r')?i)([+-]' + DECIMAL + r')\Z')
FRACTION = re.compile(r'([+-]?)\s*([0-9]+)\s*/\s*([0-9]+)\Z')
FUNCTIONS = {
    'abs': (abs, 1, 1), 'sqrt': (math.sqrt, 1, 1),
    'sin': (math.sin, 1, 1), 'cos': (math.cos, 1, 1), 'tan': (math.tan, 1, 1),
    'asin': (math.asin, 1, 1), 'acos': (math.acos, 1, 1), 'atan': (math.atan, 1, 1),
    'atan2': (math.atan2, 2, 2), 'sinh': (math.sinh, 1, 1),
    'cosh': (math.cosh, 1, 1), 'tanh': (math.tanh, 1, 1),
    'exp': (math.exp, 1, 1), 'log': (math.log, 1, 2),
    'log10': (math.log10, 1, 1), 'log2': (math.log2, 1, 1),
    'floor': (math.floor, 1, 1), 'ceil': (math.ceil, 1, 1),
}
CONSTANTS = {'pi': math.pi, 'e': math.e, 'tau': math.tau}
def _modulo(dividend, divisor):
    # mathjs defines modulus using floor division, unlike JavaScript's %
    # remainder. Limit this subset to a positive divisor.
    if divisor <= 0:
        raise ValueError('A modulus divisor must be positive')
    return dividend - divisor * math.floor(dividend / divisor)


BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.Div: operator.truediv, ast.Mod: _modulo}
MAX_QUESTIONS = 1000
MAX_CHOICES = 1000
# Per-answer characters are Unicode code points; the wire budget is UTF-8 bytes.
MAX_TEXT = 65536
MAX_REQUEST_BYTES = 1024 * 1024
EXPRESSIONS = ('number', 'significant', 'expression')  # model answers may be calculations
COMPARISONS = {'string', 'lowercase', 'normalised', 'integer', 'complex', *EXPRESSIONS}
TEXT_QUOTES = str.maketrans({'\u2018': "'", '\u2019': "'", '\u201c': '"', '\u201d': '"'})


# ECMAScript WhiteSpace and LineTerminator code points used by String.trim().
# Python's default strip() also removes U+0085 and U+001C..U+001F but omits
# U+FEFF, so it cannot define the shared browser/server text-answer policy.
ECMASCRIPT_WHITESPACE = ''.join(map(chr, (
    0x0009, 0x000B, 0x000C, 0x0020, 0x00A0, 0x1680,
    0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007,
    0x2008, 0x2009, 0x200A, 0x202F, 0x205F, 0x3000, 0xFEFF,
    0x000A, 0x000D, 0x2028, 0x2029,
)))


def trim_text(value):
    """Trim text answers using the same outer whitespace as JavaScript."""
    return value.strip(ECMASCRIPT_WHITESPACE)


def normalise_text(value):
    """Match Unicode spellings and typographic quotes without case folding."""
    return unicodedata.normalize('NFC', value).translate(TEXT_QUOTES)


def valid_quiz_name(name):
    return (isinstance(name, str) and name not in ('', '.', '..') and
            len(name) <= 200 and not any(c in name for c in '/\\') and
            not any(ord(c) < 32 for c in name))


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('Expected a finite real number')
    result = float(value)
    if not math.isfinite(result):
        raise ValueError('Expected a finite real number')
    return result


def evaluate_number(expression):
    """Evaluate a small arithmetic expression without code execution or loops."""
    if not isinstance(expression, str) or not expression.strip() or len(expression) > 2048:
        raise ValueError('Unsupported numeric expression')
    try:
        expression = expression.strip().replace('^', '**')
        for token in tokenize.generate_tokens(io.StringIO(expression).readline):
            if token.type == tokenize.NUMBER and not LITERAL.fullmatch(token.string):
                raise ValueError('Only decimal numeric literals are supported')
        tree = ast.parse(expression, mode='eval')
    except (SyntaxError, RecursionError, tokenize.TokenError) as error:
        raise ValueError('Unsupported numeric expression') from error
    if sum(1 for _ in ast.walk(tree)) > 128:
        raise ValueError('Numeric expression is too complex')

    def visit(node, depth=0):
        if depth > 24:
            raise ValueError('Numeric expression is too deeply nested')
        if isinstance(node, ast.Constant):
            return _finite(node.value)
        if isinstance(node, ast.Name) and node.id in CONSTANTS:
            return CONSTANTS[node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            operand = visit(node.operand, depth + 1)
            return operand if isinstance(node.op, ast.UAdd) else -operand
        if isinstance(node, ast.BinOp):
            left, right = visit(node.left, depth + 1), visit(node.right, depth + 1)
            if isinstance(node.op, ast.Pow):
                if abs(right) > 1000:
                    raise ValueError('Numeric exponent is too large')
                return _finite(math.pow(left, right))
            if type(node.op) in BINARY:
                return _finite(BINARY[type(node.op)](left, right))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and
                node.func.id in FUNCTIONS and not node.keywords):
            function, minimum, maximum = FUNCTIONS[node.func.id]
            if minimum <= len(node.args) <= maximum:
                return _finite(function(*(visit(arg, depth + 1) for arg in node.args)))
        raise ValueError('Unsupported numeric expression')
    try:
        return visit(tree.body)
    except (ArithmeticError, TypeError, OverflowError, RecursionError) as error:
        raise ValueError('Invalid numeric expression') from error


def evaluate_complex(expression):
    """Accept math.complex-style decimal real/imaginary literals, using i."""
    if not isinstance(expression, str) or len(expression) > 2048:
        raise ValueError('Unsupported complex number')
    # Permit spaces around signs and i, but never combine separate numeric
    # tokens: '1 2' is not the real number 12.
    if re.search(r'[0-9.]\s+(?=[0-9.eE])|[eE]\s+|[eE][+-]\s+', expression):
        raise ValueError('Whitespace inside a complex numeric literal')
    value = re.sub(r'\s+', '', expression)
    if LITERAL.fullmatch(value):
        return complex(_finite(float(value)), 0)
    if value in ('i', '+i', '-i'):
        return complex(0, -1 if value == '-i' else 1)
    if value.endswith('i') and LITERAL.fullmatch(value[:-1]):
        return complex(0, _finite(float(value[:-1])))
    match = IMAGINARY_FIRST.fullmatch(value)
    if match:  # 3i+2 is the same as +2+3i
        imaginary = match[1] if match[1][0] in '+-' else '+' + match[1]
        value = match[2] + imaginary
    match = COMPLEX.fullmatch(value)
    if match and match[1] is not None:
        real = _finite(float(match[1]))
        imaginary = match[2]
        imaginary = imaginary + '1' if imaginary in ('+', '-') else imaginary
        return complex(real, _finite(float(imaginary)))
    raise ValueError('Unsupported complex number')


def typed_number(response, model):
    """Read a number typed by a student, without doing calculations for them.

    A fraction such as 3/4 counts as a number only when the model is one too.
    """
    text = response.strip()
    number = LITERAL.fullmatch(re.sub(r'\A([+-])\s+', r'\1', text))
    if number:
        return _finite(float(number[0]))
    fraction = FRACTION.fullmatch(text)
    if not fraction or len(text) > 2048 or not FRACTION.fullmatch(model.strip()):
        raise ValueError('Expected a number')
    value = _finite(float(fraction[2])) / _finite(float(fraction[3]))
    return -value if fraction[1] == '-' else value


def same_number(actual, expected):
    """Ignore floating-point noise, but keep whole numbers exact."""
    if actual == expected:
        return True
    if all(value.is_integer() and abs(value) < 2 ** 53 for value in (actual, expected)):
        return False
    return abs(actual - expected) <= (1e-15 if expected == 0 else 1e-12 * abs(expected))


# Names that mathjs evaluates to a real number without calling a function.
MATHJS_CONSTANTS = {'pi', 'PI', 'e', 'E', 'tau', 'phi', 'LN2', 'LN10', 'LOG2E',
                    'LOG10E', 'SQRT1_2', 'SQRT2'}


def model_answer_problem(answer, comparison):
    """Return (fatal, message) for a model answer that cannot be marked.

    mathjs accepts more than evaluate_number does, such as 2pi and 5!. Reject
    only models that neither can evaluate, and warn about any other failure.
    """
    if '<math' in answer:
        return True, 'contains typeset mathematics, which students cannot type: write it without $ signs'
    if comparison == 'integer':
        if INTEGER.fullmatch(answer.strip()):
            return None
        return True, 'is not an integer, such as 42'
    if comparison == 'complex':
        try:
            evaluate_complex(answer)
        except ValueError:
            return True, 'is not a complex number, such as 2+3i'
        return None
    if comparison not in EXPRESSIONS:
        return None
    try:
        value = evaluate_number(answer)
        if (comparison == 'expression' or LITERAL.fullmatch(answer.strip()) or
                FRACTION.fullmatch(answer.strip()) or same_number(float(f'{value:.10g}'), value)):
            return None
        return False, ('has no short decimal form, and students cannot type calculations: write a decimal '
                       'and use significant, or use expression to accept calculations')
    except ValueError:
        pass
    text = re.sub(r'(?<![A-Za-z_])' + DECIMAL, ' ', answer)
    names = set(re.findall(r'[A-Za-z_][A-Za-z0-9_]*', text)) - MATHJS_CONSTANTS - {'mod'}
    if not answer.isascii() or (names and '(' not in answer and '/' not in answer):
        return True, 'is not a number, such as 1.5 or 3/4'
    return False, 'could not be checked: make sure that this question works in the web page'


def significant_equal(response, answer):
    actual, expected = typed_number(response, answer), evaluate_number(answer)
    match = LITERAL.fullmatch(answer.strip())
    if not match or expected == 0:
        return same_number(actual, expected)
    # The exponent does not contribute to the precision written in the model.
    mantissa = re.split('[eE]', match[2])[0]
    figures = len(mantissa.replace('.', '').lstrip('0'))
    with localcontext() as context:
        context.prec = max(32, figures + 32)
        def rounded(value):
            if value == 0:
                return Decimal(0)
            decimal = Decimal(str(value))
            quantum = Decimal(1).scaleb(decimal.copy_abs().adjusted() - figures + 1)
            return decimal.quantize(quantum, rounding=ROUND_HALF_UP)
        return rounded(actual) == rounded(expected)


def compare_answer(response, question):
    """Compare one validated response; invalid student syntax scores zero."""
    if response is None:
        return False
    if question.get('alternatives'):
        primary = {k: v for k, v in question.items() if k != 'alternatives'}
        return any(compare_answer(response, {**primary, 'answer': model})
                   for model in [question['answer'], *question['alternatives']])
    kind, expected = question['type'], question['answer']
    if kind == 'single':
        return response == expected
    if kind == 'multiple':
        return set(response) == set(expected)
    if response == '':
        return False
    comparison = question['comparison']
    if comparison == 'string':
        return trim_text(response) == trim_text(expected)
    if comparison == 'lowercase':
        return trim_text(response).lower() == trim_text(expected).lower()
    if comparison == 'normalised':
        return trim_text(normalise_text(response)) == trim_text(normalise_text(expected))
    if comparison == 'integer':
        actual, model = response.strip(), expected.strip()
        if not INTEGER.fullmatch(actual) or not INTEGER.fullmatch(model):
            return False
        # Compare normalized decimal strings without huge integer conversion.
        def integer(value):
            negative = value.startswith('-')
            digits = value.lstrip('+-').lstrip('0') or '0'
            return ('-' if negative and digits != '0' else '') + digits
        return integer(actual) == integer(model)
    try:
        if comparison == 'number':
            return same_number(typed_number(response, expected), evaluate_number(expected))
        if comparison == 'expression':
            return same_number(evaluate_number(response), evaluate_number(expected))
        if comparison == 'significant':
            return significant_equal(response, expected)
        if comparison == 'complex':
            return evaluate_complex(response) == evaluate_complex(expected)
    except (ValueError, ArithmeticError, InvalidOperation):
        return False
    raise ValueError('Unsupported answer comparison')


def _validate_key_metadata(key, *, quiz=None, quiz_version=None, minimum_questions=1):
    if (not isinstance(key, dict) or key.get('format') != 'webquiz-answer-key' or
            type(key.get('version')) is not int or key['version'] != 1 or
            not valid_quiz_name(key.get('quiz')) or
            not isinstance(key.get('quiz_version'), str) or
            not VERSION.fullmatch(key['quiz_version']) or
            (quiz is not None and key['quiz'] != quiz) or
            (quiz_version is not None and key['quiz_version'] != quiz_version) or
            not isinstance(key.get('questions'), list) or
            not minimum_questions <= len(key['questions']) <= MAX_QUESTIONS):
        raise ValueError('Invalid or mismatched quiz answer key')


def validate_answer_key(key, *, quiz=None, quiz_version=None, marking=True):
    """Reject corrupt keys and unsupported models before marking any response."""
    _validate_key_metadata(key, quiz=quiz, quiz_version=quiz_version)
    for number, question in enumerate(key['questions'], 1):
        if not isinstance(question, dict):
            raise ValueError('Invalid quiz answer key question')
        kind, answer = question.get('type'), question.get('answer')
        if kind == 'input':
            comparison = question.get('comparison')
            if (comparison not in COMPARISONS or not isinstance(answer, str) or
                    len(answer) > MAX_TEXT):
                raise ValueError('Invalid input answer key')
            alternatives = question.get('alternatives', [])
            if (not isinstance(alternatives, list) or len(alternatives) > 32 or
                    any(not isinstance(a, str) or not a or len(a) > MAX_TEXT for a in alternatives)):
                raise ValueError('Invalid alternative input models')
            if alternatives:
                for alternative in alternatives:
                    validate_answer_key({**key, 'questions': [{**question, 'answer': alternative, 'alternatives': []}]}, marking=marking)
            if marking:
                try:
                    if comparison == 'integer':
                        if not INTEGER.fullmatch(answer.strip()):
                            raise ValueError('Invalid integer model')
                    elif comparison in EXPRESSIONS:
                        evaluate_number(answer)
                    elif comparison == 'complex':
                        evaluate_complex(answer)
                except ValueError as error:
                    raise ValueError(f'Unsupported model answer in question {number}') from error
        elif kind in ('single', 'multiple'):
            count = question.get('choices')
            if type(count) is not int or not 1 <= count <= MAX_CHOICES:
                raise ValueError('Invalid choice answer key')
            if kind == 'single':
                if type(answer) is not int or not 0 <= answer < count:
                    raise ValueError('Invalid single-choice model answer')
            elif (not isinstance(answer, list) or
                    any(type(part) is not int or not 0 <= part < count for part in answer) or
                    len(set(answer)) != len(answer)):
                raise ValueError('Invalid multiple-choice model answer')
        else:
            raise ValueError('Invalid answer key question type')
    return key


def validate_marking_config(config, *, quiz=None, quiz_version=None, marking=True):
    """Validate a private store/grade configuration before accepting a result.

    Store configurations deliberately have no model answers. The receiver uses
    their trusted question count and mode, rather than accepting either from a
    submission. ``marking=False`` is useful while generating a grade key: the
    browser's expression language is wider than the example Python marker's.
    """
    if (not isinstance(config, dict) or config.get('format') != 'webquiz-marking' or
            config.get('marking_mode') not in ('store', 'grade')):
        raise ValueError('Invalid quiz marking configuration')
    # Older development configurations may contain results_directory. Ignore
    # it: CSV destinations belong entirely to the receiver's own settings.
    # Reuse the bounded model validator for metadata and grade questions.
    key = {**config, 'format': 'webquiz-answer-key'}
    if config['marking_mode'] == 'grade':
        validate_answer_key(key, quiz=quiz, quiz_version=quiz_version, marking=marking)
    else:
        _validate_key_metadata(key, quiz=quiz, quiz_version=quiz_version, minimum_questions=0)
        questions = config.get('questions')
        if not isinstance(questions, list):
            raise ValueError('Invalid store questions')
        models = []
        for question in questions:
            if not isinstance(question, dict) or set(question) - {'type', 'choices'}:
                raise ValueError('Store configuration contains private model data')
            kind = question.get('type')
            if kind == 'input':
                if set(question) != {'type'}:
                    raise ValueError('Invalid store input question')
                models.append({'type': 'input', 'comparison': 'string', 'answer': ''})
            elif kind in ('single', 'multiple'):
                models.append({**question, 'answer': 0 if kind == 'single' else []})
            else:
                raise ValueError('Invalid store question type')
        if models:
            validate_answer_key({**key, 'questions': models}, quiz=quiz,
                                quiz_version=quiz_version, marking=False)
    return config


def validate_responses(responses, questions):
    if not isinstance(responses, list) or len(responses) != len(questions):
        raise ValueError('Responses do not match the quiz questions')
    for response, question in zip(responses, questions):
        if response is None:
            continue
        if question['type'] == 'input':
            valid = isinstance(response, str) and len(response) <= MAX_TEXT
        elif question['type'] == 'single':
            valid = type(response) is int and 0 <= response < question['choices']
        else:
            valid = (isinstance(response, list) and len(response) <= question['choices'] and
                     all(type(part) is int and 0 <= part < question['choices'] for part in response) and
                     len(set(response)) == len(response))
        if not valid:
            raise ValueError('Invalid quiz response')
    return responses
