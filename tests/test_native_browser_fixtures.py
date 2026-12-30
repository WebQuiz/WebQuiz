"""Validate native-browser fixture XML and public start/completion contracts."""
import ast
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tests/browser_platforms.py'
sys.path[:0] = [str(ROOT / 'webquiz'), str(ROOT)]
import webquiz_xml

SPEC = importlib.util.spec_from_file_location('native_fixture_settings', ROOT / 'webquiz/webquiz.py')
CLI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CLI)


def fixture_xml():
    tree = ast.parse(SOURCE.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == 'QUESTIONS' for target in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError('Native-browser questions are missing')


def parsed_fixture():
    return webquiz_xml.ReadWebQuizXmlFile(io.StringIO('<webquiz><title>Fixture</title>' + fixture_xml() + '</webquiz>'),
                                        CLI.WebQuizSettings(load_personal=False))


NODE = r'''const fs=require('node:fs'),vm=require('node:vm');
const input=JSON.parse(fs.readFileSync(0,'utf8'));
let completed=input.completed;
const submitQuiz=async()=>{if(input.reject)throw new Error('Completion rejected');completed=true;return true;};
const context=vm.createContext({window:{submitQuiz},submitQuiz,WQ:Object.freeze({}),Promise,
  document:{activeElement:{id:input.focus},getElementById:id=>({classList:{contains:name=>id==='button3'&&name==='star'&&input.marked}})},setTimeout,clearTimeout});
const operation=vm.runInContext('(function(){'+input.script+'})',context);
(async()=>{
 let value;
 if(input.async){
  value=await new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(new Error('Browser callback did not finish')),1000);
   try{operation(...input.arguments,result=>{clearTimeout(timer);resolve(result);});}
   catch(error){clearTimeout(timer);reject(error);}
  });
 }else value=operation(...input.arguments);
 process.stdout.write(JSON.stringify({value,completed}));
})().catch(error=>{console.error(error);process.exitCode=1;});'''


class Driver:
    def __init__(self, first):
        self.first, self.focus, self.identifier = first, '', ''
        self.completed, self.reject = False, False
    def script(self, source, arguments, asynchronous):
        payload = {'script': source, 'arguments': arguments, 'async': asynchronous,
                   'focus': self.focus, 'completed': self.completed, 'reject': self.reject,
                   'marked': getattr(self, 'marked', False)}
        result = subprocess.run(['node', '-e', NODE], input=json.dumps(payload),
            encoding='utf-8', capture_output=True, timeout=5)
        if result.returncode:
            raise AssertionError(result.stderr)
        data = json.loads(result.stdout)
        self.completed = data['completed']
        return data.get('value')
    def execute_script(self, source, *arguments):
        return self.script(source, arguments, False)
    def execute_async_script(self, source, *arguments):
        return self.script(source, arguments, True)
    def find_element(self, by, value):
        if value == '#starting-page input[type=text]':
            return SimpleNamespace(send_keys=lambda text: setattr(self, 'identifier', text))
        if value == '#starting-page input[type=submit]':
            def enter(key):
                if key != 'ENTER' or not self.identifier:
                    raise AssertionError('A keyboard start needs an identifier and Enter')
                self.focus = self.first
            return SimpleNamespace(send_keys=enter)
        if value == 'quiz-result':
            return SimpleNamespace(is_displayed=lambda: self.completed,
                get_attribute=lambda name: 'status' if name == 'role' else None,
                text='Quiz completed' if self.completed else '')
        raise AssertionError('Unexpected fixture element: ' + value)


class NativeFixtureTests(unittest.TestCase):
    def helpers(self):
        tree = ast.parse(SOURCE.read_text())
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name in ('start_quiz', 'complete_quiz', 'open_side_menu', 'install_pointer_trace', 'native_click', 'native_controls', 'answer_choice', 'failure_diagnostics')]
        self.assertEqual({node.name for node in functions},
                         {'start_quiz', 'complete_quiz', 'open_side_menu', 'install_pointer_trace', 'native_click', 'native_controls', 'answer_choice', 'failure_diagnostics'})
        scope = {'By': SimpleNamespace(CSS_SELECTOR='css', ID='id'), 'Keys': SimpleNamespace(ENTER='ENTER'), 'json': json,
                 'WebDriverWait': lambda driver, seconds: self.polling_wait(driver)}
        exec(compile(ast.Module(body=functions, type_ignores=[]), str(SOURCE), 'exec'), scope)
        return scope

    @staticmethod
    def polling_wait(driver):
        def until(predicate, message=''):
            for _ in range(3):
                value = predicate(driver)
                if value:
                    return value
            raise AssertionError(message)
        return SimpleNamespace(until=until)

    def test_questions_are_valid_xml_with_complete_choice_symbols(self):
        quiz = parsed_fixture()
        self.assertEqual([question.type for question in quiz.question_list], ['input', 'input', 'single'])
        self.assertEqual([item.symbol for item in quiz.question_list[-1].items], ['A', 'B'])
        self.assertEqual(len(quiz.discussion_list), 0)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is needed for the public browser-script contract')
    def test_start_and_completion_use_actual_fixture_focus_and_public_api(self):
        quiz = parsed_fixture()
        first = 'question-1' if quiz.discussion_list else 'question1'
        driver = Driver(first)
        def until(predicate):
            result = predicate(driver)
            self.assertTrue(result, 'Start/completion did not satisfy the public DOM contract')
            return result
        wait = SimpleNamespace(until=until)
        helpers = self.helpers()
        helpers['start_quiz'](driver, wait)
        self.assertEqual(driver.focus, first)
        helpers['complete_quiz'](driver, wait)
        self.assertTrue(driver.completed)
        # The VM intentionally exposes no private finishQuiz or WQ.completed.
        driver.reject = True
        with self.assertRaises(AssertionError):
            helpers['complete_quiz'](driver, wait)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is needed for the public browser-script contract')
    def test_native_choice_waits_for_selection_before_pressing_check(self):
        # Model a native click whose selected state is not visible on the first
        # poll. The check action must not run early or force the checked state.
        class ChoiceDriver(Driver):
            def __init__(self, selects=True, marks=True):
                super().__init__('question1')
                self.selects, self.marks = selects, marks
                self.clicked = self.checked = self.marked = False
                self.polls = self.check_clicks = 0
                self.current_window_handle = 'native-window'
                self.switch_to = SimpleNamespace(window=lambda handle: None)
            def execute_async_script(self, source, *arguments):
                return True
            def execute_script(self, source, *arguments):
                if arguments:
                    return {'ready': True}
                return super().execute_script(source, *arguments)
            def find_element(self, by, value):
                if value == 'Q3option0':
                    def click():
                        self.clicked = True
                    def is_selected():
                        self.polls += 1
                        self.checked = self.selects and self.clicked and self.polls > 1
                        return self.checked
                    return SimpleNamespace(click=click, is_selected=is_selected)
                if value == '#Q3Form input[name=answer]':
                    def check():
                        if not self.checked:
                            raise AssertionError('Checking before native selection was observed')
                        self.check_clicks += 1
                        self.marked = self.marks
                    return SimpleNamespace(click=check)
                return super().find_element(by, value)
        helper = self.helpers()['answer_choice']
        driver = ChoiceDriver()
        helper(driver, self.polling_wait(driver))
        self.assertTrue(driver.marked)
        self.assertEqual(driver.check_clicks, 1)
        self.assertGreaterEqual(driver.polls, 2)
        missing_selection = ChoiceDriver(selects=False)
        with self.assertRaisesRegex(AssertionError, 'native radio click'):
            helper(missing_selection, self.polling_wait(missing_selection))
        self.assertEqual(missing_selection.check_clicks, 0)
        failed_mark = ChoiceDriver(marks=False)
        with self.assertRaisesRegex(AssertionError, 'not marked correct'):
            helper(failed_mark, self.polling_wait(failed_mark))
        self.assertEqual(failed_mark.check_clicks, 1)

    def test_native_pointer_waits_for_paint_and_unobscured_hit_target(self):
        class PointerDriver:
            current_window_handle = 'native-window'
            def __init__(self, painted=True, ready_after=2):
                self.events, self.painted, self.ready_after = [], painted, ready_after
                self.polls = 0
                self.switch_to = SimpleNamespace(window=lambda handle: self.events.append(('window', handle)))
            def find_element(self, by, value):
                return SimpleNamespace(click=lambda: self.events.append(('native-click', value)))
            def execute_async_script(self, source, *arguments):
                self.events.append(('paint',))
                return self.painted
            def execute_script(self, source, *arguments):
                self.polls += 1
                self.events.append(('hit-test', self.polls))
                return {'ready': self.polls >= self.ready_after, 'hit': {'id': 'target'}}
        native_click = self.helpers()['native_click']
        driver, progress = PointerDriver(), {}
        native_click(driver, self.polling_wait(driver), 'id', 'target', progress)
        self.assertEqual(driver.events,
            [('window', 'native-window'), ('paint',), ('hit-test', 1), ('hit-test', 2), ('native-click', 'target')])
        self.assertEqual(progress['pointerTarget'], {'by': 'id', 'value': 'target'})
        self.assertTrue(progress['pointerReadiness']['ready'])
        unpainted = PointerDriver(painted=False)
        with self.assertRaisesRegex(AssertionError, 'animation frames'):
            native_click(unpainted, self.polling_wait(unpainted), 'id', 'target')
        self.assertFalse(any(event[0] == 'native-click' for event in unpainted.events))
        blocked = PointerDriver(ready_after=100)
        with self.assertRaisesRegex(AssertionError, 'obscured'):
            native_click(blocked, self.polling_wait(blocked), 'id', 'target')
        self.assertFalse(any(event[0] == 'native-click' for event in blocked.events))

    def test_closed_side_menu_uses_the_native_pointer_helper(self):
        clicked = []
        scope = self.helpers()
        scope['native_click'] = lambda driver, wait, by, value, progress: clicked.append((by, value, progress))
        driver = SimpleNamespace(find_element=lambda by, value: SimpleNamespace(is_displayed=lambda: False))
        progress = {'phase': 'reader settings'}
        scope['open_side_menu'](driver, object(), progress)
        self.assertEqual(clicked, [('id', 'side-label-closed', progress)])
        driver.find_element = lambda by, value: SimpleNamespace(is_displayed=lambda: True)
        scope['open_side_menu'](driver, object(), progress)
        self.assertEqual(len(clicked), 1)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is needed for the native event trace')
    def test_quiz_event_trace_records_native_selection_and_stays_bounded(self):
        scripts = []
        self.helpers()['install_pointer_trace'](SimpleNamespace(execute_script=scripts.append))
        harness = r'''const vm=require('node:vm');
const source=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const listeners={},document={activeElement:{id:'question3'},addEventListener:(type,listener)=>listeners[type]=listener};
const window={},context=vm.createContext({window,document});
vm.runInContext(source,context);
for(let i=0;i<205;i++)listeners.input({type:'input',target:{id:'Q3option0',tagName:'INPUT',checked:true},isTrusted:true});
process.stdout.write(JSON.stringify(window.nativePointerEvents));'''
        result = subprocess.run(['node', '-e', harness], input=json.dumps(scripts[0]),
            text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        events = json.loads(result.stdout)
        self.assertEqual(len(events), 200)
        self.assertTrue(events[-1]['checked'])
        self.assertTrue(events[-1]['trusted'])
        self.assertEqual(events[-1]['activeElement'], 'question3')

    def test_independent_native_probe_requires_radio_and_button_clicks(self):
        class NativeDriver:
            current_window_handle = 'native-window'
            switch_to = SimpleNamespace(window=lambda handle: None)
            def __init__(self):
                self.checked = self.observed = False
                self.clicks = []
            def get(self, url):
                self.url = url
            def execute_async_script(self, source, *arguments):
                return True
            def execute_script(self, source, *arguments):
                return {'ready': True}
            def find_element(self, by, value):
                def click():
                    self.clicks.append(value)
                    if value == 'native-radio':
                        self.checked = True
                    elif value == 'native-button':
                        self.observed = self.checked
                    else:
                        raise AssertionError('Unexpected native element: ' + value)
                return SimpleNamespace(click=click, is_selected=lambda: self.checked,
                    get_attribute=lambda name: str(self.observed).lower())
        driver = NativeDriver()
        result = self.helpers()['native_controls'](driver, 'http://fixture', {})
        self.assertEqual(result, {'radio': True, 'button': True})
        self.assertEqual(driver.url, 'http://fixture/native-controls.html')
        self.assertEqual(driver.clicks, ['native-radio', 'native-button'])
        tree = ast.parse(SOURCE.read_text())
        source = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == 'NATIVE_CONTROLS' for target in node.targets)).decode()
        self.assertIn('id="native-radio" type="radio"', source)
        self.assertIn('id="native-button" type="button"', source)
        self.assertNotIn('<script src=', source)
        self.assertNotIn('webQuizInit', source)

    def test_failure_diagnostics_preserve_phase_state_and_screenshot(self):
        class FailedDriver:
            def save_screenshot(self, name):
                Path(name).write_bytes(b'fixture screenshot')
                return True
            def execute_script(self, source, *arguments):
                return {'status': 'webquiz_initialised', 'question3': {'controls': [{'checked': False}]}}
            def get_window_rect(self):
                return {'x': 0, 'y': 0, 'width': 1200, 'height': 900}
            current_window_handle = 'native-window'
            def get_log(self, name):
                raise RuntimeError('Browser logging is unsupported')
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            details = self.helpers()['failure_diagnostics'](FailedDriver(), output,
                {'fixture': 'darkblue', 'phase': 'select and check Q3'}, TimeoutError('No native selection'))
            self.assertEqual(details['fixture'], 'darkblue')
            self.assertEqual(details['phase'], 'select and check Q3')
            self.assertEqual(details['errorType'], 'TimeoutError')
            self.assertFalse(details['state']['question3']['controls'][0]['checked'])
            self.assertTrue(Path(details['screenshot']).is_file())
            self.assertIn('unsupported', details['browserLogError'])
            self.assertEqual(json.loads((output / 'darkblue-failure.json').read_text()), details)

    def test_failure_diagnostics_do_not_replace_original_error_when_browser_is_gone(self):
        class GoneDriver:
            def __getattr__(self, name):
                def unavailable(*arguments):
                    raise RuntimeError('Browser disconnected')
                return unavailable
        with tempfile.TemporaryDirectory() as temporary:
            details = self.helpers()['failure_diagnostics'](GoneDriver(), Path(temporary),
                {'fixture': 'darkblue', 'phase': 'select and check Q3'}, TimeoutError('Original timeout'))
        self.assertEqual(details['error'], 'Original timeout')
        for key in ('screenshotError', 'stateError', 'windowError', 'browserLogError'):
            self.assertEqual(details[key], 'Browser disconnected')


if __name__ == '__main__':
    unittest.main()
