"""Manual screenshot tooling with isolated fixtures and optional native integrations."""
import base64
from contextlib import redirect_stdout, redirect_stderr
from concurrent.futures import ProcessPoolExecutor
import importlib.util
import io
import json
import math
import multiprocessing
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urljoin

from specifications import encode_specifications

import numpy
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('check_images', ROOT / 'tools/check_images.py')
check_images = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = check_images
SPEC.loader.exec_module(check_images)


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
        if '.MathJax_Error' in script:
            return []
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
    options = check_images.make_parser().parse_args(['--fast', '--update'])
    options.examples_dir = directory
    page = check_images.Convert(name, delay=0)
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
    with patch.object(check_images, 'create_driver', return_value=driver):
        return check_images.run_group([page], options)


def parallel_result_fixture(path):
    """Return fresh-diff metadata through a real spawn process boundary."""
    return check_images.ImageResult('quiz', False, 'dimensions changed', path)


class CheckImagesTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        previous = Path.cwd()
        os.chdir(self.directory.name)
        self.addCleanup(os.chdir, previous)
        Path('quiz.tex').write_text('source')
        self.options = check_images.make_parser().parse_args([])
        self.options.quiet = True
        self.options.examples_dir = Path.cwd()
        # Unit capture fixtures run inline; real subprocess tests below exercise
        # the actual spawned dispatcher and cancellation/tree cleanup.
        def inline(function, items, workers, on_result, *, on_progress=None, on_error=None):
            for index, item in enumerate(items):
                progress = lambda result: on_progress(index, result) if on_progress else None
                on_result(index, function(item, progress))
        runner = patch.object(check_images, 'run_tasks', side_effect=inline)
        runner.start()
        self.addCleanup(runner.stop)

    def image(self, path, colour='white', size=(100, 100)):
        Image.new('RGB', size, colour).save(path)
        return Path(path)

    def render(self, output, options, driver):
        self.image(output, 'blue')

    def cached_comparison(self, same=False, reference=True):
        self.image('quiz.png', 'blue')
        if reference:
            self.image('quiz-good.png', 'blue' if same else 'red')
        self.options.check_only = True
        self.options.diff = True
        page = check_images.Convert('quiz')
        page.record_capture(self.options, page.capture_fingerprint(self.options))
        return page

    def test_mathjax_processing_errors_cannot_be_recorded_as_a_successful_capture(self):
        driver = FakeDriver()
        original = driver.execute_script
        driver.execute_script = lambda script: (['[Math Processing Error]']
            if '.MathJax_Error' in script else original(script))
        with self.assertRaisesRegex(RuntimeError, 'MathJax rendering failed'):
            check_images.wait_for_rendering(driver, 1)

    def test_capture_server_serves_only_public_files_and_stops_after_use(self):
        public = Path('public')
        public.mkdir()
        (public / 'quiz.html').write_text('public quiz')
        (public / 'key.json').write_text('private key')
        (public / 'quiz.tex').write_text('private answer')
        Path('outside.html').write_text('outside file')
        (public / 'leak.html').symlink_to(Path('outside.html').resolve())
        with check_images.capture_server(public) as base:
            with urlopen(base + '/quiz.html', timeout=3) as response:
                self.assertEqual(response.read(), b'public quiz')
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
            with urlopen(Request(base + '/quiz.html', method='HEAD'), timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), b'')
            for folder, name in (('javascript', 'webquiz.min.js'), ('css', 'webquiz-default.css')):
                with urlopen(urljoin(base + '/', '../../' + folder + '/' + name), timeout=3) as response:
                    self.assertEqual(response.read(), (ROOT / folder / name).read_bytes())
            for path in ('/', '/key.json', '/quiz.tex', '/leak.html', '/%2e%2e/outside.html',
                         '/%00.js', '/%2fetc/passwd', '/.git/config'):
                with self.subTest(path=path), self.assertRaises(HTTPError) as error:
                    urlopen(base + path, timeout=3)
                self.assertEqual(error.exception.code, 404)
        with self.assertRaises(URLError):
            urlopen(base + '/quiz.html', timeout=3)

    def test_worker_uses_checkout_server_without_publishing_its_temporary_address(self):
        self.options.force = True
        addresses = []
        def render(page, options, get_driver):
            self.assertIsNone(options.capture_url)
            addresses.append(options.url)
            self.assertTrue(options.url.startswith('http://127.0.0.1:'))
            self.assertIn('webquiz-url = ../..\n', Path('capture.webquizrc').read_text())
            html = '<script src="../../javascript/webquiz.min.js"></script>'
            (options.capture_directory / 'quiz.html').write_text(html)
            with urlopen(options.url + '/quiz.html', timeout=3) as response:
                self.assertEqual(response.read().decode(), html)
            self.assertEqual(page.capture_fingerprint(options), page.capture_fingerprint(self.options))
            return True
        with patch.object(check_images.Convert, 'write_image', render):
            self.assertEqual(check_images.run_group([check_images.Convert('quiz')], self.options),
                             [('quiz', True, '')])
        self.assertIn('../../javascript/webquiz.min.js', Path('quiz.html').read_text())
        self.assertNotIn(addresses[0], Path('quiz.html').read_text())
        with self.assertRaises(URLError):
            urlopen(addresses[0] + '/quiz.html', timeout=3)

    def test_explicit_server_and_check_only_do_not_start_a_checkout_server(self):
        self.options.url = 'https://example.invalid/WebQuiz/doc/examples'
        self.options.force = True
        def render(page, options, get_driver):
            self.assertTrue(options.url.startswith(self.options.url + '/wq-capture-'))
            self.assertEqual(options.assets_url, 'https://example.invalid/WebQuiz')
            self.assertEqual(options.capture_directory.parent, self.options.examples_dir)
            return True
        with patch.object(check_images, 'capture_server') as server, \
             patch.object(check_images.Convert, 'write_image', render):
            self.assertEqual(check_images.run_group([check_images.Convert('quiz')], self.options),
                             [('quiz', True, '')])
            server.assert_not_called()
        self.options.url = None
        self.options.force = False
        self.options.check_only = True
        with patch.object(check_images, 'capture_server') as server:
            result = check_images.run_group([check_images.Convert('quiz')], self.options)
            self.assertFalse(result[0][1])
            self.assertIn('missing image', result[0][2])
            server.assert_not_called()

    def test_reviewed_index_fixture_does_not_depend_on_a_generated_shared_index(self):
        fixture = Path('quizindex-example.js')
        fixture.write_text('WQ.quizIndex = [["Reviewed menu", "quiz.html"]];')
        Path('quizindex.js').write_text('stale generated index')
        page = check_images.Convert('quiz')
        fingerprint = page.capture_fingerprint(self.options)
        Path('quizindex.js').write_text('another generated index')
        self.assertEqual(page.capture_fingerprint(self.options), fingerprint)
        with tempfile.TemporaryDirectory() as temporary:
            check_images.seed_workspace(Path(temporary), [page], self.options, Path(temporary) / 'keys')
            self.assertEqual((Path(temporary) / 'quizindex.js').read_text(), fixture.read_text())
        self.assertEqual(Path('quizindex.js').read_text(), 'another generated index')
        fixture.write_text('WQ.quizIndex = [["Revised menu", "quiz.html"]];')
        self.assertNotEqual(page.capture_fingerprint(self.options), fingerprint)

    def test_dimensions_and_colour_are_compared_without_resizing(self):
        a = self.image('a.png', (255, 0, 0))
        b = self.image('b.png', (0, 130, 0))  # approximately the same grey luminance
        self.assertEqual(check_images.image_difference(a, b), 100)
        self.image(b, (255, 0, 0), (50, 50))
        self.assertTrue(math.isinf(check_images.image_difference(a, b)))

    def test_comparison_tolerance_and_percentage_match_atableau(self):
        a = self.image('a.png', (100, 100, 100))
        b = self.image('b.png', (108, 100, 100))
        self.assertEqual(check_images.image_difference(a, b), 0)
        with Image.open(a) as image:
            for x in range(6): image.putpixel((x, 0), (109, 100, 100))
            image.save(b)
        self.assertAlmostEqual(check_images.image_difference(a, b), 0.06)

    def test_recovered_good_images_are_readable_and_self_compare(self):
        images = sorted((ROOT / 'doc/examples').glob('*-good.png'))
        self.assertTrue(images)
        for image in images:
            with self.subTest(image=image.name):
                self.assertEqual(check_images.image_difference(image, image), 0)

    @unittest.skipUnless(shutil.which('magick'), 'ImageMagick is needed for diff integration')
    def test_real_imagemagick_diff_handles_changed_dimensions_and_marks_red(self):
        a = self.image('new image.png', 'white', (80, 60))
        b = self.image('good image.png', 'white', (120, 100))
        with Image.open(a) as image:
            image.paste('black', (10, 10, 60, 50)); image.save(a)
        with Image.open(b) as image:
            image.paste('black', (10, 10, 30, 50)); image.save(b)
        originals = a.read_bytes(), b.read_bytes()
        for fonts in (check_images.LABEL_FONTS, ()):
            with self.subTest(bundled_font=not fonts), patch.object(check_images, 'LABEL_FONTS', fonts):
                output = Path('three panel diff.png')
                check_images.make_image_diff(a, b, output)
                with Image.open(output) as image:
                    self.assertEqual(image.size, (590, 210))
                    pixels = numpy.asarray(image.convert('RGB'))
                    self.assertTrue(numpy.any((pixels[:, :, 0] > 200) &
                                              (pixels[:, :, 1] < 50) & (pixels[:, :, 2] < 50)))
                    blue = (pixels[:, :, 2] > 150) & (pixels[:, :, 0] < 100) & (pixels[:, :, 1] < 100)
                    self.assertFalse(numpy.any(blue[15:55, 15:175]))
                    self.assertFalse(numpy.any(blue[15:55, 215:375]))
                    self.assertTrue(numpy.any(blue[15:55, 415:575]))
        self.assertEqual((a.read_bytes(), b.read_bytes()), originals)

    def test_failed_comparison_generation_preserves_previous_diff(self):
        current = self.image('current.png', 'blue')
        good = self.image('reference.png', 'red')
        original = self.image('comparison.png', 'yellow').read_bytes()
        with patch.object(check_images, 'run_command', side_effect=RuntimeError('comparison failed')):
            with self.assertRaisesRegex(RuntimeError, 'comparison failed'):
                check_images.make_image_diff(current, good, Path('comparison.png'))
        self.assertEqual(Path('comparison.png').read_bytes(), original)
        self.assertFalse(list(Path().glob('.comparison-*.png')))

    def test_native_image_opener_uses_platform_arguments_without_a_shell(self):
        image = self.image("comparison with spaces ; $name.png").resolve()
        for platform, command in [('darwin', 'open'), ('linux', 'xdg-open'), ('win32', None)]:
            with self.subTest(platform=platform), patch.object(check_images.sys, 'platform', platform), \
                 patch.object(check_images.subprocess, 'run') as run, \
                 patch.object(check_images.os, 'startfile', create=True) as startfile:
                check_images.open_image_diff(image)
                if command:
                    run.assert_called_once_with([command, str(image)], check=True,
                                                capture_output=True, text=True, timeout=5)
                    startfile.assert_not_called()
                else:
                    startfile.assert_called_once_with(str(image))
                    run.assert_not_called()

    def test_fresh_diff_metadata_survives_real_spawn_and_retains_three_tuple_contract(self):
        path = str(Path('quiz-diff.png').resolve())
        with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context('spawn')) as pool:
            result = pool.submit(parallel_result_fixture, path).result(timeout=15)
        self.assertEqual(result, ('quiz', False, 'dimensions changed'))
        self.assertEqual(len(result), 3)
        self.assertEqual(result.diff_path, path)

    def test_tools_location_preserves_default_examples_and_cache_paths(self):
        self.assertEqual(Path(check_images.__file__).resolve(), ROOT / 'tools/check_images.py')
        self.assertEqual(check_images.ROOT, ROOT)
        options = check_images.make_parser().parse_args([])
        self.assertEqual(options.examples_dir, ROOT / 'doc/examples')
        self.assertEqual(check_images.Convert('quiz').cache_path(options),
                         ROOT / 'doc/examples/.check-images-cache/quiz.json')
        self.assertEqual(check_images.shlex.split(options.webquiz_command),
                         [sys.executable, str(ROOT / 'webquiz/webquiz.py')])

    def test_capture_fingerprint_tracks_the_moved_checker_source(self):
        with tempfile.TemporaryDirectory(prefix='webquiz-checker-source-') as temporary:
            script = Path(temporary) / 'tools/check_images.py'
            script.parent.mkdir()
            script.write_bytes(Path(check_images.__file__).read_bytes())
            page = check_images.Convert('quiz')
            with patch.object(check_images, '__file__', str(script)):
                fingerprint = page.capture_fingerprint(self.options)
                stamp = script.stat()
                script.write_bytes(script.read_bytes() + b'\n# Changed capture implementation.\n')
                os.utime(script, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                self.assertNotEqual(page.capture_fingerprint(self.options), fingerprint)

    def test_worker_only_change_invalidates_capture_without_touching_reference(self):
        self.image('quiz.png', 'blue')
        original_reference = self.image('quiz-good.png', 'blue').read_bytes()
        page = check_images.Convert('quiz')
        with tempfile.TemporaryDirectory(prefix='webquiz-worker-source-') as temporary:
            package = Path(temporary)
            worker = package / 'webquiz/webquiz-math-worker.js'
            worker.parent.mkdir()
            worker.write_text('// Worker version A.\n')
            with patch.object(check_images, 'ROOT', package):
                page.record_capture(self.options, page.capture_fingerprint(self.options))
                receipt = page.cache_path(self.options).read_bytes()
                self.assertEqual(page.freshness_issue(self.options), '')
                stamp = worker.stat()
                worker.write_text('// Worker version B.\n')
                os.utime(worker, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                self.assertIn('stale image', page.freshness_issue(self.options))
                self.options.check_only = True
                driver = Mock()
                self.assertFalse(page.write_image(self.options, driver))
                driver.assert_not_called()
                self.assertEqual(page.cache_path(self.options).read_bytes(), receipt)
                self.assertEqual(Path('quiz-good.png').read_bytes(), original_reference)

    def test_image_preferences_keep_eight_workers_and_diff_flags_out_of_capture_fingerprint(self):
        self.assertEqual(check_images.make_parser().parse_args([]).workers, 8)
        page = check_images.Convert('quiz')
        before = page.capture_fingerprint(self.options)
        self.options.diff = True
        self.options.no_open = True
        self.assertEqual(page.capture_fingerprint(self.options), before)

    def test_fresh_comparisons_open_in_coordinator_unless_saving_only(self):
        page = self.cached_comparison()
        path = str(Path('quiz-diff.png').resolve())
        def comparison(current, reference, output):
            self.image(output, 'yellow')
        with patch.object(check_images, 'make_image_diff', side_effect=comparison), \
             patch.object(check_images, 'open_image_diff') as opener:
            results = check_images.run_group([page], self.options)
        self.assertEqual(results[0].diff_path, path)
        opener.assert_not_called()  # Workers only return metadata.
        for extra in ([], ['--no-open']):
            with self.subTest(extra=extra), patch.object(check_images, 'expand_pages', return_value=[page]), \
                 patch.object(check_images, 'make_image_diff', side_effect=comparison), \
                 patch.object(check_images, 'open_image_diff') as opener, redirect_stdout(io.StringIO()) as output:
                self.assertEqual(check_images.main(['--examples-dir', '.', '--check-only', '--workers', '1',
                    '--diff', '--quiet', '--summary', *extra]), 1)
            self.assertIn(''.join(path.split()), ''.join(output.getvalue().split()))
            self.assertIn('comparison saved:', output.getvalue())
            if extra:
                opener.assert_not_called()
            else:
                opener.assert_called_once_with(path)

    def test_stale_comparison_never_opens_after_build_failure_or_without_a_new_diff(self):
        for case in ('unchanged', 'missing-reference', 'build-failure'):
            with self.subTest(case=case):
                Path('quiz-good.png').unlink(missing_ok=True)
                page = self.cached_comparison(same=case == 'unchanged', reference=case != 'missing-reference')
                old_diff = self.image('quiz-diff.png', 'yellow').read_bytes()
                page.diff_path = str(Path('quiz-diff.png').resolve())
                with patch.object(check_images, 'expand_pages', return_value=[page]), \
                     patch.object(check_images, 'open_image_diff') as opener, \
                     patch.object(check_images, 'make_image_diff') as build_diff, \
                     redirect_stdout(io.StringIO()):
                    if case == 'build-failure':
                        with patch.object(check_images.Convert, 'write_image', side_effect=RuntimeError('build failed')):
                            self.assertEqual(check_images.main(['--examples-dir', '.', '--check-only', '--workers', '1', '--diff']), 1)
                    else:
                        self.assertEqual(check_images.main(['--examples-dir', '.', '--check-only', '--workers', '1', '--diff']),
                                         int(case != 'unchanged'))
                opener.assert_not_called()
                build_diff.assert_not_called()
                self.assertEqual(Path('quiz-diff.png').read_bytes(), old_diff)

    def test_viewer_failure_warns_with_path_and_keeps_remaining_results(self):
        first, second = self.image('first diff.png').resolve(), self.image('second diff.png').resolve()
        jobs = [check_images.Convert('answer'), check_images.Convert('choice-single')]
        results = [check_images.ImageResult(jobs[0].page_out, False, 'pixels changed', first),
                   check_images.ImageResult(jobs[1].page_out, False, 'dimensions changed', second)]
        def completed(groups, options, show):
            show(results)
            show(results)  # A duplicate completion must not launch extra viewers.
        with patch.object(check_images, 'expand_pages', return_value=jobs), \
             patch.object(check_images, 'collect_groups', side_effect=completed), \
             patch.object(check_images, 'open_image_diff', side_effect=[OSError('no desktop viewer'), None]) as opener, \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(check_images.main(['--examples-dir', '.', '--check-only', '--diff', '--quiet', '--summary']), 1)
        self.assertEqual(opener.call_count, 2)
        self.assertIn(str(first), errors.getvalue())
        self.assertIn('no desktop viewer', errors.getvalue())
        self.assertIn('2 of 2 failed', output.getvalue())
        self.assertIn(''.join(str(second).split()), ''.join(output.getvalue().split()))

    def test_build_failure_retains_previous_image_and_never_starts_browser(self):
        original = self.image('quiz.png').read_bytes()
        self.options.force = True
        driver = Mock()
        with patch.object(check_images, 'run_command', side_effect=subprocess.CalledProcessError(1, ['webquiz'])):
            with self.assertRaises(subprocess.CalledProcessError):
                check_images.Convert('quiz').write_image(self.options, driver)
        driver.assert_not_called()
        self.assertEqual(Path('quiz.png').read_bytes(), original)

    def test_capture_failure_retains_previous_image_and_cleans_temporary_files(self):
        original = self.image('quiz.png').read_bytes()
        self.options.force = self.options.fast = True
        with patch.object(check_images.Convert, 'selenium', side_effect=RuntimeError('capture failed')):
            with self.assertRaisesRegex(RuntimeError, 'capture failed'):
                check_images.Convert('quiz').write_image(self.options, Mock())
        self.assertEqual(Path('quiz.png').read_bytes(), original)
        self.assertEqual(list(Path().glob('.quiz-*.png')), [])

    def test_postprocessing_failure_also_retains_previous_image(self):
        original = self.image('quiz.png').read_bytes()
        self.options.force = self.options.fast = True
        with patch.object(check_images.Convert, 'selenium', self.render), \
             patch.object(check_images, 'run_command', side_effect=subprocess.CalledProcessError(1, ['magick'])):
            with self.assertRaises(subprocess.CalledProcessError):
                check_images.Convert('quiz').write_image(self.options, Mock())
        self.assertEqual(Path('quiz.png').read_bytes(), original)

    def test_capture_waits_without_custom_js_and_captures_full_height(self):
        driver = FakeDriver()
        page = check_images.Convert('quiz', delay=3000)
        with patch.object(check_images.time, 'sleep') as sleep:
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
        page = check_images.Convert('quiz', Question='1:answer', delay=0)
        page.selenium(Path('full.png'), self.options, driver)
        scripts = [event[1] for event in driver.events if event[0] in ('js', 'render')]
        self.assertIn('dataset.webquizStatus', scripts[0])
        self.assertIn("state === 'webquiz_failed'", scripts[0])
        start = next(i for i, script in enumerate(scripts) if "startQuiz(" in script)
        answer = next(i for i, script in enumerate(scripts) if 'checkAnswer(1)' in script)
        self.assertLess(start, answer)
        driver = FakeDriver()
        check_images.Convert('quiz', start=False, delay=0).selenium(Path('start.png'), self.options, driver)
        self.assertFalse(any(event[0] == 'js' and 'startQuiz(' in event[1] for event in driver.events))
        timed = next(page for page in check_images.pages if page.page == 'timed')
        self.assertFalse(timed.start)
        start = next(page for page in check_images.pages if page.page == 'start-page')
        self.assertFalse(start.start)

    def test_generated_action_uses_async_completion_and_failure_is_not_captured(self):
        page = check_images.Convert('quiz', Question='1:answer', delay=0)
        driver = FakeDriver()
        page.selenium(Path('completed.png'), self.options, driver)
        actions = next(event[1] for event in driver.events
                       if event[0] == 'render' and 'checkAnswer(1)' in event[1])
        self.assertIn(page.js, actions)
        self.assertIn('then(() => done(null)', actions)
        action_index = driver.events.index(('render', actions))
        self.assertGreater(driver.events.index(('js', check_images.RESTING_CARD_FOCUS)), action_index)
        original = driver.execute_async_script
        def fail_actions(script):
            return 'delayed action failed' if 'checkAnswer(1)' in script else original(script)
        driver.execute_async_script = fail_actions
        with self.assertRaisesRegex(RuntimeError, 'Capture actions failed: delayed action failed'):
            page.selenium(Path('failed.png'), self.options, driver)
        self.assertFalse(Path('failed.png').exists())

    def test_capture_waits_for_authored_index_before_opening_menu(self):
        Path('quizindex.js').write_text('WQ.quizIndex = [["Quiz", "quiz.html"]];')
        driver = FakeDriver()
        page = check_images.Convert('quiz', js='toggleQuizIndexMenu();', delay=0)
        page.selenium(Path('index.png'), self.options, driver)
        scripts = [event[1] for event in driver.events if event[0] == 'js']
        wait = next(i for i, script in enumerate(scripts) if "getElementById('webquiz-quizindex')" in script)
        opened = next(i for i, script in enumerate(scripts) if script == 'toggleQuizIndexMenu();')
        self.assertLess(wait, opened)
        self.assertIn("index?.dataset.webquizLoad === 'failed'", scripts[wait])
        self.assertIn('Quiz index failed to load:', scripts[wait])

    def test_capture_without_authored_index_does_not_wait_for_one(self):
        driver = FakeDriver()
        check_images.Convert('quiz', delay=0).selenium(Path('no-index.png'), self.options, driver)
        self.assertFalse(any(event[0] == 'js' and 'webquiz-quizindex' in event[1]
                             for event in driver.events))

    def test_timeout_reports_the_stage_and_page_diagnostics(self):
        driver = FakeDriver()
        driver.execute_script = Mock(side_effect=[False, '{"runtime":"undefined","url":"http://localhost/quiz.html"}'])
        with patch.object(check_images.time, 'monotonic', side_effect=[0, 2]):
            with self.assertRaisesRegex(TimeoutError, 'quiz initialisation.*runtime.*undefined'):
                check_images.wait_for(driver, 'return ready;', 1, 'quiz initialisation')

    def test_manual_capture_uses_desktop_layout_above_mobile_breakpoint(self):
        css = (ROOT / 'css/webquiz.scss').read_text()
        breakpoints = [int(width) for width in re.findall(r'@media\s*\(max-width:\s*(\d+)px\)', css)]
        self.assertTrue(breakpoints)
        self.assertGreater(check_images.Convert('quiz').width, max(breakpoints),
                           'Manual screenshots should retain the sidebar and copyright label')

    def test_check_only_never_builds_or_starts_a_browser_or_removes_diffs(self):
        self.image('quiz.png', 'blue')
        self.image('quiz-good.png', 'blue')
        diff = self.image('quiz-diff.png', 'red').read_bytes()
        page = check_images.Convert('quiz')
        page.record_capture(self.options, page.capture_fingerprint(self.options))
        before = {p: p.read_bytes() for p in Path().rglob('*') if p.is_file()}
        self.options.check_only = True
        with patch.object(check_images, 'run_command') as command, \
             patch.object(check_images.Convert, 'modified', side_effect=AssertionError('do not rebuild')):
            driver = Mock()
            self.assertTrue(check_images.Convert('quiz').write_image(self.options, driver))
        command.assert_not_called()
        driver.assert_not_called()
        self.assertEqual(Path('quiz-diff.png').read_bytes(), diff)
        self.assertEqual({p: p.read_bytes() for p in Path().rglob('*') if p.is_file()}, before)
        Path('quiz.png').unlink()
        page = check_images.Convert('quiz')
        self.assertFalse(page.write_image(self.options, driver))
        self.assertIn('missing image', page.issue)
        driver.assert_not_called()

    def test_matching_images_without_render_provenance_are_not_release_evidence(self):
        self.image('quiz.png', 'blue')
        self.image('quiz-good.png', 'blue')
        self.options.check_only = True
        page = check_images.Convert('quiz')
        with patch.object(check_images, 'run_command') as command:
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
        page = check_images.Convert('quiz')
        page.record_capture(self.options, page.capture_fingerprint(self.options))
        self.options.check_only = True
        self.assertTrue(page.write_image(self.options, Mock()))
        stamp = Path('quiz.tex').stat()
        os.utime('quiz.tex', ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 10_000_000_000))
        self.assertTrue(page.write_image(self.options, Mock()))
        Path('quiz.tex').write_text('different question with the same old PNG')
        os.utime('quiz.tex', ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        with patch.object(check_images, 'run_command') as command:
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
        page = check_images.Convert('quiz')
        with patch.object(check_images, 'ROOT', package):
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
        page = check_images.Convert('quiz')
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
        page = check_images.Convert('quiz')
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
        page = check_images.Convert('quiz')
        with patch.object(check_images.Convert, 'selenium', self.render):
            self.assertTrue(page.write_image(self.options, Mock()))
        self.options.update = False
        self.options.check_only = True
        self.assertTrue(page.write_image(self.options, Mock()))
        cache = page.cache_path(self.options).read_bytes()
        image = Path('quiz.png').read_bytes()
        Path('quiz.tex').write_text('changed question')
        self.options.check_only = False
        with patch.object(check_images.Convert, 'selenium', side_effect=RuntimeError('capture failed')):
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
        page = check_images.Convert('quiz', delay=0)
        with patch.object(check_images, 'create_driver', return_value=driver):
            results = check_images.run_group([page], self.options)
        self.assertEqual(results, [('quiz', True, '')])
        self.assertFalse(list(Path().glob('wq-capture-*')))
        self.options.update = False
        self.options.check_only = True
        self.assertTrue(page.write_image(self.options, Mock()))
        driver.quit.assert_called_once()

    @unittest.skipUnless(shutil.which('magick'), 'ImageMagick is needed for render integration')
    def test_identical_recapture_refreshes_provenance_without_replacing_the_png(self):
        self.options.fast = self.options.update = True
        page = check_images.Convert('quiz')
        with patch.object(check_images.Convert, 'selenium', self.render):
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
            page = check_images.Convert(name, delay=0)
            self.assertTrue(page.write_image(self.options, Mock()), page.issue)
        self.assertFalse(list(Path().glob('.*.png')))
        self.assertFalse(list(Path('.check-images-cache').glob('*.png')))

    def test_render_errors_propagate_and_remove_storage_reset_hook(self):
        driver = FakeDriver()
        driver.execute_async_script = Mock(return_value='Image failed')
        with self.assertRaisesRegex(RuntimeError, 'Image failed'):
            check_images.Convert('quiz').selenium(Path('failed.png'), self.options, driver)
        self.assertEqual(driver.events[-1][0], 'Page.removeScriptToEvaluateOnNewDocument')

    def test_capture_blurs_only_the_card_focused_by_navigation(self):
        script = check_images.RESTING_CARD_FOCUS
        result = subprocess.run(['node', '-e', r'''
const vm = require('node:vm'), assert = require('node:assert/strict');
const source = require('node:fs').readFileSync(0, 'utf8');
for (const [id, isCard, tabIndex, expected] of [
    ['question1', true, '-1', true], ['question-2', true, '-1', true],
    ['Q1Form', false, '0', false], ['question-label', true, '-1', false],
    ['question1', true, '0', false], ['question1', false, '-1', false]]) {
    let blurred = false;
    const active = {id, matches(selector) {
        assert.equal(selector, '.question[tabindex="-1"]');
        return isCard && tabIndex === '-1';
    }, blur() {blurred = true;}};
    vm.runInNewContext(source, {document: {activeElement: active}});
    assert.equal(blurred, expected, id);
}
vm.runInNewContext(source, {document: {activeElement: null}});
'''], input=script, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        driver = FakeDriver()
        check_images.Convert('quiz', js='gotoQuestion(1);', delay=0).selenium(Path('resting.png'), self.options, driver)
        commands = [args for name, args in driver.events if name == 'js']
        self.assertLess(commands.index('gotoQuestion(1);'), commands.index(script))

    def test_browser_diagnostics_are_retained_without_hiding_a_capture_error(self):
        driver = FakeDriver()
        original = RuntimeError('Original runtime failed')
        driver.execute_script = Mock(side_effect=[original, {'runtime': 'undefined'}])
        driver.get_log = Mock(return_value=[{'message': 'webquiz.js net::ERR_CONNECTION_RESET'}])
        with self.assertRaises(RuntimeError) as result:
            check_images.Convert('quiz').selenium(Path('failed.png'), self.options, driver)
        self.assertIs(result.exception, original)
        check_images.failure_issue(check_images.Convert('quiz'), original, self.options)
        log = Path('.check-images-logs/quiz.log').read_text()
        self.assertIn('Original runtime failed', log)
        self.assertIn('runtime', log)
        self.assertIn('net::ERR_CONNECTION_RESET', log)
        driver.execute_script = Mock(side_effect=original)
        driver.get_log = Mock(side_effect=RuntimeError('Browser is gone'))
        command = driver.execute_cdp_cmd
        def failed_cleanup(name, arguments):
            if name == 'Page.removeScriptToEvaluateOnNewDocument':
                raise RuntimeError('Browser closed during cleanup')
            return command(name, arguments)
        driver.execute_cdp_cmd = failed_cleanup
        with self.assertRaises(RuntimeError) as result:
            check_images.Convert('quiz').selenium(Path('failed.png'), self.options, driver)
        self.assertIs(result.exception, original)

    def test_theme_patterns_expand_before_selection_without_mutating_definitions(self):
        for name in ['theme-blue', 'theme-default']: Path(name + '.tex').touch()
        definition = check_images.Convert('theme-*')
        jobs = check_images.expand_pages([definition])
        self.assertEqual([j.page_out for j in jobs if check_images.selected_page(j, ['theme-blue.png'])], ['theme-blue'])
        self.assertEqual(definition.page, 'theme-*')
        self.assertEqual(len(check_images.expand_pages([definition])), 2)

    def test_list_does_not_start_browser(self):
        Path('theme-blue.tex').touch()
        with patch.object(check_images, 'create_driver') as driver, redirect_stdout(io.StringIO()) as output:
            result = check_images.main(['--examples-dir', '.', '--list', 'theme-blue'])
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
        with patch.object(check_images.Convert, 'modified', return_value=False):
            self.assertTrue(check_images.Convert('quiz').write_image(self.options, Mock()))

    def test_tools_cli_finds_good_images_from_any_working_directory(self):
        project = Path('project').resolve()
        examples = project / 'doc/examples'
        examples.mkdir(parents=True)
        script = project / 'tools/check_images.py'
        script.parent.mkdir()
        shutil.copyfile(ROOT / 'tools/check_images.py', script)
        shutil.copyfile(ROOT / 'tools/webquiz_process.py', script.parent/'webquiz_process.py')
        (script.parent/'__init__.py').touch()
        (examples / 'answer-string.tex').touch()
        reference = self.image(examples / 'answer-string-good.png', 'blue').read_bytes()
        for directory in [project, project / 'doc', examples, project / 'tools', Path.cwd()]:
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
        with patch.object(check_images.Convert, 'modified', return_value=False), redirect_stdout(io.StringIO()):
            self.assertFalse(check_images.Convert('quiz').write_image(self.options, Mock()))
        self.assertEqual(Path('quiz-good.png').read_bytes(), original)

    def test_missing_reference_fails_and_legacy_reference_is_supported(self):
        self.image('quiz.png')
        page = check_images.Convert('quiz')
        with patch.object(page, 'modified', return_value=False), redirect_stdout(io.StringIO()):
            self.assertFalse(page.write_image(self.options, Mock()))
            shutil.copyfile('quiz.png', 'quiz-test.png')
            self.assertTrue(page.write_image(self.options, Mock()))
        self.assertFalse(Path('quiz-good.png').exists())

    @unittest.skipUnless(shutil.which('magick'), 'ImageMagick is needed for render integration')
    def test_initialise_creates_only_missing_and_update_is_explicit(self):
        page = check_images.Convert('quiz')
        self.options.initialise = self.options.fast = True
        with patch.object(check_images.Convert, 'selenium', self.render):
            self.assertTrue(page.write_image(self.options, Mock()))
            original = Path('quiz-good.png').read_bytes()
            with patch.object(page, 'selenium', side_effect=AssertionError('should retain reference')):
                self.assertTrue(page.write_image(self.options, Mock()))
            self.assertEqual(Path('quiz-good.png').read_bytes(), original)
            self.image('quiz-good.png', 'red')
            self.options.initialise = False
            self.options.update = True
            self.assertTrue(page.write_image(self.options, Mock()))
        self.assertEqual(check_images.image_difference('quiz.png', 'quiz-good.png'), 0)

    def test_initialise_migrates_legacy_reference_without_replacing_it(self):
        original = self.image('quiz-test.png', 'red').read_bytes()
        self.options.initialise = True
        with patch.object(check_images.Convert, 'selenium', side_effect=AssertionError('legacy is already approved')):
            self.assertTrue(check_images.Convert('quiz').write_image(self.options, Mock()))
        self.assertEqual(Path('quiz-good.png').read_bytes(), original)
        self.assertEqual(Path('quiz-test.png').read_bytes(), original)

    def test_main_returns_failure_and_closes_browser_when_capture_fails(self):
        self.options.force = True
        driver = FakeDriver()
        previous = Path.cwd()
        def fail(page, options, get_driver):
            get_driver()
            raise RuntimeError('capture failed')
        with patch.object(check_images, 'pages', [check_images.Convert('quiz')]), \
             patch.object(check_images, 'resolve_driver', return_value={}), \
             patch.object(check_images, 'create_driver', return_value=driver), \
             patch.object(check_images.Convert, 'write_image', fail), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertEqual(check_images.main(['--examples-dir', '.']), 1)
        driver.quit.assert_called_once()
        self.assertEqual(Path.cwd(), previous)

    def test_parallel_cli_reports_each_result_and_propagates_failures(self):
        for name in ['answer', 'answer-string', 'choice-single']:
            Path(name + '.tex').touch()
            self.image(name + '.png', 'blue')
            self.image(name + '-good.png', 'blue' if name != 'answer-string' else 'red')
        for name in ['answer', 'answer-string', 'choice-single']:
            page = next(p for p in check_images.pages if p.page == name)
            page.record_capture(self.options, page.capture_fingerprint(self.options))
        result = subprocess.run([sys.executable, str(ROOT / 'tools/check_images.py'),
            '--examples-dir', str(Path.cwd()), '--check-only', '--workers', '2',
            '^answer$', '^answer-string$', '^choice-single$'], capture_output=True, text=True,
            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, timeout=30)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(set(result.stdout.splitlines()), {
            '✓ answer', '✗ answer-string: 100.000% pixels changed', '✓ choice-single'})
        self.assertEqual(result.stderr, '')

    def test_summary_counts_failures_without_printing_individual_images(self):
        jobs = [check_images.Convert('answer'), check_images.Convert('choice-single')]
        for failed, expected in ((False, 'all 2 passed'), (True, '1 of 2 failed')):
            with self.subTest(failed=failed), patch.object(check_images, 'expand_pages', return_value=jobs), \
                 patch.object(check_images, 'run_group', side_effect=lambda group, options: [
                     (p.page_out, not (failed and p.page_out == 'answer'), 'private detail') for p in group]), \
                 redirect_stdout(io.StringIO()) as output:
                code = check_images.main(['--examples-dir', '.', '--check-only', '--workers', '1', '--summary'])
            self.assertEqual(code, int(failed))
            self.assertEqual(output.getvalue(), ('✗' if failed else '✓') + ' Manual images: ' + expected + '\n')

    def test_explicit_quiet_with_summary_reports_failures_and_total(self):
        jobs = [check_images.Convert('answer'), check_images.Convert('choice-single')]
        with patch.object(check_images, 'expand_pages', return_value=jobs), \
             patch.object(check_images, 'run_group', side_effect=lambda group, options: [
                 (p.page_out, p.page_out != 'answer', 'dimensions changed') for p in group]), \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(check_images.main(['--examples-dir', '.', '--check-only', '--workers', '1',
                                               '--quiet', '--summary']), 1)
        self.assertEqual(output.getvalue(),
            '✗ answer: dimensions changed\n✗ Manual images: 1 of 2 failed\n')

    def test_serial_interruption_reports_completed_and_unfinished_not_total_failures(self):
        jobs = [check_images.Convert(name) for name in ('answer', 'choice-single', 'french')]
        with patch.object(check_images, 'expand_pages', return_value=jobs), \
             patch.object(check_images, 'run_group', side_effect=[
                 [('answer', True, '')], [('choice-single', False, 'pixels changed')], KeyboardInterrupt()]), \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(check_images.main(['--examples-dir', '.', '--check-only', '--workers', '1',
                                               '--quiet', '--summary']), 130)
        text = output.getvalue()
        self.assertIn('choice-single: pixels changed', text)
        self.assertIn('interrupted: 2 completed (1 failed); 1 unfinished', text)
        self.assertNotIn('of 3 failed', text)
        self.assertNotIn('all 3 passed', text)

    def test_interrupted_source_group_preserves_completed_alias_and_cleans_up(self):
        jobs = [check_images.Convert('quiz', page_out=name) for name in ('first', 'second')]
        previous, environment = Path.cwd(), os.environ.copy()
        with patch.object(check_images, 'expand_pages', return_value=jobs), \
             patch.object(check_images.Convert, 'write_image', side_effect=[True, KeyboardInterrupt()]), \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(check_images.main(['--examples-dir', '.', '--check-only', '--workers', '1',
                                               '--quiet', '--summary']), 130)
        self.assertIn('interrupted: 1 completed (0 failed); 1 unfinished', output.getvalue())
        self.assertEqual(Path.cwd(), previous)
        self.assertEqual(dict(os.environ), environment)

    def test_coordinator_keeps_progress_when_dispatch_is_interrupted(self):
        jobs = [check_images.Convert(name) for name in ('answer', 'choice-single')]
        def interrupted(function, items, workers, on_result, *, on_progress, on_error):
            on_progress(0, [check_images.ImageResult('answer', True, '')])
            raise KeyboardInterrupt
        with patch.object(check_images, 'expand_pages', return_value=jobs), \
             patch.object(check_images, 'run_tasks', side_effect=interrupted), \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(check_images.main(['--examples-dir', '.', '--check-only', '--workers', '2', '--summary']), 130)
        self.assertIn('interrupted: 1 completed (0 failed); 1 unfinished', output.getvalue())

    @unittest.skipUnless(os.name in ('posix', 'nt'), 'Native process signalling required')
    def test_real_serial_cli_cancellation_stops_owned_native_children(self):
        from process_cancellation import check_cancelled
        check_cancelled(self, ROOT, 'images', workers=1)

    @unittest.skipUnless(os.name in ('posix', 'nt'), 'Native process signalling required')
    def test_real_parallel_cli_cancellation_stops_active_and_detached_children(self):
        from process_cancellation import check_cancelled
        check_cancelled(self, ROOT, 'images')

    @unittest.skipUnless(os.name == 'posix', 'POSIX process-group signals required')
    def test_whole_group_image_cancellation_keeps_completed_results(self):
        from process_cancellation import check_cancelled
        check_cancelled(self, ROOT, 'images', whole_group=True)

    def test_source_aliases_share_a_group_but_not_other_sources(self):
        jobs = [check_images.Convert('simple', page_out='simple-html'),
                check_images.Convert('answer'), check_images.Convert('simple', src='pdf', page_out='simple-pdf')]
        groups = check_images.group_pages(jobs)
        self.assertEqual([[p.page_out for p in group] for group in groups],
                         [['simple-html', 'simple-pdf'], ['answer']])

    def test_capture_explicitly_sets_scale_and_reproducible_state_and_waits_for_svg(self):
        driver = FakeDriver()
        check_images.Convert('quiz', delay=0).selenium(Path('quiz.png'), self.options, driver)
        metrics = next(args for name, args in driver.events if name == 'Emulation.setDeviceMetricsOverride')
        self.assertEqual(metrics, dict(width=800, height=900, deviceScaleFactor=2, mobile=False))
        script = next(args['source'] for name, args in driver.events if name == 'Page.addScriptToEvaluateOnNewDocument')
        self.assertIn('Math.random =', script)
        self.assertIn('CaptureDate.now', script)
        self.assertTrue(any(name == 'js' and 'contentDocument' in script for name, script in driver.events))

    def test_capture_waits_for_pending_quiz_actions_before_math_and_paint(self):
        driver = FakeDriver()
        check_images.wait_for_rendering(driver, 2)
        script = next(value for name, value in driver.events if name == 'render')
        result = subprocess.run(['node', '-e', r"""
const fs=require('node:fs'), assert=require('node:assert/strict');
const script=fs.readFileSync(0,'utf8');
let release, rendered=false, finished=false;
const idle=new Promise(resolve=>release=resolve);
global.window={webQuizWhenIdle:()=>idle,MathJax:{startup:{promise:Promise.resolve()},typesetPromise:()=>{rendered=true;return Promise.resolve();}}};
global.MathJax=window.MathJax;
global.document={images:[]};
global.requestAnimationFrame=callback=>queueMicrotask(callback);
new Function(script)(error=>{assert.equal(error,null);finished=true;});
(async()=>{
 await Promise.resolve();assert.equal(rendered,false);assert.equal(finished,false);
 release();await new Promise(resolve=>setImmediate(resolve));
 assert.equal(rendered,true);assert.equal(finished,true);
})().catch(error=>{console.error(error);process.exitCode=1;});
"""], input=script, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_capture_resets_scoped_storage_and_repeats_the_random_sequence(self):
        driver = FakeDriver()
        check_images.Convert('quiz', delay=0).selenium(Path('quiz.png'), self.options, driver)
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
        with patch.object(check_images.shutil, 'get_terminal_size', return_value=os.terminal_size((80, 24))):
            check_images.report_image('quiz', False, 'dimensions changed', stream=stream)
            self.assertEqual(stream.getvalue(), '✗ quiz: dimensions changed\n')
            stream.isatty = lambda: True
            check_images.report_image('quiz', True, stream=stream)
            reset = '\033[0m\033[39m\033[49m'
            self.assertIn('\033[1;38;2;34;139;34m✓' + reset + ' quiz', stream.getvalue())
            before = stream.getvalue()
            check_images.report_image('quiet pass', True, quiet=True, stream=stream)
            self.assertEqual(stream.getvalue(), before)
            check_images.report_image('failed', False, '\033[31mNested error', quiet=True, stream=stream)
            self.assertNotIn('\033[31mNested', stream.getvalue())
            self.assertIn('\033[1;31m✗' + reset + ' failed: Nested error', stream.getvalue())
            self.assertTrue(stream.getvalue().endswith('Nested error' + reset + '\n'))

    def test_reports_reset_every_terminal_line_and_discard_nested_styles(self):
        stream = io.StringIO()
        stream.isatty = lambda: True
        reset = '\033[0m\033[39m\033[49m'
        with patch.object(check_images.shutil, 'get_terminal_size', return_value=os.terminal_size((32, 24))):
            check_images.report_image('failed', False,
                '\033[90mThe grey diagnostic is too long for the terminal\033[31m', stream=stream)
            check_images.report_image('\033[90mpassed', True, stream=stream)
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
        with patch.object(check_images.shutil, 'get_terminal_size', return_value=os.terminal_size((28, 24))):
            check_images.report_image(name, False, issue, stream=stream)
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
        with patch.object(check_images.shutil, 'get_terminal_size', return_value=os.terminal_size((80, 24))):
            check_images.report_image(name, False, issue, stream=stream)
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
            self.assertIn(str(check_images.ROOT / 'latex'), os.environ['TEXINPUTS'])
            Path('quizindex.js').write_text('changed only in isolated job')
            raise RuntimeError('capture failed')
        self.options.force = True
        with patch.object(check_images.Convert, 'write_image', fail):
            results = check_images.run_group([check_images.Convert('quiz')], self.options)
        self.assertFalse(results[0][1])
        self.assertIn('capture failed', results[0][2])
        self.assertIn('capture failed', Path('.check-images-logs/quiz.log').read_text())
        self.assertEqual(Path('quizindex.js').read_text(), 'index')
        self.assertEqual(Path.cwd(), previous)
        self.assertEqual(dict(os.environ), old_env)
        self.assertFalse(list(Path().glob('wq-capture-*')))

    def test_input_strings_are_escaped_and_random_fixture_uses_public_ordering(self):
        page = check_images.Convert('quiz', Question="1:l'école: française")
        self.assertIn('l\'\\u00e9cole: fran\\u00e7aise', page.js)
        random = next(page for page in check_images.pages if page.page == 'random')
        self.assertIn('WQ.setQuestionOrder([4,3,2,1])', random.js)
        self.assertNotIn('questionOrder=', random.js)

    def test_generated_actions_wait_for_delayed_checks_before_next_navigation(self):
        page = check_images.Convert('quiz', Question='1:first|2:second',
            question='3:1|4:2:', js='events.push("before");', js_end='events.push("after");')
        result = subprocess.run(['node', '-e', r'''
const fs=require('node:fs'), assert=require('node:assert/strict');
const actions=fs.readFileSync(0,'utf8'), events=[], pending=new Set();
global.window=global;
global.events=events;
global.document={forms:Object.fromEntries([1,2,3,4].map(q=>['Q'+q+'Form',{
 elements:{response:{value:''}},choices:[{checked:false},{checked:false}],
 querySelectorAll(){return this.choices;}
}]))};
global.gotoQuestion=q=>{assert.equal(pending.size,0,'Navigation outran a pending check');events.push('goto'+q);};
global.checkAnswer=q=>{
 events.push('check'+q);
 if(q===3){events.push('done3');return true;}
 const promise=new Promise(resolve=>setTimeout(()=>{events.push('done'+q);pending.delete(promise);resolve(true);},5));
 pending.add(promise);return promise;
};
global.webQuizWhenIdle=()=>Promise.all([...pending]).then(()=>events.push('idle'));
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction(actions)().then(()=>{
 assert.deepEqual(events,['before','goto1','check1','done1','idle','goto2','check2','done2','idle','goto3','check3','done3','idle','after']);
 assert.equal(document.forms.Q1Form.elements.response.value,'first');
 assert.equal(document.forms.Q2Form.elements.response.value,'second');
 assert.equal(document.forms.Q3Form.choices[0].checked,true);
 assert.equal(document.forms.Q4Form.choices[1].checked,true);
}).catch(error=>{console.error(error);process.exitCode=1;});
'''], input=page.js, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


    def test_registry_covers_maintained_quiz_examples(self):
        examples = ROOT / 'doc/examples'
        covered = {page.page for page in check_images.expand_pages(check_images.pages, examples)}
        maintained = set()
        for source in examples.glob('*.tex'):
            # An old interactive debugging probe and generated PSTricks fragments
            # are not standalone manual examples, even when they use webquiz.cls.
            if source.stem == 'breadcrumbs-user' or source.stem.startswith('pst2pdf-fig-'):
                continue
            if re.search('\\\\documentclass\\s*(?:\\[[^\\]]*\\]\\s*)?\\{webquiz\\}',
                         source.read_text(encoding='utf-8')):
                maintained.add(source.stem)
        self.assertTrue(maintained)
        self.assertFalse(maintained - covered, 'Missing screenshot definitions: ' +
                         ', '.join(sorted(maintained - covered)))
        self.assertIn('external-marking', covered)

    def test_external_capture_selects_source_question_without_submitting(self):
        page = next(page for page in check_images.pages if page.page == 'external-marking')
        self.assertTrue(page.start)
        self.assertIn('gotoSourceQuestion(1)', page.js)
        self.assertNotIn('gotoQuestion(', page.js)
        self.assertNotIn('submitQuiz(', page.js)
        result = subprocess.run([sys.executable, str(ROOT / 'tools/check_images.py'),
            '--examples-dir', str(ROOT / 'doc/examples'), '--list', 'external-marking'],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'external-marking')
        self.assertFalse((ROOT / 'doc/examples/makeimages.py').exists())

    def test_capture_keys_stay_outside_served_directory_and_are_always_cleaned(self):
        keys = []
        def render(page, options, get_driver):
            config = Path('capture.webquizrc').read_text()
            value = next(line.split('=', 1)[1].strip() for line in config.splitlines()
                         if line.startswith('api-directory'))
            private = Path(json.loads(value))
            self.assertTrue(private.is_dir())
            self.assertFalse(private.resolve().is_relative_to(self.options.examples_dir.resolve()))
            (private / 'quiz.json').write_text('private model answer')
            keys.append(private)
            return True
        self.options.force = True
        self.options.cleaning = False
        with patch.object(check_images.Convert, 'write_image', render):
            result = check_images.run_group([check_images.Convert('quiz')], self.options)
        self.assertEqual(result, [('quiz', True, '')])
        self.assertTrue(keys)
        self.assertTrue(all(not path.exists() for path in keys))

    def test_seed_copies_shared_and_nested_author_inputs_without_stale_products(self):
        files = {'shared.tex': 'Shared question', 'parts/question.tex': 'Nested input',
                 'figures/diagram.png': 'PNG input', 'figures/drawing.svg': 'SVG input',
                 'figures/photo.webp': 'WebP input', 'data/table.dat': 'Author data',
                 'figures/printable.pdf': 'Authored PDF', 'quizindex.js': 'Index script',
                 'quiz.html': 'Stale page', 'quiz.pdf': 'Generated PDF',
                 'quiz.aux': 'Stale references', 'quiz0x.svg': 'Generated diagram',
                 'pst2pdf-fig-1.tex': 'Generated fragment', 'quiz-good.png': 'Reference',
                 'quiz.png': 'Cached screenshot', 'quiz/wq-quiz.js': 'Generated data',
                 'quiz/assets/part.tex': 'Authored input in matching subdirectory',
                 'quiz/diagram.png': 'Authored diagram in matching subdirectory',
                 'quiz/image-' + 'a' * 64 + '.svg': 'Generated immutable diagram',
                 'quiz/quiz.css': 'Generated stylesheet', 'quiz/quizindex.js': 'Copied index',
                 'keys/quiz.json': 'Private answer key', '.check-images-cache/quiz.json': 'Cache'}
        for name, text in files.items():
            path = Path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            check_images.seed_workspace(directory, [check_images.Convert('quiz')], self.options,
                                        directory / 'private')
            for name in ('quiz.tex', 'shared.tex', 'parts/question.tex', 'figures/diagram.png',
                         'figures/drawing.svg', 'figures/photo.webp', 'data/table.dat',
                         'figures/printable.pdf', 'quizindex.js', 'quiz/assets/part.tex', 'quiz/diagram.png'):
                self.assertEqual((directory / name).read_bytes(), Path(name).read_bytes())
            for name in set(files) - {'shared.tex', 'parts/question.tex', 'figures/diagram.png',
                                     'figures/drawing.svg', 'figures/photo.webp', 'data/table.dat',
                                     'figures/printable.pdf', 'quizindex.js', 'quiz/assets/part.tex', 'quiz/diagram.png'}:
                self.assertFalse((directory / name).exists(), name)
            page = check_images.Convert('quiz')
            previous = page.capture_fingerprint(self.options)
            Path('parts/question.tex').write_text('Changed shared question')
            self.assertNotEqual(page.capture_fingerprint(self.options), previous)

    @unittest.skipUnless(shutil.which('make4ht') and shutil.which('magick'), 'TeX/ImageMagick are required')
    def test_native_capture_overrides_document_directories_and_builds_shared_inputs(self):
        index = 'WQ.quizIndex = [["Quiz list", "quiz.html"]];\n'
        Path('quizindex.js').write_text(index)
        Path('quiz/assets').mkdir(parents=True)
        Path('figures').mkdir()
        self.image('quiz/diagram.png', 'black', (20, 10))
        Path('figures/drawing.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
        Path('quiz/assets/part.tex').write_text(r'\begin{question}Private word. '
            r'\includegraphics[width=1cm]{quiz/diagram.png}\answer{private-secret}\end{question}')
        Path('quiz.tex').write_text(r'\documentclass[markingmode=grade,markingapi={/api},'
            r'apidirectory={keys},webdirectory={redirected}]{webquiz}'
            r'\usepackage{graphicx}\title{Private capture}\begin{document}'
            r'\input{quiz/assets/part.tex}\end{document}')
        self.options.force = self.options.update = True
        self.options.cleaning = False
        commands = []
        native_command = check_images.run_command
        def run(command):
            commands.append(command)
            return native_command(command)
        def render(page, output, options, driver):
            self.assertTrue((options.capture_directory / 'quiz.html').is_file())
            self.assertEqual((options.capture_directory / 'quizindex.js').read_text(), index)
            self.assertTrue(Path('figures/drawing.svg').is_file())
            self.assertFalse(Path.cwd().is_relative_to(self.options.examples_dir))
            self.assertFalse(Path('redirected').exists())
            self.assertFalse(Path('keys').exists())
            self.assertFalse(list(Path.cwd().rglob('*.json')))
            private = list(options.private_keys.glob('*.json'))
            self.assertTrue(private)
            self.assertTrue(any('private-secret' in path.read_text() for path in private))
            self.assertFalse(list(options.capture_directory.rglob('*.tex')))
            self.assertFalse(list(options.capture_directory.rglob('*.xml')))
            self.assertFalse(list(options.capture_directory.rglob('*.json')))
            self.assertFalse(any('private-secret' in path.read_text(errors='replace')
                                 for path in options.capture_directory.rglob('*') if path.is_file()))
            self.image(output, 'blue')
        with patch.object(check_images, 'run_command', side_effect=run), \
             patch.object(check_images, 'create_driver', return_value=FakeDriver()), \
             patch.object(check_images.Convert, 'selenium', render):
            results = check_images.run_group([check_images.Convert('quiz', delay=0)], self.options)
        self.assertEqual(results, [('quiz', True, '')], results)
        command = next(command for command in commands if '--latex' in command)
        self.assertIn('--api-directory', command)
        self.assertIn('--web-directory', command)
        self.assertFalse(Path(command[command.index('--api-directory') + 1]).exists())
        self.assertEqual(Path('quiz/quizindex.js').read_text(), index)
        self.assertIn('index.src = "quiz/quizindex.js"', Path('quiz.html').read_text())
        self.assertFalse(any('private-secret' in path.read_text(errors='replace')
                             for path in Path.cwd().rglob('*.js')))

    def test_encrypted_reader_needs_the_key_from_its_matching_html(self):
        resources = Path('quiz')
        resources.mkdir()
        model = {'markingMode': 'store', 'feedback': True, 'questions': [None,
                 {'type': 'input', 'comparison': 'string', 'answer': 'réponse privée'}]}
        first = encode_specifications(model)
        source = resources / 'wq-quiz.js'
        source.write_text(first, encoding='ascii')
        with self.assertRaises((OSError, ValueError)):
            check_images.read_specifications(source)
        first_html = '<meta name="webquiz-data-key" content="' + first.key + '">'
        Path('quiz.html').write_text(first_html)
        self.assertEqual(check_images.read_specifications(source), model)
        Path('cached.html').write_text(first_html)
        second = encode_specifications(model)
        Path('quiz.html').write_text('<meta name="webquiz-data-key" content="' + second.key + '">')
        with self.assertRaises(ValueError):
            check_images.read_specifications(source)
        self.assertEqual(check_images.read_specifications(source, html_path=Path('cached.html')), model)
        self.assertNotIn(first.key, source.read_text())
        self.assertNotIn('réponse', source.read_text())

    def test_publication_keeps_an_encrypted_capture_paired_with_its_html_key(self):
        data = {'markingMode': 'store', 'questions': [None,
                {'type': 'input', 'comparison': 'string', 'answer': 'protected model'}]}
        script = encode_specifications(data)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / 'quiz').mkdir()
            (directory / 'quiz/wq-quiz.js').write_text(script)
            (directory / 'quiz.html').write_text('<meta name="webquiz-data-key" content="' + script.key + '">')
            check_images.publish_quiz(check_images.Convert('quiz'), directory, Path.cwd())
        self.assertEqual(check_images.read_specifications(Path('quiz/wq-quiz.js')), data)
        self.assertIn(script.key, Path('quiz.html').read_text())
        self.assertNotIn(script.key, Path('quiz/wq-quiz.js').read_text())

    def publication_fixture(self, directory):
        resources = directory / 'quiz'
        resources.mkdir(parents=True)
        data = {'markingMode': 'grade', 'externalMarking': True, 'feedback': False,
                'questions': [None, {'type': 'input'}]}
        encoded = encode_specifications(data)
        (resources / 'wq-quiz.js').write_text(encoded)
        (directory / 'quiz.html').write_text('new public questions')
        return resources

    def test_publication_excludes_private_answer_keys(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.publication_fixture(directory)
            private = directory / '.webquiz-private'
            private.mkdir()
            (private / 'quiz.json').write_text('private answers')
            check_images.publish_quiz(check_images.Convert('quiz'), directory, Path.cwd())
        self.assertEqual(Path('quiz.html').read_text(), 'new public questions')
        self.assertFalse(list(Path('quiz').glob('*.json')))
        self.assertFalse(Path('.webquiz-private').exists())

    def test_external_publication_rejects_previous_browser_answer_files(self):
        Path('quiz').mkdir()
        old = encode_specifications({'questions': [None,
            {'type': 'input', 'answer': 'old secret'}]})
        Path('quiz/wq-old.js').write_text(old)
        Path('quiz.html').write_text('old public questions')
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.publication_fixture(directory)
            with self.assertRaisesRegex(ValueError, 'clean public quiz directory'):
                check_images.publish_quiz(check_images.Convert('quiz'), directory, Path.cwd())
        self.assertEqual(Path('quiz.html').read_text(), 'old public questions')
        self.assertEqual(Path('quiz/wq-old.js').read_text(), old)
        self.assertFalse(Path('quiz/wq-quiz.js').exists())

    def test_external_publication_retains_safe_earlier_external_versions(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            resources = self.publication_fixture(directory)
            Path('quiz').mkdir()
            old = (resources / 'wq-quiz.js').read_text()
            Path('quiz/wq-old.js').write_text(old)
            check_images.publish_quiz(check_images.Convert('quiz'), directory, Path.cwd())
        self.assertEqual(Path('quiz/wq-old.js').read_text(), old)
        self.assertEqual(Path('quiz.html').read_text(), 'new public questions')


if __name__ == '__main__':
    unittest.main()
