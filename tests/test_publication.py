"""Published questions must always retain their matching answer specifications."""
from contextlib import chdir
import io
from contextlib import redirect_stdout
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_layout
import webquiz_makequiz
import webquiz_util
from test_review import settings
from specifications import decode_specifications
from webquiz_codec import extract_specifications_key

XML = '''<webquiz><title>Version {answer}</title><question><text>Question {answer}?</text>
<answer comparison="integer" prompt="true"><text>{answer}</text></answer></question></webquiz>'''


def data_url(page):
    return re.search(r'"([^"\n]*wq-[0-9a-f]{64}\.js)"', page)[1]


def answer(data, page):
    text = data.decode('ascii') if isinstance(data, bytes) else data
    if isinstance(page, bytes):
        page = page.decode('utf-8')
    return decode_specifications(text, extract_specifications_key(page))['questions'][1]['answer']


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-publication-')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.metadata = webquiz_util.MetaData(ROOT / 'latex/webquiz.ini')
        self.options = SimpleNamespace(write_web_page=webquiz_layout.write_web_page,
            talk=lambda message: None, draft=False, engine='latex', shell_escape=False,
            make4ht_options='', debugging=False)

    def build(self, number, extension='xml', formatter=None):
        if extension == 'xml':
            Path('quiz.xml').write_text(XML.format(answer=number))
        if formatter is not None:
            self.options.write_web_page = formatter
        return webquiz_makequiz.MakeWebQuiz('quiz', 'quiz.' + extension,
            self.options, settings(), self.metadata)

    def snapshot(self):
        return {str(p.relative_to(self.directory)): p.read_bytes()
                for p in self.directory.rglob('*') if p.is_file() and p.suffix != '.xml'
                and '.webquiz-logs' not in p.relative_to(self.directory).parts}

    def test_formatter_failure_does_not_publish_answers_or_index(self):
        with chdir(self.directory):
            self.build(2)
            Path('quizindex.js').write_text('previous quiz index')
            before = self.snapshot()
            def failure(quiz):
                quiz.pending_outputs[Path('quizindex.js')] = b'new index'
                raise ValueError('formatter failed')
            with self.assertRaisesRegex(ValueError, 'formatter failed'):
                self.build(3, formatter=failure)
            self.assertEqual(self.snapshot(), before)

    def test_new_pages_retire_old_data_only_after_publication(self):
        with chdir(self.directory):
            self.build(2)
            old_page = Path('quiz.html').read_text()
            old_url = data_url(old_page)
            old_data = Path(old_url).read_bytes()
            self.build(3)
            new_page = Path('quiz.html').read_text()
            new_url = data_url(new_page)
            self.assertNotEqual(new_url, old_url)
            self.assertIn('Question 2?', old_page)
            self.assertIn('Question 3?', new_page)
            self.assertFalse(Path(old_url).exists())
            self.assertFalse(Path('quiz/wq-version.txt').exists())
            self.assertEqual(answer(Path(new_url).read_bytes(), new_page), '3')
            self.assertEqual(Path('quiz/wq-quiz.js').read_bytes(), Path(new_url).read_bytes())
            # Rebuilds get fresh keys/ciphertext and retire the previous data file.
            self.build(3)
            rebuilt_page = Path('quiz.html').read_text()
            self.assertNotEqual(data_url(rebuilt_page), new_url)
            self.assertNotEqual(extract_specifications_key(rebuilt_page), extract_specifications_key(new_page))
            self.assertFalse(Path(new_url).exists())
            self.assertEqual(len(list(Path('quiz').glob('wq-' + '[0-9a-f]'*64 + '.js'))), 1)
            with self.assertRaises(ValueError):
                answer(old_data, new_page)

    def test_failed_html_replace_rolls_back_mutable_resources(self):
        with chdir(self.directory):
            self.build(2)
            Path('quiz/quiz.css').write_text('previous CSS')
            old_page = Path('quiz.html').read_bytes()
            old_data = Path('quiz/wq-quiz.js').read_bytes()
            old_manifest = Path('quiz/.webquiz-public').read_bytes()
            replace = webquiz_makequiz.os.replace
            def fail_once(source, destination):
                if Path(destination) == Path('quiz.html'):
                    raise OSError('cannot publish HTML')
                return replace(source, destination)
            def formatter(quiz):
                quiz.pending_outputs[Path('quiz/quiz.css')] = b'new CSS'
                return webquiz_layout.write_web_page(quiz)
            with patch.object(webquiz_makequiz.os, 'replace', side_effect=fail_once), \
                 self.assertRaisesRegex(OSError, 'cannot publish HTML'):
                self.build(3, formatter=formatter)
            self.assertEqual(Path('quiz.html').read_bytes(), old_page)
            self.assertEqual(Path('quiz/wq-quiz.js').read_bytes(), old_data)
            self.assertEqual(Path('quiz/.webquiz-public').read_bytes(), old_manifest)
            self.assertEqual(Path('quiz/quiz.css').read_text(), 'previous CSS')
            self.assertEqual(answer(Path(data_url(old_page.decode())).read_bytes(), old_page), '2')
            self.assertFalse(list(self.directory.rglob('.*-backup-*')))

    def test_pruning_failure_restores_html_marker_and_all_previous_data(self):
        with chdir(self.directory):
            self.build(2)
            legacy = Path('quiz/wq-' + 'a'*64 + '.js')
            legacy.write_text('previous legacy data')
            marker = Path('quiz/wq-version.txt')
            marker.write_text('obsolete version marker')
            before = self.snapshot()
            unlink = Path.unlink
            for failing in (legacy, marker):
                with self.subTest(file=failing):
                    def fail_legacy(path, *args, **kwargs):
                        if path == failing:
                            raise OSError('cannot remove obsolete data')
                        return unlink(path, *args, **kwargs)
                    with patch.object(Path, 'unlink', fail_legacy), self.assertRaisesRegex(OSError, 'cannot remove obsolete'):
                        self.build(3)
                    self.assertEqual(self.snapshot(), before)

    def test_reserved_hashes_are_pruned_but_authored_javascript_is_preserved(self):
        with chdir(self.directory):
            self.build(2)
            Path('quiz/wq-' + 'a'*64 + '.js').write_text('old base64 data')
            Path('quiz/wq-helper.js').write_text('authored helper')
            Path('quiz/wq-version.txt').write_text('obsolete marker')
            self.build(3)
            self.assertFalse(Path('quiz/wq-' + 'a'*64 + '.js').exists())
            self.assertFalse(Path('quiz/wq-version.txt').exists())
            self.assertEqual(Path('quiz/wq-helper.js').read_text(), 'authored helper')

    def compiler(self, number, status=0):
        def run(command):
            self.assertIn('--build-dir', command)
            folder = Path(command[command.index('--build-dir') + 1])
            self.assertNotEqual(folder.resolve(), self.directory)
            (folder / 'quiz.html').write_text(XML.format(answer=number))
            (folder / 'quiz.log').write_text('Successful build' if status == 0 else '! broken quiz\n\n')
            (folder / 'quiz.css').write_text('new CSS')
            (folder / 'drawing.svg').write_text(f'<svg>diagram {number}</svg>')
            xml = (folder / 'quiz.html').read_text().replace(
                f'<text>Question {number}?</text>',
                f'<text><![CDATA[Question {number}?<object data="drawing.svg"></object>]]></text>')
            (folder / 'quiz.html').write_text(xml)
            return subprocess.CompletedProcess(command, status)
        return run

    def test_cached_graphical_questions_retain_their_matching_diagram(self):
        with chdir(self.directory):
            Path('quiz.tex').write_text('author source')
            self.options.run = self.compiler(2)
            self.build(2, 'tex')
            old_html = Path('quiz.html').read_text()
            old_image = re.search(r'data="([^"]+image-[0-9a-f]+\.svg)"', old_html)[1]
            self.options.run = self.compiler(3)
            self.build(3, 'tex')
            new_html = Path('quiz.html').read_text()
            new_image = re.search(r'data="([^"]+image-[0-9a-f]+\.svg)"', new_html)[1]
            self.assertNotEqual(old_image, new_image)
            self.assertEqual(Path(old_image).read_text(), '<svg>diagram 2</svg>')
            self.assertEqual(Path(new_image).read_text(), '<svg>diagram 3</svg>')
            self.assertFalse(Path(data_url(old_html)).exists())
            self.assertEqual(answer(Path(data_url(new_html)).read_bytes(), new_html), '3')

    def test_failed_restore_keeps_recovery_backup_and_restores_other_files(self):
        with chdir(self.directory):
            self.build(2)
            Path('quiz/quiz.css').write_text('previous CSS')
            old_alias = Path('quiz/wq-quiz.js').read_bytes()
            replace = webquiz_makequiz.os.replace
            def fail_html_and_css_restore(source, destination):
                if Path(destination) == Path('quiz.html'):
                    raise OSError('cannot publish HTML')
                if Path(destination) == Path('quiz/quiz.css') and '-backup-' in str(source):
                    raise OSError('cannot restore CSS')
                return replace(source, destination)
            def formatter(quiz):
                quiz.pending_outputs[Path('quiz/quiz.css')] = b'new CSS'
                return webquiz_layout.write_web_page(quiz)
            with patch.object(webquiz_makequiz.os, 'replace', side_effect=fail_html_and_css_restore), \
                 self.assertRaisesRegex(OSError, 'Could not restore.*quiz.css'):
                self.build(3, formatter=formatter)
            self.assertEqual(Path('quiz/wq-quiz.js').read_bytes(), old_alias)
            backups = list(Path('quiz').glob('.*-backup-*'))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(), 'previous CSS')

    def test_xml_images_are_versioned_without_rewriting_the_source(self):
        with chdir(self.directory):
            Path('drawing.svg').write_text('<svg>original diagram</svg>')
            source = ('<?xml version="1.0" encoding="UTF-8"?>\n' + XML.format(answer=2)).replace('<text>Question 2?</text>',
                '<text><![CDATA[Question française 2?<img src="drawing.svg"/>]]></text>')
            Path('quiz.xml').write_text(source)
            webquiz_makequiz.MakeWebQuiz('quiz', 'quiz.xml', self.options, settings(), self.metadata)
            html = Path('quiz.html').read_text()
            image = re.search(r'src="([^"]+image-[0-9a-f]+\.svg)"', html)[1]
            self.assertEqual(Path(image).read_text(), '<svg>original diagram</svg>')
            self.assertEqual(Path('drawing.svg').read_text(), '<svg>original diagram</svg>')
            self.assertEqual(Path('quiz.xml').read_text(), source)

    def test_xml_companion_stylesheet_is_copied_without_moving_the_input(self):
        with chdir(self.directory):
            Path('quiz.css').write_text('author CSS')
            self.build(2)
            self.assertEqual(Path('quiz.css').read_text(), 'author CSS')
            self.assertEqual(Path('quiz/quiz.css').read_text(), 'author CSS')

    def test_tex4ht_output_is_isolated_when_formatter_fails(self):
        with chdir(self.directory):
            self.build(2)
            Path('quiz/quiz.css').write_text('previous CSS')
            Path('quiz.tex').write_text('author source')
            self.options.run = self.compiler(3)
            before = self.snapshot()
            with self.assertRaisesRegex(ValueError, 'bad formatter'):
                self.build(3, 'tex', formatter=lambda quiz: (_ for _ in ()).throw(ValueError('bad formatter')))
            self.assertEqual(self.snapshot(), before)
            self.assertFalse(list(self.directory.glob('.webquiz-build-*')))

    def test_tex4ht_failure_cannot_overwrite_the_published_html(self):
        with chdir(self.directory), redirect_stdout(io.StringIO()):
            self.build(2)
            Path('quiz.tex').write_text('author source')
            self.options.run = self.compiler(3, status=1)
            before = self.snapshot()
            with self.assertRaises(SystemExit):
                self.build(3, 'tex')
            self.assertEqual(self.snapshot(), before)


if __name__ == '__main__':
    unittest.main()
