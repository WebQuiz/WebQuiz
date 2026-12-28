#!/usr/bin/env python3
r'''
------------------------------------------------------------------------------
    webquiz_makequiz | build and generate the quiz page using webquiz_xml
                        | and webquiz_layout
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL)
                  http://www.gnu.org/licenses/

    This file is part of the WebQuiz system.

    <andrew.mathas@gmail.com>
    <Donald.Taylor@sydney.edu.au>
------------------------------------------------------------------------------
'''
import subprocess
import hashlib
import io
import tempfile
from contextlib import contextmanager
from pathlib import Path
import json
import shutil
import os
import re
import shlex
import secrets
from html import escape, unescape
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit

import webquiz_templates
import webquiz_author
import webquiz_resources
import webquiz_util
import webquiz_xml
from webquiz_codec import decode_specifications, encode_specifications, KEY_META_NAME, obsolete_specifications


def validate_quiz_filename(filename):
    """Reject basename characters unsafe in compiler commands or public URLs.

    Spaces and Unicode names are supported. make4ht constructs shell commands
    internally, and generated resource URLs use the public quiz basename, so
    quoting only our subprocess argument list cannot make every name safe.
    """
    unsupported = set("\"'`$\\{}?#%<>|:&;()[]*!^~")
    invalid = sorted({character for character in Path(filename).name
                      if character in unsupported or ord(character) < 32
                      or 127 <= ord(character) <= 159})
    if invalid:
        raise ValueError('quiz filename contains unsupported characters: '
                         + ', '.join(repr(character) for character in invalid)
                         + '; rename the source file to remove them')


def question_grid_columns(count):
    """Balance empty cells and grid shape without making the menu too wide."""
    if count <= 3:
        return max(1, count)

    def score(columns):
        rows = (count + columns - 1) // columns
        # Favour filled rows and a roughly square grid; break ties horizontally.
        return (2 * (rows * columns - count) + abs(columns - rows), -columns)

    # Keep at least two rows, and limit larger quizzes to five columns.
    return min(range(2, min(5, (count + 1) // 2) + 1), key=score)


#################################################################################
class MakeWebQuiz(object):
    """
    Convert a webquiz latex file to an online quiz.

    There are several steps:
      1. If given a LaTeX file then run htlatex/make4ht on the latex file to generate an
         xml file for the quiz that has all LaTeS markup converted to html.
      2. Read in the xml file version of the quiz
      3. Spit out the html version

    The HTMl is constructed using the template strings in webquiz_templates
    """
    # attributes that will form part of the generated web page
    header         = ''  # page header: title, meta data, links
    css            = ''  # css specifications
    javascript     = ''  # javascript code
    quiz_questions = ''  # the main quiz page
    side_menu      = ''  # the left hand quiz menu

    def __init__(self, quiz_name, quiz_file, options, settings, metadata):
        self.options = options
        self.settings = settings
        self.metadata = metadata
        self.quiz_file, extension = os.path.splitext(quiz_file)
        self.quiz_name = quiz_name
        try:
            validate_quiz_filename(quiz_file)
            validate_quiz_filename(quiz_name)
        except ValueError as error:
            self.webquiz_error(str(error))
        # make4ht normalizes whitespace in the TeX job name. Keep its private
        # products separate from the public, author-selected quiz filename.
        self.compile_name = re.sub(r'\s', '_', Path(self.quiz_file).name)
        self.source_extension = extension
        self.webquiz_url = settings['webquiz_url'].rstrip('/')

        self.pending_outputs = {}
        self.resource_dependencies = {}
        self.immutable_outputs = set()
        self.private_outputs = set()
        # TeX4ht emits <jobname>.html too. Keep it away from the published page,
        # and leave relative author inputs resolving from the source directory.
        with self.build_workspace(extension) as directory:
            self.build_directory = directory
            self.xml_file = (directory / (Path(self.quiz_name).name + '.xml')
                             if extension == '.tex' else Path(self.quiz_name + '.xml'))
            self.make_quiz(extension)

    @contextmanager
    def build_workspace(self, extension):
        if extension != '.tex':
            yield Path('.')
            return
        directory = Path(tempfile.mkdtemp(prefix='.webquiz-build-', dir='.'))
        debugging = getattr(self.options, 'debugging', False)
        try:
            # Cross-references/draft builds can reuse auxiliaries without ever
            # allowing the compiler to modify the author's existing sidecars.
            for suffix in ('.aux', '.4ct', '.4tc', '.xref', '.toc', '.out'):
                source = Path(self.quiz_file + suffix)
                if source.is_file():
                    shutil.copy2(source, directory / (self.compile_name + suffix))
            yield directory
        finally:
            if debugging and getattr(getattr(self, 'quiz', None), 'marking_mode', 'store') != 'grade':
                self.options.talk(f'TeX4ht build files retained in {directory}')
            else:
                shutil.rmtree(directory)

    def make_quiz(self, extension):
        # An XML input may have an author-supplied companion stylesheet. Copy
        # it during publication without moving or overwriting that input file.
        if extension == '.xml':
            css_file = Path(self.quiz_name + '.css')
            if css_file.is_file():
                self.stage_stylesheet(css_file)
        # run htlatex only if quiz_file has a .tex extension
        if extension == '.tex':
            self.htlatex_quiz_file()

        self.read_xml_file()
        self.check_author_values()
        if getattr(self.options, 'report_settings', False):
            return
        if getattr(self.options, 'scorm', False):
            if self.quiz.marking_mode == 'grade':
                self.webquiz_error('--scorm cannot be used with markingmode=grade: a learning management system '
                                   'records marks that are calculated in the browser')
            self.quiz.marking_api = ''  # the learning management system records the marks instead
        self.configure_output_directories()
        if self.quiz.marking_mode == 'grade':
            if not self.quiz.marking_api.strip():
                self.webquiz_error('markingmode=grade requires a markingapi URL')
            self.check_external_public_outputs()
            # External marking always starts with an identified attempt and
            # never exposes correct/incorrect feedback in browser resources.
            self.quiz.submit_button = True
            self.quiz.feedback = False
            self.quiz.mathjs = False
            self.pending_outputs.pop(Path(self.quiz_file + '.html.orig'), None)
            if getattr(self.options, 'debugging', False):
                self.webquiz_error('markingmode=grade cannot be combined with debugging: intermediate files contain model answers')

        # use kpsewhich to fine the webquiz language file
        try:
            bundled = Path(__file__).resolve().parents[1] / 'latex'
            def translation(name):
                local = bundled / name
                try:
                    return webquiz_util.kpsewhich(name)
                except (FileNotFoundError, subprocess.CalledProcessError):
                    if local.is_file(): return str(local)
                    raise
            english_file = translation('webquiz-english.lang')
            language_file = translation(f'webquiz-{self.quiz.language}.lang')
        except subprocess.CalledProcessError:
            self.webquiz_error(f'kpsewhich is unable to find the language file "{self.quiz.language}"')
        # Older translations may omit messages added by newer quiz runtimes.
        self.language = webquiz_util.MetaData(english_file)
        for key, value in webquiz_util.MetaData(language_file).items():
            self.language[key] = value
            setattr(self.language, key, value)

        # initialise number of quiz and discussion items
        self.number_discussions = len(self.quiz.discussion_list)
        self.number_questions = len(self.quiz.question_list)

        # build the different components of the quiz web page
        self.add_meta_data()
        self.add_question_javascript()
        self.add_side_menu()
        self.add_quiz_header_and_questions()
        self.add_breadcrumbs()

        # Format before opening the destination: a failing custom formatter
        # must not truncate the previous HTML page.
        page = self.options.write_web_page(self)
        if webquiz_util.html_direction(self.language) == 'rtl':
            page = webquiz_util.isolate_math(page)
        if self.quiz.marking_mode == 'grade':
            # Feedback may contain diagrams that disclose model answers. Only
            # resources referenced by the final browser page may be published.
            live = {path for path in self.pending_outputs if
                    escape(path.as_posix(), quote=True) in page}
            pending = list(live)
            while pending:
                for dependency in self.resource_dependencies.get(pending.pop(), ()):
                    if dependency not in live:
                        live.add(dependency)
                        pending.append(dependency)
            for path in list(self.pending_outputs):
                if (path in self.immutable_outputs and path not in self.private_outputs
                        and path not in live):
                    self.pending_outputs.pop(path)
                    self.immutable_outputs.discard(path)
        if getattr(self.options, 'check_build', False):
            self.html_path = (self.web_directory / (self.quiz_name + '.html')).resolve()
            self.public_outputs = {(self.web_directory / path).resolve(): contents
                for path, contents in self.pending_outputs.items() if path not in self.private_outputs}
            self.public_outputs[self.html_path] = page.encode('utf-8')
            self.public_outputs[(self.web_directory / self.specifications_path).resolve()] = self.quiz_specifications.encode('ascii')
            try:
                # A SCORM package brings its own assets and checks them itself.
                if not getattr(self.options, 'scorm', False):
                    webquiz_author.public_files(self)
            except (OSError, ValueError) as error:
                self.webquiz_error('Local resource check failed: ' + str(error))
            if getattr(self.options, 'check_marking', False):
                from webquiz_grading import validate_marking_config
                try:
                    for path in self.private_outputs:
                        validate_marking_config(json.loads(self.pending_outputs[path]), marking=True)
                except ValueError as error:
                    self.webquiz_error('Private marking check failed: ' + str(error))
        else:
            self.publish_web_page(page)

    def check_author_values(self):
        """Report values that LaTeX accepts but that would break the web page."""
        from webquiz_config import THEMES, suggestion
        from webquiz_grading import model_answer_problem
        theme = getattr(self.quiz, 'theme', 'default')
        if theme not in THEMES:
            message = f'unknown theme "{theme}".' + suggestion(theme, THEMES) + ' The themes are: ' + ', '.join(THEMES)
            # A site that hosts its own WebQuiz files can add its own themes.
            if (getattr(self.settings, 'origins', {}).get('webquiz_url', 'default') == 'default'
                    and 'webquiz_url' not in getattr(self.settings, 'cli_overrides', {})):
                self.webquiz_error(message)
            webquiz_util.webquiz_warning(message)
        problems = []
        for number, question in enumerate(getattr(self.quiz, 'question_list', ()), 1):
            if question.type != 'input':
                continue
            for answer in [question.answer, *getattr(question, 'alternatives', ())]:
                problem = model_answer_problem(answer, question.comparison)
                if problem is None:
                    continue
                shown = re.sub(r'\s+', ' ', re.sub(r'<!--.*?-->|<[^>]*>', '', answer)).strip() if '<math' in answer else answer
                message = f'question {number}: the {question.comparison} answer "{shown}" {problem[1]}'
                if problem[0]:
                    problems.append(message)
                else:
                    webquiz_util.webquiz_warning(message)
        if problems:
            self.webquiz_error('\n  '.join(problems))

    def warn_unused_options(self, log_text):
        """Report class options that neither LaTeX nor any package has used."""
        from webquiz_config import suggestion
        unused = re.search(r'Unused global option\(s\):\s*\[(.*?)\]\.', log_text, re.S)
        if not unused:
            return
        try:
            class_file = Path(webquiz_util.kpsewhich('webquiz.cls')).read_text(encoding='utf-8', errors='replace')
        except (OSError, subprocess.CalledProcessError):
            class_file = ''
        known = set(re.findall(r'^ +([a-z]+)/\.(?:code|initial|is choice)', class_file, re.M))
        for option in re.sub(r'\s+', '', unused[1]).split(','):
            name = option.split('=')[0]
            webquiz_util.webquiz_warning(f'the document class option "{name}" is unknown and has no effect.'
                                         + suggestion(name, known))

    def configure_output_directories(self):
        """Resolve output roots independently of the isolated TeX workspace."""
        self.web_directory = Path(self.quiz.web_directory).expanduser()
        self.api_directory = Path(self.quiz.api_directory).expanduser()
        if not (self.quiz.marking_api or self.quiz.marking_mode == 'grade'):
            return
        public_assets = (self.web_directory / self.quiz_name).resolve()
        api_directory = self.api_directory.resolve()
        if api_directory.is_relative_to(public_assets):
            self.webquiz_error('api-directory must be outside the public quiz directory')
        if self.quiz.web_directory and api_directory.is_relative_to(self.web_directory.resolve()):
            self.webquiz_error('api-directory must be outside web-directory')

    def check_external_public_outputs(self):
        """Do not leave an older browser answer key beside a private quiz.

        Moving from browser marking to external marking still needs a clean
        public directory: previously published model answers cannot be made
        private by changing the current page. Unknown author files are never
        removed automatically; generated hashed data is retired on publication.
        """
        for path in sorted((self.web_directory / self.quiz_name).glob('wq-*.js')):
            try:
                # Grade data is deliberately readable and schema-checked. An
                # encrypted browser key remains answer-bearing even when its
                # current HTML page/key is no longer present in this folder.
                data = decode_specifications(path.read_text(encoding='ascii'))
                if data.get('markingMode') != 'grade':
                    raise ValueError('Existing quiz data may contain browser-side answers')
            except (OSError, ValueError, UnicodeError, AttributeError, TypeError) as error:
                self.webquiz_error('markingmode=grade requires a clean public quiz directory; '
                    'existing data may expose answers: ' + str(path) + '. '
                    'Use a new quiz name, or explicitly move the previous published assets '
                    'out of the web directory before rebuilding.', error)

    def publish_web_page(self, page):
        """Publish complete resources first and atomically switch the HTML last.

        The page names its exact answer file and embeds the quiz revision.
        Publish HTML last, then retire obsolete data. Cached pages check the
        current HTML and reload rather than reading another build's answers.
        """
        outputs = dict(self.pending_outputs)
        immutable = set(getattr(self, 'immutable_outputs', ()))
        private = set(getattr(self, 'private_outputs', ()))
        specifications_path = getattr(self, 'specifications_path', None)
        if specifications_path is not None:
            data = self.quiz_specifications.encode('ascii')
            outputs[specifications_path] = data
            immutable.add(specifications_path)
            # Keep a stable copy for inspection and capture tools.
            outputs[Path(self.quiz_name) / ('wq-' + Path(self.quiz_name).name + '.js')] = data
        html_file = Path(self.quiz_name + '.html')
        outputs[html_file] = page.encode('utf-8', errors='replace')
        manifest_file = webquiz_author.public_manifest_path(html_file)
        if manifest_file in outputs:
            raise ValueError('Quiz output conflicts with its public resource manifest')
        outputs[manifest_file] = webquiz_author.publication_manifest(
            html_file, {path: contents for path, contents in outputs.items() if path not in private})
        # Keep URL paths relative to the HTML. Output directories affect only
        # filesystem publication, including the stylesheet and quiz index.
        destinations = {path: path if path in private else self.web_directory / path
                        for path in outputs}
        resolved = [path.resolve() for path in destinations.values()]
        if len(resolved) != len(set(resolved)):
            raise ValueError('Quiz output paths must name distinct files')
        outputs = {destinations[path]: contents for path, contents in outputs.items()}
        immutable = {destinations[path] for path in immutable if path in destinations}
        private = {destinations[path] for path in private}
        html_file = destinations[html_file]
        manifest_file = destinations[manifest_file]
        obsolete = [path for path in obsolete_specifications(self.web_directory / self.quiz_name, specifications_path.name) if path not in outputs] if specifications_path else []
        staged, backups, replaced = {}, {}, []
        retained_backups = set()
        try:
            # Prepare every file before touching an existing published output.
            for destination, contents in outputs.items():
                if destination in private:
                    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    if os.name == 'nt':
                        webquiz_util.restrict_windows_path(destination.parent)
                        if destination.exists():
                            webquiz_util.restrict_windows_path(destination)
                    elif destination.parent.stat().st_mode & 0o077:
                        raise OSError('API directory must be private (chmod 700): ' + str(destination.parent))
                    if os.name != 'nt' and destination.exists() and destination.stat().st_mode & 0o077:
                        raise OSError('API configuration must be private (chmod 600): ' + str(destination))
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                if destination in immutable and destination.exists():
                    if destination.read_bytes() != contents:
                        raise OSError('Immutable quiz resource was modified: ' + str(destination))
                    continue
                with tempfile.NamedTemporaryFile(dir=destination.parent,
                        prefix='.' + destination.name + '-', delete=False) as file:
                    temporary = Path(file.name)
                    staged[destination] = temporary
                    file.write(contents)
                temporary.chmod(0o600 if destination in private else
                                destination.stat().st_mode & 0o777 if destination.exists() else 0o644)
                if destination not in immutable:
                    if destination.exists() or destination.is_symlink():
                        with tempfile.NamedTemporaryFile(dir=destination.parent,
                                prefix='.' + destination.name + '-backup-', delete=False) as file:
                            backup = Path(file.name)
                        backups[destination] = backup
                        backup.unlink()
                        shutil.copy2(destination, backup, follow_symlinks=False)
                    else:
                        backups[destination] = None
            # Prepare rollback copies before removing any old generated data.
            for destination in obsolete:
                with tempfile.NamedTemporaryFile(dir=destination.parent,
                        prefix='.' + destination.name + '-backup-', delete=False) as file:
                    backup = Path(file.name)
                backups[destination] = backup
                backup.unlink()
                shutil.copy2(destination, backup, follow_symlinks=False)
            # Diagrams and answers must exist before HTML can refer to them.
            for destination, temporary in staged.items():
                if destination in immutable:
                    os.replace(temporary, destination)
            mutable = [path for path in staged if path not in immutable and path != html_file]
            for destination in mutable + [html_file]:
                os.replace(staged[destination], destination)
                replaced.append(destination)
            for destination in obsolete:
                destination.unlink()
                replaced.append(destination)
        except BaseException as error:
            # Attempt every restoration. If a restore fails, keep its backup
            # and report its location rather than destroying the recovery copy.
            failures = []
            for destination in reversed(replaced):
                backup = backups[destination]
                try:
                    if backup is None:
                        destination.unlink(missing_ok=True)
                    else:
                        os.replace(backup, destination)
                except OSError as restore_error:
                    retained_backups.add(backup)
                    failures.append(f'{destination}: {restore_error}; backup: {backup}')
            if specifications_path is not None:
                new_data = destinations[specifications_path]
                if new_data in staged:
                    try:
                        new_data.unlink(missing_ok=True)
                    except OSError as cleanup_error:
                        failures.append(f'{new_data}: {cleanup_error}')
            if failures:
                raise OSError('Could not restore published files: ' + '; '.join(failures)) from error
            raise
        finally:
            for temporary in (*staged.values(), *backups.values()):
                if temporary is not None and temporary not in retained_backups:
                    temporary.unlink(missing_ok=True)

        # Keep this build's exact public bytes for export/preview. Do not glob
        # a resource directory which may contain obsolete or private files.
        self.html_path = html_file.resolve()
        self.public_outputs = {path.absolute(): contents for path, contents in outputs.items()
                               if path not in private and path != manifest_file}
        self.generated_outputs = {path.absolute() for path in outputs}

    def webquiz_debug(self, msg):
        r'''
            Customised debugging message for the makequiz module
        '''
        webquiz_util.webquiz_debug(self.settings.debugging, 'makequiz: '+msg)

    def webquiz_error(self, msg, err=None):
        r'''
            Customised eror message for the makequiz module
        '''
        webquiz_util.webquiz_error(self.settings.debugging, 'makequiz: '+msg, err)

    def add_breadcrumbs(self):
        r'''
        Build the breadcrumbs by appropriately parsing the magic crumbs
        '''
        self.breadcrumbs = ''
        if self.quiz.breadcrumbs != '':
            # build the bread crumbs
            crumbs = '\n  '
            for crumb in self.quiz.breadcrumbs.split('|'):
                crumb = crumb.strip()

                if crumb == 'breadcrumb':
                    crumbs += self.add_breadcrumb_line(self.quiz.breadcrumb, missing='breadcrumb')

                elif crumb == 'department':
                    crumbs += self.add_breadcrumb_line(
                        text=self.quiz.department,
                        url=self.quiz.department_url,
                        missing='department')

                elif crumb == 'institution':
                    crumbs += self.add_breadcrumb_line(
                        text=self.quiz.institution,
                        url=self.quiz.institution_url,
                        missing='institution')

                elif crumb == 'quizindex':
                    if self.quiz.quiz_index == []:
                        crumbs += webquiz_templates.breadcrumb_quizindex.format(
                            quizzes_url=escape(self.quiz.quizzes_url, quote=True),
                            **self.language)
                    else:
                        crumbs += self.add_breadcrumb_line('Quizzes')

                elif crumb == 'Title':
                    crumbs += self.add_breadcrumb_line(text = self.quiz.title, missing='title')

                elif crumb == 'title':
                    title = self.quiz.title
                    crumbs += self.add_breadcrumb_line(
                                  text = title[:title.index(':')] if ':' in title else title,
                                  missing='title'
                              )

                elif crumb == 'unitcode':
                    crumbs += self.add_breadcrumb_line(
                        text=self.quiz.unit_code,
                        url=self.quiz.unit_url,
                        missing='unit code')

                elif crumb == 'unitname':
                    crumbs += self.add_breadcrumb_line(
                        text=self.quiz.unit_name,
                        url=self.quiz.unit_url,
                        missing='unit name')

                elif crumb != '':
                    lastSpace = crumb.rfind(' ')
                    url = crumb[lastSpace:].strip()
                    if url[0] == '/' or url.lower()[:4] == 'http':
                        crumbs += self.add_breadcrumb_line(text=crumb[:lastSpace], url=url)
                    else:
                        crumbs += self.add_breadcrumb_line(crumb)

            self.breadcrumbs = webquiz_templates.breadcrumbs.format(crumbs=crumbs)

    def add_breadcrumb_line(self, text, url='', missing='??'):
        r'''
        Return a line to add the bread crumbs, with errors if necessary
        '''
        if url == '':
            return webquiz_templates.breadcrumb_line_text.format(
                        text=text if text != '' else '?? ' + missing)

        return webquiz_templates.breadcrumb_line_url.format(
                    url=escape(url, quote=True), text=text if text != '' else '?? ' + missing)

    def htlatex_quiz_file(self):
        r'''
        Process the file using htlatex/make4ht. This converts the quiz to an xml
        with markup specifying the different elements of the quiz page.
        '''
        try:
            self.options.talk(f'Processing {self.quiz_name}.tex with TeX4ht')
            # there is a slightly torturous process to convert the engine
            # settings into a command line option that make4ht understands
            cmd = ['make4ht', '--config', 'webquiz.cfg']
            if self.options.draft:
                cmd += ['--mode', 'draft']
            cmd += shlex.split(self.settings.settings['engine']['values'][self.options.engine])
            if self.options.shell_escape:
                cmd.append('--shell-escape')
            cmd += shlex.split(self.options.make4ht_options)
            build_directory = getattr(self, 'build_directory', Path('.'))
            # make4ht inserts this path into shell commands without quoting it.
            # A relative private basename stays safe when the source folder has spaces.
            cmd += ['--build-dir', os.path.relpath(build_directory)]
            compile_name = getattr(self, 'compile_name', Path(self.quiz_file).name)
            if compile_name != Path(self.quiz_file).name:
                cmd += ['--jobname', compile_name]
            cmd.append(self.quiz_file + '.tex')
            result = self.options.run(cmd)
            transcript = getattr(result, 'stdout', b'') or b''
            if isinstance(transcript, bytes):
                transcript = transcript.decode('utf-8', errors='replace')
            # make4ht can return zero after a TeX error and leave parseable XML.
            # Reject the compiler diagnostic before generating a usable quiz.
            log_file = build_directory / (compile_name + '.log')
            log_text = log_file.read_text(encoding='utf-8', errors='replace') if log_file.is_file() else ''
            saved_log = webquiz_author.save_build_log(Path(self.quiz_file + '.tex'), transcript, log_text)
            if re.search(r'^! ', log_text, re.M):
                self.webquiz_error(webquiz_author.tex_error(Path(self.quiz_file + '.tex'), log_text, saved_log))
            if result.returncode != 0:
                self.webquiz_error(f'make4ht failed for {self.quiz_file}.tex (exit {result.returncode})'
                                  + '\n  Full log: ' + str(saved_log))

            self.warn_unused_options(log_text)

            # Stage the compiled stylesheet with the other quiz resources.
            css_file = build_directory / (compile_name + '.css')
            if css_file.is_file():
                self.stage_stylesheet(css_file)

            # Stage any generated images and update their links. As htlatex
            # generates an html file, we rename this as an xml file at the same
            # time - in the cfg file, \Preamable{ext=xml} should lead to an xml
            # file being created but this doesn't seem to work ??
            try:
                html_file = build_directory / (compile_name + '.html')
                if getattr(self.options, 'debugging', False):
                    self.pending_outputs[Path(self.quiz_file + '.html.orig')] = html_file.read_bytes()
                with open(html_file, encoding='utf-8') as make4ht_file:
                    with open(getattr(self, 'xml_file', Path(self.quiz_name + '.xml')), 'w', encoding='utf-8') as xml_file:
                        for line in make4ht_file:
                            xml_file.write(self.stage_image_references(line, build_directory))

            except OSError as err:
                self.webquiz_error(f'there was a problem staging the image files for {self.quiz_name}', err)

        except FileNotFoundError as err:
            self.webquiz_error('Cannot run make4ht; install TeX4ht/make4ht in your TeX distribution and check PATH', err)
        except Exception as err:
            self.webquiz_error(f'cannot convert {self.quiz_file}.tex with TeX4ht', err)

    def stage_stylesheet(self, source):
        target = webquiz_resources.relocate(source, Path(self.quiz_name),
            self.pending_outputs, self.immutable_outputs, self.resource_dependencies)
        stylesheet = Path(self.quiz_name) / (Path(self.quiz_name).name + '.css')
        self.pending_outputs[stylesheet] = self.pending_outputs.pop(target)
        self.immutable_outputs.discard(target)
        self.resource_dependencies[stylesheet] = self.resource_dependencies.pop(target, set())

    def stage_image_references(self, text, directory):
        """Retain the image version associated with these questions/feedback."""
        fix_img = re.compile(
            r'''(?<![\w:-])(?P<attribute>data|src)\s*=\s*(?P<quote>["'])(?P<url>[^\n]*?)(?P=quote)''', re.I)
        def copy_image(match):
            image = unescape(match['url'])
            try:
                url = urlsplit(image)
            except ValueError:
                return match[0]
            image_path = Path(unquote(url.path))
            if (url.scheme or url.netloc or url.path.startswith('/') or image_path.is_absolute()
                    or image_path.suffix.lower() not in ('.png', '.svg', '.jpg', '.jpeg', '.gif', '.webp')):
                return match[0]
            # Preserve originals supplied by the author. A diagram can
            # determine the answer, so cached HTML must also retain its
            # matching version of each local image.
            candidates = (directory / image_path, image_path, Path(self.quiz_name) / image_path)
            original = next((path for path in candidates if path.is_file()), None)
            if original is None:
                raise FileNotFoundError(image)
            if not hasattr(self, 'resource_dependencies'):
                self.resource_dependencies = {}
            target = webquiz_resources.relocate(original, Path(self.quiz_name),
                self.pending_outputs, self.immutable_outputs, self.resource_dependencies)
            target_url = urlunsplit(('', '', target.as_posix(), url.query, url.fragment))
            quote = match['quote']
            return f'{match["attribute"]}={quote}{escape(target_url, quote=True)}{quote}'
        return fix_img.sub(copy_image, text)

    def read_xml_file(self):
        r'''
        Read in the webquiz xml file for the quiz and store the xml document
        tree in ``self.quiz``.
        '''
        try:
            # read in the xml version of the quiz
            xml_file = getattr(self, 'xml_file', Path(self.quiz_name + '.xml'))
            if not xml_file.is_file():
                self.webquiz_error(f'{self.quiz_name}.xml does not exist!?')
            source = str(xml_file)
            if getattr(self, 'source_extension', '.tex') == '.xml':
                # XML is an input, never an intermediate that we may rewrite.
                # SAX also accepts a stream, so retain the author's source file.
                text = self.stage_image_references(xml_file.read_text(encoding='utf-8'), Path('.'))
                source = io.StringIO(text)
            self.quiz = webquiz_xml.ReadWebQuizXmlFile(source, self.settings)
        except Exception as err:
            self.webquiz_error('error reading the xml generated for {}. Please check your latex source.'
                .format(self.quiz_name), err)

    def add_meta_data(self):
        """ add the meta data for the web page to self.header """
        # Legacy custom MathJax 2 URLs still need their configuration query.
        # Modern components select their input/output in the component name.
        mathjax = urlsplit(self.settings['mathjax'])
        if Path(mathjax.path).name.lower() == 'mathjax.js' and not any(
                key == 'config' for key, value in parse_qsl(mathjax.query, keep_blank_values=True)):
            query = mathjax.query + ('&' if mathjax.query else '') + 'config=MML_CHTML'
            mathjax = mathjax._replace(query=query)
        attributes = dict(
            authors=self.metadata.authors, copyright=self.metadata.copyright,
            department=self.quiz.department, description=self.metadata.description,
            institution=self.quiz.institution, mathjax=urlunsplit(mathjax),
            quiz_name=self.quiz_name, theme=self.quiz.theme, version=self.metadata.version,
            webquiz_url=self.webquiz_url)
        attributes['quiz_stylesheet'] = ''
        stylesheet = Path(self.quiz_name) / (Path(self.quiz_name).name + '.css')
        if stylesheet in getattr(self, 'pending_outputs', {}):
            attributes['quiz_stylesheet'] = '<link href="' + escape(stylesheet.as_posix(), quote=True) + '" type="text/css" rel="stylesheet">'
        escaped = {key: escape(str(value), quote=True) for key, value in attributes.items()}
        escaped['quiz_stylesheet'] = attributes['quiz_stylesheet']
        escaped['theme_script'] = (webquiz_templates.theme_script
                                   if getattr(self.quiz, 'theme_menu', True) else '')
        escaped['reader_script'] = webquiz_templates.reader_script
        from webquiz_config import DEFAULT_MATHJAX_URL, DEFAULT_MATHJAX_FONT_URL
        escaped['mathjax_config'] = (webquiz_templates.mathjax_config.format(
            font_url=webquiz_util.script_json(DEFAULT_MATHJAX_FONT_URL))
            if self.settings['mathjax'] == DEFAULT_MATHJAX_URL else '')
        self.header += webquiz_templates.html_meta.format(
            **escaped)
        if self.quiz.mathjs:
            from webquiz_config import DEFAULT_MATHJS_URL
            url = self.settings['mathjs'] if 'mathjs' in self.settings.keys() else DEFAULT_MATHJS_URL
            self.header += webquiz_templates.mathjs_template.format(url=escape(url, quote=True))
            # A worker must share the page's origin even with a CDN runtime.
            here = Path(__file__).resolve().parent
            worker = next((path for path in (here / 'webquiz-math-worker.js',
                here / 'www/javascript/webquiz-math-worker.js') if path.is_file()), None)
            if worker is None:
                self.webquiz_error('The numerical grading worker is missing; reinstall the complete WebQuiz package')
            contents = worker.read_bytes()
            path = Path(self.quiz_name) / ('math-worker-' + hashlib.sha256(contents).hexdigest() + '.js')
            self.pending_outputs[path] = contents
            self.immutable_outputs.add(path)
            self.header += '  <meta name="webquiz-math-worker" content="' + escape(path.as_posix(), quote=True) + '">\n'

    def add_side_menu(self):
        """ construct the left hand quiz menu """
        if self.quiz.discussion_list != []:  # links for discussion items
            discussion_list = '\n       <ul>\n   {}\n       </ul>'.format(
                '\n   '.join(webquiz_templates.discuss.format(b=q + 1, title=d.short_heading,
                                    attempt_control='aria-disabled="true" tabindex="-1"'
                                        if getattr(self.quiz, 'submit_button', False) else 'tabindex="0"')
                                for (q, d) in enumerate(self.quiz.discussion_list)))
        else:
            discussion_list = ''

        # department and institution links
        department  = f'''<a href="{escape(self.quiz.department_url, quote=True)}">{self.quiz.department}</a>'''
        institution = f'''<a href="{escape(self.quiz.institution_url, quote=True)}">{self.quiz.institution}</a>'''

        # question buttons
        if self.number_questions == 0:
            question_buttons = ''
        else:
            buttons = '\n' + '\n'.join(
                webquiz_templates.button.format(b=q,
                    cls='button-selected' if self.quiz.discussion_list==[] and q==1 and not getattr(self.quiz, 'submit_button', False) else 'blank',
                    attempt_control='aria-disabled="true" tabindex="-1"'
                        if getattr(self.quiz, 'submit_button', False) else 'tabindex="0"'
                )
                for q in range(1, self.number_questions + 1))
            question_buttons=webquiz_templates.question_buttons.format( buttons=buttons)
            if self.quiz.time_limit == 0 and self.quiz.feedback:
                question_buttons += webquiz_templates.marking_key.format( ** self.language )

        # The author can hide the colour control without removing reading aids.
        theme_control = (webquiz_templates.theme_menu.format(**self.language)
                         if getattr(self.quiz, 'theme_menu', True) else '')
        reader_settings = webquiz_templates.reader_settings.format(
            **{**self.language, 'theme_control': theme_control})
        # the full side menu
        self.side_menu = webquiz_templates.side_menu.format(
            discussion_list=discussion_list,
            version=self.metadata.version,
            department=department,
            institution=institution,
            side_questions=self.language['questions'] if self.number_questions>0 else '',
            question_buttons=question_buttons,
            question_columns=question_grid_columns(self.number_questions),
            copyright_years=self.metadata.copyright.split()[0],
            **{**self.language, 'reader_settings': reader_settings})

    def add_question_javascript(self):
        """
        Prepare the encoded specification data without publishing any files.
        A content-addressed file and the historical <quiz>/wq-<quiz_name>.js
        alias are written only after the whole page has formatted successfully.
        Despite their extension, these files contain data, not JavaScript.
        When the quiz page is loaded, webQuizInit fetches the specification
        to load the quiz questions and answers and other quiz data.
        Browser-marked specifications use AES-GCM and a fresh random key in
        the matching HTML. Answer-free grade data has an inspectable format
        so old published files can be checked before a private quiz rebuild.
        A working browser receives the key; encryption deters data-file-only
        inspection rather than keeping answers secret from the quiz user.
        """

        external = getattr(self.quiz, 'marking_mode', 'store') == 'grade'
        try:
            # Use real JSON rather than a JavaScript object literal inside a
            # JSON string. This also escapes quotes and backslashes in answers.
            discussions = [discussion.heading for discussion in self.quiz.discussion_list]
            if webquiz_util.html_direction(self.language) == 'rtl':
                # These headings are inserted again when navigating discussions.
                discussions = [webquiz_util.isolate_math(heading) for heading in discussions]
            wq = {
                'store': ('sessionStorage' if self.quiz.store in ('session', 'sessionStorage')
                          else 'localStorage'),
                'feedback': self.quiz.feedback,
                'sideMenuOpen': not self.quiz.hide_side_menu,
                'checkOn': getattr(self.quiz, 'check_on', 'button'),
                'menuStyle': getattr(self.quiz, 'menu_style', 'auto'),
                'showProgress': getattr(self.quiz, 'show_progress', True),
                'markingApi': self.quiz.marking_api or None,
                'markingMode': self.quiz.marking_mode,
                'onePage': self.quiz.one_page,
                'shuffleQuestions': self.quiz.shuffle_questions,
                'shuffleParts': getattr(self.quiz, 'shuffle_parts', False),
                'timeLimit': self.quiz.time_limit,
                'startPage': self.quiz.submit_button,
                'words': {
                    'storageUnavailable': self.language['storage_unavailable'],
                    'storageRequired': self.language['storage_required'],
                    'noMore': self.language['no_more'],
                    'progress': self.language['progress'],
                    'question': self.language['question'],
                    'answered': self.language['answered'],
                    'firstTry': self.language['side_menu_star'],
                    'right': self.language['side_menu_tick'],
                    'wrong': self.language['side_menu_cross'],
                    'retry': self.language['retry'],
                    'startAgain': self.language['start_again'],
                    'confirmStartAgain': self.language['confirm_start_again'],
                    'downloadAnswers': self.language['download_answers'],
                    'submissionFailed': self.language['submission_failed'],
                    'pleaseAnswer': self.language['please_answer'],
                    'quizComplete': self.language['quiz_complete'],
                    'responsesReady': self.language['responses_ready'],
                    'responsesSaved': self.language['responses_saved'],
                    'resultsNotSaved': self.language['results_not_saved'],
                    'markingFailed': self.language['marking_failed'],
                    'mathLoadFailed': self.language['math_load_failed'],
                    'cryptoUnavailable': self.language['crypto_unavailable'],
                    'anotherTab': self.language.get('another_tab',
                        'This quiz is being edited in another tab. Continue there, or close it and reload this tab. You can download the answers shown here.'),
                    'reloadQuiz': self.language.get('reload_quiz',
                        'Reload quiz'),
                    'answerTooLong': self.language.get('answer_too_long',
                        'This answer is too long. Use at most {limit} characters, then try again.'),
                    'responsesTooLarge': self.language.get('responses_too_large',
                        'Your responses are too large to submit. Shorten them, then try again.'),
                    'requestTimedOut': self.language['request_timed_out'],
                },
                # Question and discussion numbers in the HTML start at one.
                'discussions': [None] + discussions,
                'questions': [None],
            }
            if not external:
                # Encryption gets a fresh key/nonce on every build, but saved
                # attempts belong to the displayed quiz content. Include text
                # that is rendered in HTML rather than in the specification,
                # so editing a question while retaining its answer resets an
                # old attempt too. No build paths or randomness enter this hash.
                content = {
                    'title': getattr(self.quiz, 'title_html', '') or getattr(self.quiz, 'title', ''),
                    'questions': [
                        {'text': getattr(question, 'text', ''),
                         'after_text': getattr(question, 'after_text', ''),
                         'items': [(getattr(item, 'text', ''), getattr(item, 'symbol', ''))
                                   for item in getattr(question, 'items', ())]}
                        for question in self.quiz.question_list],
                    'discussions': [getattr(discussion, 'text', '')
                                    for discussion in self.quiz.discussion_list],
                }
                content_json = json.dumps(content, ensure_ascii=False, sort_keys=True,
                                          separators=(',', ':')).encode('utf-8')
                wq['contentSignature'] = hashlib.sha256(content_json).hexdigest()
            if any(getattr(question, 'solutions', '') for question in self.quiz.question_list) and not external:
                wq['solutionAfter'] = getattr(self.quiz, 'solution_after', 3)
            key_questions = []
            api_config = external or bool(self.quiz.marking_api)
            if api_config:
                quiz_version = secrets.token_hex(32)
                wq['quizVersion'] = quiz_version
            if external:
                wq['externalMarking'] = True
                wq['feedback'] = False
                wq['startPage'] = True
            for i, question in enumerate(self.quiz.question_list):
                spec = {'type': question.type}
                if question.type == 'input':
                    spec['answer'] = (question.answer.lower()
                                      if question.comparison == 'lowercase'
                                      else question.answer)
                    spec['comparison'] = question.comparison
                    if getattr(question, 'alternatives', []):
                        spec['alternatives'] = [answer.lower() if question.comparison == 'lowercase' else answer
                                                for answer in question.alternatives]
                else:
                    answers = [q for q, item in enumerate(question.items)
                               if item.correct == 'true']
                    spec['choices'] = len(question.items)
                    spec['columns'] = question.columns
                    if question.type == 'single':
                        spec['answer'] = answers[0] if answers else -1
                        if not answers:
                            print(f'WARNING: Question {i+1} does not have a correct answer: {question.items}')
                    else:
                        spec['answer'] = answers
                if api_config:
                    # Store mode still needs a trusted question schema, but
                    # the receiver must never need its model answers.
                    key_questions.append({key: value for key, value in spec.items()
                                          if key != 'columns' and
                                          (external or key not in ('answer', 'alternatives', 'comparison'))})
                if external:
                    spec = {key: value for key, value in spec.items()
                            if key not in ('answer', 'alternatives', 'comparison')}
                else:
                    spec['feedback'] = self.question_feedback(question, i + 1)
                    solution = getattr(question, 'solutions', '')
                    if solution:
                        if webquiz_util.html_direction(self.language) == 'rtl':
                            solution = webquiz_util.isolate_math(solution)
                        spec['solution'] = solution
                wq['questions'].append(spec)

            if api_config:
                key = dict(format='webquiz-marking', version=1,
                           quiz=self.quiz_name, quiz_version=quiz_version,
                           marking_mode=self.quiz.marking_mode, questions=key_questions)
                from webquiz_grading import validate_marking_config
                validate_marking_config(key, marking=False)
                name = Path(self.quiz_name).name
                key_directory = getattr(self, 'api_directory',
                    Path(getattr(self.quiz, 'api_directory', self.settings['api_directory'])).expanduser())
                versioned_key = key_directory / (name + '-' + quiz_version + '.json')
                stable_key = key_directory / (name + '.json')
                # Leave room for atomic staging filenames on filesystems with
                # a 255-byte basename limit.
                if len(versioned_key.name.encode('utf-8')) > 240:
                    raise ValueError('Quiz name is too long for a versioned API configuration filename '
                                     '(maximum 170 UTF-8 bytes)')
                key_data = (json.dumps(key, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
                if len(key_data) > 1024 * 1024:
                    raise ValueError('API configuration exceeds the 1 MiB limit supported by webquiz_record.py')
                self.pending_outputs[versioned_key] = key_data
                self.pending_outputs[stable_key] = key_data
                self.private_outputs = {versioned_key, stable_key}
                self.immutable_outputs.add(versioned_key)
                self.answer_key_path = stable_key

            specifications = json.dumps(wq, ensure_ascii=False)
            self.webquiz_debug('\nWebQuiz settings:\n  ' + specifications)
            encoded, key = encode_specifications(wq)
            self.quiz_specifications = encoded
            self.quiz_specifications_key = key
            if key is not None:
                self.header += f'  <meta name="{KEY_META_NAME}" content="{key}">\n'
            digest = hashlib.sha256(encoded.encode('ascii')).hexdigest()
            self.specifications_path = Path(self.quiz_name) / ('wq-' + digest + '.js')
            self.header += f'  <meta name="webquiz-data-version" content="{digest}">\n'

        except Exception as err:
            self.webquiz_error('error writing quiz specifications', err)

        self.webquiz_init = webquiz_templates.webquiz_init.format(
            number_questions   = self.number_questions,
            number_discussions = self.number_discussions,
            quiz_name_json     = webquiz_util.script_json(self.quiz_name),
            specifications_url_json = webquiz_util.script_json(self.specifications_path.as_posix()),
            load_messages_json = webquiz_util.script_json({
                'quizLoadFailed': self.language['quiz_load_failed'],
                'runtimeLoadFailed': self.language['runtime_load_failed'],
                'cryptoUnavailable': self.language['crypto_unavailable'],
                'anotherTab': self.language.get('another_tab',
                    'This quiz is being edited in another tab. Continue there, or close it and reload this tab. You can download the answers shown here.'),
                'reloadQuiz': self.language.get('reload_quiz',
                    'Reload quiz'),
                'answerTooLong': self.language.get('answer_too_long',
                    'This answer is too long. Use at most {limit} characters, then try again.'),
                'responsesTooLarge': self.language.get('responses_too_large',
                    'Your responses are too large to submit. Shorten them, then try again.'),
                'externalMarking': external,
                'markingMode': self.quiz.marking_mode if self.quiz.marking_api else None,
                'startPage': self.quiz.submit_button,
            }),
        )

    def add_quiz_header_and_questions(self):
        r'''
        Write the quiz head and the main body of the quiz.
        '''
        if self.quiz.one_page:
            arrows=''
        else:
            arrows = webquiz_templates.navigation_arrows.format(
                        navigation_display='none' if self.quiz.submit_button else 'contents',
                        question_number='' if self.quiz.submit_button else self.quiz.discussion_list[0].heading
                                    if self.quiz.discussion_list != []
                                    else '1' if self.quiz.question_list > []
                                    else '',
                        **self.language
                    )

        self.quiz_header = webquiz_templates.quiz_header.format(
            title=getattr(self.quiz, 'title_html', '') or self.quiz.title,
            arrows=arrows,
            quiztimer = '' if self.quiz.time_limit == 0 and not self.quiz.submit_button else webquiz_templates.quiz_timer.format(
                **self.language, timer_display='' if self.quiz.time_limit else 'display:none;',
                row_display='display:none;' if self.quiz.submit_button and not self.quiz.time_limit else '',
                more_time_js=escape(webquiz_util.script_json(self.language['more_time']), quote=True)),
            **self.language
        )

        # index for quiz
        if self.quiz.quiz_index != []:
            # add index to the web page
            self.quiz_questions += webquiz_templates.quiz_index_div.format(
                title=self.quiz.title if self.quiz.title!='' else self.quiz.unit_name,
                quiz_index='\n          '.join(
                    webquiz_templates.index_item.format(
                        url=escape(q.url, quote=True),
                        title=f'{self.language["quiz"]} {num+1}. {q.title}' if q.prompt else q.title,
                    ) for (num, q) in enumerate(self.quiz.quiz_index)),
                **self.language)
            # write a javascript file for displaying the menu
            # quizmenu = the index file for the quizzes in this directory
            titles = [[f'{self.language["quiz"]} {num+1}. {q.title}' if q.prompt else q.title,
                       q.url] for num, q in enumerate(self.quiz.quiz_index)]
            self.pending_outputs[Path('quizindex.js')] = (
                'WQ.quizIndex = ' + webquiz_util.script_json(titles) + ';\n').encode('utf-8')

        # start with the starting page
        if self.quiz.submit_button:
            notice = '<p>' + escape(self.language['assessment_notice']) + '</p>'
            if self.quiz.marking_api:
                notice += '<p>' + escape(self.language['assessment_submission_notice']) + '</p>'
            self.quiz_questions += webquiz_templates.starting_page.format(
                **{**self.language, 'assessment_notice': notice,
                   'your_name_js': escape(webquiz_util.script_json(self.language['your_name']), quote=True)})
            display = 'none'  # used below for the initial state of the question/discussion blocks
        else:
            display = 'inline' if self.quiz.one_page else 'none'

        # now comes the main page text
        # discussion(s) masquerade as negative questions
        if self.quiz.discussion_list != []:
            dnum = 0
            for d in self.quiz.discussion_list:
                dnum += 1
                self.quiz_questions += webquiz_templates.discussion.format(
                    dnum=dnum,
                    discussion=d,
                    attempt_state='inert aria-hidden="true"' if self.quiz.submit_button else '',
                    display=display,
                    heading=webquiz_templates.discussion_heading.format(d.heading)
                            if self.quiz.one_page else ''
                )

        # finally we print the questions
        if self.quiz.question_list != []:
            self.quiz_questions += ''.join(
                webquiz_templates.question_wrapper.format(
                    qnum=qnum + 1,
                    attempt_state='inert aria-hidden="true"' if self.quiz.submit_button else '',
                    question_number=f'{self.language.question} {qnum+1}. ',
                    number_class='question-label' if self.quiz.one_page else 'visually-hidden',
                    display=display,
                    question=self.print_question(quiz_question, qnum + 1),
                    solution=webquiz_templates.question_solution.format(
                        qnum=qnum + 1, solution=self.language['solution'])
                        if getattr(quiz_question, 'solutions', '') and self.quiz.marking_mode != 'grade' else ''
                )
                for (qnum, quiz_question) in enumerate(self.quiz.question_list))

    def print_question(self, question, qnum):
        r'''Here:
            - question is the question
            - qnum is the number of the question
        '''
        if question.type == 'input':
            self.webquiz_debug(f'Q{qnum}: after_text={question.after_text}.')
            question_options = webquiz_templates.input_answer.format(
                                 size=getattr(self.quiz, 'answer_width', 20),
                                 after_text=question.after_text,
                                 qnum=qnum,
                                 answer_label=escape(self.language['answer'], quote=True),
                                 answer_direction='ltr' if question.comparison in
                                     ('number', 'significant', 'expression', 'integer', 'complex') else 'auto',
                                 answer=self.language['answer']+':' if question.prompt else ''
            )
        elif question.type in ['single', 'multiple']:
            question_options = webquiz_templates.choice_answer.format(
                    after_text=question.after_text,
                    choices='\n'.join(self.print_choices(qnum, question, choice)
                        for choice in range(len(question.items)))
            )
        else:
            self.webquiz_error(f'Unknown question type "{question.type}" in question {qnum}')
        next_label = self.language['next_unanswered'] if self.quiz.feedback and self.quiz.time_limit <= 0 else self.language['next_question']
        next_control = webquiz_templates.next_question.format(
            next_label=escape(next_label, quote=True),
            next_question=escape(self.language['next_question'], quote=True),
            next_unanswered=escape(self.language['next_unanswered'], quote=True))
        return webquiz_templates.question_text.format(
            qnum=qnum,
            question_text=question.text,
            question_options=question_options,
            nextquestion='' if self.quiz.one_page else next_control,
            checkanswer=webquiz_templates.check_answer.format(qnum=qnum,**self.language) if getattr(self.quiz, 'marking_mode', 'store') != 'grade' and getattr(self.quiz,'check_on','button') == 'button' else '',
            **self.language
        )

    def print_choices(self, qnum, question, part):
        r'''
        Here:
            - qnum     = question number
            - question = current question
            - part     = number of the option we need to process.
        We put the parts into question.columns multicolumn format, so we have
        to add '<tr>' and '</tr>' tags depending on part.
        '''
        choice = question.items[part]
        item = '<tr>' if question.columns == 1 or (part % question.columns) == 0 else '<td class="choice-gap">&nbsp;</td>'
        if question.type == 'single':
            item += webquiz_templates.single_item.format(choice=choice.symbol, qnum=qnum, part=part, text=choice.text)
        elif question.type == 'multiple':
            item += webquiz_templates.multiple_item.format(
                choice=choice.symbol,
                qnum=qnum,
                optnum=part, part=part,
                text=choice.text
            )
        else:
            item += '<!-- internal error: %s -->\n' % question.type
            self.webquiz_error(f'Unknown question type "{question.type}" in question {qnum}')

        if question.columns == 1 or (part+1) % question.columns == 0 or part == len(question.items) - 1:
            item += f'   </tr><!-- part={part}, cols={question.columns}, # answers = {len(question.items)} -->\n'
        return item

    def question_feedback(self, question, qnum):
        fragments = self._question_feedback(question, qnum)
        if webquiz_util.html_direction(self.language) == 'rtl':
            return {key: webquiz_util.isolate_math(html) for key, html in fragments.items()}
        return fragments

    def _question_feedback(self, question, qnum):
        """Build feedback fragments for the encoded specification, keyed by ID.

        The page contains only empty feedback containers. JavaScript inserts
        the selected fragment after an answer is checked.
        """
        if question.type == 'input':
            return {
                f'q{qnum}true': webquiz_templates.tf_feedback_text.format(
                    choice=qnum, feedback='true',
                    correct_answer=self.language.correct, answer2='',
                    text=question.feedback_right),
                f'q{qnum}false': webquiz_templates.tf_feedback_text.format(
                    choice=qnum, feedback='false',
                    correct_answer=self.language.incorrect,
                    answer2=self.language.try_again, text=question.feedback_wrong),
            }
        if question.type == 'single':
            return {
                f'q{qnum}feedback{part}': webquiz_templates.single_feedback.format(
                    qnum=qnum, part=part,
                    correct_answer=self.language.correct if item.correct == 'true' else self.language.incorrect,
                    alpha_choice=self.language.choice.format(
                        f'<span data-webquiz-part="{part-1}">{item.symbol}</span>'),
                    feedback=item.feedback, **self.language)
                for part, item in enumerate(question.items, start=1)
            }
        if question.type == 'multiple':
            feedback = {
                f'q{qnum}feedback{part}': webquiz_templates.multiple_feedback.format(
                    qnum=qnum, part=part,
                    correct_answer=getattr(self.language, item.correct).capitalize(),
                    feedback=item.feedback,
                    multiple_choice_opener=self.language.multiple_incorrect.format(
                        f'<span data-webquiz-part="{part-1}">{item.symbol}</span>'),
                    **self.language)
                for part, item in enumerate(question.items, start=1)
            }
            feedback[f'q{qnum}feedback0'] = webquiz_templates.multiple_feedback_correct.format(
                qnum=qnum,
                feedback='\n'.join(webquiz_templates.multiple_feedback_answer.format(
                    correct_answer=getattr(self.language, item.correct).capitalize(),
                    reason=item.feedback, part=part,
                    alpha_choice=f'<span data-webquiz-part="{part}">{item.symbol}</span>')
                    for part, item in enumerate(question.items)),
                **self.language)
            return feedback
        self.webquiz_error(f'Unknown question type "{question.type}" in question {qnum}')
