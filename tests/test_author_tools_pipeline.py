"""Exact public snapshots, resource collection and quiet watched rebuilds."""
from contextlib import chdir, redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'webquiz'), str(ROOT)]
import webquiz_author as author
import webquiz_layout as layout
import webquiz_makequiz as make
import webquiz_resources as resources
from webquiz_util import MetaData

SPEC = importlib.util.spec_from_file_location('pipeline_settings_cli', ROOT / 'webquiz/webquiz.py')
CLI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CLI)
PLAIN = ('<webquiz><title>Original</title><question><text>A word?</text>'
         '<answer comparison="string" prompt="true"><text>yes</text></answer>'
         '</question></webquiz>')
INDEX = PLAIN.replace('<question>', '<quizindex><index_item url="other.html" prompt="true">'
                      'Other quiz</index_item></quizindex><question>')
FEEDBACK = PLAIN.replace('</question>', '<when type="right"><![CDATA['
                        '<img src="feedback.svg" alt="Feedback diagram">]]></when></question>')


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-pipeline-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.directory = chdir(self.root)
        self.directory.__enter__()
        self.addCleanup(self.directory.__exit__, None, None, None)

    def build(self, xml=None):
        source = Path('quiz.xml').absolute()
        if xml is not None or not source.exists():
            source.write_text(xml or PLAIN, encoding='utf-8')
        options = SimpleNamespace(write_web_page=layout.write_web_page,
                                  talk=lambda message: None, debugging=False)
        with patch.object(make.webquiz_util, 'kpsewhich', side_effect=lambda name: str(ROOT / 'latex' / name)):
            result = make.MakeWebQuiz('quiz', 'quiz.xml', options,
                                     CLI.WebQuizSettings(load_personal=False), MetaData(ROOT / 'latex/webquiz.ini'))
        result.source_path = source
        result.invocation_directory = Path.cwd()
        result.preview_snapshot = author.preview_files
        return result

    def manifest(self, build):
        return author.public_manifest_path(build.html_path)

    def test_feedback_only_images_survive_refresh_and_new_content_hashes(self):
        Path('feedback.svg').write_text('<svg><text>First feedback</text></svg>')
        first = self.build(FEEDBACK)
        initial = author.public_files(first, preview_assets=True)
        self.assertEqual(author.preview_files(first), initial)
        old_images = {name for name in initial if '/image-' in name}
        self.assertTrue(old_images)
        self.assertFalse(any(name in initial['quiz.html'].decode() for name in old_images))
        Path('feedback.svg').write_text('<svg><text>Updated feedback</text></svg>')
        second = self.build()
        expected = author.public_files(second, preview_assets=True)
        refreshed = author.preview_files(first)
        self.assertEqual(refreshed, expected)
        self.assertTrue(old_images.isdisjoint(refreshed))
        self.assertTrue(all(Path(name).is_file() for name in old_images))
        self.assertTrue({name for name in refreshed if '/image-' in name})

    def test_refresh_retains_custom_styles_and_transitive_resources_only(self):
        Path('nested pixel.png').write_bytes(b'Pixel resource')
        Path('feedback.svg').write_text('<svg><image href="nested pixel.png"/></svg>')
        Path('custom background.svg').write_text('<svg/>')
        Path('quiz.css').write_text('div {background:url("custom background.svg")}')
        build = self.build(FEEDBACK)
        Path('unrelated.js').write_text('Unrelated author file')
        Path('private.json').write_text('{"private":true}')
        initial = author.public_files(build, preview_assets=True)
        refreshed = author.preview_files(build)
        self.assertEqual(refreshed, initial)
        self.assertIn('quiz/quiz.css', refreshed)
        self.assertTrue(any(name.endswith('.png') for name in refreshed))
        self.assertNotIn('unrelated.js', refreshed)
        self.assertNotIn('private.json', refreshed)

    def test_manifest_is_not_exported_and_never_lists_private_outputs(self):
        build = self.build(PLAIN.replace('<webquiz>', '<webquiz marking_mode="grade" marking_api="/mark">'))
        manifest = self.manifest(build)
        declared = json.loads(manifest.read_text())['files']
        self.assertNotIn(manifest, build.public_outputs)
        self.assertTrue(all(not name.startswith('.') and not name.endswith('.json') for name in declared))
        self.assertTrue(set(declared).isdisjoint(str(path) for path in build.private_outputs))
        self.assertFalse(any(path.suffix == '.json' for path in Path('.').glob('quiz/*')))
        self.assertFalse(any(author.PUBLIC_MANIFEST in name for name in author.public_files(build)))
        browser_build = self.build(PLAIN)
        self.assertFalse(any(author.PUBLIC_MANIFEST in name for name in author.scorm_files(browser_build)))

    def test_manifest_rejects_non_public_paths_and_external_symlinks(self):
        build = self.build()
        path = self.manifest(build)
        original = path.read_bytes()
        for name in ('../outside.js', '/outside.js', 'quiz/.private.js', 'quiz/answers.json', 'quiz\\outside.js'):
            with self.subTest(name=name):
                data = json.loads(original)
                data['files'][name] = hashlib.sha256(b'private').hexdigest()
                path.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, '[Nn]on-public'):
                    author.preview_files(build)
        path.write_bytes(original)
        with tempfile.TemporaryDirectory(prefix='webquiz-outside-') as temporary:
            outside = Path(temporary) / 'outside.js'
            outside.write_bytes(b'private')
            link = Path('quiz/external.js')
            try:
                link.symlink_to(outside)
            except OSError:
                self.skipTest('symlinks unavailable')
            data = json.loads(original)
            data['files']['quiz/external.js'] = hashlib.sha256(outside.read_bytes()).hexdigest()
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, '[Nn]on-public'):
                author.preview_files(build)

    def test_manifest_requires_matching_page_data_and_resource_bytes(self):
        Path('feedback.svg').write_text('<svg>Feedback</svg>')
        build = self.build(FEEDBACK)
        path = self.manifest(build)
        original = path.read_bytes()
        for change in ('missing-page', 'missing-data', 'page-hash', 'bad-schema'):
            with self.subTest(change=change):
                data = json.loads(original)
                if change == 'missing-page':
                    del data['files']['quiz.html']
                elif change == 'missing-data':
                    for name in list(data['files']):
                        if name.startswith('quiz/wq-'):
                            del data['files'][name]
                elif change == 'page-hash':
                    data['files']['quiz.html'] = '0' * 64
                else:
                    data['version'] = True
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    author.preview_files(build)
        path.write_bytes(original)
        image = next(name for name in json.loads(original)['files'] if '/image-' in name)
        Path(image).write_text('<svg>Corrupted resource</svg>')
        with self.assertRaisesRegex(ValueError, 'changed after'):
            author.preview_files(build)
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'Cannot read'):
            author.preview_files(build)

    def test_quoted_css_spaces_are_shared_by_collection_and_relocation(self):
        Path('my image.svg').write_text('<svg/>')
        Path('my style.css').write_text('body {background:url("my image.svg")}')
        css = '@import "my style.css"; p {background:url(\'my image.svg\')}'
        self.assertEqual(resources.css_urls(css), ['my style.css', 'my image.svg'])
        rewritten = resources.rewrite_css(css, lambda value: value.replace(' ', '%20'))
        self.assertEqual(resources.css_urls(rewritten), ['my%20style.css', 'my%20image.svg'])
        page = Path('quiz.html').absolute()
        page.write_text('<style>@import "my style.css";</style>'
                        '<div style="background:url(\'my image.svg\')">Question</div>')
        fake = SimpleNamespace(html_path=page, public_outputs={page: page.read_bytes()})
        self.assertEqual(set(author.public_files(fake)), {'quiz.html', 'my style.css', 'my image.svg'})
        outputs = {}
        target = resources.relocate(Path('my style.css'), Path('quiz'), outputs, set(), {})
        self.assertEqual(len(outputs), 2)
        self.assertIn('image-', outputs[target].decode())

    def test_generated_index_is_excluded_but_authored_scripts_are_watched(self):
        build = self.build(INDEX)
        Path('authored.js').write_text('Author script')
        watched = author.watch_inputs(build, [])
        self.assertIn(str(Path('authored.js').absolute()), watched)
        self.assertIn(str(build.source_path), watched)
        self.assertNotIn(str(Path('quizindex.js').absolute()), watched)
        self.assertNotIn(str(self.manifest(build)), watched)

    def drive_watch(self, build, edited, *, real_child, edit_during_build=False):
        source = build.source_path
        snapshots, polls, child_builds = [], [], []
        class StopWatch(Exception):
            pass
        def sleep(seconds):
            if seconds != 0.5:
                return
            polls.append(seconds)
            if len(polls) == 1:
                source.write_text(edited)
            if len(polls) == 4:
                raise StopWatch()
        owner = self
        class Child:
            returncode = 0
            def communicate(self, timeout):
                child_builds.append(True)
                owner.build()
                if edit_during_build and len(child_builds) == 1:
                    source.write_text(source.read_text().replace('Edited once', 'Edited during build'))
                return '', None
        configuration = Path('settings.rc').absolute()
        configuration.write_text('language=english\n')
        command = [sys.executable, '-B', str(ROOT / 'webquiz/webquiz.py'), '-qq',
                   '--rcfile', str(configuration), str(source)]
        server = SimpleNamespace(replace_snapshot=lambda files: snapshots.append(files))
        output = io.StringIO()
        with patch('time.sleep', side_effect=sleep), redirect_stdout(output):
            if real_child:
                with self.assertRaises(StopWatch):
                    author.run_watcher(server, build, command)
            else:
                with patch.object(author.subprocess, 'Popen', return_value=Child()), self.assertRaises(StopWatch):
                    author.run_watcher(server, build, command)
        self.assertNotIn('Rebuild failed', output.getvalue(), output.getvalue())
        self.assertNotIn('Preview update failed', output.getvalue(), output.getvalue())
        return snapshots

    def test_real_xml_watch_is_quiet_after_index_edit_addition_or_removal(self):
        for initial, edited in ((INDEX, INDEX.replace('Original', 'Edited once')),
                                (PLAIN, INDEX), (INDEX, PLAIN)):
            with self.subTest(initial=initial, edited=edited), tempfile.TemporaryDirectory(dir=self.root) as temporary, chdir(temporary):
                build = self.build(initial)
                snapshots = self.drive_watch(build, edited, real_child=True)
                self.assertEqual(len(snapshots), 1)

    def test_author_edit_made_during_rebuild_is_not_lost(self):
        build = self.build(INDEX)
        snapshots = self.drive_watch(build, INDEX.replace('Original', 'Edited once'),
                                     real_child=False, edit_during_build=True)
        self.assertEqual(len(snapshots), 2)
        self.assertIn('Edited during build', snapshots[-1]['quiz.html'].decode())


    def test_new_bootstrap_messages_fall_back_for_older_translations(self):
        keys = ('another_tab', 'reload_quiz', 'answer_too_long', 'responses_too_large')
        def old_metadata(filename, *args, **kwargs):
            result = MetaData(filename, *args, **kwargs)
            if str(filename).endswith('.lang'):
                for key in keys:
                    result.pop(key, None)
            return result
        with patch.object(make.webquiz_util, 'MetaData', side_effect=old_metadata):
            build = self.build()
        for key, value in (
                ('anotherTab', 'This quiz is being edited in another tab.'),
                ('reloadQuiz', 'Reload quiz'),
                ('answerTooLong', 'Use at most {limit} characters'),
                ('responsesTooLarge', 'Your responses are too large to submit.')):
            self.assertIn('"' + key + '"', build.webquiz_init)
            self.assertIn(value, build.webquiz_init)


if __name__ == '__main__':
    unittest.main()
