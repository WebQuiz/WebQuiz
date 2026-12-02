"""Regression checks for manual screenshots; no browser or TeX installation needed."""
import base64
from contextlib import redirect_stdout, redirect_stderr
from concurrent.futures import ProcessPoolExecutor
import importlib.util
import io
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('makeimages', ROOT / 'doc/examples/makeimages.py')
makeimages = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(makeimages)


class FakeDriver:
    def __init__(self):
        self.events = []
        self.quit = Mock()

    def set_script_timeout(self, value): self.events.append(('script-timeout', value))
    def set_page_load_timeout(self, value): self.events.append(('page-timeout', value))
    def set_window_size(self, *value): self.events.append(('window', value))
    def get(self, url): self.events.append(('url', url))

    def execute_script(self, script):
        self.events.append(('js', script))
        return True

    def execute_async_script(self, script):
        self.events.append(('render', script))
        return None

    def execute_cdp_cmd(self, name, args):
        self.events.append((name, args))
        if name == 'Page.addScriptToEvaluateOnNewDocument': return {'identifier': 'reset'}
        if name == 'Page.getLayoutMetrics': return {'cssContentSize': {'width': 700, 'height': 2400}}
        if name == 'Page.captureScreenshot':
            buffer = io.BytesIO()
            Image.new('RGB', (700, 2400), 'blue').save(buffer, format='PNG')
            return {'data': base64.b64encode(buffer.getvalue()).decode('ascii')}
        return {}


def parallel_capture_fixture(directory, name):
    """Hold both real worker captures open together to expose transient inputs."""
    directory = Path(directory)
    if name == 'answer-number':
        deadline = time.monotonic() + 10
        while not (directory / '.render-ready-answer').is_file():
            if time.monotonic() >= deadline:
                raise RuntimeError('first capture did not reach its open temporary PNG')
            time.sleep(0.01)
    options = makeimages.make_parser().parse_args(['--fast', '--update'])
    options.examples_dir = directory
    page = makeimages.Convert(name, delay=0)
    driver = FakeDriver()
    original_command = driver.execute_cdp_cmd
    def capture_command(command, arguments):
        if command == 'Page.captureScreenshot':
            (directory / ('.render-ready-' + name)).touch()
            deadline = time.monotonic() + 10
            while len(list(directory.glob('.render-ready-*'))) < 2:
                if time.monotonic() >= deadline:
                    raise RuntimeError('parallel capture fixture did not synchronise')
                time.sleep(0.01)
        return original_command(command, arguments)
    driver.execute_cdp_cmd = capture_command
    with patch.object(makeimages, 'create_driver', return_value=driver):
        return makeimages.run_group([page], options)


class MakeImagesTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        previous = Path.cwd()
        os.chdir(self.directory.name)
        self.addCleanup(os.chdir, previous)
        Path('quiz.tex').write_text('source')
        self.options = makeimages.make_parser().parse_args([])
        self.options.quiet = True
        self.options.examples_dir = Path.cwd()

    def image(self, path, colour='white', size=(100, 100)):
        Image.new('RGB', size, colour).save(path)
        return Path(path)

    def render(self, output, options, driver):
        self.image(output, 'blue')

    def test_dimensions_and_colour_are_compared_without_resizing(self):
        a = self.image('a.png', (255, 0, 0))
        b = self.image('b.png', (0, 130, 0))  # approximately the same grey luminance
        self.assertEqual(makeimages.image_difference(a, b), 100)
        self.image(b, (255, 0, 0), (50, 50))
        self.assertTrue(math.isinf(makeimages.image_difference(a, b)))

    def test_comparison_tolerance_and_percentage_match_atableau(self):
        a = self.image('a.png', (100, 100, 100))
        b = self.image('b.png', (108, 100, 100))
        self.assertEqual(makeimages.image_difference(a, b), 0)
        with Image.open(a) as image:
            for x in range(6): image.putpixel((x, 0), (109, 100, 100))
            image.save(b)
        self.assertAlmostEqual(makeimages.image_difference(a, b), 0.06)

    def test_recovered_good_images_are_readable_and_self_compare(self):
        images = sorted((ROOT / 'doc/examples').glob('*-good.png'))
        self.assertTrue(images)
        for image in images:
            with self.subTest(image=image.name):
                self.assertEqual(makeimages.image_difference(image, image), 0)

    @unittest.skipUnless(shutil.which('magick'), 'ImageMagick is needed for diff integration')
    def test_real_imagemagick_diff_handles_changed_dimensions_and_marks_red(self):
        a = self.image('new image.png', 'white', (80, 60))
        b = self.image('good image.png', 'white', (120, 100))
        with Image.open(a) as image:
            image.paste('black', (10, 10, 60, 50)); image.save(a)
        with Image.open(b) as image:
            image.paste('black', (10, 10, 30, 50)); image.save(b)
        output = Path('three panel diff.png')
        makeimages.make_image_diff(a, b, output)
        with Image.open(output) as image:
            self.assertGreater(image.width, 3 * 120)
            pixels = numpy.asarray(image.convert('RGB'))
            self.assertTrue(numpy.any((pixels[:, :, 0] > 200) &
                                      (pixels[:, :, 1] < 50) & (pixels[:, :, 2] < 50)))

    def test_build_failure_retains_previous_image_and_never_starts_browser(self):
        original = self.image('quiz.png').read_bytes()
        self.options.force = True
        driver = Mock()
        with patch.object(makeimages, 'run_command', side_effect=subprocess.CalledProcessError(1, ['webquiz'])):
            with self.assertRaises(subprocess.CalledProcessError):
                makeimages.Convert('quiz').write_image(self.options, driver)
        driver.assert_not_called()
        self.assertEqual(Path('quiz.png').read_bytes(), original)

    def test_capture_failure_retains_previous_image_and_cleans_temporary_files(self):
        original = self.image('quiz.png').read_bytes()
        self.options.force = self.options.fast = True
        with patch.object(makeimages.Convert, 'selenium', side_effect=RuntimeError('capture failed')):
            with self.assertRaisesRegex(RuntimeError, 'capture failed'):
                makeimages.Convert('quiz').write_image(self.options, Mock())
        self.assertEqual(Path('quiz.png').read_bytes(), original)
        self.assertEqual(list(Path().glob('.quiz-*.png')), [])

    def test_postprocessing_failure_also_retains_previous_image(self):
        original = self.image('quiz.png').read_bytes()
        self.options.force = self.options.fast = True
        with patch.object(makeimages.Convert, 'selenium', self.render), \
             patch.object(makeimages, 'run_command', side_effect=subprocess.CalledProcessError(1, ['magick'])):
            with self.assertRaises(subprocess.CalledProcessError):
                makeimages.Convert('quiz').write_image(self.options, Mock())
        self.assertEqual(Path('quiz.png').read_bytes(), original)

    def test_capture_waits_without_custom_js_and_captures_full_height(self):
        driver = FakeDriver()
        page = makeimages.Convert('quiz', delay=3000)
        with patch.object(makeimages.time, 'sleep') as sleep:
            page.selenium(Path('full.png'), self.options, driver)
        sleep.assert_called_once_with(3)
        self.assertEqual(sum(event[0] == 'render' for event in driver.events), 2)
        self.assertTrue(all('document.fonts.load(' in event[1] for event in driver.events if event[0] == 'render'))
        capture = next(args for name, args in driver.events if name == 'Page.captureScreenshot')
        self.assertTrue(capture['captureBeyondViewport'])
        self.assertEqual(capture['clip']['height'], 2400)
        with Image.open('full.png') as image: self.assertEqual(image.height, 2400)
        self.assertEqual(driver.events[-1], ('Page.removeScriptToEvaluateOnNewDocument', {'identifier': 'reset'}))

    def test_quiz_wait_uses_durable_status_and_starts_before_filling_answers(self):
        driver = FakeDriver()
        page = makeimages.Convert('quiz', Question='1:answer', delay=0)
        page.selenium(Path('full.png'), self.options, driver)
        scripts = [event[1] for event in driver.events if event[0] == 'js']
        self.assertIn('dataset.webquizStatus', scripts[0])
        self.assertIn("state === 'webquiz_failed'", scripts[0])
        start = next(i for i, script in enumerate(scripts) if "startQuiz(" in script)
        answer = next(i for i, script in enumerate(scripts) if 'checkAnswer(1)' in script)
        self.assertLess(start, answer)
        driver = FakeDriver()
        makeimages.Convert('quiz', start=False, delay=0).selenium(Path('start.png'), self.options, driver)
        self.assertFalse(any(event[0] == 'js' and 'startQuiz(' in event[1] for event in driver.events))
        timed = next(page for page in makeimages.pages if page.page == 'timed')
        self.assertFalse(timed.start)
        start = next(page for page in makeimages.pages if page.page == 'start-page')
        self.assertFalse(start.start)

    def test_timeout_reports_the_stage_and_page_diagnostics(self):
        driver = FakeDriver()
        driver.execute_script = Mock(side_effect=[False, '{"runtime":"undefined","url":"http://localhost/quiz.html"}'])
        with patch.object(makeimages.time, 'monotonic', side_effect=[0, 2]):
            with self.assertRaisesRegex(TimeoutError, 'quiz initialisation.*runtime.*undefined'):
                makeimages.wait_for(driver, 'return ready;', 1, 'quiz initialisation')

    def test_manual_capture_uses_desktop_layout_above_mobile_breakpoint(self):
        css = (ROOT / 'css/webquiz.scss').read_text()
        breakpoints = [int(width) for width in re.findall(r'@media\s*\(max-width:\s*(\d+)px\)', css)]
        self.assertTrue(breakpoints)
        self.assertGreater(makeimages.Convert('quiz').width, max(breakpoints),
                           'Manual screenshots should retain the sidebar and copyright label')

    def test_check_only_never_builds_or_starts_a_browser_or_removes_diffs(self):
        self.image('quiz.png', 'blue')
        self.image('quiz-good.png', 'blue')
        diff = self.image('quiz-diff.png', 'red').read_bytes()
        page = makeimages.Convert('quiz')
        page.record_capture(self.options, page.capture_fingerprint(self.options))
        before = {p: p.read_bytes() for p in Path().rglob('*') if p.is_file()}
        self.options.check_only = True
        with patch.object(makeimages, 'run_command') as command, \
             patch.object(makeimages.Convert, 'modified', side_effect=AssertionError('do not rebuild')):
            driver = Mock()
            self.assertTrue(makeimages.Convert('quiz').write_image(self.options, driver))
        command.assert_not_called()
        driver.assert_not_called()
        self.assertEqual(Path('quiz-diff.png').read_bytes(), diff)
        self.assertEqual({p: p.read_bytes() for p in Path().rglob('*') if p.is_file()}, before)
        Path('quiz.png').unlink()
        page = makeimages.Convert('quiz')
        self.assertFalse(page.write_image(self.options, driver))
        self.assertIn('missing image', page.issue)
        driver.assert_not_called()

    def test_matching_images_without_render_provenance_are_not_release_evidence(self):
        self.image('quiz.png', 'blue')
        self.image('quiz-good.png', 'blue')
        self.options.check_only = True
        page = makeimages.Convert('quiz')
        with patch.object(makeimages, 'run_command') as command:
            driver = Mock()
            self.assertFalse(page.write_image(self.options, driver))
        self.assertIn('unverified cached image', page.issue)
        self.assertIn('./check_release --images', page.issue)
        command.assert_not_called()
        driver.assert_not_called()
        self.assertFalse(page.cache_path(self.options).exists())

    def test_freshness_follows_source_content_even_when_mtime_is_restored(self):
        self.image('quiz.png', 'blue')
        self.image('quiz-good.png', 'blue')
        page = makeimages.Convert('quiz')
        page.record_capture(self.options, page.capture_fingerprint(self.options))
        self.options.check_only = True
        self.assertTrue(page.write_image(self.options, Mock()))
        stamp = Path('quiz.tex').stat()
        os.utime('quiz.tex', ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 10_000_000_000))
        self.assertTrue(page.write_image(self.options, Mock()))
        Path('quiz.tex').write_text('different question with the same old PNG')
        os.utime('quiz.tex', ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        with patch.object(makeimages, 'run_command') as command:
            driver = Mock()
            self.assertFalse(page.write_image(self.options, driver))
        self.assertIn('stale image', page.issue)
        command.assert_not_called()
        driver.assert_not_called()

    def test_fingerprints_cover_shared_inputs_assets_and_visual_settings(self):
        self.image('quiz.png', 'blue')
        self.image('quiz-good.png', 'blue')
        package = Path('package').resolve()
        files = ['javascript/webquiz.js', 'css/webquiz.scss', 'css/webquiz-default.css',
                 'webquiz/webquiz_layout.py', 'latex/webquiz.cfg', 'latex/webquiz-english.lang']
        for name in files:
            target = package / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('original')
        for name in ['included.tex', 'diagram.svg', 'quizindex.js']:
            Path(name).write_text('original')
        page = makeimages.Convert('quiz')
        with patch.object(makeimages, 'ROOT', package):
            fingerprint = page.capture_fingerprint(self.options)
            for target in [*(package / name for name in files), Path('included.tex'),
                           Path('diagram.svg'), Path('quizindex.js')]:
                with self.subTest(input=str(target)):
                    stamp = target.stat()
                    target.write_text('changed')
                    os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                    self.assertNotEqual(page.capture_fingerprint(self.options), fingerprint)
                    target.write_text('original')
            self.assertEqual(page.capture_fingerprint(self.options), fingerprint)
            # Reference approval and unrelated documentation are not rendering inputs.
            self.image('quiz-good.png', 'red')
            (package / 'README.md').write_text('new prose')
            self.assertEqual(page.capture_fingerprint(self.options), fingerprint)
            self.options.scale = 1
            self.assertNotEqual(page.capture_fingerprint(self.options), fingerprint)
            self.options.scale = 2
            page.width += 1
            self.assertNotEqual(page.capture_fingerprint(self.options), fingerprint)
            page.width -= 1
            page.js += 'gotoQuestion(2);'
            self.assertNotEqual(page.capture_fingerprint(self.options), fingerprint)

    def test_copying_another_matching_pair_does_not_revalidate_an_old_capture(self):
        self.image('quiz.png', 'blue')
        self.image('quiz-good.png', 'blue')
        page = makeimages.Convert('quiz')
        page.record_capture(self.options, page.capture_fingerprint(self.options))
        self.image('quiz.png', 'red')
        self.image('quiz-good.png', 'red')
        self.options.check_only = True
        self.assertFalse(page.write_image(self.options, Mock()))
        self.assertIn('changed since capture', page.issue)

    def test_fast_capture_cannot_certify_a_normal_source_build(self):
        self.image('quiz.png', 'blue')
        self.image('quiz-good.png', 'blue')
        Path('quiz.html').write_text('old generated HTML')
        page = makeimages.Convert('quiz')
        self.options.fast = True
        page.record_capture(self.options, page.capture_fingerprint(self.options))
        self.options.check_only = True
        self.assertTrue(page.write_image(self.options, Mock()))
        Path('quiz.html').write_text('different generated HTML')
        self.assertFalse(page.write_image(self.options, Mock()))
        Path('quiz.html').write_text('old generated HTML')
        self.options.fast = False
        self.assertFalse(page.write_image(self.options, Mock()))
        self.assertIn('stale image', page.issue)

    @unittest.skipUnless(shutil.which('magick'), 'ImageMagick is needed for render integration')
    def test_capture_records_provenance_but_a_failed_recapture_keeps_old_evidence(self):
        self.options.fast = self.options.update = True
        page = makeimages.Convert('quiz')
        with patch.object(makeimages.Convert, 'selenium', self.render):
            self.assertTrue(page.write_image(self.options, Mock()))
        self.options.update = False
        self.options.check_only = True
        self.assertTrue(page.write_image(self.options, Mock()))
        cache = page.cache_path(self.options).read_bytes()
        image = Path('quiz.png').read_bytes()
        Path('quiz.tex').write_text('changed question')
        self.options.check_only = False
        with patch.object(makeimages.Convert, 'selenium', side_effect=RuntimeError('capture failed')):
            with self.assertRaisesRegex(RuntimeError, 'capture failed'):
                page.write_image(self.options, Mock())
        self.assertEqual(page.cache_path(self.options).read_bytes(), cache)
        self.assertEqual(Path('quiz.png').read_bytes(), image)
        self.options.check_only = True
        self.assertFalse(page.write_image(self.options, Mock()))

    @unittest.skipUnless(shutil.which('magick'), 'ImageMagick is needed for render integration')
    def test_isolated_worker_capture_remains_fresh_after_temporary_url_is_removed(self):
        self.options.fast = self.options.update = True
        Path('quiz.html').write_text('reused HTML')
        driver = FakeDriver()
        page = makeimages.Convert('quiz', delay=0)
        with patch.object(makeimages, 'create_driver', return_value=driver):
            results = makeimages.run_group([page], self.options)
        self.assertEqual(results, [('quiz', True, '')])
        self.assertFalse(list(Path().glob('wq-capture-*')))
        self.options.update = False
        self.options.check_only = True
        self.assertTrue(page.write_image(self.options, Mock()))
        driver.quit.assert_called_once()

    @unittest.skipUnless(shutil.which('magick'), 'ImageMagick is needed for render integration')
    def test_identical_recapture_refreshes_provenance_without_replacing_the_png(self):
        self.options.fast = self.options.update = True
        page = makeimages.Convert('quiz')
        with patch.object(makeimages.Convert, 'selenium', self.render):
            self.assertTrue(page.write_image(self.options, Mock()))
            before = Path('quiz.png').stat()
            previous_cache = page.cache_path(self.options).read_bytes()
            Path('quiz.tex').write_text('source changed, but it renders identically')
            self.options.update = False
            self.options.force = True
            self.assertTrue(page.write_image(self.options, Mock()))
        after = Path('quiz.png').stat()
        self.assertEqual((before.st_mtime_ns, before.st_ino), (after.st_mtime_ns, after.st_ino))
        self.assertNotEqual(page.cache_path(self.options).read_bytes(), previous_cache)
        self.options.force = False
        self.options.check_only = True
        self.assertTrue(page.write_image(self.options, Mock()))
        self.assertFalse(list(Path().glob('.quiz-*.png')))

    @unittest.skipUnless(shutil.which('magick'), 'ImageMagick is needed for render integration')
    def test_parallel_captures_never_fingerprint_other_workers_temporary_pngs(self):
        names = ['answer', 'answer-number']
        for name in names:
            Path(name + '.tex').write_text('source')
            Path(name + '.html').write_text('reused HTML')
        with ProcessPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(parallel_capture_fixture, str(Path.cwd()), name) for name in names]
            results = [future.result(timeout=20) for future in futures]
        self.assertEqual(results, [[(name, True, '')] for name in names])
        self.options.fast = self.options.check_only = True
        for name in names:
            page = makeimages.Convert(name, delay=0)
            self.assertTrue(page.write_image(self.options, Mock()), page.issue)
        self.assertFalse(list(Path().glob('.*.png')))
        self.assertFalse(list(Path('.makeimages-cache').glob('*.png')))

    def test_render_errors_propagate_and_remove_storage_reset_hook(self):
        driver = FakeDriver()
        driver.execute_async_script = Mock(return_value='Image failed')
        with self.assertRaisesRegex(RuntimeError, 'Image failed'):
            makeimages.Convert('quiz').selenium(Path('failed.png'), self.options, driver)
        self.assertEqual(driver.events[-1][0], 'Page.removeScriptToEvaluateOnNewDocument')

    def test_theme_patterns_expand_before_selection_without_mutating_definitions(self):
        for name in ['theme-blue', 'theme-default']: Path(name + '.tex').touch()
        definition = makeimages.Convert('theme-*')
        jobs = makeimages.expand_pages([definition])
        self.assertEqual([j.page_out for j in jobs if makeimages.selected_page(j, ['theme-blue.png'])], ['theme-blue'])
        self.assertEqual(definition.page, 'theme-*')
        self.assertEqual(len(makeimages.expand_pages([definition])), 2)

    def test_list_does_not_start_browser(self):
        Path('theme-blue.tex').touch()
        with patch.object(makeimages, 'create_driver') as driver, redirect_stdout(io.StringIO()) as output:
            result = makeimages.main(['--examples-dir', '.', '--list', 'theme-blue'])
        self.assertEqual(result, 0)
        self.assertEqual(output.getvalue().strip(), 'theme-blue')
        driver.assert_not_called()

    def test_references_use_examples_directory_even_when_cwd_differs(self):
        references = Path('references').resolve()
        references.mkdir()
        self.image(references / 'quiz-good.png', 'blue')
        self.image(references / 'quiz.png', 'blue')
        (references / 'quiz.tex').write_text('source')
        self.options.examples_dir = references
        with patch.object(makeimages.Convert, 'modified', return_value=False):
            self.assertTrue(makeimages.Convert('quiz').write_image(self.options, Mock()))

    def test_cli_finds_good_images_from_project_doc_and_examples_directories(self):
        project = Path('project').resolve()
        examples = project / 'doc/examples'
        examples.mkdir(parents=True)
        script = examples / 'makeimages.py'
        shutil.copyfile(ROOT / 'doc/examples/makeimages.py', script)
        (examples / 'answer-string.tex').touch()
        reference = self.image(examples / 'answer-string-good.png', 'blue').read_bytes()
        for directory in [project, project / 'doc', examples]:
            with self.subTest(directory=directory):
                result = subprocess.run(
                    [sys.executable, str(script), '--initialise', 'answer-string'],
                    cwd=directory, capture_output=True, text=True,
                    env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual('✓ answer-string', result.stdout.strip())
                self.assertNotIn('does not exist', result.stdout)
        self.assertEqual((examples / 'answer-string-good.png').read_bytes(), reference)

    def test_normal_run_checks_cached_images_and_retains_good_reference(self):
        self.image('quiz.png', 'blue')
        original = self.image('quiz-good.png', 'red').read_bytes()
        with patch.object(makeimages.Convert, 'modified', return_value=False), redirect_stdout(io.StringIO()):
            self.assertFalse(makeimages.Convert('quiz').write_image(self.options, Mock()))
        self.assertEqual(Path('quiz-good.png').read_bytes(), original)

    def test_missing_reference_fails_and_legacy_reference_is_supported(self):
        self.image('quiz.png')
        page = makeimages.Convert('quiz')
        with patch.object(page, 'modified', return_value=False), redirect_stdout(io.StringIO()):
            self.assertFalse(page.write_image(self.options, Mock()))
            shutil.copyfile('quiz.png', 'quiz-test.png')
            self.assertTrue(page.write_image(self.options, Mock()))
        self.assertFalse(Path('quiz-good.png').exists())

    @unittest.skipUnless(shutil.which('magick'), 'ImageMagick is needed for render integration')
    def test_initialise_creates_only_missing_and_update_is_explicit(self):
        page = makeimages.Convert('quiz')
        self.options.initialise = self.options.fast = True
        with patch.object(makeimages.Convert, 'selenium', self.render):
            self.assertTrue(page.write_image(self.options, Mock()))
            original = Path('quiz-good.png').read_bytes()
            with patch.object(page, 'selenium', side_effect=AssertionError('should retain reference')):
                self.assertTrue(page.write_image(self.options, Mock()))
            self.assertEqual(Path('quiz-good.png').read_bytes(), original)
            self.image('quiz-good.png', 'red')
            self.options.initialise = False
            self.options.update = True
            self.assertTrue(page.write_image(self.options, Mock()))
        self.assertEqual(makeimages.image_difference('quiz.png', 'quiz-good.png'), 0)

    def test_initialise_migrates_legacy_reference_without_replacing_it(self):
        original = self.image('quiz-test.png', 'red').read_bytes()
        self.options.initialise = True
        with patch.object(makeimages.Convert, 'selenium', side_effect=AssertionError('legacy is already approved')):
            self.assertTrue(makeimages.Convert('quiz').write_image(self.options, Mock()))
        self.assertEqual(Path('quiz-good.png').read_bytes(), original)
        self.assertEqual(Path('quiz-test.png').read_bytes(), original)

    def test_main_returns_failure_and_closes_browser_when_capture_fails(self):
        self.options.force = True
        driver = FakeDriver()
        previous = Path.cwd()
        def fail(page, options, get_driver):
            get_driver()
            raise RuntimeError('capture failed')
        with patch.object(makeimages, 'pages', [makeimages.Convert('quiz')]), \
             patch.object(makeimages, 'resolve_driver', return_value={}), \
             patch.object(makeimages, 'create_driver', return_value=driver), \
             patch.object(makeimages.Convert, 'write_image', fail), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertEqual(makeimages.main(['--examples-dir', '.']), 1)
        driver.quit.assert_called_once()
        self.assertEqual(Path.cwd(), previous)

    def test_parallel_cli_reports_each_result_and_propagates_failures(self):
        for name in ['answer', 'answer-string', 'choice-single']:
            Path(name + '.tex').touch()
            self.image(name + '.png', 'blue')
            self.image(name + '-good.png', 'blue' if name != 'answer-string' else 'red')
        for name in ['answer', 'answer-string', 'choice-single']:
            page = next(p for p in makeimages.pages if p.page == name)
            page.record_capture(self.options, page.capture_fingerprint(self.options))
        result = subprocess.run([sys.executable, str(ROOT / 'doc/examples/makeimages.py'),
            '--examples-dir', str(Path.cwd()), '--check-only', '--workers', '2',
            '^answer$', '^answer-string$', '^choice-single$'], capture_output=True, text=True,
            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, timeout=30)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(set(result.stdout.splitlines()), {
            '✓ answer', '✗ answer-string: 100.000% pixels changed', '✓ choice-single'})
        self.assertEqual(result.stderr, '')

    def test_source_aliases_share_a_group_but_not_other_sources(self):
        jobs = [makeimages.Convert('simple', page_out='simple-html'),
                makeimages.Convert('answer'), makeimages.Convert('simple', src='pdf', page_out='simple-pdf')]
        groups = makeimages.group_pages(jobs)
        self.assertEqual([[p.page_out for p in group] for group in groups],
                         [['simple-html', 'simple-pdf'], ['answer']])

    def test_capture_explicitly_sets_scale_and_reproducible_state_and_waits_for_svg(self):
        driver = FakeDriver()
        makeimages.Convert('quiz', delay=0).selenium(Path('quiz.png'), self.options, driver)
        metrics = next(args for name, args in driver.events if name == 'Emulation.setDeviceMetricsOverride')
        self.assertEqual(metrics, dict(width=800, height=900, deviceScaleFactor=2, mobile=False))
        script = next(args['source'] for name, args in driver.events if name == 'Page.addScriptToEvaluateOnNewDocument')
        self.assertIn('Math.random =', script)
        self.assertIn('CaptureDate.now', script)
        self.assertTrue(any(name == 'js' and 'contentDocument' in script for name, script in driver.events))

    def test_capture_resets_scoped_storage_and_repeats_the_random_sequence(self):
        driver = FakeDriver()
        makeimages.Convert('quiz', delay=0).selenium(Path('quiz.png'), self.options, driver)
        bootstrap = next(args['source'] for name, args in driver.events
                         if name == 'Page.addScriptToEvaluateOnNewDocument')
        result = subprocess.run(['node', '-e', """
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const source = fs.readFileSync(0, 'utf8');
function capture() {
    const data = new Map([['quiz','old'], ['/doc/quiz.html:quiz','saved'], ['other','keep']]);
    const storage = {removeItem: key => data.delete(key)};
    const page = {localStorage: storage, sessionStorage: storage, Date,
                  location: {pathname: '/doc/quiz.html'}, Math: Object.create(Math)};
    page.window = page;
    vm.runInNewContext(source, page);
    assert.deepEqual([...data], [['other','keep']]);
    return [page.Math.random(), page.Math.random(), page.Math.random()];
}
assert.deepEqual(capture(), capture());
"""], input=bootstrap, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_compact_reports_colour_only_on_terminal(self):
        stream = io.StringIO()
        with patch.object(makeimages.shutil, 'get_terminal_size', return_value=os.terminal_size((80, 24))):
            makeimages.report_image('quiz', False, 'dimensions changed', stream=stream)
            self.assertEqual(stream.getvalue(), '✗ quiz: dimensions changed\n')
            stream.isatty = lambda: True
            makeimages.report_image('quiz', True, stream=stream)
            reset = '\033[0m\033[39m\033[49m'
            self.assertIn('\033[1;38;2;34;139;34m✓' + reset + ' quiz', stream.getvalue())
            before = stream.getvalue()
            makeimages.report_image('quiet pass', True, quiet=True, stream=stream)
            self.assertEqual(stream.getvalue(), before)
            makeimages.report_image('failed', False, '\033[31mNested error', quiet=True, stream=stream)
            self.assertNotIn('\033[31mNested', stream.getvalue())
            self.assertIn('\033[1;31m✗' + reset + ' failed: Nested error', stream.getvalue())
            self.assertTrue(stream.getvalue().endswith('Nested error' + reset + '\n'))

    def test_reports_reset_every_terminal_line_and_discard_nested_styles(self):
        stream = io.StringIO()
        stream.isatty = lambda: True
        reset = '\033[0m\033[39m\033[49m'
        with patch.object(makeimages.shutil, 'get_terminal_size', return_value=os.terminal_size((32, 24))):
            makeimages.report_image('failed', False,
                '\033[90mThe grey diagnostic is too long for the terminal\033[31m', stream=stream)
            makeimages.report_image('\033[90mpassed', True, stream=stream)
        lines = stream.getvalue().splitlines()
        self.assertGreater(len(lines), 3)
        self.assertTrue(all(line.startswith(reset) and line.endswith(reset) for line in lines))
        self.assertNotIn('\033[90m', stream.getvalue())
        self.assertNotIn('\033[31m', stream.getvalue())
        self.assertEqual(stream.getvalue().count('\033[1;31m'), 1)
        self.assertEqual(stream.getvalue().count('\033[1;38;2;34;139;34m'), 1)
        self.assertEqual(re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', lines[-1]), '✓ passed')

    def test_long_report_uses_heading_and_indented_details_within_terminal_width(self):
        stream = io.StringIO()
        name = 'quiz-with-a-very-long-unbroken-filename-' + 'x' * 48 + '.png'
        issue = 'dimensions changed from 700x900 to 720x940; inspect the generated comparison image'
        with patch.object(makeimages.shutil, 'get_terminal_size', return_value=os.terminal_size((28, 24))):
            makeimages.report_image(name, False, issue, stream=stream)
        lines = stream.getvalue().splitlines()
        self.assertTrue(all(len(line) <= 27 for line in lines), lines)
        self.assertTrue(lines[0].startswith('✗ '))
        self.assertTrue(all(line.startswith('    ') for line in lines[1:]))
        # The source name is retained in full, even when it cannot fit its heading.
        flattened = ''.join(lines[0][2:].split())
        index = 1
        while len(flattened) < len(name):
            flattened += lines[index].strip()
            index += 1
        self.assertEqual(flattened, name)
        self.assertEqual(' '.join(line.strip() for line in lines[index:]), issue)

    def test_reports_strip_osc_titles_and_links_without_losing_visible_names(self):
        stream = io.StringIO()
        name = '\033]8;;https://example.invalid\033\\quiz\033]8;;\033\\'
        issue = '\033]0;hidden title\007dimensions changed'
        with patch.object(makeimages.shutil, 'get_terminal_size', return_value=os.terminal_size((80, 24))):
            makeimages.report_image(name, False, issue, stream=stream)
        self.assertEqual(stream.getvalue(), '✗ quiz: dimensions changed\n')

    def test_worker_isolates_inputs_preserves_environment_and_records_failure(self):
        previous = Path.cwd()
        old_env = os.environ.copy()
        Path('quiz.html').write_text('stale')
        Path('quizindex.js').write_text('index')
        def fail(page, options, get_driver):
            self.assertNotEqual(Path.cwd(), previous)
            self.assertEqual(Path('quiz.tex').read_text(), 'source')
            self.assertFalse(Path('quiz.html').exists())
            self.assertIn(str(makeimages.ROOT / 'latex'), os.environ['TEXINPUTS'])
            Path('quizindex.js').write_text('changed only in isolated job')
            raise RuntimeError('capture failed')
        self.options.force = True
        with patch.object(makeimages.Convert, 'write_image', fail):
            results = makeimages.run_group([makeimages.Convert('quiz')], self.options)
        self.assertFalse(results[0][1])
        self.assertIn('capture failed', results[0][2])
        self.assertIn('capture failed', Path('.makeimages-logs/quiz.log').read_text())
        self.assertEqual(Path('quizindex.js').read_text(), 'index')
        self.assertEqual(Path.cwd(), previous)
        self.assertEqual(dict(os.environ), old_env)
        self.assertFalse(list(Path().glob('wq-capture-*')))

    def test_input_strings_are_escaped_and_random_fixture_uses_public_ordering(self):
        page = makeimages.Convert('quiz', Question="1:l'école: française")
        self.assertIn('l\'\\u00e9cole: fran\\u00e7aise', page.js)
        random = next(page for page in makeimages.pages if page.page == 'random')
        self.assertIn('WQ.setQuestionOrder([4,3,2,1])', random.js)
        self.assertNotIn('questionOrder=', random.js)


if __name__ == '__main__':
    unittest.main()
