/*! ----------------------------------------------------------------------
 *   webquiz-math-worker.js | bounded background numerical grading
 *   Copyright (C) Andrew Mathas, University of Sydney.
 *
 *   Distributed under the terms of the GNU General Public License (GPL),
 *   version 3 or later. https://www.gnu.org/licenses/
 *   This file is part of the WebQuiz system.
 *   <andrew.mathas@gmail.com>
 * ----------------------------------------------------------------------- */
// The parent owns loading/evaluation deadlines and terminates this worker.
// Guidance: https://mathjs.org/docs/expressions/security.html
// Classic importScripts preserves supported custom browser mathjs URLs.
// Decimal-string rounding avoids binary rounding surprises at decimal midpoints.
function significantKey(value, figures) {
    if (value === 0) return '0';
    const [mantissa, power] = Math.abs(value).toExponential().split('e');
    let digits = mantissa.replace('.', ''), exponent = Number(power);
    if (digits.length > figures) {
        const roundUp = digits[figures] >= '5';
        digits = digits.slice(0, figures);
        if (roundUp) digits = String(BigInt(digits) + 1n);
        if (digits.length > figures) { exponent++; digits = digits.slice(0, figures); }
    }
    return (value < 0 ? '-' : '') + digits.padEnd(figures, '0') + 'e' + exponent;
}

// Calculations such as 0.1+0.2 differ from their exact values in the last few
// digits. Ignore that rounding noise, but keep whole numbers exact.
function sameNumber(a, b) {
    if (a === b) return true;
    if (Number.isSafeInteger(a) && Number.isSafeInteger(b)) return false;
    return Math.abs(a - b) <= (b === 0 ? 1e-15 : 1e-12 * Math.abs(b));
}

let numericalSource = null;
let numericalEvaluate = null;
function evaluateNumber(expression) {
    const text = String(expression);
    if (text.length > 2048) throw new Error('Numerical expression is too long');
    if (numericalSource !== math) {
        // Keep expression-side configuration changes away from the shared
        // library used for other questions. Retain the evaluator before hiding
        // the configuration/import APIs, as recommended by mathjs.
        const isolated = typeof math.create === 'function'
            ? (math.all ? math.create(math.all) : math.create()) : math;
        const evaluate = isolated.evaluate || isolated.eval;
        if (typeof evaluate !== 'function') throw new Error('Numerical grading is unavailable');
        if (typeof isolated.import === 'function') {
            const disabled = () => { throw new Error('Library configuration is not a numerical answer'); };
            isolated.import({config: disabled, import: disabled,
                createUnit: disabled, reviver: disabled}, {override: true});
        }
        numericalEvaluate = evaluate.bind(isolated);
        numericalSource = math;
    }
    const value = numericalEvaluate(text);
    return typeof value === 'number' && Number.isFinite(value) ? value : NaN;
}

// Students must type a number, so that a quiz is not a calculator. A fraction
// is a number too, but only when the author also wrote the answer as one.
function typedNumber(ans, val) {
    const text = String(ans).trim();
    const number = /^([+-]?)\s*((?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$/.exec(text);
    const fraction = /^([+-]?)\s*(\d+)\s*\/\s*(\d+)$/;
    const parts = fraction.test(String(val).trim()) ? fraction.exec(text) : null;
    const value = number ? Number(number[2]) : parts ? Number(parts[2]) / Number(parts[3]) : NaN;
    return Number.isFinite(value) ? ((number || parts)[1] === '-' ? -value : value) : NaN;
}

function compareSignificant(ans, val) {
    const a = typedNumber(ans, val), b = evaluateNumber(val);
    if (Number.isNaN(a) || Number.isNaN(b)) return false;
    const literal = /^[+-]?(\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.exec(String(val).trim());
    // Expressions have no written precision; zero has no significant digits.
    if (!literal || b === 0) return sameNumber(a, b);
    const figures = literal[1].replace('.', '').replace(/^0+/, '').length;
    return significantKey(a, figures) === significantKey(b, figures);
}

// ----------------------------------------------------------------------
// dictionary of comparison methods for when question.type=='input'
// each function in the dictionary returns true or false
function normalisedText(value) {
    return String(value).normalize('NFC').replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"');
}

// One real part and one imaginary part, in either order.
const complexNumber = (() => {
    const real = '(?:\\d+(?:\\.\\d*)?|\\.\\d+)(?:[eE][+-]?\\d+)?', imaginary = '(?:' + real + ')?\\s*[iI]';
    return new RegExp('^\\s*[+-]?\\s*(?:' + real + '|' + imaginary + '|' + real + '\\s*[+-]\\s*' + imaginary +
        '|' + imaginary + '\\s*[+-]\\s*' + real + ')\\s*$');
})();

// Model answers may be calculations, even where student answers may not.
function validModel(comparison, model) {
    return comparison === 'complex' ? compare.complex(model, model) : !Number.isNaN(evaluateNumber(model));
}

var compare = {
  'complex': function(ans, val) {// check real and imaginary parts
               if (!complexNumber.test(String(ans))) return false;
               var a = math.complex(ans);
               var b = math.complex(val);
               return Number.isFinite(a.re) && Number.isFinite(a.im) &&
                   a.re === b.re && a.im === b.im;
             },
  'integer': function(ans, val) {// compare as integers
               const a = String(ans).trim(), b = String(val).trim();
               return /^[+-]?\d+$/.test(a) && /^[+-]?\d+$/.test(b) && BigInt(a) === BigInt(b);
             },
  'lowercase':  function(ans, val) {//convert to lowercase string and compare
               return String(val).trim() === String(ans).trim().toLowerCase();
             },
  'normalised': function(ans, val) {
               return normalisedText(ans).trim() === normalisedText(val).trim();
             },
  'significant': compareSignificant,
  'number':  function(ans, val) {// compare as numbers
               return sameNumber(typedNumber(ans, val), evaluateNumber(val));
             },
  'expression': function(ans, val) {// evaluate the student's calculation too
               return sameNumber(evaluateNumber(ans), evaluateNumber(val));
             },
  'string':  function(ans, val) {// compare as strings, ignoring outer spaces
               return String(val).trim() === String(ans).trim();
             }
};


self.onmessage = event => {
    const request = event.data;
    if (!request || !Number.isSafeInteger(request.id)) return;
    try {
        if (request.type === 'init') {
            importScripts(request.libraryURL);
            if (typeof math === 'undefined') throw new Error('Library missing');
            for (const question of request.questions) {
                if (!question.models.every(model => validModel(question.comparison, model))) {
                    throw new Error('Invalid model');
                }
            }
            self.postMessage({id: request.id, ok: true, version: String(math.version || 'custom')});
            return;
        }
        if (request.type !== 'grade' || !['number','significant','expression','complex'].includes(request.comparison)) {
            throw new Error('Invalid numerical request');
        }
        let correct = false;
        if (String(request.answer).length <= 2048) {
            try { correct = request.models.some(model => !!compare[request.comparison](request.answer, model)); }
            catch (error) {
                if (!request.models.every(model => validModel(request.comparison, model))) throw error;
            }
        }
        self.postMessage({id: request.id, ok: true, correct});
    } catch (error) {
        self.postMessage({id: request.id, ok: false, error: 'unavailable'});
    }
};
