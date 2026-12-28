// Exercise the shipped runtime with generated Python specifications and a small DOM.
// Node's atob/btoa implement the browser byte-string rules (unlike Buffer decoding).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const crypto = require('node:crypto').webcrypto;
const flush = () => new Promise(setImmediate);
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const runtime = fs.readFileSync(process.argv[2], 'utf8');
const path = require('node:path');
const workerRuntime = fs.readFileSync(path.resolve(path.dirname(process.argv[2]), '../webquiz/webquiz-math-worker.js'), 'utf8');
// Expected data is only used to construct the simulated page. The runtime
// still fetches and authenticates the actual encrypted Python fixture.
const specs = input.fixtureSpecifications;
assert.ok(specs && Array.isArray(specs.questions));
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
async function load(overrides = {}) {
    const nodes = new Map();
    const focusCalls = [];
    function element(id) {
        if (!nodes.has(id)) {
            const classes = new Set();
            const node = {id, style: {}, children: [], firstElementChild: null,
                classList: {add: c => classes.add(c), remove: c => classes.delete(c),
                            contains: c => classes.has(c)},
                appendChild(child) { this.children.push(child); if (child.id) nodes.set(child.id, child); if(child.className==='warning')warnings.push(child); },
                querySelector(selector) { return this.children.find(child => child.tagName?.toLowerCase() === selector) || null; },
                querySelectorAll(selector) {
                    if (this.feedbackSymbols && selector === 'span[data-webquiz-part]') return this.feedbackSymbols;
                    if (this.feedbackList && selector === 'ol[data-webquiz-parts]') return [this.feedbackList];
                    return this.controls || [];
                },
                attributes: {},
                setAttribute(key, value) { this.attributes[key] = String(value); },
                getAttribute(key) { return this.attributes[key]; },
                focus(options) { focusCalls.push({id: this.id, options}); },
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
                    if (input.mode === 'custom_feedback' && String(id).startsWith('feedback')) {
                        node.feedbackSymbols = Array.from(value.matchAll(/<span data-webquiz-part="(\d+)">([\s\S]*?)<\/span>/g), match => ({
                            sourcePart: Number(match[1]), innerHTML: match[2],
                            getAttribute: () => match[1],
                        }));
                        node.feedbackList = {
                            children: node.feedbackSymbols.map(symbol => ({sourcePart: symbol.sourcePart, symbol})),
                            appendChild(child) {
                                this.children.splice(this.children.indexOf(child), 1);
                                this.children.push(child);
                            },
                        };
                    }
                },
            });
            nodes.set(id, node);
        }
        return nodes.get(id);
    }
    for (const id of ['side-menu', 'side-label-open', 'side-label-closed', 'quiz-index-menu',
                      'quizzes-menu-icon', 'question-label', 'question-number', 'question-navigation', 'starting-page',
                      'submit-button', 'quiz-timer', 'quiz-timer-submit', 'quiz-header', 'arrows']) element(id);
    if (specs.questions.length > 1 && specs.discussions.length === 1) element('button1').classList.add('button-selected');
    if (input.omitTimer) nodes.delete('quiz-timer');
    if (input.legacyNavigation) nodes.delete('question-navigation');
    element('submit-button').controls = [{type: 'button', disabled: false}];
    specs.questions.slice(1).forEach((q, i) => {
        for (const prefix of ['question', 'button', 'feedback']) element(prefix + (i + 1));
        if (q.solution) element('solution' + (i + 1)).hidden = true;
    });
    specs.discussions.slice(1).forEach((d, i) => {
        element('question-' + (i + 1)); element('button-' + (i + 1));
    });
    let questionContainer;
    const scrolls = [];
    if (specs.onePage) {
        questionContainer = {
            children: [],
            insertBefore(node, reference) {
                const old = this.children.indexOf(node);
                if (old >= 0) this.children.splice(old, 1);
                const at = this.children.indexOf(reference);
                assert.ok(at >= 0);
                this.children.splice(at, 0, node); node.parentNode = this;
            },
            removeChild(node) {
                const at = this.children.indexOf(node); assert.ok(at >= 0);
                this.children.splice(at, 1); node.parentNode = null;
            },
        };
        const prefix = element('prefix'), footer = element('footer');
        questionContainer.children = [prefix,
            ...specs.discussions.slice(1).map((d,i) => element('question-' + (i+1))),
            ...specs.questions.slice(1).map((q,i) => {
                const node = element('question' + (i+1));
                node.heading = {textContent: 'Question ' + (i+1) + '. '};
                node.querySelector = () => node.heading;
                node.scrollIntoView = () => scrolls.push(i+1);
                return node;
            }), footer];
        questionContainer.children.forEach(node => { node.parentNode = questionContainer; });
    }
    const forms = [{elements: [{value: ''}], reset() {}}];
    let reloads = 0;
    specs.questions.slice(1).forEach((q, i) => {
        forms['Q' + (i + 1) + 'Form'] = {elements: q.type === 'input'
            ? [{value: '', type: 'text'}] : Array.from({length: q.choices}, () => ({checked: false, type: q.type === 'single' ? 'radio' : 'checkbox'})),
            handlers: {}, reset() {},
            addEventListener(event, fn) { this.handlers[event] = fn; },
            change() { if (this.handlers.change) this.handlers.change(); },
            input() { if (this.handlers.input) this.handlers.input(); },
        };
    });
    specs.questions.slice(1).forEach((q, i) => {
        if (q.type === 'input') return;
        const form = forms['Q' + (i + 1) + 'Form'];
        const controls = form.elements.slice();
        controls.forEach((control, part) => {
            const content = {innerHTML: 'Choice ' + part};
            const labelHtml = input.partSymbols ? input.partSymbols[i][part] : String(part + 1);
            const label = input.choiceLabels ? {innerHTML: labelHtml, htmlFor: 'Q' + (i + 1) + 'option' + part} : null;
            const symbol = {innerHTML: labelHtml, nextElementSibling: content,
                            querySelector: () => label};
            control.choiceLabel = label;
            control.id = 'Q' + (i + 1) + 'option' + part;
            const cell = {control, nextElementSibling: symbol};
            control.closest = () => cell;
            control.sourcePart = part;
        });
        const table = {replaceChildren(body) {
            form.elements = body.children.flatMap(row => row.children)
                .filter(cell => cell.control).map(cell => cell.control);
        }};
        form.querySelector = () => table;
    });
    if (input.authorDisabled) forms.Q1Form.elements[0].disabled = true;
    const historyChanges = [];
    const scripts = [], alerts = [], logs = [], timers = [], requestTimers = [], typeset = [], warnings = [], requests = [];
    const mathLibrary = {evaluate: expression => vm.runInNewContext(expression),
        complex: expression => {const m=/^([+-]?\d+)([+-]\d+)i$/.exec(expression); if(!m)throw new SyntaxError('Invalid complex input');return {re:Number(m[1]),im:Number(m[2])};}};
    const events = {};
    let releaseDecryption;
    const browserCrypto = input.cryptoFailure === 'missing' ? undefined :
        input.cryptoFailure === 'subtle-missing' ? {getRandomValues: values => crypto.getRandomValues(values)} :
        input.mode === 'crypto_pending' ? {
            getRandomValues: values => crypto.getRandomValues(values),
            subtle: {importKey: (...args) => crypto.subtle.importKey(...args),
                decrypt: (...args) => new Promise((resolve, reject) => {
                    releaseDecryption = () => crypto.subtle.decrypt(...args).then(resolve, reject);
                })},
        } : crypto;
    const workers = [];
    class FixtureWorker {
        constructor() {
            this.terminated = false; this.held = [];
            const worker = this;
            const scope = {importScripts() { scope.math = page.math; },
                postMessage(data) { Promise.resolve().then(() => { if (!worker.terminated) worker.onmessage?.({data}); }); }};
            scope.self = scope; this.scope = scope; workers.push(this);
            vm.runInNewContext(workerRuntime, scope);
        }
        postMessage(data) {
            if (data.type === 'grade' && input.workerBehavior === 'manual') { this.held.push(data); return; }
            if (data.type === 'init' && input.mathFailure === 'pending-error') {
                mathScriptListeners.error = () => this.onmessage?.({data:{id:data.id,ok:false,error:'unavailable'}});
                return;
            }
            Promise.resolve().then(() => { if (!this.terminated) this.scope.onmessage({data}); });
        }
        release(index=0) { const data=this.held[index]; this.scope.onmessage({data}); }
        terminate() { this.terminated = true; }
    }
    const page = vm.createContext({
        Date: QuizDate, TextEncoder, TextDecoder, Uint8Array, atob, btoa, AbortController, URL, Worker: FixtureWorker,
        crypto: browserCrypto, isSecureContext: input.cryptoFailure !== 'insecure',
        Math: input.randomZero ? Object.assign(Object.create(Math), {random: () => 0}) : Math,
        math: input.mathFailure && input.mathFailure !== 'lost' ?
            (input.mathFailure === 'broken' ? {evaluate() {throw new Error('Broken library');},complex() {throw new Error('Broken library');}} : undefined) : mathLibrary,
        MathJax: {Hub: {Queue: action => typeset.push(action)}},
        document: {forms, baseURI:'https://fixture.test/unicode.html', readyState: input.mathFailure === 'pending-error' ? 'interactive' : 'complete', documentElement: {dataset: {}, dir: input.rtl ? 'rtl' : 'ltr'}, body: {appendChild: node => {
                       if (node.className === 'warning') warnings.push(node);
                       if (node.id) nodes.set(node.id, node);
                   }}, getElementById: id => nodes.get(id) || null,
                   querySelector: selector => selector === '.quiz-header' ? nodes.get('quiz-header') : null, createElement: tag => Object.assign(element(Symbol()), {tagName: tag.toUpperCase()}),
                   querySelectorAll: () => [],
                   createDocumentFragment: () => element(Symbol()), createComment: () => ({}),
                   addEventListener: (event, fn) => { events[event] = fn; },
                   head: {appendChild: script => scripts.push(script)}},
        history: {pushState(q) {historyChanges.push(['push',q]);}, replaceState(q) {historyChanges.push(['replace',q]);}},
        console: {log: (...args) => logs.push(args), error: (...args) => logs.push(args),
                  warn: (...args) => logs.push(args)},
        alert: message => alerts.push(message), confirm: () => input.confirm !== false,
        setTimeout: (fn, delay) => {fn.deadlineMs=delay;const list=delay===1000?timers:requestTimers;return {list,index:list.push(fn)-1};},
        clearTimeout: id => { if(id)id.list[id.index]=null; },
        addEventListener: (event, fn) => { events[event] = fn; },
        removeEventListener: event => { delete events[event]; },
        location: input.pagePath ? {pathname: input.pagePath} : input.mode === 'start_again' ? {pathname: '', reload() { reloads++; }} : undefined,
        scrollTo() {},
        localStorage: storage(localData), sessionStorage: storage(sessionData),
        fetch: async (url, data) => {
            if (data && data.method === 'POST') {
                assert.equal(data.headers['Content-Type'], 'application/json');
                assert.equal(typeof JSON.parse(data.body), 'object');
                posted = data; posts.push(data);
                if (postBehavior === 'network') throw new Error('Network unavailable');
                if (postBehavior === 'timeout') return new Promise(() => {});
                return {ok: postBehavior !== 'http', status: 500,
                    json: async () => {
                        if (postBehavior === 'body-timeout') return new Promise(() => {});
                        if (postBehavior === 'json') throw new SyntaxError('Invalid JSON');
                        return postBehavior === 'application'
                            ? {status: 'error', message: 'Unable to write results'} : {status: 'success'};
                    }};
            }
            requests.push({url, data});
            if (input.failure === 'network') throw new Error('Network unavailable');
            if (input.failure === 'timeout') return new Promise(() => {});
            return {ok: input.failure !== 'http', status: input.failure === 'http' ? 404 : 200,
                    text: async () => input.failure === 'body-timeout' ? new Promise(() => {}) : input.failure === 'invalid' ? 'invalid data!' : overrides.payload || input.payload || input.script};
        },
    });
    if (input.storageFailure) {
        for (const key of ['localStorage', 'sessionStorage']) {
            if (input.storageFailure === 'access') Object.defineProperty(page, key, {get() { throw new Error('Storage blocked'); }});
            else page[key].setItem = () => { throw new Error('Quota exceeded'); };
        }
    }
    let mathScriptListeners = {};
    element('webquiz-mathjs').src='https://fixture.test/mathjs.js';
    element('webquiz-mathjs').dataset={};
    element('webquiz-runtime').src='https://fixture.test/javascript/webquiz.min.js';
    if (input.mathFailure === 'pending-error') {
        const script=element('webquiz-mathjs');script.dataset={};mathScriptListeners={};
        script.addEventListener=(event,handler)=>{mathScriptListeners[event]=handler;};
        script.removeEventListener=event=>{delete mathScriptListeners[event];};
    }
    page.window = page;
    for (let q = -(specs.discussions.length - 1); q < specs.questions.length; q++) {
        if (q === 0) continue;
        const button = element('button' + q);
        button.setAttribute('role', 'button');
        button.click = () => page.gotoQuestion(q);
    }
    vm.runInContext(runtime, page);
    const key = Object.hasOwn(overrides, 'key') ? overrides.key :
        Object.hasOwn(input, 'keyOverride') ? input.keyOverride : input.encryptionKey;
    const loading = page.webQuizInit(specs.questions.length - 1, specs.discussions.length - 1, 'unicode', input.loadMessages, input.specificationsUrl, key);
    assert.equal(page.status, 'webquiz_loading');
    if (input.mode === 'crypto_pending') {
        for (let attempt = 0; attempt < 50 && !releaseDecryption; attempt++) await flush();
        assert.equal(typeof releaseDecryption, 'function');
        assert.equal(page.status, 'webquiz_loading');
        assert.equal(forms.Q1Form.elements[0].disabled, true);
        assert.equal(element('feedback1').innerHTML, '');
        page.checkAnswer(1);
        assert.equal(localData.size, 0);
        releaseDecryption();
    }
    if (input.mode === 'start_gate') {
        // Even a click between page bootstrap and the data fetch must be inert.
        page.gotoQuestion(1);page.gotoSourceQuestion(-1);page.nextQuestion(1);page.nextQuestion(-1);
        events.popstate({state: 2});
        assert.equal(page.startQuiz('name'),false);
        assert.equal(historyChanges.length,0);
        assert.equal(element('question1').style.display,'none');
        assert.equal(forms.Q1Form.elements[0].disabled,true);
        assert.equal(element('button1').getAttribute('aria-disabled'),'true');
        let clicks=0;const button=element('button1'),original=button.click;
        button.click=()=>{clicks++;original();};
        for(const key of ['Enter',' ']) events.keydown({target:button,key,preventDefault(){}});
        assert.equal(clicks,0);
    }
    if (['timeout','body-timeout'].includes(input.failure)) {await flush();requestTimers.find(Boolean)();}
    if (input.mathFailure==='pending-error') {
        const deadline = Date.now() + 2000;
        while (typeof mathScriptListeners.error !== 'function' && Date.now() < deadline) {
            await new Promise(resolve => setTimeout(resolve, 1));
        }
        assert.equal(typeof mathScriptListeners.error, 'function');
        mathScriptListeners.error(new Error('script failed'));
    }
    const needsMath = specs.questions.slice(1).some(q=>q.type==='input'&&['number','complex','significant','expression'].includes(q.comparison));
    const failed = !!input.failure || (specs.markingMode === 'store' && !!input.cryptoFailure) ||
        (needsMath && !!input.mathFailure && input.mathFailure !== 'lost');
    assert.equal(await loading, !failed);
    assert.equal(scripts.length, 0); // never execute the specification as a script
    assert.equal(requests[0].url, input.specificationsUrl || 'unicode/wq-unicode.js');
    assert.equal(requests[0].data.cache, 'no-cache');
    assert.equal(page.status, failed ? 'webquiz_failed' : 'webquiz_initialised');
    page.status = ''; // MathJax can clear the status after the quiz has loaded.
    assert.equal(page.document.documentElement.dataset.webquizStatus,
                 failed ? 'webquiz_failed' : 'webquiz_initialised');
    assert.equal(vm.runInContext('typeof WQ.manna', page), 'undefined');
    assert.equal(vm.runInContext('WQ.questions', page), undefined);
    assert.equal(vm.runInContext('WQ.correct', page), undefined);
    assert.equal(vm.runInContext('WQ.feedback', page), undefined);
    for (const name of ['read', 'write', 'decodeSessionData', 'encodeSessionData', 'readQuizSpecifications', 'initialiseQuizData', 'compare']) {
        assert.equal(vm.runInContext('typeof ' + name, page), 'undefined');
    }
    assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(WQ)', page)), {});
    return {page, workers, forms, element, alerts, logs, timers, requestTimers, requests, mathLibrary, nodes, typeset, warnings, events, questionContainer, scrolls, historyChanges, focusCalls, reloads: () => reloads};
}
const saved = () => decode((specs.store === 'sessionStorage' ? sessionData : localData).get(input.pagePath ? input.pagePath + ':unicode' : input.mode === 'start_again' ? ':unicode' : 'unicode'));
function marker(browser, q, name) {
    assert.ok(browser.element('button' + saved().buttonOrder[q]).classList.contains(name),
              `question ${q} should be marked ${name}`);
}
(async () => {
    let browser = await load();
    if (input.mode === 'crypto_feedback') {
        const feedback = specs.questions[1].feedback.q1true;
        assert.equal(browser.element('feedback1').innerHTML, '');
        browser.forms.Q1Form.elements[0].value = input.answer;
        browser.page.checkAnswer(1);
        assert.equal(browser.element('feedback1').innerHTML, feedback);
        assert.equal(saved().questions, undefined);
        assert.equal(JSON.stringify(saved()).includes(input.encryptionKey), false);
        assert.equal(JSON.stringify(saved()).includes('réponse privée'), false);
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'crypto_grade') {
        assert.equal(specs.markingMode, 'grade');
        assert.equal(browser.forms.Q1Form.elements[0].disabled, true);
        browser.forms[0].elements[0].value = 'Student';
        browser.page.startQuiz('name');
        assert.equal(browser.forms.Q1Form.elements[0].disabled, false);
        assert.equal(saved().started, true);
        assert.equal(browser.warnings.length, 0);
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'crypto_pending') {
        assert.equal(browser.page.status, '');
        browser.forms.Q1Form.elements[0].value = input.answer;
        browser.page.checkAnswer(1);
        assert.equal(saved().correct[1], true);
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'crypto_rekey') {
        browser.forms.Q1Form.elements[0].value = input.answer;
        browser.page.checkAnswer(1);
        const original = saved();
        assert.equal(original.correct[1], true);
        browser = await load({payload: input.secondScript, key: input.secondKey});
        if (input.changedContent) {
            assert.notEqual(saved().signature, original.signature);
            assert.equal(saved().correct[1], false);
            assert.equal(browser.forms.Q1Form.elements[0].value, '');
        } else {
            assert.equal(saved().signature, original.signature);
            assert.equal(saved().correct[1], true);
            assert.equal(browser.forms.Q1Form.elements[0].value, input.answer);
        }
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'navigation_focus') {
        assert.equal(browser.focusCalls.length, 0, 'Loading must not steal focus');
        browser.page.gotoQuestion(2);
        assert.equal(browser.focusCalls.length, 1);
        assert.equal(browser.focusCalls[0].id, 'question2');
        assert.equal(browser.focusCalls[0].options.preventScroll, true);
        assert.equal(browser.element('question2').getAttribute('tabindex'), '-1');
        browser.page.gotoSourceQuestion(-1);
        assert.equal(browser.focusCalls[1].id, 'question-1');
        browser.page.gotoSourceQuestion(0);
        assert.equal(browser.focusCalls.length, 2, 'Invalid navigation must not move focus');
        browser = await load();
        assert.equal(browser.focusCalls.length, 0, 'Restoring an attempt must not steal focus');
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'history_focus') {
        browser.page.gotoQuestion(2);
        browser.events.popstate({state:1});
        assert.equal(browser.focusCalls.at(-1).id,'question1');
        assert.equal(saved().currentQ,1);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'worker_timeout') {
        const field=browser.forms.Q1Form.elements[0];field.value='2';browser.forms.Q1Form.input();
        const checking=browser.page.checkAnswer(1);await flush();
        assert.equal(browser.workers[0].held.length,1);
        browser.requestTimers.find(fn=>fn&&fn.deadlineMs===1500)();
        assert.equal(await checking,false);
        await browser.page.webQuizWhenIdle();
        assert.equal(saved().attempts[1],0);assert.equal(saved().correct[1],false);
        assert.equal(field.disabled,false);assert.equal(browser.workers[0].terminated,true);
        assert.equal(browser.nodes.get('quiz-grading-warning').style.display,'block');
        const retry=browser.page.checkAnswer(1);await flush();
        browser.workers[1].release();await retry;
        assert.equal(saved().correct[1],true);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'worker_submission') {
        browser.forms[0].elements[0].value='Student';browser.page.startQuiz('name');
        const field=browser.forms.Q1Form.elements[0];field.value='2';browser.forms.Q1Form.input();
        const submission=browser.page.submitQuiz();await flush();
        assert.equal(saved().completed,false);assert.equal(field.disabled,false);
        browser.requestTimers.find(fn=>fn&&fn.deadlineMs===1500)();
        assert.equal(await submission,false);assert.equal(posts.length,0);
        assert.equal(saved().completed,false);assert.equal(field.disabled,false);
        const retry=browser.page.submitQuiz();await flush();browser.workers[1].release();
        assert.equal(await retry,true);assert.equal(posts.length,1);assert.equal(saved().completed,true);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'worker_deadline') {
        browser.forms[0].elements[0].value='Student';browser.page.startQuiz('name');
        const field=browser.forms.Q1Form.elements[0];field.value='2';browser.forms.Q1Form.input();
        const checking=browser.page.checkAnswer(1);await flush();
        field.value='3';browser.forms.Q1Form.input();
        now=new Date(saved().finishingTime).getTime()+1;
        const finishing=browser.timers.find(Boolean)();await flush();
        assert.equal(browser.workers[0].held.length,1);
        browser.workers[0].release(0);await checking;await flush();
        assert.equal(browser.workers[0].held.length,2);
        browser.workers[0].release(1);assert.equal(await finishing,true);
        await browser.page.webQuizWhenIdle();
        assert.equal(saved().completed,true);assert.equal(saved().student[1],'3');
        assert.equal(saved().correct[1],false);assert.equal(JSON.parse(posts[0].body).values[1],0);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'worker_feedback_order') {
        browser.forms.Q1Form.elements[0].value='wrong';browser.forms.Q1Form.input();
        const earlier=browser.page.checkAnswer(1);await flush();
        browser.page.gotoQuestion(2);
        browser.forms.Q2Form.elements[0].value='second';browser.forms.Q2Form.input();
        browser.page.checkAnswer(2);
        const latest=browser.element('feedback2').innerHTML;assert.notEqual(latest,'');
        browser.workers[0].release();await earlier;
        assert.equal(browser.element('feedback2').innerHTML,latest);
        assert.equal(saved().currentFeedbackTag,'q2true');assert.equal(saved().attempts[1],1);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'worker_queue_deadline') {
        browser.forms[0].elements[0].value='Student';browser.page.startQuiz('name');
        for(let q=1;q<=3;q++){browser.forms['Q'+q+'Form'].elements[0].value='2';browser.forms['Q'+q+'Form'].input();}
        const submission=browser.page.submitQuiz();await flush();
        const activeTimers=()=>browser.requestTimers.filter(fn=>fn&&fn.deadlineMs===1500);
        assert.equal(browser.workers[0].held.length,1);assert.equal(activeTimers().length,1);
        const first=activeTimers()[0];now+=2000; // Time spent queued must not use the next job's budget.
        browser.workers[0].release(0);await flush();
        assert.equal(browser.workers[0].held.length,2);assert.equal(activeTimers().length,1);
        assert.notEqual(activeTimers()[0],first,'Each dispatched job gets a fresh deadline');
        activeTimers()[0]();assert.equal(await submission,false);await browser.page.webQuizWhenIdle();
        assert.equal(browser.workers.length,1,'Queued old-generation jobs must not restart workers');
        assert.equal(browser.workers[0].held.length,2,'Queued third job must be aborted without dispatch');
        assert.equal(saved().completed,false);assert.equal(posts.length,0);
        const retry=browser.page.submitQuiz();await flush();
        for(let i=0;i<3;i++){browser.workers[1].release(i);await flush();}
        assert.equal(await retry,true);assert.equal(posts.length,1);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'worker_stale') {
        const field=browser.forms.Q1Form.elements[0];field.value='wrong';browser.forms.Q1Form.input();
        const stale=browser.page.checkAnswer(1);await flush();
        field.value='2';browser.forms.Q1Form.input();
        const fresh=browser.page.checkAnswer(1);const duplicate=browser.page.checkAnswer(1);
        assert.equal(fresh,duplicate);await flush();
        assert.equal(browser.workers[0].held.length,1);
        let idle=false;const waiting=browser.page.webQuizWhenIdle().then(()=>{idle=true;});await flush();
        assert.equal(idle,false,'Idle must include superseded worker checks');
        browser.workers[0].release(0);await stale;await flush();
        assert.equal(browser.workers[0].held.length,2);
        browser.workers[0].release(1);await fresh;await waiting;
        assert.equal(saved().correct[1],true);assert.equal(saved().attempts[1],0);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'deadline_crossing_submission') {
        browser.forms[0].elements[0].value='Student';browser.page.startQuiz('name');
        const field=browser.forms.Q1Form.elements[0];
        field.value='saved before submission';browser.forms.Q1Form.input();
        field.value='response being submitted';
        const deadline=new Date(saved().finishingTime).getTime();
        now=deadline-1;
        const select=browser.page.document.querySelector;
        let crossed=false;
        browser.page.document.querySelector=selector=>{
            // Advance after preparation chooses live answers, before completion.
            if(!crossed&&selector==='meta[name="webquiz-max-answer-chars"]') {
                now=deadline+1;crossed=true;
            }
            return select(selector);
        };
        assert.equal(await browser.page.submitQuiz(),true);
        assert.equal(crossed,true);
        assert.equal(JSON.parse(posts[0].body).answers[0],'response being submitted');
        assert.equal(saved().student[1],JSON.parse(posts[0].body).answers[0]);
        assert.equal(saved().completed,true);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'timed_response_limits') {
        browser.forms[0].elements[0].value='Student';browser.page.startQuiz('name');
        for(let q=1;q<=4;q++) {
            browser.forms['Q'+q+'Form'].elements[0].value='😀'.repeat(65536);
            browser.forms['Q'+q+'Form'].input();
        }
        assert.equal(saved().student[4]??null,null,'An oversized request must not replace the last valid timed snapshot');
        now += specs.timeLimit*60000+1;
        await browser.timers.find(Boolean)();
        assert.equal(posts.length,1);assert.equal(saved().completed,true);
        assert.ok(new TextEncoder().encode(posts[0].body).length<=1048576);
        assert.equal(JSON.parse(posts[0].body).answers[3],null);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'response_limits') {
        browser.forms[0].elements[0].value='Student';browser.page.startQuiz('name');
        browser.forms.Q1Form.elements[0].value='x'.repeat(65537);
        assert.equal(await browser.page.submitQuiz(),false);
        assert.equal(posts.length,0);assert.equal(saved().completed,false);
        assert.equal(browser.forms.Q1Form.elements[0].disabled,false);
        for(let q=1;q<=4;q++)browser.forms['Q'+q+'Form'].elements[0].value='😀'.repeat(65536);
        assert.equal(await browser.page.submitQuiz(),false);
        assert.equal(posts.length,0);assert.equal(saved().completed,false);
        assert.equal(browser.forms.Q1Form.elements[0].disabled,false);
        for(let q=2;q<=4;q++)browser.forms['Q'+q+'Form'].elements[0].value='short';
        assert.equal(await browser.page.submitQuiz(),true);
        assert.equal(posts.length,1);assert.equal(saved().completed,true);
        assert.equal([...JSON.parse(posts[0].body).answers[0]].length,65536);
        assert.equal(browser.forms.Q1Form.elements[0].disabled,true);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'dropdown_actions') {
        const icon = browser.element('quizzes-menu-icon'), menu = browser.element('quiz-index-menu');
        icon.contains = target => target === icon || target.parent === icon;
        menu.contains = target => target === menu || target.parent === menu;
        const click = (target, handler) => {
            let stopped = false;
            const event = {target, stopPropagation() { stopped = true; }};
            if (browser.events.click) browser.events.click(event);
            if (!stopped) handler();
            assert.equal(stopped, false, 'Closing a menu must preserve the target click');
        };
        const open = () => {
            browser.page.toggleQuizIndexMenu();
            assert.equal(menu.style.display, 'block');
            assert.equal(icon.getAttribute('aria-expanded'), 'true');
        };
        open();
        browser.forms.Q1Form.elements[0].value = 'answer';
        click(browser.element('check'), () => browser.page.checkAnswer(1));
        assert.equal(saved().correct[1], true);
        assert.equal(menu.style.display, 'none');
        open();
        click(browser.element('next'), () => browser.page.nextQuestion(1));
        assert.equal(saved().currentQ, 2);
        assert.equal(menu.style.display, 'none');
        open();
        click({parent: icon}, () => browser.page.toggleQuizIndexMenu());
        assert.equal(menu.style.display, 'none', 'The icon must toggle only once');
        assert.equal(icon.getAttribute('aria-expanded'), 'false');
        assert.equal(browser.events.click, undefined);
        open();
        click({parent: menu}, () => {
            assert.equal(menu.style.display, 'block', 'An inside click reaches the menu handler');
            browser.page.toggleQuizIndexMenu();
        });
        assert.equal(menu.style.display, 'none');
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'custom_feedback') {
        const check = () => {
            const controls = browser.forms.Q1Form.elements;
            controls.forEach(control => { control.checked = specs.questions[1].answer.includes(control.sourcePart); });
            browser.page.checkAnswer(1);
            assert.equal(saved().correct[1], true);
            assert.equal(saved().currentFeedbackTag, 'q1feedback0');
            const displayed = browser.element('feedback1').feedbackList.children;
            assert.deepEqual(displayed.map(item => item.sourcePart), controls.map(control => control.sourcePart));
            assert.deepEqual(displayed.map(item => item.symbol.innerHTML), input.partSymbols[0]);
            assert.deepEqual(controls.map(control => control.choiceLabel.innerHTML), input.partSymbols[0]);
            if (specs.shuffleParts) assert.deepEqual(controls.map(control => control.sourcePart), [1, 2, 0]);
        };
        check();
        browser = await load();
        check();
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'start_gate') {
        const assertWaiting = () => {
            const navigation=browser.nodes.get('question-navigation');
            if(navigation) assert.equal(navigation.style.display,'none');
            for(const id of ['question-label','question-number','arrows']) assert.equal(browser.element(id).style.display,'none');
            for(let q=-(specs.discussions.length-1);q<specs.questions.length;q++) {
                if(q===0)continue;
                assert.equal(browser.element('question'+q).style.display,'none');
                assert.equal(browser.element('question'+q).inert,true);
                assert.equal(browser.element('button'+q).getAttribute('aria-disabled'),'true');
                assert.equal(browser.element('button'+q).getAttribute('tabindex'),'-1');
            }
            assert.equal(browser.forms.Q1Form.elements[0].disabled,true);
            assert.equal(browser.timers.filter(Boolean).length,0);
        };
        assertWaiting();
        for(const q of [1,2,3,-1]) {browser.page.gotoQuestion(q);browser.page.gotoSourceQuestion(q);}
        browser.page.nextQuestion(1);browser.page.nextQuestion(-1);
        browser.events.popstate({state:2});browser.events.popstate({state:null});
        browser.page.checkAnswer(1);assert.equal(await browser.page.submitQuiz(),false);
        assert.equal(browser.page.startQuiz('name'),false);
        assert.equal(browser.element('quiz-notice').textContent,'name');
        assert.equal(browser.historyChanges.length,0);
        assertWaiting();
        // Saving a harmless menu preference before Start must not unlock on reload.
        browser.page.toggleSideMenu();assert.equal(saved().started,false);assert.equal(saved().currentQ,0);
        // Older runtimes could persist navigation before the attempt had started.
        const waiting=saved();waiting.currentQ=2;
        (specs.store==='sessionStorage'?sessionData:localData).set('unicode',
            Buffer.from(JSON.stringify(waiting)).toString('base64url').split('').reverse().join(''));
        browser=await load();assertWaiting();
        browser.forms[0].elements[0].value='Student';
        assert.equal(browser.page.startQuiz('name'),false);
        assert.equal(saved().started,true);
        const deadline=saved().finishingTime;
        assert.equal(browser.timers.filter(Boolean).length,specs.timeLimit>0?1:0);
        for(let q=-(specs.discussions.length-1);q<specs.questions.length;q++) {
            if(q===0)continue;
            assert.equal(browser.element('question'+q).inert,false);
            assert.equal(browser.element('button'+q).getAttribute('aria-disabled'),'false');
            assert.equal(browser.element('button'+q).getAttribute('tabindex'),'0');
        }
        assert.equal(browser.forms.Q1Form.elements[0].disabled,!!input.authorDisabled);
        const initial=specs.discussions.length>1?-1:1;
        if(specs.onePage) {
            for(let q=-(specs.discussions.length-1);q<specs.questions.length;q++)if(q!==0)
                assert.equal(browser.element('question'+q).style.display,'inline');
        } else {
            assert.equal(browser.element('question'+initial).style.display,'block');
            assert.equal(browser.element('question-label').style.display,initial<0?'none':'contents');
        }
        const navigation=browser.nodes.get('question-navigation');
        if(navigation)assert.equal(navigation.style.display,specs.onePage?'none':'contents');
        browser.page.gotoSourceQuestion(2);assert.equal(saved().currentQ,2);
        browser=await load();assert.equal(saved().started,true);assert.equal(saved().finishingTime,deadline);
        if(!specs.onePage)assert.equal(browser.element('question2').style.display,'block');
        await browser.page.submitQuiz();assert.equal(saved().completed,true);
        browser=await load();assert.equal(saved().completed,true);
        assert.equal(browser.forms.Q1Form.elements[0].disabled,true);
        // Completed attempts remain navigable, but their answers stay read-only.
        browser.page.gotoSourceQuestion(3);assert.equal(saved().currentQ,3);
        assert.equal(browser.forms.Q1Form.elements[0].disabled,true);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'external_submission' || input.mode === 'external_deadline') {
        assert.equal(specs.markingMode, 'grade');
        assert.equal(specs.externalMarking, true);
        assert.ok(specs.quizVersion.match(/^[0-9a-f]{64}$/));
        for (const q of specs.questions.slice(1)) {
            for (const field of ['answer', 'feedback', 'comparison']) assert.equal(field in q, false);
        }
        assert.equal(posts.length, 0);
        browser.forms[0].elements[0].value = 'Élève, "A"';
        browser.page.startQuiz('name');
        const attempt = saved().attemptID;
        const fill = (q, answer) => {
            const form = browser.forms['Q' + q + 'Form'];
            if (specs.questions[q].type === 'input') form.elements[0].value = answer;
            else for (const control of form.elements) control.checked = answer.includes(control.sourcePart);
            form.input();
        };
        fill(1, '0.1+0.2'); fill(2, [2]); fill(3, [0,2]);
        if (input.mode === 'external_deadline') {
            now += specs.timeLimit * 60000 + 1;
            browser.forms.Q1Form.elements[0].value = 'late response';
            browser.forms.Q1Form.input();
        }
        browser.page.checkAnswer(1);
        assert.deepEqual(saved().correct.slice(1), [false,false,false]);
        assert.deepEqual(saved().attempts.slice(1), [0,0,0]);
        assert.deepEqual(saved().student.slice(1), ['0.1+0.2',2,[2,0]]);
        for (let q = 1; q <= 3; q++) {
            const button = browser.element('button' + saved().buttonOrder[q]);
            for (const name of ['cross','tick','star']) assert.equal(button.classList.contains(name),false);
            assert.equal(button.classList.contains('answered'),true);
            assert.equal(browser.element('feedback' + q).innerHTML,'');
        }
        await browser.page.submitQuiz();
        assert.equal(saved().completed,true);
        const payload = JSON.parse(posts.at(-1).body);
        assert.deepEqual(payload.answers, ['0.1+0.2',2,[2,0]]);
        assert.equal(payload.mode,'grade');
        assert.equal(payload.quiz_version,specs.quizVersion);
        assert.equal(payload.attempt_id,attempt);
        assert.equal(payload.ID,'Élève, "A"');
        for (const field of ['columns','values','headers','results','score','correct']) assert.equal(field in payload,false);
        if (input.postFailure) {
            assert.equal(saved().submitted,false);
            assert.equal(browser.element('quiz-result').textContent,specs.words.responsesReady);
            browser.forms.Q1Form.elements[0].value = 'tampered after completion';
            postBehavior = 'success';
            await browser.page.submitQuiz();
            assert.equal(posts.length,2);
            assert.equal(posts[0].body,posts[1].body);
        }
        assert.equal(saved().submitted,true);
        assert.equal(browser.element('quiz-result').textContent,specs.words.responsesSaved);
        browser = await load();
        assert.equal(saved().submitted,true);
        assert.equal(browser.element('quiz-result').textContent,specs.words.responsesSaved);
        assert.equal(browser.forms.Q1Form.elements[0].value,'0.1+0.2');
        process.stdout.write(JSON.stringify({payload}));return;
    }
    if (input.mode === 'math_dependency') {
        assert.equal(browser.warnings.length, 1);
        assert.equal(browser.warnings[0].textContent, specs.words.mathLoadFailed);
        browser.forms.Q1Form.elements[0].value = input.answer;
        browser.page.checkAnswer(1);
        assert.equal(browser.element('button1').classList.contains('cross'), false);
        assert.equal(browser.typeset.length, 0);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'lost_math') {
        const before=saved();browser.page.math=input.throwAfterLoad ? {evaluate(){throw new Error('Worker library failed');}} : undefined;browser.workers[0].scope.math=browser.page.math;
        browser.forms.Q1Form.elements[0].value=input.answer;await browser.page.checkAnswer(1);
        assert.deepEqual(saved().attempts,before.attempts);
        assert.deepEqual(saved().correct,before.correct);
        assert.equal(await browser.page.submitQuiz(),false);
        assert.equal(saved().completed,false);
        assert.equal(browser.nodes.get('quiz-grading-warning').textContent,specs.words.mathLoadFailed);
        browser.page.math=browser.mathLibrary;await browser.page.checkAnswer(1);
        assert.equal(saved().correct[1],true);
        assert.equal(browser.nodes.get('quiz-grading-warning').style.display,'none');
        process.stdout.write('{}');return;
    }
    if (input.mode === 'deadline_snapshot') {
        browser.forms[0].elements[0].value='Student';browser.page.startQuiz('name');
        if (input.beforeDeadline) {
            browser.forms.Q1Form.elements[0].value='école';browser.forms.Q1Form.input();
            browser.forms.Q2Form.elements[0].checked=true;browser.forms.Q2Form.input();
            browser.forms.Q3Form.elements[0].checked=true;browser.forms.Q3Form.elements[2].checked=true;browser.forms.Q3Form.input();
        }
        now=new Date(saved().finishingTime).getTime()+10000;
        browser.forms.Q1Form.elements[0].value=input.beforeDeadline?'wrong':'école';
        browser.forms.Q2Form.elements[0].checked=!input.beforeDeadline;
        browser.forms.Q2Form.elements[1].checked=!!input.beforeDeadline;
        browser.forms.Q3Form.elements[0].checked=!input.beforeDeadline;
        browser.forms.Q3Form.elements[2].checked=!input.beforeDeadline;
        if(input.expiry==='input')browser.forms.Q1Form.input();
        else if(input.expiry==='timer')await browser.timers.find(Boolean)();
        else if(input.expiry==='submit')await browser.page.submitQuiz();
        else browser.page.checkAnswer(1);
        await browser.page.submitQuiz();
        assert.equal(saved().completed,true);
        assert.deepEqual(saved().correct.slice(1),Array(3).fill(!!input.beforeDeadline));
        assert.equal(browser.forms.Q1Form.elements[0].value,input.beforeDeadline?'école':'');
        assert.equal(browser.forms.Q2Form.elements[0].checked,!!input.beforeDeadline);
        process.stdout.write('{}');return;
    }
    if (input.mode === 'block_display') {
        assert.equal(browser.nodes.get('question1').style.display, 'block');
        browser.page.gotoQuestion(2);
        assert.equal(browser.nodes.get('question1').style.display, 'none');
        assert.equal(browser.nodes.get('question2').style.display, 'block');
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'localized_completion') {
        browser.forms.Q1Form.elements[0].value = 'oui';
        browser.page.checkAnswer(1);
        await browser.page.submitQuiz();
        assert.equal(browser.nodes.get('quiz-result').textContent, input.expected);
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'onepage_order') {
        const assertOrder = order => {
            assert.deepEqual(browser.questionContainer.children.filter(node => /^question[1-9]/.test(node.id || ''))
                .map(node => Number(node.id.slice(8))), order);
            order.forEach((q, i) => assert.equal(browser.element('question' + q).heading.textContent,
                'Question ' + (i+1) + '. '));
            assert.equal(browser.questionContainer.children[0].id, 'prefix');
            assert.equal(browser.questionContainer.children.at(-1).id, 'footer');
        };
        assert.equal(browser.scrolls.length, 0);
        browser.forms.Q1Form.elements[0].value = 'one'; browser.page.checkAnswer(1);
        vm.runInContext('WQ.setQuestionOrder([3,1,2])', browser.page);
        assertOrder([3,1,2]); assert.ok(browser.element('button2').classList.contains('star'));
        assert.ok(browser.element('button1').classList.contains('blank'));
        browser.page.gotoSourceQuestion(1);
        assert.deepEqual(browser.scrolls, [1]);
        browser.forms.Q2Form.elements[0].value = 'wrong'; browser.page.checkAnswer(2);
        vm.runInContext('WQ.setQuestionOrder([2,3,1])', browser.page);
        assertOrder([2,3,1]);
        assert.ok(browser.element('button3').classList.contains('star'));
        assert.ok(browser.element('button1').classList.contains('cross'));
        browser.page.gotoQuestion(1);
        browser = await load();
        assertOrder([2,3,1]); marker(browser, 1, 'star'); marker(browser, 2, 'cross');
        assert.equal(browser.scrolls.length, 0);
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'numeric') {
        for (const [answer, correct] of input.responses) {
            browser.forms.Q1Form.elements[0].value = answer;
            await browser.page.checkAnswer(1);
            assert.equal(saved().correct[1], correct, answer);
        }
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'solutions') {
        const shown = () => [1,2].map(q => browser.element('solution' + q).hidden === false);
        if (specs.startPage) { browser.forms[0].elements[0].value = 'Student'; browser.page.startQuiz('name'); }
        const check = (q, answer) => {
            browser.forms['Q' + q + 'Form'].elements[0].value = answer; browser.forms['Q' + q + 'Form'].input();
            browser.page.checkAnswer(q);
        };
        assert.deepEqual(shown(), [input.after === 0, input.after === 0]);
        check(1, 'one');
        assert.equal(shown()[0], !input.hidden && !specs.timeLimit);
        for (let attempt = 1; attempt <= 4; attempt++) {
            check(2, 'wrong' + attempt);
            assert.equal(shown()[1], !!input.practice && attempt >= input.after, 'attempt ' + attempt);
        }
        if (!input.hidden) {
            if (!input.practice) await browser.page.submitQuiz();
            assert.deepEqual(shown(), [true, true]);
            assert.equal(browser.element('solution2').children.length, 1);
            assert.equal(browser.element('solution2').children[0].innerHTML, 'Because <b>two</b>.');
            browser = await load();
            assert.deepEqual(shown(), [true, true]); // a reload keeps it
        }
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'start_again') {
        const button = () => { const node = browser.nodes.get('start-again'); return node && !node.hidden ? node : null; };
        const begin = () => {
            if (!specs.startPage) return;
            browser.forms[0].elements[0].value = 'Student'; browser.page.startQuiz('name');
        };
        const answer = () => { browser.forms.Q1Form.elements[0].value = 'wrong'; browser.forms.Q1Form.input(); };
        assert.equal(button(), null);
        begin();
        assert.equal(button(), null, 'There is nothing to clear yet');
        answer();
        assert.equal(!!button(), !specs.timeLimit && !specs.markingApi, 'A running clock must not be reset');
        if (specs.markingApi) {
            await browser.page.submitQuiz();
            assert.equal(saved().submitted, true);
            assert.equal(button(), null, 'A submitted attempt must not be restarted');
            process.stdout.write('{}'); return;
        }
        const old = saved().attemptID;
        if (input.finish) { await browser.page.submitQuiz(); assert.equal(saved().completed, true); }
        const key = ':unicode', data = specs.store === 'sessionStorage' ? sessionData : localData;
        input.confirm = false; button().onclick();
        assert.equal(browser.reloads(), 0); assert.ok(data.has(key));
        input.confirm = true; button().onclick();
        assert.equal(browser.reloads(), 1); assert.equal(data.has(key), false);
        assert.equal(browser.forms.Q1Form.elements[0].disabled, false);
        browser.forms.Q1Form.input(); browser.page.checkAnswer(1);
        assert.equal(data.has(key), false, 'The old attempt must not be saved again');
        browser = await load(); begin();
        assert.equal(button(), null);
        const session = decode(data.get(key));
        assert.notEqual(session.attemptID, old);
        assert.equal(session.completed, false);
        assert.deepEqual(session.attempts.slice(1).filter(Boolean), []);
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'completed_feedback') {
        if (specs.startPage) {
            browser.forms[0].elements[0].value = 'Student';
            browser.page.startQuiz('name');
        }
        const answer = () => {
            browser.forms.Q1Form.elements[0].value = 'wrong'; browser.forms.Q1Form.change();
            browser.forms.Q2Form.elements[1].checked = true; browser.forms.Q2Form.change();
        };
        const shown = () => [1,2,3].map(q => browser.element('feedback' + q).innerHTML);
        const feedback = specs.questions.map(question => question && question.feedback);
        const expected = input.hidden ? ['', '', ''] :
            [feedback[1].q1false, feedback[2].q2feedback2, feedback[3].q3feedback1];
        answer();
        if (specs.timeLimit) browser.page.checkAnswer(1);
        assert.deepEqual(shown(), ['', '', '']);
        await browser.page.submitQuiz();
        assert.equal(saved().completed, true);
        assert.deepEqual(shown(), expected);
        assert.ok(!saved().currentFeedbackTag);
        if (!specs.onePage) { browser.page.gotoQuestion(2); browser.page.gotoQuestion(1); }
        assert.deepEqual(shown(), expected); // navigation must not clear it
        browser = await load();
        assert.deepEqual(shown(), expected); // nor must a reload
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'shuffle_parts') {
        if (input.choiceLabels) {
            for (const form of Object.values(browser.forms)) {
                for (const [index, control] of form.elements.entries()) {
                    if (control.choiceLabel) {
                        assert.equal(control.choiceLabel.htmlFor, control.id);
                        assert.equal(control.choiceLabel.innerHTML, String(index + 1));
                    }
                }
            }
        }
        const orders = JSON.parse(JSON.stringify(saved().partOrder));
        assert.deepEqual(orders[1], [1,2,3,0]);
        assert.deepEqual(orders[2], [1,2,0]);
        const select = (q, parts) => {
            const controls = browser.forms['Q' + q + 'Form'].elements;
            controls.forEach(control => { control.checked = parts.includes(control.sourcePart); });
        };
        const assertGrading = () => {
            select(1, [2]); browser.page.checkAnswer(1);
            assert.equal(saved().correct[1], true);
            if (!specs.timeLimit) assert.match(saved().currentFeedbackTag, /q1feedback3/);
            select(2, [0,2]); browser.page.checkAnswer(2);
            assert.equal(saved().correct[2], true);
            assert.deepEqual(saved().student[2].slice().sort(), [0,2]);
        };
        assertGrading();
        browser = await load();
        assert.deepEqual(saved().partOrder, orders);
        for (const [q, parts] of [[1,[2]], [2,[0,2]]]) {
            assert.deepEqual(browser.forms['Q' + q + 'Form'].elements
                .filter(control => control.checked).map(control => control.sourcePart).sort(), parts);
        }
        assertGrading();
        if (specs.timeLimit) {
            browser.forms.Q1Form.change(); browser.forms.Q2Form.change();
            now += specs.timeLimit * 60000 + 1;
            browser = await load();
            assert.equal(saved().completed, true);
            assert.deepEqual(saved().correct.slice(1), [true, true]);
            assert.deepEqual(saved().partOrder, orders);
        }
        // A corrupt permutation must discard the saved attempt, not mismatch marks.
        const session = saved(); session.partOrder[1] = [0,0,1,2];
        const data = specs.store === 'sessionStorage' ? sessionData : localData;
        data.set('unicode', Buffer.from(JSON.stringify(session)).toString('base64url').split('').reverse().join(''));
        browser = await load();
        assert.equal(saved().attempts[1], 0);
        assert.equal(browser.forms.Q1Form.elements.some(control => control.checked), false);
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'selection_resume') {
        browser.page.gotoQuestion(3);
        browser = await load();
        assert.ok(browser.element('button3').classList.contains('button-selected'));
        assert.ok(!browser.element('button1').classList.contains('button-selected'));
        process.stdout.write('{}');
        return;
    }
    if (input.mode === 'references') {
        vm.runInContext('WQ.setQuestionOrder([3,1,2])', browser.page);
        const history = [];
        browser.page.history.pushState = q => history.push(q);
        browser.page.gotoSourceQuestion(1);
        assert.equal(saved().currentQ, 1);
        assert.equal(browser.nodes.get('question-number').innerHTML, '2');
        browser.page.gotoQuestion(1);
        assert.equal(saved().currentQ, 3);
        assert.equal(browser.nodes.get('question-number').innerHTML, '1');
        browser.page.gotoSourceQuestion(-1);
        assert.equal(saved().currentQ, -1);
        assert.deepEqual(history, [1, 3, -1]);
        for (const invalid of [0, 4, -2, NaN, '1']) browser.page.gotoSourceQuestion(invalid);
        assert.deepEqual(history, [1, 3, -1]);
        browser.page.gotoSourceQuestion(1);
        browser = await load();
        assert.equal(saved().currentQ, 1);
        assert.equal(browser.nodes.get('question-number').innerHTML, '2');
        assert.ok(browser.element('button2').classList.contains('button-selected'));
        assert.ok(!browser.element('button1').classList.contains('button-selected'));
        vm.runInContext('WQ.setQuestionOrder([1,2,3])', browser.page);
        browser.page.gotoSourceQuestion(1);
        assert.equal(saved().currentQ, 1);
        assert.equal(browser.nodes.get('question-number').innerHTML, '1');
        process.stdout.write('{}');
        return;
    }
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
            await browser.page.checkAnswer(1);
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
        if (input.expectedWarning) assert.equal(browser.warnings[0].textContent, input.expectedWarning);
        else assert.match(browser.warnings[0].textContent, /Unable to load the quiz/);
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
        assert.equal(browser.element('question1-notice').textContent, specs.words.pleaseAnswer);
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
        assert.equal(browser.element('question1').style.display, 'none');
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
            assert.equal(browser.forms.Q1Form.elements[0].disabled, false);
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
                for (const q of [1,2,3])browser.forms['Q'+q+'Form'].input();
                now = new Date(deadline).getTime() + 1;
                await browser.timers.find(Boolean)();
            } else {
                const first = browser.page.submitQuiz();
                const second = browser.page.submitQuiz();
                if (specs.markingApi) assert.equal(first, second);
                assert.equal(browser.forms.Q1Form.elements[0].disabled, true);
                if (specs.markingApi) assert.equal(browser.element('submit-button').controls[0].disabled, true);
                if(['timeout','body-timeout'].includes(input.postFailure)){await flush();browser.requestTimers.find(Boolean)();}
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
                assert.equal(browser.element('quiz-submission-error').querySelector('p').textContent, specs.words.submissionFailed);
                assert.equal(browser.element('submit-button').style.display, 'inline');
                assert.equal(browser.element('submit-button').controls[0].disabled, false);
                const failedBody = posted.body;
                if(['timeout','body-timeout'].includes(input.postFailure))assert.equal(posted.signal.aborted,true);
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
                assert.equal(JSON.parse(posted.body).results, 'Zoë, 1, 1, 1, 3');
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
    } else if (input.mode === 'discussion_headings') {
        const heading = browser.element('question-number');
        assert.equal(heading.innerHTML, specs.discussions[1]);
        assert.ok(browser.typeset.length > 0, 'Initial discussion math needs typesetting');
        let action = browser.typeset.at(-1);
        assert.equal(action[0], 'Typeset');
        assert.equal(action[1], browser.page.MathJax.Hub);
        assert.equal(action[2], heading);
        const initialCount = browser.typeset.length;
        browser.page.gotoQuestion(-2);
        assert.equal(heading.innerHTML, specs.discussions[2]);
        assert.equal(browser.typeset.length, initialCount + 1);
        assert.equal(browser.typeset.at(-1)[2], heading);
        browser.page.gotoQuestion(-3);
        assert.equal(heading.innerHTML, specs.discussions[3]);
        assert.equal(browser.typeset.length, initialCount + 1);
        delete browser.page.MathJax;
        browser.page.gotoQuestion(-1);
        assert.equal(heading.innerHTML, specs.discussions[1]);
        assert.equal(browser.typeset.length, initialCount + 1);
    } else if (input.mode === 'discussion') {
        assert.equal(browser.element('question-number').innerHTML, specs.discussions[1]);
        assert.equal(browser.element('side-menu').style.display, 'none');
        browser.page.toggleSideMenu();
        assert.equal(browser.element('side-menu').style.display, 'block');
    }
    assert.deepEqual(browser.logs, []); // no answers logged during grading
    process.stdout.write(JSON.stringify({body: posted && posted.body}));
})().catch(error => { console.error(error); process.exitCode = 1; });
