/*! ----------------------------------------------------------------------
 *   webquiz.js | javascript for controlling webquiz web pages
 * -----------------------------------------------------------------------
 *
 *   Copyright (C) Andrew Mathas, University of Sydney
 *
 *   Distributed under the terms of the GNU General Public License (GPL)
 *               http://www.gnu.org/licenses/
 *
 *   This file is part of the WebQuiz system.
 *   <andrew.mathas@gmail.com>
 *
 * ----------------------------------------------------------------------
 *   Partly based on earlier code by Donald Taylor
 *   Substantially rewritten for version 6
 */

// ----------------------------------------------------------------------
// Quiz state and the codec stay inside this closure. Only the loader and
// the handlers used by the generated HTML are exposed to the page.
let WQ = (function() {
    const WQ = {
        student: [],
        drafts: [],
        lastCheckedAnswers: [],
        checkOn: 'button',
        menuStyle: 'auto',
        showProgress: true,
        menuTouched: false,
        attempts: [],
        buttonOrder: [],
        correct: [],
        feedback: true,
        finishingTime: null,
        markingApi: null,
        onePage: false,
        solutionAfter: 3,
        questionOrder: [],
        questions: [],
        partOrder: [],
        partSymbols: [],
        scorm: null,
        store: 'localStorage',
        externalMarking: false,
        markingMode: 'store',
        submitted: false,
        completed: false,
        started: false,
        loaded: false,
        submitting: null,
        timerId: null,
        attemptID: null,
        currentB: null,
        currentFeedback: null,
        currentQ: 0,
        discussions: [],
        quizIndex: [],
        quizIndexCreated: false,
        sideMenuOpen: true,
        answerRevisions: [],
        pendingChecks: [],
        feedbackRequest: 0,
        readOnly: false,
        writerBase: null,
        writerRelease: null,
        writerLocked: false,
    };

    // atob/btoa convert binary strings, not Unicode text. Convert between
    // UTF-8 bytes and text explicitly, and normalise the URL-safe alphabet.
    function decodeSessionData(encoded) {
        const base64 = encoded.split('').reverse().join('')
            .replace(/-/g, '+').replace(/_/g, '/');
        const bytes = Uint8Array.from(atob(base64), c => c.charCodeAt(0));
        return JSON.parse(new TextDecoder('utf-8', {fatal: true}).decode(bytes));
    }

    function encodeBase64(data) {
        const bytes = new TextEncoder().encode(JSON.stringify(data));
        let binary = '';
        for (const byte of bytes) {
            binary += String.fromCharCode(byte);
        }
        return btoa(binary);
    }

    function encodeSessionData(data) {
        return encodeBase64(data).replace(/\+/g, '-').replace(/\//g, '_')
            .split('').reverse().join('');
    }

    function decodeBase64url(encoded) {
        if (typeof encoded !== 'string' || !/^[A-Za-z0-9_-]+$/.test(encoded) || encoded.length % 4 === 1) {
            throw new Error('Invalid quiz data encoding');
        }
        const bytes = Uint8Array.from(atob(encoded.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
        let binary = '';
        for (const byte of bytes) binary += String.fromCharCode(byte);
        if (btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '') !== encoded) {
            throw new Error('Invalid quiz data encoding');
        }
        return bytes;
    }

    class QuizCryptoUnavailable extends Error {}

    async function readQuizSpecifications(text, encodedKey) {
        let bytes, encrypted;
        if (text.startsWith('WQ1.')) {
            if (window.isSecureContext === false || !window.crypto ||
                    !window.crypto.subtle || typeof window.crypto.subtle.importKey !== 'function' ||
                    typeof window.crypto.subtle.decrypt !== 'function') {
                throw new QuizCryptoUnavailable(Words.cryptoUnavailable);
            }
            const keyBytes = decodeBase64url(encodedKey);
            if (keyBytes.length !== 32) throw new Error('Invalid quiz decryption key');
            const payload = decodeBase64url(text.slice(4));
            if (payload.length < 30) throw new Error('Truncated encrypted quiz data');
            const key = await window.crypto.subtle.importKey('raw', keyBytes,
                {name: 'AES-GCM'}, false, ['decrypt']);
            const plaintext = await window.crypto.subtle.decrypt({name: 'AES-GCM',
                iv: payload.slice(0, 12), tagLength: 128,
                additionalData: new TextEncoder().encode('WebQuiz specifications v1')},
                key, payload.slice(12));
            bytes = new Uint8Array(plaintext);
            encrypted = true;
        } else if (text.startsWith('WQG1.')) {
            bytes = decodeBase64url(text.slice(5));
            encrypted = false;
        } else {
            throw new Error('Unsupported quiz data format');
        }
        const plaintext = new TextDecoder('utf-8', {fatal: true}).decode(bytes);
        const specifications = JSON.parse(plaintext);
        if (!specifications || !Array.isArray(specifications.questions) ||
                specifications.questions[0] !== null || !Array.isArray(specifications.discussions) ||
                specifications.discussions[0] !== null ||
                specifications.discussions.slice(1).some(heading => typeof heading !== 'string') ||
                !specifications.words || typeof specifications.words !== 'object' || Array.isArray(specifications.words) ||
                Object.values(specifications.words).some(word => typeof word !== 'string')) {
            throw new Error('Invalid quiz specifications');
        }
        if (!['button', 'change'].includes(specifications.checkOn) ||
            !['auto', 'sidebar', 'drawer'].includes(specifications.menuStyle) ||
            typeof specifications.showProgress !== 'boolean') {
            throw new Error('Invalid quiz interface options');
        }
        const publicFields = ['store', 'feedback', 'sideMenuOpen', 'markingApi', 'markingMode',
            'onePage', 'shuffleQuestions', 'shuffleParts', 'timeLimit', 'startPage', 'words',
            'discussions', 'questions', 'quizVersion', 'externalMarking', 'checkOn', 'menuStyle', 'showProgress'];
        if (encrypted ? specifications.markingMode !== 'store' :
                specifications.markingMode !== 'grade' || specifications.externalMarking !== true ||
                Object.keys(specifications).some(key => !publicFields.includes(key)) ||
                specifications.feedback !== false || specifications.questions.slice(1).some(question => {
                    if (!question || !['input', 'single', 'multiple'].includes(question.type)) return true;
                    const keys = Object.keys(question);
                    if (question.type === 'input') return keys.length !== 1;
                    return keys.length !== 3 || keys.some(key => !['type', 'choices', 'columns'].includes(key)) ||
                        !Number.isInteger(question.choices) || question.choices < 1 ||
                        !Number.isInteger(question.columns) || question.columns < 1;
                })) {
            throw new Error('Invalid public quiz marking mode');
        }
        return {specifications, plaintext};
    }

    // Save only session data: answers in the specification and DOM nodes
    // must not be copied into browser storage.
    const sessionFields = [
        'drafts', 'menuTouched', 'student', 'attempts', 'correct', 'buttonOrder', 'questionOrder', 'partOrder',
        'studentID', 'currentQ', 'currentFeedbackTag', 'sideMenuOpen',
        'finishingTime', 'submitted', 'started', 'completed', 'attemptID',
    ];

// ----------------------------------------------------------------------
// Translations
const Words = {
    storageUnavailable: 'Progress cannot be saved in this browser. Keep this page open and download your answers before closing it.',
    storageRequired: 'This quiz needs browser storage. Allow this site to save data, then reload before starting.',
    anotherTab: 'This quiz is being edited in another tab. Continue there, or close it and reload this tab. You can download the answers shown here.',
    reloadQuiz: 'Reload quiz',
    answerTooLong: 'This answer is too long. Use at most {limit} characters, then try again.',
    responsesTooLarge: 'Your responses are too large to submit. Shorten them, then try again.',
    progress: 'Answered {answered}/{total}',
    question: 'Question', answered: 'answered', firstTry: 'right first attempt',
    startAgain: 'Start again', confirmStartAgain: 'Start again? Your answers to this quiz will be cleared from this browser.',
    right: 'right', wrong: 'wrong', retry: 'Retry', downloadAnswers: 'Download my answers',
    submissionFailed: 'Your answers could not be saved. Retry, or download a copy.',
    noMore:        'There are no more unanswered questions',    // string used in alerts
    quizComplete: 'Quiz complete: {score}/{total} correct.',
    responsesReady: 'Quiz complete. Your responses are ready to submit.',
    responsesSaved: 'Your responses have been saved by the marking service.',
    resultsNotSaved: 'Your quiz is complete, but the results were not saved. Please try Submit again, or send {data} to your unit administrator.',
    markingFailed: 'The marking server did not confirm that results were saved',
    mathLoadFailed: 'Numerical grading is unavailable. Reload the page or contact the quiz author.',
    requestTimedOut: 'The request timed out. Please try again.',
    quizLoadFailed: 'Unable to load the quiz. Please reload the page or contact the quiz author.',
    cryptoUnavailable: 'This quiz needs HTTPS and a browser with Web Crypto support. Open its secure (https://) address or contact the quiz author.',
    pleaseAnswer:  'Please answer the question first',    // string used in alerts
}

// ----------------------------------------------------------------------


// Bound both the request and its body read. Abort alone is insufficient when
// a server or browser leaves either promise unsettled.
const REQUEST_TIMEOUT_MS = 30000;
class GradingUnavailable extends Error {}
class StorageUnavailable extends Error {}

async function withRequestDeadline(operation, cancel = () => {}) {
    let timer;
    const timeout = new Promise((resolve, reject) => {
        timer = setTimeout(() => {
            reject(new Error(Words.requestTimedOut));
            cancel();
        }, REQUEST_TIMEOUT_MS);
    });
    try {
        return await Promise.race([Promise.resolve().then(operation), timeout]);
    } finally {
        clearTimeout(timer);
    }
}

function requestData(url, options, reader) {
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    return withRequestDeadline(async () => {
        const response = await fetch(url, {...options, ...(controller ? {signal: controller.signal} : {})});
        if (!response.ok && !(typeof reader === 'function' && response.status === 304)) {
            throw new Error('HTTP error! Status: ' + response.status);
        }
        return typeof reader === 'function' ? reader(response) : response[reader]();
    }, () => { if (controller) controller.abort(); });
}

const mathComparisons = ['number', 'significant', 'expression', 'complex'];

const MATH_WORKER_INIT_MS = 15000, MATH_WORKER_EVALUATION_MS = 1500;
let mathWorker = null, mathWorkerReady = null, mathWorkerSequence = 0, mathWorkerActive = null;
const mathWorkerQueue = [];
const mathWorkerRequests = new Map();
const checksInFlight = new Set();
const isPromise = value => value && typeof value.then === 'function';
function stopMathWorker() {
    const worker = mathWorker;
    mathWorker = null; mathWorkerReady = null; mathWorkerActive = null;
    mathWorkerQueue.length = 0;
    if (worker) worker.terminate();
    for (const request of mathWorkerRequests.values()) {
        clearTimeout(request.timer);
        request.reject(new GradingUnavailable(Words.mathLoadFailed));
    }
    mathWorkerRequests.clear();
}
function dispatchMathWorker() {
    if (!mathWorker || mathWorkerActive || !mathWorkerQueue.length) return;
    const request = mathWorkerQueue.shift();
    mathWorkerActive = request;
    request.timer = setTimeout(() => {
        if (mathWorkerActive === request) stopMathWorker();
    }, request.timeout);
    try { mathWorker.postMessage({id: request.id, type: request.type, ...request.data}); }
    catch (error) { stopMathWorker(); }
}
function postMathWorker(type, data, timeout, generation = mathWorker) {
    return new Promise((resolve, reject) => {
        if (!mathWorker || generation !== mathWorker) {
            reject(new GradingUnavailable(Words.mathLoadFailed)); return;
        }
        const id = ++mathWorkerSequence;
        const request = {id, type, data, timeout, resolve, reject, timer: null};
        mathWorkerRequests.set(id, request);
        mathWorkerQueue.push(request);
        dispatchMathWorker();
    });
}
function mathWorkerURLs() {
    const library = document.getElementById('webquiz-mathjs');
    const runtime = document.getElementById('webquiz-runtime');
    const base = document.baseURI || window.location?.href;
    const local = document.querySelector('meta[name="webquiz-math-worker"]')?.content;
    if (typeof Worker !== 'function' || !library || !base) throw new GradingUnavailable(Words.mathLoadFailed);
    const worker = new URL(local || 'webquiz-math-worker.js', local ? base : runtime?.src || base);
    if (worker.origin !== new URL(base).origin) throw new GradingUnavailable(Words.mathLoadFailed);
    return {worker: worker.href, library: new URL(library.src, base).href};
}
function ensureMathWorker() {
    if (mathWorkerReady) return mathWorkerReady;
    let urls, created;
    try { urls = mathWorkerURLs(); created = new Worker(urls.worker); }
    catch (error) { return Promise.reject(new GradingUnavailable(Words.mathLoadFailed)); }
    mathWorker = created;
    created.onmessage = event => {
        if (mathWorker !== created) return;
        const response = event.data, request = response && mathWorkerRequests.get(response.id);
        if (!request || request !== mathWorkerActive) return;
        if (response.ok !== true) { stopMathWorker(); return; }
        clearTimeout(request.timer); mathWorkerRequests.delete(response.id);
        mathWorkerActive = null;
        request.resolve(response);
        dispatchMathWorker();
    };
    created.onerror = event => { event.preventDefault?.(); if (mathWorker === created) stopMathWorker(); };
    const questions = WQ.questions.slice(1).filter(q => q.type === 'input' && mathComparisons.includes(q.comparison))
        .map(q => ({comparison: q.comparison, models: [q.answer, ...(q.alternatives || [])]}));
    mathWorkerReady = postMathWorker('init', {libraryURL: urls.library, questions}, MATH_WORKER_INIT_MS)
        .then(response => {
            document.getElementById('webquiz-mathjs').dataset.webquizMathVersion = response.version;
            return created;
        }).catch(error => { if (mathWorker === created) stopMathWorker(); throw error; });
    return mathWorkerReady;
}
function comparisonAvailable(comparison) {
    if (!mathComparisons.includes(comparison)) return true;
    try { mathWorkerURLs(); return true; } catch (error) { return false; }
}
async function requireGradingDependencies() {
    if (WQ.externalMarking || !WQ.questions.slice(1).some(q => q.type === 'input' && mathComparisons.includes(q.comparison))) return;
    await ensureMathWorker();
}
function numericalGrade(question, answer) {
    return ensureMathWorker().then(generation => postMathWorker('grade', {
        comparison: question.comparison, answer, models: [question.answer, ...(question.alternatives || [])],
    }, MATH_WORKER_EVALUATION_MS, generation)).then(result => {
        if (typeof result.correct !== 'boolean') throw new GradingUnavailable(Words.mathLoadFailed);
        return result.correct;
    });
}

async function webQuizWhenIdle() {
    while (true) {
        const pending = [...checksInFlight];
        if (WQ.submitting) pending.push(WQ.submitting);
        if (!pending.length) return;
        await Promise.allSettled(pending);
    }
}

function reportGradingFailure(error) {
    console.error('Grading unavailable:', error);
    let warning = document.getElementById('quiz-grading-warning');
    if (!warning) {
        warning = document.createElement('p'); warning.id = 'quiz-grading-warning';
        warning.className = 'warning'; warning.setAttribute('role', 'alert');
        (document.querySelector('.quiz-header') || document.body).appendChild(warning);
    }
    warning.textContent = Words.mathLoadFailed;
    warning.style.clear = 'both';
    warning.style.display = 'block';
    if (typeof warning.scrollIntoView === 'function') warning.scrollIntoView({block: 'nearest'});
}

// ----------------------------------------------------------------------
// SCORM 1.2: pages made by webquiz --scorm report their marks to the learning
// management system (LMS) that opens them, using the API object it provides.
const SCORM_DATA_LIMIT = 4096; // characters of suspend_data allowed by SCORM 1.2

function findScormAPI() {
    const search = start => {
        for (let frame = start, depth = 0; frame && depth < 20; depth++) {
            try { if (frame.API) return frame.API; }
            catch (error) { return null; } // a frame from another site
            if (frame === frame.parent) return null;
            frame = frame.parent;
        }
        return null;
    };
    return search(window) || search(window.opener);
}

function connectScorm() {
    if (!document.querySelector('meta[name="webquiz-scorm"]')) return;
    const crumbs = document.querySelector('.breadcrumbs');
    if (crumbs) crumbs.hidden = true; // links to pages that are not in the package
    const scorm = WQ.scorm = {api: null, writable: false, opened: Date.now(), student: '', resume: ''};
    try {
        const api = findScormAPI();
        if (!api || String(api.LMSInitialize('')) !== 'true') throw new Error('No SCORM API');
        scorm.api = api;
        const get = name => String(api.LMSGetValue('cmi.core.' + name) ?? '');
        scorm.student = get('student_name');
        // Several students can use one computer, so keep their progress apart.
        WQ.storageKey += ':scorm:' + get('student_id');
        const mode = get('lesson_mode');
        scorm.writable = !mode || mode === 'normal';
        if (get('entry') === 'ab-initio') sessionStorageOperation('removeItem'); // a new attempt
        else {
            // The LMS copy may be newer than one left behind in this browser.
            const data = String(api.LMSGetValue('cmi.suspend_data') ?? '');
            if (data) sessionStorageOperation('setItem', data);
        }
        if (scorm.writable) {
            if (['', 'not attempted'].includes(get('lesson_status'))) setScorm('core.lesson_status', 'incomplete');
            // Later visits continue this attempt, even if this page crashes.
            setScorm('core.exit', 'suspend');
            api.LMSCommit('');
        }
    } catch (error) { console.error('SCORM is unavailable:', error); }
    window.addEventListener('pagehide', closeScorm);
    window.addEventListener('pageshow', event => { if (event.persisted) window.location.reload(); });
}

function setScorm(name, value) {
    return String(WQ.scorm.api.LMSSetValue('cmi.' + name, String(value))) === 'true';
}

// Called whenever progress is saved. The LMS stores it at the next commit.
function saveScormProgress(data) {
    if (!WQ.scorm?.writable) return;
    try { setScorm('suspend_data', data.length <= SCORM_DATA_LIMIT ? data : ''); }
    catch (error) { console.error('SCORM progress was not saved:', error); }
}

// Report the current mark. Practice quizzes have no Submit button, so they are
// complete once every question has been checked.
function reportScorm() {
    const scorm = WQ.scorm;
    if (!scorm || scorm.api && !scorm.writable) return true;
    let saved = false;
    try {
        if (scorm.api) {
            let score = 0, checked = 0;
            for (let q = 1; q <= WQ.qTotal; q++) {
                if (WQ.correct[q]) score++;
                if (WQ.correct[q] || WQ.attempts[q] > 0) checked++;
            }
            const values = [['core.lesson_status', WQ.completed || checked === WQ.qTotal && !WQ.startPage ? 'completed' : 'incomplete']];
            if (WQ.qTotal) values.push(['core.score.min', 0], ['core.score.max', 100],
                ['core.score.raw', Math.round(10000 * score / WQ.qTotal) / 100]);
            saved = values.map(([name, value]) => setScorm(name, value)).every(Boolean) &&
                String(scorm.api.LMSCommit('')) === 'true';
        }
    } catch (error) { console.error('SCORM marks were not saved:', error); }
    submissionNotice(saved ? null : Words.submissionFailed);
    return saved;
}

function closeScorm() {
    const scorm = WQ.scorm;
    if (!scorm.api) return;
    try {
        if (scorm.writable) {
            const seconds = Math.floor((Date.now() - scorm.opened) / 1000);
            const pad = (value, length) => String(value).padStart(length, '0');
            setScorm('core.session_time', pad(Math.min(9999, Math.floor(seconds / 3600)), 4) + ':' +
                pad(Math.floor(seconds / 60) % 60, 2) + ':' + pad(seconds % 60, 2));
            setScorm('core.exit', WQ.completed ? '' : 'suspend');
            scorm.api.LMSCommit('');
        }
        scorm.api.LMSFinish('');
    } catch (error) { console.error('The SCORM session was not closed:', error); }
    scorm.api = null;
}

function newAttemptID() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') return window.crypto.randomUUID();
    if (window.crypto && typeof window.crypto.getRandomValues === 'function') {
        return Array.from(window.crypto.getRandomValues(new Uint8Array(16)),
            byte => byte.toString(16).padStart(2, '0')).join('');
    }
    // This identifier deduplicates retries; it does not authenticate a student.
    return Date.now().toString(36) + '-' + Math.random().toString(36).slice(2) + '-' + Math.random().toString(36).slice(2);
}

// create the drop down menu dynamically using the WQ.quizIndex array
function createQuizIndexMenu() {
    if ( !WQ.quizIndexCreated ) {
      // add the menu icon for the quizzes menu - only called if there is at least one quiz
      document.getElementById("quizzes-menu-icon").innerHTML = " &#9776;";

      var max = 0, q, quiz_link, menu = document.createDocumentFragment();
      for (q = 0; q < WQ.quizIndex.length; q++) {
          quiz_link = document.createElement("li");
            const link = document.createElement('a');
            link.setAttribute('href', WQ.quizIndex[q][1]);
            link.innerHTML = WQ.quizIndex[q][0];
            quiz_link.appendChild(link);
          menu.appendChild(quiz_link);
          max = Math.max(max, WQ.quizIndex[q][0].length);
      }
      WQ.quizIndexMenu.style.width = Math.round(max) + "ex";
      WQ.quizIndexMenu.appendChild(menu);
      WQ.quizIndexCreated = true;
    }
}

// create an event listener so that we can close the drop-down menu
// whenever some one clicks outside of it
function MenuEventListener(evnt) {
    var menu_icon = document.getElementById('quizzes-menu-icon');
    if (WQ.quizIndexMenu.contains(evnt.target) || (menu_icon && menu_icon.contains(evnt.target))) return;
    // The icon's own click handler toggles it once. An outside click closes
    // the menu and continues to the chosen control (Check, Next, etc.).
    if (WQ.quizIndexMenu.style.display === 'block') toggleQuizIndexMenu();
}

function drawerMenu() {
    return WQ.menuStyle === 'drawer' || (WQ.menuStyle === 'auto' &&
        !!window.matchMedia?.('(max-width: 700px)').matches);
}

// toggle the display of the side menu that contains the question numbers
function toggleQuizIndexMenu() {
    if (!WQ.quizIndexMenu) return;
    if (WQ.quizIndexMenu.style.display === 'block') {
      WQ.quizIndexMenu.style.display = 'none';
      window.removeEventListener('click', MenuEventListener, true);
    } else {
      WQ.quizIndexMenu.style.display = 'block';
      window.addEventListener('click', MenuEventListener, true);
    }
    const icon = document.getElementById('quizzes-menu-icon');
    if (icon) icon.setAttribute('aria-expanded', String(WQ.quizIndexMenu.style.display === 'block'));
    positionQuizIndexMenu();
}

// Clamp the disclosure, including when its breadcrumb is near an edge.
function positionQuizIndexMenu() {
    const menu = WQ.quizIndexMenu;
    if (!menu || menu.style.display !== 'block' || !menu.getBoundingClientRect) return;
    menu.style.transform = '';
    const bounds = menu.getBoundingClientRect();
    const viewport = document.documentElement.clientWidth || window.innerWidth;
    const margin = 12;
    let shift = Math.min(0, viewport - margin - bounds.right);
    if (bounds.left + shift < margin) shift += margin - bounds.left - shift;
    if (shift) menu.style.transform = 'translateX(' + shift + 'px)';
}

// show or hide the sidemenu
function showSideMenu() {
    for (const control of [WQ.sideOpen, WQ.sideClosed]) {
        control.disabled = false;
        control.setAttribute('aria-expanded', String(WQ.sideMenuOpen));
    }
    if ( WQ.sideMenuOpen ) {
        WQ.sideMenu.style.display = "block";
        WQ.sideOpen.style.display = "block";
        WQ.sideClosed.style.display = "none";
    } else {
        WQ.sideMenu.style.display = "none";
        WQ.sideOpen.style.display = "none";
        WQ.sideClosed.style.display = "block";
    }
}

// Reader preferences belong to the person, independently of any quiz attempt.
// The page restores allowlisted choices before CSS loads; these controls apply
// changes immediately without touching the author's layout or saved answers.
function initThemeMenu() {
    const page = document.documentElement?.dataset;
    if (!page) return;
    for (const [id, attribute, key, allowed] of [
        ['theme-menu', 'webquizTheme', 'webquiz-theme', ['auto', 'light', 'dark', 'contrast']],
        ['text-size-menu', 'webquizTextSize', 'webquiz-text-size', ['large', 'larger']],
        ['line-spacing-menu', 'webquizLineSpacing', 'webquiz-line-spacing', ['relaxed', 'spacious']],
        ['reading-layout-menu', 'webquizReadingLayout', 'webquiz-reading-layout', ['spacious']]
    ]) {
        const menu = document.getElementById(id);
        if (!menu) continue; // Colour controls can be hidden by the author.
        menu.value = allowed.includes(page[attribute]) ? page[attribute] : '';
        menu.disabled = false;
        menu.onchange = () => {
            const value = allowed.includes(menu.value) ? menu.value : '';
            if (value) page[attribute] = value;
            else delete page[attribute];
            try {
                if (value) window.localStorage.setItem(key, value);
                else window.localStorage.removeItem(key);
            } catch (error) {
                console.warn('WebQuiz cannot remember this reader preference in this browser:', error);
            }
        };
    }
    const settings = document.getElementById('quiz-settings');
    const toggle = document.getElementById('quiz-settings-toggle');
    const panel = document.getElementById('quiz-settings-panel');
    if (!settings || !toggle || !panel) return; // Older pages keep their visible select.
    const open = () => !panel.hidden;
    const setOpen = value => {
        panel.hidden = !value;
        toggle.setAttribute('aria-expanded', String(value));
    };
    setOpen(false);
    toggle.disabled = false;
    toggle.onclick = () => setOpen(!open());
    settings.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || !open()) return;
        event.preventDefault();
        event.stopPropagation(); // Close settings before the surrounding drawer.
        setOpen(false);
        toggle.focus();
    });
    settings.addEventListener('focusout', event => {
        // A native select popup can report no related target. Leave it open
        // after a colour choice; close when Tab moves to another page control.
        if (event.relatedTarget && !settings.contains(event.relatedTarget)) setOpen(false);
    });
    document.addEventListener('click', event => {
        if (open() && !settings.contains(event.target)) setOpen(false);
    });
}

// toggle the display of the side menu and its many associated labels
function toggleSideMenu() {
    WQ.menuTouched = true;
    WQ.sideMenuOpen = ! WQ.sideMenuOpen
    showSideMenu()
    // remember whether the side menu is open or closed
    saveQuizData()
}

// Keep the start page separate from the attempt, including while data loads.
// These controls guard ordinary navigation; they do not authenticate a student.
const originalDisabled = new WeakMap();
function setAttemptControlsEnabled(enabled) {
    const submitRow = document.getElementById('quiz-timer-submit');
    if (submitRow) {
        submitRow.style.display = enabled || WQ.timeLimit > 0 ? 'flex' : 'none';
        for (const control of submitRow.querySelectorAll('input')) control.disabled = !enabled || WQ.readOnly || !!WQ.submitting;
    }
    const navigation = document.getElementById('question-navigation');
    if (navigation) {
        navigation.style.display = enabled && !WQ.onePage ? 'contents' : 'none';
        for (const button of navigation.querySelectorAll('button')) button.disabled = !enabled;
    }
    // Older generated pages have no navigation wrapper.
    for (const id of ['question-label', 'question-number', 'arrows']) {
        const control = document.getElementById(id);
        if (control) control.style.display = enabled && !WQ.onePage &&
            (id !== 'arrows' || WQ.qTotal > 0) ? '' : 'none';
    }
    for (let q = -WQ.dTotal; q <= WQ.qTotal; q++) {
        if (q === 0) continue;
        const button = document.getElementById('button' + q);
        if (button) {
            button.disabled = !enabled;
            button.setAttribute('aria-disabled', String(!enabled));
            button.setAttribute('tabindex', enabled ? '0' : '-1');
            button.inert = !enabled;
            if (!enabled) button.classList.remove('button-selected');
        }
        const question = document.getElementById('question' + q);
        if (question) {
            question.inert = !enabled;
            question.setAttribute('aria-hidden', String(!enabled));
            if (!enabled) question.style.display = 'none';
        }
        const form = q > 0 && document.forms['Q' + q + 'Form'];
        if (form) for (const control of form.elements) {
            if (!originalDisabled.has(control)) originalDisabled.set(control,
                control.hasAttribute?.('data-webquiz-pending') ? false : !!control.disabled);
            const completedAnswer = (WQ.completed || WQ.readOnly) &&
                (!['button', 'submit'].includes(control.type) || control.name === 'answer');
            control.disabled = !enabled || completedAnswer || originalDisabled.get(control);
        }
    }
}

// Code to hide/show questions
// Version 4 tracks MathItems separately from the DOM. Release those items
// before replacing a fragment, and use its asynchronous font-aware renderer.
function clearMath(node) {
    if (typeof window.MathJax?.typesetClear === 'function') window.MathJax.typesetClear([node]);
    else if (window.MathJax?.Hub?.getAllJax) {
        for (const item of window.MathJax.Hub.getAllJax(node)) item.Remove();
    }
}

function typesetMath(node) {
    const maths = window.MathJax;
    if (typeof maths?.typesetPromise === 'function') {
        Promise.resolve(maths.startup?.promise).then(() => maths.typesetPromise([node]))
            .catch(error => console.warn('MathJax typesetting failed:', error));
    } else if (maths?.Hub?.Queue) {
        maths.Hub.Queue(['Typeset', maths.Hub, node]);
    }
}

function showQuestion(newB, newQ) { // newQ is an integer which is always in the WQ.correct range
    const previous = document.getElementById('button' + (WQ.currentQ > 0 ? buttonNumber(WQ.currentQ) : WQ.currentQ));
    if (previous) previous.setAttribute('aria-current', 'false');
    if (!WQ.onePage) {
      // hide the current question and feedback
      if (newQ!=WQ.currentQ && WQ.currentQ!=0) {
            hideFeedback();
            document.getElementById("question" + WQ.currentQ).style.display = "none";
            // "de-select" the current button
            WQ.currentB.classList.remove("button-selected");
            WQ.currentB.setAttribute('aria-current','false');
      }
      // display the new question
      // Cards must shrink to their container in both writing directions.
      // display:table expands the entire page to the width of long mathematics.
      document.getElementById("question" + newQ).style.display = 'block';

      // update the question/discussion header and select question button
      clearMath(document.getElementById('question-number'));
      if (newQ > 0) {
          document.getElementById("question-label").style.display = 'contents';
          document.getElementById("question-number").innerHTML = String(newB);
      } else {
          document.getElementById("question-label").style.display = 'none';
          const heading = document.getElementById("question-number");
          heading.innerHTML = WQ.discussions[-newQ];
          // Navigation inserts fresh MathML after the page's initial typesetting.
          if (/<math(?:\s|>)/i.test(heading.innerHTML)) typesetMath(heading);
      }
      // set WQ.currentB = the current button and "select" the current button
      WQ.currentB = document.getElementById("button" + newB);
      WQ.currentB.classList.add("button-selected");
    }

    // finally set WQ.currentQ = current question
    WQ.currentQ = newQ;
    const selected = document.getElementById('button' + newB);
    if (selected) selected.setAttribute('aria-current', 'step');
    updateQuestionNumber(newB, newQ);
    updateProgress();
}

// ----------------------------------------------------------------------
// Code to hide/show feedback

function hideFeedback() {
    if (WQ.currentFeedback) {
        clearMath(WQ.currentFeedback);
        WQ.currentFeedback.innerHTML = '';
        WQ.currentFeedback.style.display = 'none';
        WQ.currentFeedback = null;
    }
    WQ.currentFeedbackTag = null;
}

// Insert only the selected feedback. Unused fragments stay in private state.
// Timed quizzes continue to suppress feedback.
function showFeedback(tag) {
    if (!WQ.feedback || (WQ.finishingTime && !WQ.completed)) return;
    const match = /^q(\d+)(?:true|false|feedback\d+)$/.exec(tag);
    if (!match) return;
    const question = WQ.questions[Number(match[1])];
    const html = question && question.feedback && question.feedback[tag];
    const container = document.getElementById('feedback' + match[1]);
    if (!html || !container) return;

    hideFeedback();
    container.innerHTML = html;
    if (WQ.shuffleParts && WQ.partSymbols[Number(match[1])]) {
        const qnum = Number(match[1]);
        for (const symbol of container.querySelectorAll('span[data-webquiz-part]')) {
            symbol.innerHTML = WQ.partSymbols[qnum][Number(symbol.getAttribute('data-webquiz-part'))];
        }
        for (const list of container.querySelectorAll('ol[data-webquiz-parts]')) {
            const items = Array.from(list.children);
            for (const part of WQ.partOrder[qnum]) list.appendChild(items[part]);
        }
    }
    // A completed quiz cannot be tried again.
    if (WQ.completed) container.querySelector('.try-again')?.remove();
    if (container.firstElementChild) container.firstElementChild.style.display = 'block';
    container.style.display = 'block';
    WQ.currentFeedback = container;
    WQ.currentFeedbackTag = tag;

    // Feedback can contain mathematics that was absent at initial typesetting.
    typesetMath(container);
}

// Once a quiz is complete its answers are locked, so each question can carry
// its own feedback. This does not depend on which question is displayed.
function showCompletedFeedback() {
    if (!WQ.feedback || WQ.externalMarking || !WQ.completed) return;
    hideFeedback();
    for (let q = 1; q <= WQ.qTotal; q++) {
        const tag = WQ.questions[q].type === 'input'
            ? 'q' + q + (WQ.correct[q] ? 'true' : 'false') : gradeQuestion(q, true)?.tag;
        if (tag) showFeedback(tag);
        // Release this container so that the next question does not clear it.
        WQ.currentFeedback = null;
        WQ.currentFeedbackTag = null;
    }
}

// A solution appears once its question is right or the quiz is over. Practice
// quizzes also show it after some wrong attempts, but a quiz that ends does
// not: the student could copy the solution and then submit the right answer.
function solutionAvailable(q) {
    if (!WQ.feedback || WQ.externalMarking) return false;
    if (WQ.completed) return true;
    if (!WQ.started || WQ.timeLimit > 0) return false;
    return WQ.correct[q] || (!WQ.startPage && !WQ.markingApi && !WQ.scorm && WQ.attempts[q] >= WQ.solutionAfter);
}

function updateSolutions() {
    for (let q = 1; q <= WQ.qTotal; q++) {
        const html = WQ.questions[q]?.solution, node = html && document.getElementById('solution' + q);
        if (!node || !node.hidden || !solutionAvailable(q)) continue;
        const text = document.createElement('div');
        text.innerHTML = html;
        node.appendChild(text);
        node.hidden = false;
        // Mathematics can only be measured when it is visible.
        let typeset = false;
        node.ontoggle = () => {
            if (typeset || !node.open || !(window.MathJax?.typesetPromise || window.MathJax?.Hub?.Queue)) return;
            typeset = true;
            typesetMath(text);
        };
    }
}

// Follow the displayed order. Skip correct responses until every question
// has a response, then allow all questions to be reviewed.
function nextQuestion(increment) {
    if (!WQ.loaded || !WQ.started) return;
    if (WQ.qTotal === 0 || (increment !== 1 && increment !== -1)) return;
    const skipCorrect = skipCorrectQuestions(answeredQuestionCount());
    if (WQ.currentQ < 0) { // a discussion item => go to either first or last question
        if (increment === 1) {
            gotoQuestion(1);
        } else {
            gotoQuestion(WQ.qTotal);
        }
    } else {
        var b = buttonNumber(WQ.currentQ), q;
        do {
            b += increment;
            if (b === 0) {
                b = WQ.qTotal;
            } else if (b > WQ.qTotal) {
                b = 1;
            }
            q = WQ.questionOrder[b];
        } while (q !== WQ.currentQ && skipCorrect && correctAnswerIsCurrent(q));
        if (q === WQ.currentQ) {
            if (skipCorrect) showNotice(Words.noMore);
        } else {
            gotoQuestion(b);
        }
    }
}


// ----------------------------------------------------------------------
// Specification for the question buttons for use in updateQuestionMarker
const  buttons = ['answered', 'blank', 'cross', 'star', 'tick'];
const  answered = {
    "content": "",
    "name": "answered"
};
const blank = {
    "content": "",
    "name": "blank"
};
const cross = {
    "content": "\u2718",
    "name": "cross"
};
const star = {
    "content": "\u272D",
    "name": "star"
};
const tick = {
    "content": "\u2714",
    "name": "tick"
};

function updateQuestionMarker(bnum, qnum) {
    const node = document.getElementById('button' + bnum);
    if (node && qnum > 0) {
        node.setAttribute('aria-label', Words.question + ' ' + bnum);
        node.setAttribute('aria-controls', 'question' + qnum);
    }
    // here qnum is assumed to be the question number in the web form
    if ((WQ.feedback || WQ.externalMarking) && qnum > 0) {
        var marker = blank;
        var button = document.getElementById('button'+bnum);
        if (WQ.externalMarking || (WQ.finishingTime && !WQ.completed)) { // hide correctness during a timed quiz
            if (hasStudentAnswer(qnum) || WQ.attempts[qnum]>0) {
              marker = answered;
            }
        } else {
            if (WQ.correct[qnum]) {
                if (WQ.attempts[qnum] === 0) {
                    marker = star;
                } else {
                    marker = tick;
                }
            } else if (WQ.attempts[qnum] > 0 || WQ.completed) {
                marker = cross;
            }
        }
        if (!WQ.completed && WQ.drafts[qnum] !== undefined &&
                JSON.stringify(WQ.drafts[qnum]) !== JSON.stringify(WQ.student[qnum])) {
            marker = answerPresent(WQ.drafts[qnum]) ? answered : blank;
        }
        button.setAttribute('aria-label', Words.question + ' ' + bnum +
            (marker.name === 'blank' ? '' : ': ' + ({answered: Words.answered,
             star: Words.firstTry, tick: Words.right, cross: Words.wrong}[marker.name] || '')));
        button.setAttribute('aria-controls', 'question' + qnum);
        for (var b = 0; b < buttons.length; b++) {
           button.classList.remove(buttons[b]);
        }
        button.classList.add(marker.name);
        button.setAttribute("content", marker.content);
    }
}

// jumps to a chosen question and pushes the number of this question to the browser history
function gotoQuestion(bnum) {
    gotoSourceQuestion(bnum > 0 ? WQ.questionOrder[bnum] : bnum);
}

// Labels identify source questions; numbered buttons identify display positions.
function gotoSourceQuestion(qnum) {
    if (!gotoQuestionHelper(qnum)) return;
    if (drawerMenu() && WQ.sideMenuOpen) toggleSideMenu();
    const target = document.getElementById('question' + qnum);
    if (WQ.onePage) {
        if (target && target.scrollIntoView) target.scrollIntoView({block: 'start'});
    }
    // Move keyboard/screen-reader focus into the newly chosen content. Initial
    // loading/restoration uses gotoQuestionHelper and leaves focus untouched.
    focusQuestion(qnum);
    history.pushState(qnum, '', '');
    saveQuizData();
}

function focusQuestion(qnum) {
    const target = document.getElementById('question' + qnum);
    if (target && typeof target.focus === 'function') {
        target.setAttribute('tabindex', '-1');
        target.focus({preventScroll: true});
    }
}

function isQuestionNumber(qnum) {
    return Number.isInteger(qnum) &&
        ((qnum > 0 && qnum <= WQ.qTotal) || (qnum < 0 && -qnum <= WQ.dTotal));
}

function firstQuestion() {
    return WQ.dTotal > 0 ? -1 : (WQ.questionOrder[1] || 0);
}

// History can contain a null state for the original page entry.
function gotoQuestionHelper(qnum) {
    if (!WQ.loaded || !WQ.started) return false;
    if (!isQuestionNumber(qnum)) return false;
    const bnum = qnum > 0 ? buttonNumber(qnum) : qnum;
    updateQuestionMarker(bnum, qnum);
    showQuestion(bnum, qnum);
    return true;
}

function normalisedText(value) {
    return String(value).normalize('NFC').replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"');
}

// These comparisons never execute a mathematical expression.
const compare = {
    integer: (answer, model) => /^[+-]?\d+$/.test(String(answer).trim()) &&
        /^[+-]?\d+$/.test(String(model).trim()) && BigInt(String(answer).trim()) === BigInt(String(model).trim()),
    lowercase: (answer, model) => String(model).trim() === String(answer).trim().toLowerCase(),
    normalised: (answer, model) => normalisedText(answer).trim() === normalisedText(model).trim(),
    string: (answer, model) => String(model).trim() === String(answer).trim(),
};

// Fieldsets participate in HTMLFormElement.elements but are not answers.
function answerControls(form) {
    return Array.from(form.elements).filter(control => control.tagName !== 'FIELDSET');
}

// The same grader is used for interactive checks, saved timed responses,
// and final submission. It has no UI or persistence side effects.
function gradeQuestion(qnum, savedAnswer = false) {
    if (WQ.externalMarking) throw new Error('External quizzes cannot be graded in the browser');
    const question = WQ.questions[qnum];
    const form = document.forms['Q' + qnum + 'Form'];
    if (!question || !form) return null;
    if (question.type === 'input') {
        const answer = savedAnswer ? (WQ.student[qnum] ?? '') : answerControls(form)[0].value;
        if (!comparisonAvailable(question.comparison)) throw new GradingUnavailable(Words.mathLoadFailed);
        const result = correct => ({answer, answered: answer !== '', correct,
            tag: 'q' + qnum + (correct ? 'true' : 'false')});
        if (answer !== '' && mathComparisons.includes(question.comparison)) {
            return numericalGrade(question, answer).then(result);
        }
        let correct = false;
        if (answer !== '') {
            try { correct = [question.answer, ...(question.alternatives || [])]
                .some(model => !!compare[question.comparison](answer, model)); }
            catch (error) { throw new GradingUnavailable(Words.mathLoadFailed); }
        }
        return result(correct);
    }
    const selected = [];
    const badAnswers = [];
    const controls = savedAnswer ? null : answerControls(form);
    const correctParts = question.type === 'multiple' ? new Set(question.answer) : null;
    for (let i = 0; i < question.choices; i++) {
        const part = WQ.partOrder[qnum] ? WQ.partOrder[qnum][i] : i;
        const checked = savedAnswer ? (question.type === 'single' ? WQ.student[qnum] === part :
            (WQ.student[qnum] || []).includes(part)) : !!controls[i].checked;
        if (checked) selected.push(part);
        if (question.type === 'multiple' && checked !== correctParts.has(part)) badAnswers.push(part);
    }
    if (question.type === 'single') {
        const answer = selected.length ? selected[0] : null;
        return {answer, answered: answer !== null, correct: answer === question.answer,
                tag: answer === null ? null : 'q' + qnum + 'feedback' + (answer + 1)};
    }
    if (question.type === 'multiple') {
        // Choosing none is a valid answer when none of the choices is correct.
        return {answer: selected, answered: selected.length > 0 || question.answer.length === 0,
                correct: badAnswers.length === 0,
                tag: 'q' + qnum + 'feedback' + (badAnswers.length === 0 ? 0 :
                    1 + badAnswers[savedAnswer ? 0 : Math.floor(Math.random() * badAnswers.length)])};
    }
    return null;
}

function hasStudentAnswer(qnum) {
    const answer = WQ.student[qnum];
    return answer !== undefined && answer !== null && answer !== '' &&
        (!Array.isArray(answer) || answer.length > 0);
}

function recordGrade(qnum, grade) {
    WQ.student[qnum] = grade.answer;
    WQ.correct[qnum] = grade.correct;
}

function answerPresent(answer) {
    return typeof answer === 'string' ? answer.trim().length > 0 :
        Array.isArray(answer) ? answer.length > 0 : Number.isInteger(answer) && answer >= 0;
}

function answeredQuestionCount() {
    let count = 0;
    for (let q=1; q<=WQ.qTotal; q++) {
        const response = q in WQ.drafts ? WQ.drafts[q] : WQ.student[q];
        // A checked, correct 'none of these' response is answered too.
        if (answerPresent(response) || (WQ.questions[q]?.type === 'multiple' && correctAnswerIsCurrent(q))) count++;
    }
    return count;
}

function skipCorrectQuestions(answeredCount) {
    return WQ.feedback && !WQ.completed && WQ.timeLimit <= 0 && answeredCount < WQ.qTotal;
}

function correctAnswerIsCurrent(q) {
    return WQ.correct[q] && (WQ.drafts[q] === undefined ||
        JSON.stringify(WQ.drafts[q]) === JSON.stringify(WQ.student[q]));
}

function updateProgress() {
    updateSolutions();
    const count = answeredQuestionCount();
    const skipCorrect = skipCorrectQuestions(count);
    for (const button of document.querySelectorAll('[data-webquiz-next]')) {
        const label = skipCorrect ? button.dataset.nextUnanswered : button.dataset.nextQuestion;
        if (button.value !== label) button.value = label;
        if (button.title !== label) button.title = label;
    }
    const node = document.getElementById('quiz-progress');
    updateStartAgain();
    if (!node) return;
    node.hidden = !WQ.showProgress || !WQ.started || !WQ.qTotal || WQ.currentQ < 0;
    if (node.hidden) return;
    const text = Words.progress.replace('{answered}', count).replace('{total}', WQ.qTotal);
    if (node.textContent !== text) node.textContent = text;
}

// Attempts recorded by a marking service, or by SCORM, are never restarted here, and the button
// must not reset the clock of a timed quiz that is still running.
function canStartAgain() {
    if (!WQ.loaded || WQ.readOnly || WQ.markingApi || WQ.scorm) return false;
    if (WQ.completed) return true;
    return WQ.started && WQ.timeLimit <= 0 && WQ.questions.some((question, q) =>
        q > 0 && (WQ.attempts[q] > 0 || hasStudentAnswer(q) || answerPresent(WQ.drafts[q])));
}

function updateStartAgain() {
    let button = document.getElementById('start-again');
    if (!button) {
        if (!canStartAgain()) return;
        button = document.createElement('button'); button.id = 'start-again';
        button.type = 'button'; button.className = 'input-button';
        button.textContent = Words.startAgain; button.onclick = startAgain;
    }
    button.hidden = !canStartAgain();
    // The side menu can be closed, so a finished quiz shows it below the result.
    if (WQ.completed && !document.getElementById('quiz-result')) return;
    const menu = document.getElementById('side-menu');
    const parent = !WQ.completed && menu || document.querySelector('.quiz-header') || document.body;
    if (button.parentNode === parent) return;
    const before = parent === menu && menu.querySelector(':scope > .school, :scope > .copyright');
    if (before) menu.insertBefore(button, before);
    else parent.appendChild(button);
}

// Reloading gives a fresh attempt, with a new question order, timer and
// attempt identifier. Reset the controls first, because some browsers restore
// what was typed, and which fields were locked, when a page is reloaded.
function startAgain() {
    if (!canStartAgain() || !confirm(Words.confirmStartAgain)) return;
    if (WQ.timerId !== null) clearTimeout(WQ.timerId);
    WQ.completed = false;
    setAttemptControlsEnabled(true);
    WQ.loaded = false; // nothing may save the old attempt again
    for (const form of document.forms) form.reset();
    sessionStorageOperation('removeItem');
    window.scrollTo(0, 0);
    window.location.reload();
}

function showNotice(message, qnum = null) {
    const id = qnum === null ? 'quiz-notice' : 'question' + qnum + '-notice';
    let node = document.getElementById(id);
    if (!node) {
        node = document.createElement('p'); node.id = id; node.className = 'quiz-notice';
        node.setAttribute('role', 'alert');
    }
    const parent = (qnum === null ? (!WQ.started && document.getElementById('starting-page')) :
        document.getElementById('question' + qnum)) || document.querySelector('.quiz-header') || document.body;
    if (node.parentNode !== parent) parent.appendChild(node);
    node.hidden = false; node.textContent = message;
}

function captureDraft(q) {
    if (!WQ.loaded || WQ.readOnly || !WQ.started || WQ.completed ||
            (WQ.finishingTime && new Date() >= WQ.finishingTime)) return;
    WQ.answerRevisions[q] = (WQ.answerRevisions[q] || 0) + 1;
    WQ.drafts[q] = readStudentAnswer(q);
    if (WQ.currentFeedback?.id === 'feedback' + q &&
        JSON.stringify(WQ.drafts[q]) !== JSON.stringify(WQ.student[q])) hideFeedback();
    if (WQ.timeLimit > 0 || WQ.externalMarking) {
        if (captureTimedAnswer(q) === false) return;
    }
    else saveQuizData();
    updateQuestionMarker(buttonNumber(q), q);
    updateProgress();
    const notice = document.getElementById('question' + q + '-notice');
    if (notice) notice.hidden = true;
}

function submitAnswer(q) {
    if (WQ.externalMarking) captureDraft(q);
    else if (WQ.checkOn !== 'change' || WQ.lastCheckedAnswers[q] !== JSON.stringify(readStudentAnswer(q))) checkAnswer(q);
    return false;
}

function downloadAnswers() {
    const payload = {format: 'webquiz-responses-v1', quiz: WQ.quizName,
        quiz_version: WQ.quizVersion || null, mode: WQ.markingMode,
        student: WQ.studentID || '', attempt_id: WQ.attemptID,
        answers: Array.from({length: WQ.qTotal}, (_,q) =>
            (WQ.completed ? WQ.student[q+1] : WQ.drafts[q+1] ?? WQ.student[q+1]) ?? null)};
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)], {type:'application/json;charset=utf-8'}));
    const link = document.createElement('a'); link.href=url; link.download=WQ.quizName+'-answers.json';
    document.body.appendChild(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function submissionNotice(message) {
    let node = document.getElementById('quiz-submission-error');
    if (!node && !message) return;
    if (!node) {
        node = document.createElement('div'); node.id='quiz-submission-error'; node.className='quiz-notice';
        const text=document.createElement('p');text.setAttribute('role','alert');node.appendChild(text);
        const retry=document.createElement('button');retry.type='button';retry.className='input-button';
        retry.textContent=Words.retry;retry.onclick=()=>submitQuiz();node.appendChild(retry);
        const download=document.createElement('button');download.type='button';download.className='input-button';
        download.textContent=Words.downloadAnswers;download.onclick=downloadAnswers;node.appendChild(download);
        (document.querySelector('.quiz-header') || document.body).appendChild(node);
    }
    node.hidden = !message;
    if (message) node.querySelector('p').textContent = message;
}

function checkAnswer(qnum) {
    if (!WQ.loaded || WQ.readOnly || !WQ.started || WQ.completed) return;
    if (WQ.finishingTime && new Date() >= WQ.finishingTime) {
        submitQuiz();
        return;
    }
    if (WQ.externalMarking) { captureTimedAnswer(qnum); return; }
    if (!WQ.questions[qnum]) return;
    const answer = JSON.stringify(readStudentAnswer(qnum));
    const revision = WQ.answerRevisions[qnum] || 0;
    const pending = WQ.pendingChecks[qnum];
    if (pending && pending.answer === answer && pending.revision === revision) { pending.select(); return pending.promise; }
    let feedbackRequest = ++WQ.feedbackRequest;
    const current = () => WQ.loaded && !WQ.readOnly && WQ.started && !WQ.completed &&
        (WQ.answerRevisions[qnum] || 0) === revision && JSON.stringify(readStudentAnswer(qnum)) === answer;
    const apply = grade => {
        if (!grade || !current()) return false;
        if (WQ.finishingTime && Date.now() >= WQ.finishingTime.getTime()) { void submitQuiz(); return false; }
        const warning = document.getElementById('quiz-grading-warning');
        if (warning) warning.style.display = 'none';
        WQ.drafts[qnum] = grade.answer;
        WQ.lastCheckedAnswers[qnum] = JSON.stringify(grade.answer);
        recordGrade(qnum, grade);
        if (!grade.answered) {
            if (feedbackRequest === WQ.feedbackRequest) hideFeedback();
            updateQuestionMarker(buttonNumber(qnum), qnum);
            saveQuizData();
            showNotice(Words.pleaseAnswer, qnum);
            return;
        }
        if (!grade.correct) WQ.attempts[qnum] += 1;
        if (grade.tag && feedbackRequest === WQ.feedbackRequest && (WQ.onePage || WQ.currentQ === qnum)) showFeedback(grade.tag);
        updateQuestionMarker(buttonNumber(qnum), qnum);
        saveQuizData();
        reportScorm();
        return true;
    };
    let grade;
    try { grade = gradeQuestion(qnum); }
    catch (error) { reportGradingFailure(error); return false; }
    if (!isPromise(grade)) return apply(grade);
    const request = {answer, revision, select: () => { feedbackRequest = ++WQ.feedbackRequest; }};
    WQ.pendingChecks[qnum] = request;
    request.promise = grade.then(apply).catch(error => {
        if (current() && WQ.pendingChecks[qnum] === request) reportGradingFailure(error);
        return false;
    }).finally(() => { if (WQ.pendingChecks[qnum] === request) delete WQ.pendingChecks[qnum]; });
    checksInFlight.add(request.promise);
    request.promise.then(() => checksInFlight.delete(request.promise));
    return request.promise;
}

function restoreStudentAnswer(q, answer = WQ.student[q]) {
    const form = document.forms['Q' + q + 'Form'], question = WQ.questions[q];
    const controls = answerControls(form);
    if (question.type === 'input') controls[0].value = answer ?? '';
    else for (let i = 0; i < question.choices; i++) {
        const part = WQ.partOrder[q][i];
        controls[i].checked = question.type === 'single' ? answer === part :
            (answer || []).includes(part);
    }
}

// Read original source choice indices, independently of their displayed order.
function readStudentAnswer(q) {
    const form = document.forms['Q' + q + 'Form'], question = WQ.questions[q];
    if (question.type === 'input') return answerControls(form)[0].value;
    const parts = answerControls(form).slice(0, question.choices)
        .flatMap((control, position) => control.checked ? [WQ.partOrder[q][position]] : []);
    return question.type === 'single' ? (parts[0] ?? null) : parts;
}

function captureTimedAnswer(q) {
    if (WQ.readOnly || !WQ.started || WQ.completed) return;
    if (WQ.finishingTime && Date.now() >= WQ.finishingTime.getTime()) {
        restoreStudentAnswer(q);
        submitQuiz();
        return;
    }
    const answer = readStudentAnswer(q), limits = responseLimits();
    if (typeof answer === 'string' && Array.from(answer).length > limits.characters) {
        showNotice(Words.answerTooLong.replace('{limit}', limits.characters), q);
        return false;
    }
    if (WQ.externalMarking && WQ.timeLimit > 0) {
        const answers = WQ.student.slice(); answers[q] = answer;
        if (new TextEncoder().encode(JSON.stringify(submissionPayload(answers))).length > limits.bytes) {
            showNotice(Words.responsesTooLarge, q);
            return false;
        }
    }
    WQ.student[q] = answer;
    updateQuestionMarker(buttonNumber(q), q);
    saveQuizData();
}

/**
 * Shuffle the WQ.questionOrder array and make WQ.buttonOrder its inverse
 * Based on https://stackoverflow.com/questions/6274339/how-can-i-shuffle-an-array
 */
function shuffleQuestions() {
    var i, j, qi;
    for (i = WQ.questionOrder.length-1; i > 0; i--) {
        j = 1+Math.floor(Math.random() * i);
        qi = WQ.questionOrder[i];
        WQ.questionOrder[i] = WQ.questionOrder[j];
        WQ.questionOrder[j] = qi;
    }
    // ...and compute the inverse map
    for (i = WQ.qTotal; i > 0; i--) {
        WQ.buttonOrder[WQ.questionOrder[i]] = i;
    }
}

// Move whole choice cell groups, retaining labels, controls and event handlers.
function arrangeParts(qnum) {
    const form = document.forms['Q' + qnum + 'Form'];
    const table = form.querySelector('table.question-choices');
    if (!table) throw new Error('Missing multiple choice table');
    const question = WQ.questions[qnum], order = WQ.partOrder[qnum];
    const groups = answerControls(form).slice(0, question.choices).map(control => {
        const cell = control.closest('td');
        return [cell, cell.nextElementSibling, cell.nextElementSibling.nextElementSibling];
    });
    // Keep the label attached to its own control when renumbering choices.
    // Moving its entire HTML would also move the old 'for' attribute.
    const symbols = groups.map(cells => (cells[1].querySelector('label') || cells[1]).innerHTML);
    const body = document.createElement('tbody');
    const columns = question.columns || 1;
    WQ.partSymbols[qnum] = [];
    let row;
    order.forEach((part, position) => {
        if (position % columns === 0) {
            row = document.createElement('tr'); body.appendChild(row);
        } else {
            const gap = document.createElement('td'); gap.className = 'choice-gap';
            gap.innerHTML = '&nbsp;'; row.appendChild(gap);
        }
        const symbol = groups[part][1].querySelector('label') || groups[part][1];
        symbol.innerHTML = symbols[position];
        WQ.partSymbols[qnum][part] = symbols[position];
        for (const cell of groups[part]) row.appendChild(cell);
    });
    table.replaceChildren(body);
}

function initialiseParts(restored) {
    for (let q = 1; q <= WQ.qTotal; q++) {
        const question = WQ.questions[q];
        if (question.type === 'input') continue;
        if (!restored || !WQ.partOrder[q]) {
            WQ.partOrder[q] = Array.from({length: question.choices}, (_, i) => i);
            if (WQ.shuffleParts) {
                for (let i = question.choices - 1; i > 0; i--) {
                    const j = Math.floor(Math.random() * (i + 1));
                    [WQ.partOrder[q][i], WQ.partOrder[q][j]] = [WQ.partOrder[q][j], WQ.partOrder[q][i]];
                }
            }
        }
        if (WQ.shuffleParts) arrangeParts(q);
    }
}

function updateQuestionNumber(display, source) {
    const heading = document.getElementById('question' + source + '-heading');
    if (heading) heading.textContent = Words.question + ' ' + display;
    const legend = document.forms['Q' + source + 'Form']?.querySelector?.('legend');
    if (legend) legend.textContent = Words.question + ' ' + display;
}

// Keep button grades and one-page question blocks aligned with display positions.
function applyQuestionOrder() {
    for (let b = 1; b <= WQ.qTotal; b++) {
        document.getElementById('button' + b).classList.remove('button-selected');
        updateQuestionMarker(b, WQ.questionOrder[b]);
        updateQuestionNumber(b, WQ.questionOrder[b]);
    }
    if (!WQ.onePage || WQ.qTotal === 0) return;
    const blocks = Array.from({length: WQ.qTotal}, (_, i) => document.getElementById('question' + (i + 1)));
    const parent = blocks[0] && blocks[0].parentNode;
    // Custom layouts may place questions in separate containers.
    if (!parent || blocks.some(block => !block || block.parentNode !== parent)) return;
    const anchor = document.createComment('question order');
    parent.insertBefore(anchor, blocks[0]);
    for (let b = 1; b <= WQ.qTotal; b++) {
        const block = blocks[WQ.questionOrder[b] - 1];
        const heading = block.querySelector(':scope > .question-label');
        if (heading) {
            // Older HTML has no dedicated number span; retain its translated label.
            heading.textContent = heading.textContent.replace(/\d+(?=[.\s]*$)/, String(b));
        }
        parent.insertBefore(block, anchor);
    }
    parent.removeChild(anchor);
}

// Reorder question buttons without exposing the private question data.
// Useful for reproducible examples as well as custom quiz navigation.
function setQuestionOrder(order) {
    if (!Array.isArray(order) || order.length !== WQ.qTotal ||
        new Set(order).size !== WQ.qTotal ||
        order.some(q => !Number.isInteger(q) || q < 1 || q > WQ.qTotal)) {
        throw new RangeError('Question order must be a permutation of the question numbers');
    }
    WQ.questionOrder = [0, ...order];
    WQ.buttonOrder = [0];
    for (let b = 1; b <= WQ.qTotal; b++) WQ.buttonOrder[WQ.questionOrder[b]] = b;
    applyQuestionOrder();
    if (WQ.currentQ > 0) {
        if (WQ.currentB) WQ.currentB.classList.remove('button-selected');
        gotoQuestionHelper(WQ.currentQ);
    }
}

// ----------------------------------------------------------------------
// initialise the quiz, loading specifications and setting up the first question
function setQuizStatus(status) {
    // MathJax 2 also writes window.status, so keep a durable readiness marker.
    document.documentElement.dataset.webquizStatus = status;
    const loading = document.getElementById('webquiz-loading');
    if (loading) loading.hidden = status !== 'webquiz_loading';
    window.status = status;
}

function showQuizLoadError(error) {
    WQ.loaded = false;
    for (const control of document.getElementById('starting-page')?.querySelectorAll('[data-webquiz-pending]') || []) {
        control.disabled = true;
    }
    setAttemptControlsEnabled(false);
    setQuizStatus('webquiz_failed');
    const warning = document.createElement('p');
    warning.className = 'warning';
    warning.setAttribute('role', 'alert');
    warning.textContent = error instanceof QuizCryptoUnavailable ? Words.cryptoUnavailable :
        error instanceof StorageUnavailable ? Words.storageRequired :
        error instanceof GradingUnavailable ? Words.mathLoadFailed : Words.quizLoadFailed;
    warning.style.clear = 'both';
    (document.querySelector('.quiz-header') || document.body).appendChild(warning);
}

function revisionMonitor(specificationsUrl) {
    if (!window.location || !window.location.href || !specificationsUrl) return null;
    let dataUrl;
    try { dataUrl = new URL(specificationsUrl, window.location.href); }
    catch (error) { return null; }
    const expected = /\/wq-([0-9a-f]{64})\.js$/.exec(dataUrl.pathname)?.[1];
    if (!expected) return null;
    let pending = false, reloading = false, etag = null;
    const check = async () => {
        if (pending || reloading || WQ.submitting || document.hidden) return false;
        pending = true;
        try {
            const page = new URL(window.location.href);
            // Explicit validation avoids relying on browser cache heuristics.
            // Last-Modified alone can miss two builds within the same second.
            const html = await requestData(page.href, {cache: 'no-store',
                headers: etag ? {'If-None-Match': etag} : {}}, async response => {
                if (response.status === 304) return null;
                const received = response.headers?.get('ETag');
                etag = received && !received.startsWith('W/') ? received : null;
                return response.text();
            });
            if (html === null) return false;
            // Parse only the metadata tag, so polling cannot load quiz images.
            const tag = html.match(/<meta\b[^>]*>/gi)?.find(candidate =>
                /\bname\s*=\s*(['"])webquiz-data-version\1/i.test(candidate));
            const fresh = new DOMParser().parseFromString(tag || '', 'text/html');
            const version = fresh.querySelector('meta[name="webquiz-data-version"]')?.content;
            if (!/^[0-9a-f]{64}$/.test(version || '') || version === expected) return false;
            reloading = true;
            WQ.loaded = false;
            setAttemptControlsEnabled(false);
            setQuizStatus('webquiz_reloading');
            // Cache-bust the HTML, but never loop if a proxy keeps returning it.
            if (new URL(window.location.href).searchParams.get('webquiz-version') === version) {
                showQuizLoadError(new Error('The server returned an outdated quiz page'));
            } else {
                page.searchParams.set('webquiz-version', version);
                window.location.replace(page.href);
            }
            return true;
        } catch (error) {
            // Offline/version-check failures do not interrupt a loaded quiz.
            if (reloading) {
                showQuizLoadError(error);
                return true;
            }
            return false;
        } finally {
            pending = false;
        }
    };
    return {check, start() {
        void check();
        window.addEventListener('focus', () => { void check(); });
        window.addEventListener('pageshow', () => { void check(); });
        document.addEventListener('visibilitychange', () => { void check(); });
        setInterval(() => { void check(); }, 60000);
    }};
}

async function webQuizInit(questions, discussions, quizName, loadMessages = {}, specificationsUrl = null, specificationsKey = null) {
    Object.assign(Words, loadMessages);
    WQ.loaded = false;
    WQ.drafts = [];
    WQ.lastCheckedAnswers = [];
    setQuizStatus('webquiz_loading');
    initThemeMenu();
    WQ.storageKey = (window.location ? window.location.pathname + ':' : '') + quizName;
    connectScorm();
    // Support keyboard activation for navigation controls that retain their
    // original element types for existing theme and layout compatibility.
    document.addEventListener('keydown', event => {
        const control = event.target;
        if (event.key === 'Escape' && WQ.quizIndexMenu?.style.display === 'block') {
            event.preventDefault();
            toggleQuizIndexMenu();
            document.getElementById('quizzes-menu-icon')?.focus();
            return;
        }
        if (event.key === 'Escape' && drawerMenu() && WQ.sideMenuOpen) {
            toggleSideMenu();
            WQ.sideClosed.focus();
        }
        if (control.getAttribute('role') === 'button' &&
            (event.key === 'Enter' || event.key === ' ')) {
            event.preventDefault();
            if (control.getAttribute('aria-disabled') !== 'true') control.click();
        }
    });

    window.addEventListener('resize', positionQuizIndexMenu);
    window.addEventListener('pagehide', stopMathWorker);

    // callback for browser history events
    window.addEventListener('popstate', function(e) {
        // Ordinary in-page anchors do not select a different quiz question.
        if (e.state === null && window.location?.hash) return;
        if (!WQ.loaded || !WQ.started) return;
        if (gotoQuestionHelper(isQuestionNumber(e.state) ? e.state : firstQuestion())) {
            focusQuestion(WQ.currentQ);
            saveQuizData();
        }
    });

    WQ.quizName = quizName
    WQ.qTotal   = questions || 0;
    WQ.dTotal   = discussions || 0;
    setAttemptControlsEnabled(false);

    // remove question arrows when there are no questions
    if ( WQ.qTotal==0 ) {
        try { document.getElementById('arrows').style.display='none'; }
        catch(err){}
    }

    // set up arrays for tracking how many times the questions have been attempted
    var i;
    for (i = 0; i < WQ.qTotal+1; i++) {
        WQ.attempts[i] = 0;    // the number of times the question has been attempted
        WQ.correct[i] = false;     // whether or not the supplied answer is WQ.correct
        WQ.questionOrder[i] = i;   // will determine the order of the questions
        WQ.buttonOrder[i] = i;     // will determine the order of the buttons
    }

    // compute these only once
    WQ.sideMenu   = document.getElementById('side-menu');
    WQ.sideOpen   = document.getElementById('side-label-open');
    WQ.sideClosed = document.getElementById('side-label-closed');
    WQ.quizIndexMenu = document.getElementById("quiz-index-menu");
    showSideMenu()

    // make the drop down menu if WQ.quizIndex contains any entries
    if (WQ.quizIndex.length > 0 && WQ.quizIndexMenu) {
        createQuizIndexMenu();
    }

    const revision = WQ.scorm ? null : revisionMonitor(specificationsUrl);
    // Specifications are data rather than executable JavaScript, even though
    // their filename retains the .js extension for existing installations.
    try {
        // Only load the exact data file named by this page.
        const url = specificationsUrl || WQ.quizName + '/wq-' + WQ.quizName + '.js';
        await initialiseQuizData(await requestData(url, {cache: 'no-cache'}, 'text'), specificationsKey);
        setQuizStatus('webquiz_initialised');
        if (revision) revision.start();
        return true;
    } catch (error) {
        if (revision) {
            if (await revision.check()) return false;
            revision.start();
        }
        releaseSessionWriter();
        stopMathWorker();
        console.error('Unable to load quiz specifications:', error);
        showQuizLoadError(error);
        return false;
    }

}

// ----------------------------------------------------------------------
// Restores the state of the question markers from local storage
function sessionStorageOperation(operation, value) {
    if (WQ.readOnly && operation !== 'getItem') return null;
    try {
        return window[WQ.store][operation](WQ.storageKey, value);
    } catch (error) {
        if (!WQ.storageWarning) {
            console.warn('WebQuiz progress cannot be saved in this browser:', error);
            WQ.storageWarning = true;
            showStorageWarning();
        }
        return null;
    }
}

function showStorageWarning() {
    if (!WQ.started && (WQ.startPage || WQ.timeLimit > 0 || WQ.markingApi)) return;
    let warning = document.getElementById('quiz-storage-warning');
    if (!warning) {
        warning = document.createElement('div'); warning.id = 'quiz-storage-warning';
        warning.className = 'warning'; warning.setAttribute('role', 'alert');
        const text = document.createElement('p'); text.textContent = Words.storageUnavailable;
        warning.appendChild(text);
        const download = document.createElement('button'); download.type = 'button';
        download.className = 'input-button'; download.textContent = Words.downloadAnswers;
        download.onclick = downloadAnswers; warning.appendChild(download);
        (document.querySelector('.quiz-header') || document.body).appendChild(warning);
    }
}

function testStorage() {
    const key = WQ.storageKey + ':storage-check:' + newAttemptID();
    try {
        const storage = window[WQ.store];
        storage.setItem(key, key);
        if (storage.getItem(key) !== key) throw new Error('Storage did not retain the probe');
        storage.removeItem(key);
        return true;
    } catch (error) {
        if (!WQ.storageWarning) console.warn('WebQuiz storage is unavailable:', error);
        WQ.storageWarning = true;
        return false;
    }
}

function validateSession(session) {
    if (session.signature !== WQ.signature) throw new Error('Quiz specification changed');
    if (session.attemptID !== undefined && (typeof session.attemptID !== 'string' ||
        !/^[A-Za-z0-9._-]{8,128}$/.test(session.attemptID))) throw new Error('Invalid attempt identifier');
    for (const field of ['student', 'attempts', 'correct', 'buttonOrder', 'questionOrder']) {
        if (!Array.isArray(session[field])) throw new Error('Invalid saved ' + field);
    }
    const order = session.questionOrder.slice(1);
    if (order.length !== WQ.qTotal || new Set(order).size !== WQ.qTotal ||
        order.some((q, i) => !Number.isInteger(q) || q < 1 || q > WQ.qTotal ||
            session.buttonOrder[q] !== i + 1)) throw new Error('Invalid saved question order');
    if ((session.partOrder !== undefined || WQ.shuffleParts) && (!Array.isArray(session.partOrder) ||
        WQ.questions.slice(1).some((question, i) => {
            if (question.type === 'input') return false;
            const order = session.partOrder[i + 1];
            return !Array.isArray(order) || order.length !== question.choices ||
                new Set(order).size !== question.choices ||
                order.some((part, position) => !Number.isInteger(part) || part < 0 || part >= question.choices ||
                    (!WQ.shuffleParts && part !== position));
        }))) throw new Error('Invalid saved choice order');
    if (session.drafts !== undefined) {
        if (!Array.isArray(session.drafts)) throw new Error('Invalid saved drafts');
        for (let q=1; q<=WQ.qTotal; q++) {
            const answer=session.drafts[q], question=WQ.questions[q];
            if (answer === undefined || answer === null) continue;
            if (question.type === 'input' ? typeof answer !== 'string' :
                question.type === 'single' ? !Number.isInteger(answer) || answer < 0 || answer >= question.choices :
                !Array.isArray(answer) || new Set(answer).size !== answer.length ||
                    answer.some(i=>!Number.isInteger(i)||i<0||i>=question.choices)) throw new Error('Invalid saved draft');
        }
    }
    if (session.started && WQ.timeLimit > 0 && !session.finishingTime) throw new Error('Missing deadline');
    for (let q = 1; q <= WQ.qTotal; q++) {
        if (!Number.isInteger(session.attempts[q]) || session.attempts[q] < 0 ||
            typeof session.correct[q] !== 'boolean') throw new Error('Invalid saved grade');
        const answer = session.student[q], question = WQ.questions[q];
        if (answer === undefined || answer === null) continue;
        if ((question.type === 'input' && typeof answer !== 'string') ||
            (question.type === 'single' && (!Number.isInteger(answer) || answer < 0 || answer >= question.choices)) ||
            (question.type === 'multiple' && (!Array.isArray(answer) ||
                answer.some(i => !Number.isInteger(i) || i < 0 || i >= question.choices)))) {
            throw new Error('Invalid saved answer');
        }
    }
}

// One local-storage editor prevents stale tabs from replacing a whole attempt.
// Session storage is tab-scoped; an LMS manages its own attempt state.
function pauseSessionWriter() {
    WQ.readOnly = true;
    if (WQ.timerId !== null) clearTimeout(WQ.timerId);
    WQ.timerId = null;
    let notice = document.getElementById('quiz-writer-warning');
    if (!notice) {
        notice = document.createElement('div'); notice.id = 'quiz-writer-warning';
        notice.className = 'warning'; notice.setAttribute('role', 'alert');
        const text = document.createElement('p'); text.textContent = Words.anotherTab;
        notice.appendChild(text);
        const reload = document.createElement('button'); reload.type = 'button';
        reload.className = 'input-button'; reload.textContent = Words.reloadQuiz;
        reload.onclick = () => window.location.reload(); notice.appendChild(reload);
        const download = document.createElement('button'); download.type = 'button';
        download.className = 'input-button'; download.textContent = Words.downloadAnswers;
        download.onclick = downloadAnswers; notice.appendChild(download);
        (document.querySelector('.quiz-header') || document.body).appendChild(notice);
    }
    setAttemptControlsEnabled(WQ.started);
    for (const control of document.getElementById('starting-page')?.querySelectorAll('input') || []) control.disabled = true;
}

function releaseSessionWriter() {
    if (WQ.writerRelease) WQ.writerRelease();
    WQ.writerRelease = null;
    WQ.writerLocked = false;
}

async function protectSessionWriter() {
    if (WQ.store !== 'localStorage' || WQ.scorm || WQ.storageWarning) return;
    const locks = window.navigator?.locks;
    if (typeof locks?.request === 'function') {
        let decide;
        const ready = new Promise(resolve => { decide = resolve; });
        // Keep the lock for this document's lifetime, not just one save.
        Promise.resolve().then(() => locks.request('webquiz:' + WQ.storageKey,
            {ifAvailable: true}, async lock => {
                if (!lock) { decide(false); return; }
                WQ.writerLocked = true;
                await new Promise(release => { WQ.writerRelease = release; decide(true); });
            })).catch(() => { decide(null); }); // fall back if the browser denies locks
        if (await ready === false) pauseSessionWriter();
    }
    window.addEventListener('pagehide', releaseSessionWriter);
    window.addEventListener('pageshow', event => {
        // A BFCache page released its lock; reload restores and reacquires it.
        if (event.persisted) window.location.reload();
    });
    window.addEventListener('storage', event => {
        if (!WQ.writerLocked && event.key === WQ.storageKey && !WQ.storageWarning &&
                sessionStorageOperation('getItem') !== WQ.writerBase) pauseSessionWriter();
    });
}

async function initSession(timeLimit) {
    WQ.timeLimit = timeLimit;
    if (!testStorage()) {
        if (WQ.startPage || timeLimit > 0 || WQ.markingApi) throw new StorageUnavailable(Words.storageRequired);
        showStorageWarning();
    }
    await protectSessionWriter();
    WQ.quizTimer = document.getElementById('quiz-timer');
    const saved = sessionStorageOperation('getItem');
    WQ.writerBase = saved;
    let restored = false;
    if (saved !== null) {
        try {
            const session = decodeSessionData(saved);
            if (!session || typeof session !== 'object' || Array.isArray(session)) {
                throw new Error('Invalid quiz session');
            }
            if (session.finishingTime) {
                session.finishingTime = new Date(session.finishingTime);
                if (!Number.isFinite(session.finishingTime.getTime())) throw new Error('Invalid deadline');
            }
            validateSession(session);
            for (const field of sessionFields) {
                if (Object.prototype.hasOwnProperty.call(session, field)) WQ[field] = session[field];
            }
            WQ.completed = !!(WQ.completed || WQ.submitted);
            WQ.started = !!(WQ.started || WQ.studentID || WQ.finishingTime || WQ.completed);
            if (!isQuestionNumber(WQ.currentQ)) WQ.currentQ = 0;
            restored = true;
        } catch (error) {
            if (!WQ.readOnly) sessionStorageOperation('removeItem');
            WQ.writerBase = sessionStorageOperation('getItem');
        }
    }
    if (!WQ.attemptID) WQ.attemptID = newAttemptID();
    if (!restored && WQ.shuffleQuestions) shuffleQuestions();
    initialiseParts(restored);
    applyQuestionOrder();
    if (timeLimit > 0 && WQ.quizTimer) WQ.quizTimer.textContent = timeLimit + ':00';
    const narrow = () => window.matchMedia?.('(max-width: 700px)').matches || false;
    const adaptMenu = () => {
        if (!WQ.menuTouched) WQ.sideMenuOpen = WQ.defaultMenuOpen &&
            WQ.menuStyle !== 'drawer' && (WQ.menuStyle === 'sidebar' || !narrow());
        showSideMenu();
    };
    adaptMenu();
    window.matchMedia?.('(max-width: 700px)').addEventListener('change', adaptMenu);
    document.documentElement.dataset.webquizMenu = WQ.menuStyle;
    // Restore form controls before resuming an expired timer or retrying a POST.
    for (let q = 1; q <= WQ.qTotal; q++) {
        const form = document.forms['Q' + q + 'Form'];
        const question = WQ.questions[q];
        if (restored) {
            restoreStudentAnswer(q, q in WQ.drafts ? WQ.drafts[q] : WQ.student[q]);
            WQ.lastCheckedAnswers[q] = JSON.stringify(WQ.student[q]);
            updateQuestionMarker(buttonNumber(q), q);
        }
        form.addEventListener('input', () => captureDraft(q));
        form.addEventListener('change', () => {
            captureDraft(q);
            if (WQ.checkOn === 'change' && !WQ.externalMarking) checkAnswer(q);
        });
        form.addEventListener('click', event => {
            const target = event.target;
            if (target.closest?.('a,button,input,select,textarea,label,summary,[contenteditable]')) return;
            if (window.getSelection && !window.getSelection().isCollapsed) return;
            const text = target.closest?.('[id$="-label"]');
            const control = text && document.getElementById(text.id.slice(0,-6));
            if (control && !control.disabled) control.click();
        });
    }
    if (WQ.readOnly) pauseSessionWriter();
    if (!WQ.startPage && !WQ.started) {
        WQ.started = true;
        if (timeLimit > 0) WQ.finishingTime = new Date(Date.now() + timeLimit * 60000);
    }
    if (WQ.started) {
        // restartQuiz may submit an expired session; that path also works when
        // no timer DOM element has ever been cached in this page instance.
        const resumed = restartQuiz();
        saveQuizData();
        return resumed;
    }
    WQ.currentQ = 0;
    setAttemptControlsEnabled(false);
    // The LMS already knows who the student is.
    const name = WQ.scorm?.student && document.forms[0].elements[0];
    if (name) {
        name.value = WQ.scorm.student;
        name.closest('label').hidden = true;
    }
}

function buttonNumber(qnum) {
    return WQ.buttonOrder[qnum];
}

// Start the quiz -- called from the starting page.
// The `msg` says 'Please give your name before starting the quiz' in
// the language of the quiz
function startQuiz(msg) {
    if (!WQ.loaded || WQ.readOnly || WQ.started || WQ.completed) return false;
    if (!testStorage()) { showNotice(Words.storageRequired); return false; }
    const startingPage = document.forms[0];
    WQ.studentID = startingPage.elements[0].value.trim();
    if (!WQ.studentID) { showNotice(msg); return false; }
    const limit = responseLimits().characters;
    if (Array.from(WQ.studentID).length > limit) {
        showNotice(Words.answerTooLong.replace('{limit}', limit));
        return false;
    }
    WQ.started = true;
    if (WQ.timeLimit > 0) WQ.finishingTime = new Date(Date.now() + WQ.timeLimit * 60000);
    saveQuizData();
    restartQuiz();
    focusQuestion(WQ.currentQ);
    // Inline form handlers must receive false, not a Promise.
    return false;
}

function restartQuiz() {
    setAttemptControlsEnabled(true);
    const startingPage = document.getElementById('starting-page');
    if (startingPage) startingPage.style.display = 'none';
    const submit = document.getElementById('submit-button');
    if (submit) submit.style.display = 'inline';
    if (WQ.onePage) {
        for (let q = -WQ.dTotal; q <= WQ.qTotal; q++) {
            if (q !== 0) document.getElementById('question' + q).style.display = 'inline';
        }
        if (!WQ.currentQ) WQ.currentQ = firstQuestion();
        if (isQuestionNumber(WQ.currentQ)) showQuestion(WQ.currentQ > 0 ? buttonNumber(WQ.currentQ) : WQ.currentQ, WQ.currentQ);
    } else {
        gotoQuestionHelper(WQ.currentQ || firstQuestion());
    }
    if (isQuestionNumber(WQ.currentQ)) history.replaceState(WQ.currentQ, '', '');
    if (WQ.completed) {
        showCompletedFeedback();
        renderCompletion();
        if (WQ.markingApi && !WQ.submitted) return submitQuiz();
    } else {
        if (WQ.currentFeedbackTag) showFeedback(WQ.currentFeedbackTag);
        if (WQ.timeLimit > 0) return updateQuizTimer();
    }
}

function updateQuizTimer() {
    if (WQ.timerId !== null) clearTimeout(WQ.timerId);
    WQ.timerId = null;
    if (WQ.readOnly || !WQ.started || WQ.completed || !WQ.finishingTime) return;
    const remaining = WQ.finishingTime - new Date();
    if (remaining <= 0) return submitQuiz();
    const seconds = String(Math.floor(remaining / 1000) % 60).padStart(2, '0');
    const minutes = String(Math.floor(remaining / 60000) % 60).padStart(2, '0');
    const hours = Math.floor(remaining / 3600000);
    if (WQ.quizTimer) WQ.quizTimer.textContent = (hours > 0 ? hours + ':' : '') + minutes + ':' + seconds;
    WQ.timerId = setTimeout(updateQuizTimer, 1000);
}

function renderCompletion() {
    if (WQ.timerId !== null) clearTimeout(WQ.timerId);
    WQ.timerId = null;
    if (WQ.quizTimer) WQ.quizTimer.textContent = '0:00';
    let score = 0;
    for (let q = 1; q <= WQ.qTotal; q++) {
        if (WQ.correct[q]) score++;
        updateQuestionMarker(buttonNumber(q), q);
        const form = document.forms['Q' + q + 'Form'];
        for (const control of form.elements) {
            if (!['button', 'submit'].includes(control.type) || control.name === 'answer') control.disabled = true;
        }
    }
    let result = document.getElementById('quiz-result');
    if (!result) {
        result = document.createElement('p');
        result.id = 'quiz-result';
        result.setAttribute('role', 'status');
        (document.querySelector('.quiz-header') || document.body).appendChild(result);
    }
    result.textContent = WQ.externalMarking
        ? (WQ.submitted ? Words.responsesSaved : Words.responsesReady)
        : Words.quizComplete.replace('{score}', score).replace('{total}', WQ.qTotal);
    updateStartAgain();
    const container = document.getElementById('quiz-timer-submit');
    if (container) container.style.display = !WQ.markingApi || WQ.submitted ? 'none' : 'flex';
    const submit = document.getElementById('submit-button');
    if (submit) {
        submit.style.display = WQ.markingApi && !WQ.submitted ? 'inline' : 'none';
        for (const control of submit.querySelectorAll('input')) control.disabled = WQ.readOnly || !!WQ.submitting;
    }
}

function finishQuiz(prepared) {
    if (WQ.readOnly) return false;
    if (!WQ.completed) {
        const expired = prepared.expired;
        if (WQ.externalMarking) {
            if (!expired) for (let q = 1; q <= WQ.qTotal; q++) WQ.student[q] = prepared.answers[q];
        } else {
            for (let q = 1; q <= WQ.qTotal; q++) if (prepared.grades[q]) recordGrade(q, prepared.grades[q]);
        }
        if (expired) for (let q = 1; q <= WQ.qTotal; q++) restoreStudentAnswer(q);
        WQ.completed = true;
        showCompletedFeedback();
        saveQuizData();
    }
    renderCompletion();
    return true;
}

// save data for the current quiz and student to localStorage
function saveQuizData() {
    if (WQ.readOnly) return;
    if (WQ.store === 'localStorage' && !WQ.scorm && !WQ.writerLocked && !WQ.storageWarning &&
            sessionStorageOperation('getItem') !== WQ.writerBase) {
        pauseSessionWriter();
        return;
    }
    const session = {};
    for (const field of sessionFields) session[field] = WQ[field];
    updateProgress();
    session.signature = WQ.signature;
    const data = encodeSessionData(session);
    sessionStorageOperation('setItem', data);
    WQ.writerBase = data;
    saveScormProgress(data);
}

function responseLimits() {
    const read = (name, fallback) => {
        const text = document.querySelector('meta[name="' + name + '"]')?.content;
        const value = Number(text);
        return Number.isSafeInteger(value) && value > 0 ? value : fallback;
    };
    return {characters: read('webquiz-max-answer-chars', 65536),
        bytes: read('webquiz-max-request-bytes', 1048576)};
}

function submissionPayload(answers, grades = []) {
    const headers = ['Student'], values = [WQ.studentID || ''];
    let total = 0;
    for (let q = 1; q <= WQ.qTotal; q++) {
        const mark = (WQ.completed ? WQ.correct[q] : grades[q]?.correct) ? 1 : 0;
        headers.push('Q' + q); values.push(mark); total += mark;
    }
    headers.push('Total'); values.push(total);
    return WQ.externalMarking
        ? {mode: 'grade', quiz: WQ.quizName, ID: WQ.studentID || '',
           attempt_id: WQ.attemptID, quiz_version: WQ.quizVersion,
           answers: Array.from({length: WQ.qTotal}, (_, q) => answers[q + 1] ?? null)}
        : {mode: 'store', quiz: WQ.quizName, ID: WQ.studentID || '', attempt_id: WQ.attemptID,
           ...(WQ.quizVersion ? {quiz_version: WQ.quizVersion} : {}),
           columns: headers, values, headers: headers.join(', '), results: values.join(', ')};
}

// Prepare the exact request before committing completion or disabling inputs.
function prepareSubmission() {
    const expired = WQ.finishingTime && Date.now() >= WQ.finishingTime.getTime();
    const answers = [], grades = [], pending = [], limits = responseLimits();
    const revisions = WQ.answerRevisions.slice(), attempt = WQ.attemptID, completed = WQ.completed;
    let gradingError = null;
    if (Array.from(WQ.studentID || '').length > limits.characters) {
        showNotice(Words.answerTooLong.replace('{limit}', limits.characters));
        return null;
    }
    try {
        for (let q = 1; q <= WQ.qTotal; q++) {
            answers[q] = WQ.completed || expired ? WQ.student[q] : readStudentAnswer(q);
            if (typeof answers[q] === 'string' && Array.from(answers[q]).length > limits.characters) {
                showNotice(Words.answerTooLong.replace('{limit}', limits.characters), q);
                return null;
            }
            if (!WQ.externalMarking && !WQ.completed) {
                const grade = gradeQuestion(q, expired);
                if (isPromise(grade)) pending.push(grade.then(result => { grades[q] = result; }).catch(error => { gradingError = error; }));
                else grades[q] = grade;
            }
        }
    } catch (error) { reportGradingFailure(error); return null; }
    const prepared = () => {
        if (gradingError) { reportGradingFailure(gradingError); return null; }
        const payload = submissionPayload(answers, grades);
        if (WQ.markingApi && new TextEncoder().encode(JSON.stringify(payload)).length > limits.bytes) {
            showNotice(Words.responsesTooLarge);
            return null;
        }
        const notice = document.getElementById('quiz-notice');
        if (notice) notice.hidden = true;
        return {answers, grades, payload, expired, revisions, attempt, completed};
    };
    return pending.length ? Promise.all(pending).then(prepared).catch(error => {
        reportGradingFailure(error); return null;
    }) : prepared();
}

function submissionSnapshotCurrent(prepared) {
    if (!WQ.loaded || WQ.readOnly || WQ.attemptID !== prepared.attempt || WQ.completed !== prepared.completed) return false;
    for (let q = 1; q <= WQ.qTotal; q++) {
        const current = prepared.expired || WQ.completed ? WQ.student[q] : readStudentAnswer(q);
        if (JSON.stringify(current) !== JSON.stringify(prepared.answers[q])) return false;
        if (!prepared.expired && !WQ.completed && (WQ.answerRevisions[q] || 0) !== (prepared.revisions[q] || 0)) return false;
    }
    return true;
}

function submitQuiz(msg='') {
    if (WQ.submitting) return WQ.submitting;
    if (!WQ.loaded || WQ.readOnly || !WQ.started || WQ.submitted) return Promise.resolve(false);
    if (!WQ.completed && msg && WQ.finishingTime && (WQ.finishingTime - new Date()) / 60000 > 2 && !confirm(msg)) return Promise.resolve(false);
    const preparation = prepareSubmission();
    let retryExpired = false;
    const commit = prepared => {
        if (!prepared) return false;
        if (!submissionSnapshotCurrent(prepared)) {
            retryExpired = !WQ.completed && WQ.finishingTime && Date.now() >= WQ.finishingTime.getTime();
            return false;
        }
        if (!finishQuiz(prepared)) return false;
        if (!WQ.markingApi) return reportScorm();
        const data = {method: 'POST', headers: {'Accept': 'application/json', 'Content-Type': 'application/json'},
            body: JSON.stringify(prepared.payload)};
        return requestData(WQ.markingApi, data, 'json').then(receipt => {
            if (!receipt || receipt.status !== 'success') throw new Error(Words.markingFailed);
            WQ.submitted = true;
            submissionNotice(null); saveQuizData(); return true;
        }).catch(error => {
            console.error('Request failed: ' + error.message);
            submissionNotice(Words.submissionFailed); return false;
        });
    };
    const result = isPromise(preparation) ? preparation.then(commit) : commit(preparation);
    if (!isPromise(result)) return Promise.resolve(result);
    WQ.submitting = result.finally(() => {
        WQ.submitting = null;
        if (WQ.completed) renderCompletion();
        else {
            const submit = document.getElementById('submit-button');
            for (const control of submit?.querySelectorAll('input') || []) control.disabled = WQ.readOnly;
            if (retryExpired && !WQ.readOnly) void submitQuiz();
        }
    });
    if (WQ.completed) renderCompletion();
    else {
        const submit = document.getElementById('submit-button');
        for (const control of submit?.querySelectorAll('input') || []) control.disabled = true;
    }
    return WQ.submitting;
}


    async function initialiseQuizData(text, encodedKey) {
        const data = text.trim();
        const {specifications, plaintext} = await readQuizSpecifications(data, encodedKey);
        // A changed quiz must not reuse grades, controls or deadlines from
        // a previous specification stored under the same page URL.
        let signature = 2166136261;
        for (let index = 0; index < plaintext.length; index++) {
            signature = Math.imul(signature ^ plaintext.charCodeAt(index), 16777619);
        }
        WQ.signature = String(signature >>> 0);
        Object.assign(WQ, specifications);
        WQ.defaultMenuOpen = specifications.sideMenuOpen !== false;
        Object.assign(Words, specifications.words);
        const mode = specifications.markingMode;
        if (!['store', 'grade'].includes(mode)) throw new Error('Invalid marking mode');
        WQ.markingMode = mode;
        WQ.externalMarking = mode === 'grade';
        if (WQ.externalMarking) {
            if (!WQ.markingApi || !/^[0-9a-f]{64}$/.test(WQ.quizVersion || '')) {
                throw new Error('Grade mode requires a marking endpoint and quiz version');
            }
            WQ.feedback = false;
            WQ.startPage = true;
        }
        await requireGradingDependencies();
        WQ.loaded = true;
        for (const control of document.getElementById('starting-page')?.querySelectorAll('[data-webquiz-pending]') || []) {
            control.disabled = false;
        }
        return initSession(specifications.timeLimit);
    }

    // New external quizzes must fail clearly when served an older runtime.
    webQuizInit.externalMarkingVersion = 1;
    webQuizInit.markingModeVersion = 2; // UTF-8 JSON submissions
    webQuizInit.startPageVersion = 1;
    webQuizInit.encryptionVersion = 1;
    webQuizInit.revisionVersion = 2;
    webQuizInit.interfaceVersion = 2;
    webQuizInit.mathWorkerVersion = 1;

    // Existing HTML uses these handlers by name. None returns quiz state.
    Object.assign(window, {
        webQuizInit, webQuizWhenIdle, toggleQuizIndexMenu, toggleSideMenu, gotoQuestion, gotoSourceQuestion,
        nextQuestion, checkAnswer, submitAnswer, downloadAnswers, startQuiz, submitQuiz,
    });

    return Object.freeze({
        setQuestionOrder,
        set quizIndex(index) {
            WQ.quizIndex = index;
            if (WQ.quizIndexMenu && index.length > 0) createQuizIndexMenu();
        },
    });
})();
