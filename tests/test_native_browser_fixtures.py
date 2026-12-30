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
                     and node.name in ('start_quiz', 'complete_quiz', 'answer_choice', 'failure_diagnostics')]
        self.assertEqual({node.name for node in functions},
                         {'start_quiz', 'complete_quiz', 'answer_choice', 'failure_diagnostics'})
        scope = {'By': SimpleNamespace(CSS_SELECTOR='css', ID='id'), 'Keys': SimpleNamespace(ENTER='ENTER'), 'json': json}
        exec(compile(ast.Module(body=functions, type_ignores=[]), str(SOURCE), 'exec'), scope)
        return scope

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
        def wait_for(driver):
            def until(predicate, message=''):
                for _ in range(3):
                    value = predicate(driver)
                    if value:
                        return value
                raise AssertionError(message)
            return SimpleNamespace(until=until)
        helper = self.helpers()['answer_choice']
        driver = ChoiceDriver()
        helper(driver, wait_for(driver))
        self.assertTrue(driver.marked)
        self.assertEqual(driver.check_clicks, 1)
        self.assertGreaterEqual(driver.polls, 2)
        missing_selection = ChoiceDriver(selects=False)
        with self.assertRaisesRegex(AssertionError, 'native radio click'):
            helper(missing_selection, wait_for(missing_selection))
        self.assertEqual(missing_selection.check_clicks, 0)
        failed_mark = ChoiceDriver(marks=False)
        with self.assertRaisesRegex(AssertionError, 'not marked correct'):
            helper(failed_mark, wait_for(failed_mark))
        self.assertEqual(failed_mark.check_clicks, 1)

    def test_failure_diagnostics_preserve_phase_state_and_screenshot(self):
        class FailedDriver:
            def save_screenshot(self, name):
                Path(name).write_bytes(b'fixture screenshot')
                return True
            def execute_script(self, source):
                return {'status': 'webquiz_initialised', 'question3': {'controls': [{'checked': False}]}}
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
        for key in ('screenshotError', 'stateError', 'browserLogError'):
            self.assertEqual(details[key], 'Browser disconnected')


if __name__ == '__main__':
    unittest.main()
