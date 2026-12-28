"""Validate native-browser fixture XML and public start/completion contracts."""
import ast
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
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
  document:{activeElement:{id:input.focus}},setTimeout,clearTimeout});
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
                   'focus': self.focus, 'completed': self.completed, 'reject': self.reject}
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
                     and node.name in ('start_quiz', 'complete_quiz')]
        self.assertEqual({node.name for node in functions}, {'start_quiz', 'complete_quiz'})
        scope = {'By': SimpleNamespace(CSS_SELECTOR='css', ID='id'), 'Keys': SimpleNamespace(ENTER='ENTER')}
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


if __name__ == '__main__':
    unittest.main()
