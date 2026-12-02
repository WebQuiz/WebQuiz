// Exercise the shipped runtime with generated Python specifications and a small DOM.
// Node's atob/btoa implement the browser byte-string rules (unlike Buffer decoding).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const runtime = fs.readFileSync(process.argv[2], 'utf8');
const fixture = input.script.trim().replace(/^WQ\.manna\("([A-Za-z0-9_=-]+)"\);?$/, '$1');
const specs = JSON.parse(Buffer.from(fixture
    .split('').reverse().join(''), 'base64url').toString('utf8'));
const localData = new Map(), sessionData = new Map();
const storage = data => ({
    getItem: key => data.has(key) ? data.get(key) : null,
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: key => data.delete(key),
});
const decode = data => JSON.parse(Buffer.from(data.split('').reverse().join(''), 'base64url'));
let posted;
const posts = [];
let now = Date.now();
class QuizDate extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return now; }
}
let postBehavior = input.postFailure || 'success';
async function load() {
    const nodes = new Map();
    function element(id) {
        if (!nodes.has(id)) {
            const classes = new Set();
            const node = {id, style: {}, children: [], firstElementChild: null,
                classList: {add: c => classes.add(c), remove: c => classes.delete(c),
                            contains: c => classes.has(c)},
                appendChild(child) { this.children.push(child); if (child.id) nodes.set(child.id, child); },
                querySelectorAll() { return this.controls || []; },
                attributes: {},
                setAttribute(key, value) { this.attributes[key] = String(value); },
                getAttribute(key) { return this.attributes[key]; },
                contains() { return false; }};
            let html = '';
            Object.defineProperty(node, 'innerHTML', {
                get: () => html,
                set(value) {
                    if (node.firstElementChild) nodes.delete(node.firstElementChild.id);
                    html = value;
                    const match = /<div id="([^"]+)"/.exec(value);
                    node.firstElementChild = match ? {id: match[1], style: {}} : null;
                    if (match) nodes.set(match[1], node.firstElementChild);
                },
            });
            nodes.set(id, node);
        }
        return nodes.get(id);
    }
    for (const id of ['side-menu', 'side-label-open', 'side-label-closed', 'quiz-index-menu',
                      'quizzes-menu-icon', 'question-label', 'question-number', 'starting-page',
                      'submit-button', 'quiz-timer', 'quiz-timer-submit', 'quiz-header', 'arrows']) element(id);
    if (input.omitTimer) nodes.delete('quiz-timer');
    element('submit-button').controls = [{type: 'button', disabled: false}];
    specs.questions.slice(1).forEach((q, i) => {
        for (const prefix of ['question', 'button', 'feedback']) element(prefix + (i + 1));
    });
    specs.discussions.slice(1).forEach((d, i) => {
        element('question-' + (i + 1)); element('button-' + (i + 1));
    });
    const forms = [{elements: [{value: ''}]}];
    specs.questions.slice(1).forEach((q, i) => {
        forms['Q' + (i + 1) + 'Form'] = {elements: q.type === 'input'
            ? [{value: '', type: 'text'}] : Array.from({length: q.choices}, () => ({checked: false, type: q.type === 'single' ? 'radio' : 'checkbox'})),
            handlers: {},
            addEventListener(event, fn) { this.handlers[event] = fn; },
            change() { if (this.handlers.change) this.handlers.change(); },
        };
    });
    const scripts = [], alerts = [], logs = [], timers = [], typeset = [], warnings = [], requests = [];
    const events = {};
    const page = vm.createContext({
        Date: QuizDate, TextEncoder, TextDecoder, Uint8Array, atob, btoa,
        MathJax: {Hub: {Queue: action => typeset.push(action)}},
        document: {forms, documentElement: {dataset: {}}, body: {appendChild: node => {
                       if (node.className === 'warning') warnings.push(node);
                       if (node.id) nodes.set(node.id, node);
                   }}, getElementById: id => nodes.get(id) || null,
                   querySelector: selector => selector === '.quiz-header' ? nodes.get('quiz-header') : null, createElement: () => element(Symbol()),
                   createDocumentFragment: () => element(Symbol()),
                   addEventListener: (event, fn) => { events[event] = fn; },
                   head: {appendChild: script => scripts.push(script)}},
        history: {pushState() {}, replaceState() {}},
        console: {log: (...args) => logs.push(args), error: (...args) => logs.push(args),
                  warn: (...args) => logs.push(args)},
        alert: message => alerts.push(message), confirm: () => input.confirm !== false,
        setTimeout: fn => timers.push(fn), clearTimeout: id => { timers[id - 1] = null; },
        addEventListener: (event, fn) => { events[event] = fn; },
        removeEventListener: event => { delete events[event]; },
        location: input.pagePath ? {pathname: input.pagePath} : undefined,
        localStorage: storage(localData), sessionStorage: storage(sessionData),
        fetch: async (url, data) => {
            if (data && data.method === 'POST') {
                posted = data; posts.push(data);
                if (postBehavior === 'network') throw new Error('Network unavailable');
                return {ok: postBehavior !== 'http', status: 500,
                    json: async () => {
                        if (postBehavior === 'json') throw new SyntaxError('Invalid JSON');
                        return postBehavior === 'application'
                            ? {status: 'error', message: 'Unable to write results'} : {status: 'success'};
                    }};
            }
            requests.push({url, data});
            if (input.failure === 'network') throw new Error('Network unavailable');
            return {ok: input.failure !== 'http', status: input.failure === 'http' ? 404 : 200,
                    text: async () => input.failure === 'invalid' ? 'invalid data!' : input.script};
        },
    });
    if (input.storageFailure) {
        for (const key of ['localStorage', 'sessionStorage']) {
            if (input.storageFailure === 'access') Object.defineProperty(page, key, {get() { throw new Error('Storage blocked'); }});
            else page[key].setItem = () => { throw new Error('Quota exceeded'); };
        }
    }
    page.window = page;
    vm.runInContext(runtime, page);
    const loading = page.webQuizInit(specs.questions.length - 1, specs.discussions.length - 1, 'unicode');
    assert.equal(page.status, 'webquiz_loading');
    assert.equal(await loading, !input.failure);
    assert.equal(scripts.length, 0); // never execute the specification as a script
    assert.equal(requests[0].url, 'unicode/wq-unicode.js');
    assert.equal(requests[0].data.cache, 'no-cache');
    assert.equal(page.status, input.failure ? 'webquiz_failed' : 'webquiz_initialised');
    page.status = ''; // MathJax can clear the status after the quiz has loaded.
    assert.equal(page.document.documentElement.dataset.webquizStatus,
                 input.failure ? 'webquiz_failed' : 'webquiz_initialised');
    assert.equal(vm.runInContext('typeof WQ.manna', page), 'undefined');
    assert.equal(vm.runInContext('WQ.questions', page), undefined);
    assert.equal(vm.runInContext('WQ.correct', page), undefined);
    assert.equal(vm.runInContext('WQ.feedback', page), undefined);
    for (const name of ['read', 'write', 'decodeQuizData', 'encodeQuizData', 'initialiseQuizData', 'compare']) {
        assert.equal(vm.runInContext('typeof ' + name, page), 'undefined');
    }
    assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(WQ)', page)), {});
    return {page, forms, element, alerts, logs, timers, nodes, typeset, warnings, events};
}
const saved = () => decode((specs.store === 'sessionStorage' ? sessionData : localData).get(input.pagePath ? input.pagePath + ':unicode' : 'unicode'));
function marker(browser, q, name) {
    assert.ok(browser.element('button' + saved().buttonOrder[q]).classList.contains(name),
              `question ${q} should be marked ${name}`);
}
(async () => {
    let browser = await load();
    if (input.mode === 'storage_failure') {
        browser.forms.Q1Form.elements[0].value = input.answer;
        browser.page.checkAnswer(1);
        await browser.page.submitQuiz();
        assert.match(browser.nodes.get('quiz-result').textContent, /1\/1/);
        assert.equal(browser.logs.length, 1); // warn once, never stop the quiz
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'invalid_session') {
        const good = saved();
        const data = specs.store === 'sessionStorage' ? sessionData : localData;
        for (const change of [{attempts: null}, {student: 'bad'}, {signature: 'old-quiz'},
                              {questionOrder: [0, 1, 1]}, {student: [null, {}]},
                              {student: [null, 'answer', null, 'bad']}]) {
            const session = {...good, ...change};
            data.set('unicode', Buffer.from(JSON.stringify(session)).toString('base64url').split('').reverse().join(''));
            browser = await load();
            assert.equal(browser.forms.Q1Form.elements[0].value, '');
        }
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'scoped_session') {
        browser.forms.Q1Form.elements[0].value = input.answer;
        browser.page.checkAnswer(1);
        input.pagePath = '/other/unicode.html';
        browser = await load();
        assert.equal(browser.forms.Q1Form.elements[0].value, '');
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'integer') {
        for (const [value, correct] of input.responses) {
            browser.forms.Q1Form.elements[0].value = value;
            browser.page.checkAnswer(1);
            assert.equal(saved().correct[1], correct, value);
        }
        let clicked = 0, prevented = 0;
        const control = {getAttribute: () => 'button', click: () => clicked++};
        browser.events.keydown({target: control, key: 'Enter', preventDefault: () => prevented++});
        browser.events.keydown({target: control, key: ' ', preventDefault: () => prevented++});
        assert.equal(clicked, 2);
        assert.equal(prevented, 2);
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'load_failure') {
        assert.equal(browser.warnings.length, 1);
        assert.match(browser.warnings[0].textContent, /Unable to load the quiz/);
        assert.equal(browser.logs.length, 1);
        assert.equal(browser.typeset.length, 0);
        assert.equal(localData.size, 0);
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'inputs') {
        if (input.order) {
            vm.runInContext('const requested = ' + JSON.stringify(input.order) + '; WQ.setQuestionOrder(requested); requested[0] = 99;', browser.page);
            assert.throws(() => vm.runInContext('WQ.setQuestionOrder([1,1,1,1])', browser.page), /permutation/);
        }
        // Blank answers use the Unicode translations loaded from the specification.
        browser.page.checkAnswer(1);
        assert.equal(browser.alerts[0], specs.words.pleaseAnswer);
        input.answers.forEach((answer, i) => {
            browser.forms['Q' + (i + 1) + 'Form'].elements[0].value = answer;
            browser.page.checkAnswer(i + 1);
            marker(browser, i + 1, 'star');
        });
        const state = saved();
        if (input.order) assert.deepEqual(state.questionOrder, [0, ...input.order]);
        assert.deepEqual(state.student.slice(1), input.answers);
        assert.equal(state.questions, undefined);
        assert.equal(state.sideMenu, undefined);
        if (input.shuffled) {
            state.questionOrder.slice(1).forEach((q, i) => assert.equal(state.buttonOrder[q], i + 1));
        }
        browser = await load();
        input.answers.forEach((answer, i) => {
            assert.equal(browser.forms['Q' + (i + 1) + 'Form'].elements[0].value, answer);
            marker(browser, i + 1, 'star');
        });
        browser.forms.Q1Form.elements[0].value = 'wrong';
        browser.page.checkAnswer(1);
        marker(browser, 1, 'cross');
        // A quiz index may arrive after the asynchronous specification script.
        vm.runInContext('WQ.quizIndex = [["Français 🧪", "french.html"]]', browser.page);
        assert.equal(browser.element('quiz-index-menu').children.length, 1);
    } else if (input.mode === 'choices') {
        browser.forms.Q1Form.elements[2].checked = true;
        browser.page.checkAnswer(1);
        marker(browser, 1, 'cross');
        browser.forms.Q1Form.elements[2].checked = false;
        browser.forms.Q1Form.elements[0].checked = true;
        browser.page.checkAnswer(1);
        marker(browser, 1, 'tick');
        browser.forms.Q2Form.elements[0].checked = true;
        browser.forms.Q2Form.elements[2].checked = true;
        browser.page.checkAnswer(2);
        marker(browser, 2, 'star');
        browser = await load();
        assert.equal(browser.forms.Q1Form.elements[0].checked, true);
        assert.equal(browser.forms.Q2Form.elements[2].checked, true);
        browser.forms.Q2Form.elements[3].checked = true;
        browser.page.checkAnswer(2);
        marker(browser, 2, 'cross');
        browser.forms.Q2Form.elements[3].checked = false;
        browser.forms.Q2Form.elements[2].checked = false;
        browser.page.checkAnswer(2);
        assert.equal(saved().correct[2], false);
    } else if (input.mode === 'feedback') {
        for (const q of specs.questions.slice(1)) {
            for (const tag of Object.keys(q.feedback)) assert.equal(browser.nodes.has(tag), false);
        }
        function expectFeedback(qnum, tag) {
            assert.equal(browser.element('feedback' + qnum).innerHTML,
                         specs.questions[qnum].feedback[tag]);
            assert.equal(browser.nodes.get(tag).style.display, 'block');
        }
        browser.forms.Q1Form.elements[0].value = input.answer;
        browser.page.checkAnswer(1);
        expectFeedback(1, 'q1true');
        assert.equal(browser.typeset.at(-1)[0], 'Typeset');
        assert.equal(browser.nodes.has('q1false'), false);
        assert.equal(saved().questions, undefined);
        assert.equal(saved().currentFeedbackTag, 'q1true');
        browser = await load();
        expectFeedback(1, 'q1true');
        browser.forms.Q1Form.elements[0].value = 'wrong';
        browser.page.checkAnswer(1);
        expectFeedback(1, 'q1false');
        assert.equal(browser.nodes.has('q1true'), false);
        browser.page.gotoQuestion(2);
        assert.equal(browser.element('feedback1').innerHTML, '');
        browser.forms.Q2Form.elements[1].checked = true;
        browser.page.checkAnswer(2);
        expectFeedback(2, 'q2feedback2');
        assert.equal(browser.nodes.has('q2feedback1'), false);
        browser.forms.Q2Form.elements[1].checked = false;
        browser.forms.Q2Form.elements[0].checked = true;
        browser.page.checkAnswer(2);
        expectFeedback(2, 'q2feedback1');
        assert.equal(browser.nodes.has('q2feedback2'), false);
        browser.page.gotoQuestion(3);
        browser.forms.Q3Form.elements[0].checked = true;
        browser.forms.Q3Form.elements[2].checked = true;
        browser.page.checkAnswer(3);
        expectFeedback(3, 'q3feedback0');
        browser.forms.Q3Form.elements[2].checked = false;
        browser.page.checkAnswer(3);
        expectFeedback(3, 'q3feedback3');
        assert.equal(browser.nodes.has('q3feedback0'), false);
        browser = await load();
        expectFeedback(3, 'q3feedback3');
    } else if (input.mode === 'timed') {
        assert.equal(browser.element('question1').style.display, undefined);
        browser.forms[0].elements[0].value = input.student;
        assert.equal(browser.page.startQuiz('name'), false);
        assert.equal(browser.timers.length, 1);
        browser.forms.Q1Form.elements[0].value = input.answer;
        browser.page.checkAnswer(1);
        assert.equal(browser.element('feedback1').innerHTML, '');
        assert.equal(browser.typeset.length, 0);
        const finish = saved().finishingTime;
        assert.equal(typeof finish, 'string');
        browser = await load();
        assert.equal(browser.timers.length, 1); // the revived Date keeps the timer running
        assert.equal(saved().finishingTime, finish);
        await browser.page.submitQuiz();
        assert.ok(posted);
        assert.equal(localData.size, 0);
    } else if (['completion', 'expired_reload', 'local_expiry', 'cancel'].includes(input.mode)) {
        browser.forms[0].elements[0].value = 'Zoë';
        assert.equal(browser.page.startQuiz('name'), false);
        const deadline = saved().finishingTime;
        // Starting twice must not extend the time limit or create another timer.
        now += 1000;
        browser.page.startQuiz('name');
        assert.equal(saved().finishingTime, deadline);
        assert.equal(browser.timers.filter(Boolean).length, specs.timeLimit > 0 ? 1 : 0);
        browser.forms.Q1Form.elements[0].value = 'école';
        browser.forms.Q2Form.elements[0].checked = true;
        browser.forms.Q3Form.elements[0].checked = true;
        browser.forms.Q3Form.elements[2].checked = true;
        if (input.mode === 'cancel') {
            assert.equal(await browser.page.submitQuiz('Submit early?'), false);
            assert.equal(saved().completed, false);
            assert.equal(browser.forms.Q1Form.elements[0].disabled, undefined);
            assert.equal(posts.length, 0);
        } else {
            if (input.mode === 'expired_reload') {
                browser.page.checkAnswer(1);
                browser.forms.Q2Form.change();
                browser.forms.Q3Form.change();
                assert.deepEqual(saved().student.slice(1), ['école', 0, [0, 2]]);
                marker(browser, 2, 'answered'); // choice zero counts as answered
                assert.equal(browser.element('button2').classList.contains('star'), false);
                browser.page.gotoQuestion(1);
                browser.page.nextQuestion(1);
                assert.equal(saved().currentQ, 2); // do not leak correctness by skipping
                now = new Date(deadline).getTime() + 1;
                browser = await load(); // expiry is handled before any timer tick
            } else if (input.mode === 'local_expiry') {
                now = new Date(deadline).getTime() + 1;
                await browser.timers.find(Boolean)();
            } else {
                const first = browser.page.submitQuiz();
                const second = browser.page.submitQuiz();
                if (specs.markingApi) assert.equal(first, second);
                assert.equal(browser.forms.Q1Form.elements[0].disabled, true);
                if (specs.markingApi) assert.equal(browser.element('submit-button').controls[0].disabled, true);
                assert.equal(await first, !input.postFailure);
            }
            assert.equal(saved().completed, true);
            assert.deepEqual(saved().correct.slice(1), [true, true, true]);
            assert.equal(browser.nodes.get('quiz-result').textContent, 'Quiz complete: 3/3 correct.');
            assert.equal(browser.timers.filter(Boolean).length, 0);
            assert.equal(browser.forms.Q2Form.elements[0].disabled, true);
            assert.equal(browser.forms.Q3Form.elements[2].disabled, true);
            browser.page.gotoQuestion(1);
            browser.page.nextQuestion(1);
            assert.equal(saved().currentQ, 2); // completed answers remain navigable
            if (input.postFailure) {
                assert.equal(saved().submitted, false);
                assert.equal(browser.logs.length, 1);
                assert.match(browser.alerts[0], /complete, but the results were not saved/);
                assert.equal(browser.element('submit-button').style.display, 'inline');
                assert.equal(browser.element('submit-button').controls[0].disabled, false);
                const failedBody = posted.body;
                // A retry sends the completed result even if controls are changed.
                browser.forms.Q1Form.elements[0].value = 'wrong';
                browser.page.checkAnswer(1);
                postBehavior = 'success';
                if (input.retryReload) browser = await load();
                else assert.equal(await browser.page.submitQuiz(), true);
                assert.equal(posts.length, 2);
                assert.equal(posted.body, failedBody);
                browser.logs.length = 0; // only the deliberate failed request was logged
            }
            const count = posts.length;
            if (specs.markingApi) {
                assert.equal(saved().submitted, true);
                assert.equal(browser.element('submit-button').style.display, 'none');
                assert.equal(count, input.postFailure ? 2 : 1);
                assert.equal(JSON.parse(Buffer.from(posted.body, 'base64')).results, 'Zoë, 1, 1, 1, 3');
            } else assert.equal(count, 0);
            browser = await load();
            assert.equal(saved().completed, true);
            assert.equal(browser.forms.Q1Form.elements[0].disabled, true);
            assert.equal(browser.nodes.get('quiz-result').textContent, 'Quiz complete: 3/3 correct.');
            await browser.page.submitQuiz();
            assert.equal(posts.length, count); // no duplicate after success or reload
        }
    } else if (input.mode === 'navigation') {
        assert.equal(saved().currentQ, 1);
        browser.page.nextQuestion(1);
        assert.equal(saved().currentQ, 2);
        browser.page.nextQuestion(-1);
        assert.equal(saved().currentQ, 1);
        browser.page.gotoQuestion(2);
        browser.events.popstate({state: null});
        assert.equal(saved().currentQ, 1);
        browser.events.popstate({state: 2});
        assert.equal(saved().currentQ, 2);
        for (const state of [100, -100, '2', undefined]) {
            browser.events.popstate({state});
            assert.equal(saved().currentQ, 1);
        }
        browser.page.gotoQuestion(100); // invalid links are ignored
        assert.equal(saved().currentQ, 1);
    } else if (input.mode === 'cleared_answers') {
        browser.forms.Q1Form.elements[0].value = 'école';
        browser.page.checkAnswer(1);
        browser.forms.Q1Form.elements[0].value = '';
        browser.page.checkAnswer(1);
        assert.equal(saved().correct[1], false);
        assert.equal(saved().student[1], '');
        assert.equal(saved().currentFeedbackTag, null);
        assert.equal(browser.element('feedback1').innerHTML, '');
        browser.forms.Q2Form.elements[0].checked = true;
        browser.page.checkAnswer(2);
        browser.forms.Q2Form.elements[0].checked = false;
        browser.page.checkAnswer(2);
        assert.equal(saved().correct[2], false);
        assert.equal(saved().student[2], null);
        browser.forms.Q3Form.elements[0].checked = true;
        browser.forms.Q3Form.elements[2].checked = true;
        browser.page.checkAnswer(3);
        browser.forms.Q3Form.elements[0].checked = false;
        browser.forms.Q3Form.elements[2].checked = false;
        browser.page.checkAnswer(3);
        assert.equal(saved().correct[3], false);
        assert.deepEqual(saved().student[3], []);
    } else if (input.mode === 'empty') {
        browser.page.nextQuestion(1);
        browser.page.nextQuestion(-1);
        browser.events.popstate({state: null});
    } else if (input.mode === 'discussion') {
        assert.equal(browser.element('question-number').innerHTML, specs.discussions[1]);
        assert.equal(browser.element('side-menu').style.display, 'none');
        browser.page.toggleSideMenu();
        assert.equal(browser.element('side-menu').style.display, 'block');
    }
    assert.deepEqual(browser.logs, []); // no answers logged during grading
    process.stdout.write(JSON.stringify({body: posted && posted.body}));
})().catch(error => { console.error(error); process.exitCode = 1; });
