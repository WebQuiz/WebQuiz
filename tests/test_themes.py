"""Compile every theme and check contrast against the surfaces actually used."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT / "webquiz"))
from tools.webquiz_build import sass_executable
from webquiz_config import THEMES
SASS = sass_executable()
COLOUR_BLOCK = re.compile(r'(:root|html:root:root|html\[data-webquiz-theme="?(\w+)"?\])\{(--wq-color-scheme[^}]*)\}')
READER_THEMES = {'light': 'light', 'dark': 'sleek', 'contrast': 'contrast'}


LAYOUT = {'content-width', 'font-size', 'line-height', 'card-padding', 'control-gap'}


def palettes(css):
    """Return each block of colour properties, labelled by its selector and media query."""
    found = {}
    for match in COLOUR_BLOCK.finditer(css):
        before = css[:match.start()]
        # A palette inside a media query directly follows the opening brace.
        media = re.search(r'@media ?([^{}]+)\{$', before)
        name = (match[2] or 'own') + (' ' + media[1].strip() if media else '')
        properties = {key.strip().removeprefix('--wq-'): value.strip()
                      for key, value in (item.split(':', 1) for item in match[3].split(';') if item)}
        found[name] = {key: value for key, value in properties.items() if key not in LAYOUT}
    return found


def contrast(first, second):
    """WCAG relative luminance for opaque colours emitted by the Sass compiler."""
    def luminance(value):
        if re.fullmatch(r'#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?', value):
            digits = value[1:]
            if len(digits) == 3:
                digits = ''.join(char * 2 for char in digits)
            channels = [int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        else:
            # Dart Sass retains fractional channels from color.mix() instead of
            # rounding them to hex as Ruby Sass does. Accept either spelling.
            match = re.fullmatch(r'rgba?\(([^)]+)\)', value)
            if not match:
                raise ValueError('Expected an opaque RGB colour, got ' + value)
            parts = re.split(r'[,\s/]+', match[1].strip())
            if len(parts) == 4 and parts[-1] in ('1', '1.0', '100%'):
                parts.pop()
            if len(parts) != 3:
                raise ValueError('Expected an opaque RGB colour, got ' + value)
            channels = [float(c[:-1]) / 100 if c.endswith('%') else float(c) / 255 for c in parts]
        channels = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                    for c in channels]
        return sum(c * weight for c, weight in zip(channels, (0.2126, 0.7152, 0.0722)))
    values = sorted((luminance(first), luminance(second)))
    return (values[1] + 0.05) / (values[0] + 0.05)


class ContrastParsingTests(unittest.TestCase):
    def test_hex_and_sass_rgb_spellings_have_the_same_luminance(self):
        for value in ('#ffffff', '#fff', 'rgb(255, 255, 255)', 'rgb(100% 100% 100%)',
                      'rgba(255 255 255 / 1)'):
            self.assertEqual(contrast(value, '#000'), 21)
        self.assertAlmostEqual(contrast('rgb(10.5, 20.25, 30.75)', '#fff'),
                               contrast('#fff', 'rgb(10.5 20.25 30.75)'))
        with self.assertRaises(ValueError):
            contrast('rgba(255, 255, 255, 0.5)', '#000')


@unittest.skipUnless(SASS, 'Sass is needed to verify compiled theme colours')
class ThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.colours = {}
        cls.stylesheets = {}
        with tempfile.TemporaryDirectory(prefix='webquiz-theme-check-') as directory:
            directory = Path(directory)
            map_option = '--no-source-map'
            for source in sorted((ROOT / 'css').glob('webquiz-*.scss')):
                output = directory / source.with_suffix('.css').name
                subprocess.run([SASS, '--style', 'compressed', map_option, str(source), str(output)],
                               cwd=directory, text=True, capture_output=True, check=True)
                css = output.read_text(encoding='utf-8')
                cls.stylesheets[source.stem] = css
                for name, colours in palettes(css).items():
                    cls.colours[source.stem + ' ' + name] = colours
        cls.own = {theme: palettes(css)['own'] for theme, css in cls.stylesheets.items()}

    def test_known_themes_match_the_stylesheets(self):
        self.assertEqual({'webquiz-' + theme for theme in THEMES}, set(self.stylesheets))

    def test_every_stylesheet_contains_the_reader_palettes(self):
        """The menu must work without loading, or bundling, another stylesheet."""
        for theme, css in self.stylesheets.items():
            with self.subTest(theme=theme):
                found = palettes(css)
                for choice, source in READER_THEMES.items():
                    self.assertEqual(found[choice], self.own['webquiz-' + source])
                scheme = 'light' if found['own']['color-scheme'] == 'dark' else 'dark'
                self.assertEqual(found[f'auto (prefers-color-scheme: {scheme})'], found[scheme])
                self.assertNotIn(f'auto (prefers-color-scheme: {found["own"]["color-scheme"]})', found)
                self.assertEqual(found['auto (prefers-contrast: more)'], found['contrast'])
                for name in ('contrast (prefers-color-scheme: dark)',
                             'auto (prefers-contrast: more)and (prefers-color-scheme: dark)'):
                    self.assertEqual(found[name], self.own['webquiz-darkcontrast'])
                for name, colours in found.items():
                    self.assertEqual(colours.keys(), found['own'].keys(), name)

    def test_rules_take_every_colour_from_the_palette(self):
        for theme, css in self.stylesheets.items():
            with self.subTest(theme=theme):
                rules = COLOUR_BLOCK.sub('', re.sub(r'/\*[\s\S]*?\*/', '', css))
                self.assertEqual(re.findall(r':[^:;{}]*(?:#[0-9a-fA-F]{3,8}|rgb\([^)]*\))[^;{}]*', rules), [])
                self.assertEqual(set(re.findall(r'var\(--wq-([\w-]+)', rules))
                    - self.own[theme].keys(), LAYOUT | {'question-grid-width', 'question-columns'})

    def test_high_contrast_themes_reach_the_enhanced_text_ratio(self):
        for theme in ('webquiz-contrast', 'webquiz-darkcontrast'):
            colours = self.own[theme]
            for foreground, backgrounds in {
                'text': ('panel', 'surface', 'feedback-background', 'answered-background'),
                'muted': ('panel', 'surface'), 'heading': ('panel', 'surface', 'feedback-background'),
                'button-text': ('button', 'button-hover'), 'rule': ('panel',),
                'control-border': ('panel', 'surface'), 'success': ('surface', 'success-background'),
                'error': ('surface', 'error-background'), 'first-try': ('surface', 'first-try-background'),
            }.items():
                for background in backgrounds:
                    with self.subTest(theme=theme, foreground=foreground, background=background):
                        self.require_contrast(theme, colours, foreground, background, 7)

    def test_release_verification_compares_css_bytes_instead_of_timestamps(self):
        from tools.webquiz_build import validate_themes
        import os,time
        with tempfile.TemporaryDirectory(prefix='webquiz-css-freshness-') as directory:
            root=Path(directory);(root/'css').mkdir()
            source=ROOT/'css/webquiz-default.scss'
            for name in ('webquiz.scss',source.name):
                shutil.copyfile(ROOT/'css'/name,root/'css'/name)
            target=root/'css'/source.with_suffix('.css').name
            subprocess.run([SASS,'--style','compressed','--no-source-map',str(root/'css'/source.name),str(target)],check=True,capture_output=True)
            os.utime(target,(0,0))
            self.assertIn('match',validate_themes(root))
            target.write_text('body{color:magenta}')
            future=time.time()+60;os.utime(target,(future,future))
            with self.assertRaisesRegex(ValueError,'differs'):
                validate_themes(root)

    def test_compressed_stylesheets_retain_theme_license_notices(self):
        for theme, css in self.stylesheets.items():
            with self.subTest(theme=theme):
                notice = re.match(r'/\*![\s\S]*?\*/', css)
                self.assertIsNotNone(notice)
                self.assertIn(theme + '.css', notice[0])
                self.assertIn('Copyright (C)', notice[0])
                self.assertIn('GNU General Public License', notice[0])
                self.assertIn('This file is part of the WebQuiz system.', notice[0])
                self.assertEqual(css.count('This file is part of the WebQuiz system.'), 1)

    def require_contrast(self, theme, colours, foreground, background, minimum):
        ratio = contrast(colours[foreground].strip(), colours[background].strip())
        self.assertGreaterEqual(ratio, minimum,
            f'{theme}: {foreground} on {background} is only {ratio:.2f}:1; needs {minimum}:1')

    def test_text_and_status_colours_are_readable_on_their_real_surfaces(self):
        self.assertTrue(self.colours, 'No theme palettes were found')
        for theme, colours in self.colours.items():
            for foreground, backgrounds in {
                'text': ('panel', 'surface', 'feedback-background', 'answered-background',
                         'success-background', 'error-background', 'first-try-background'),
                'button-text': ('button', 'button-hover'),
                'muted': ('panel', 'surface'),
                'heading': ('panel', 'surface', 'feedback-background'),
                'accent': ('panel', 'surface', 'feedback-background'),
                'success': ('surface', 'success-background'),
                'error': ('surface', 'error-background'),
                'first-try': ('surface', 'first-try-background'),
            }.items():
                for background in backgrounds:
                    with self.subTest(theme=theme, foreground=foreground, background=background):
                        self.require_contrast(theme, colours, foreground, background, 4.5)

    def test_interactive_boundaries_and_focus_indicators_are_distinguishable(self):
        for theme, colours in self.colours.items():
            for foreground in ('control-border', 'heading'):
                for background in ('panel', 'surface', 'answered-background', 'success-background',
                                   'error-background', 'first-try-background'):
                    with self.subTest(theme=theme, foreground=foreground, background=background):
                        self.require_contrast(theme, colours, foreground, background, 3)

            # Filled buttons may use the same colour for their border and fill.
            # Their outline must remain distinguishable from the surrounding
            # panel; the text contrast above covers the interior independently.
            with self.subTest(theme=theme, foreground='button-border', background='panel'):
                self.require_contrast(theme, colours, 'button-border', 'panel', 3)


if __name__ == '__main__':
    unittest.main()
