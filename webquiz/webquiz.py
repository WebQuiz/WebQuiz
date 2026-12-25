#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    webquiz | Online quizzes generated from LaTeX using python and TeX4ht
            | This module mainly deals with command-line options and
            | settings and then calls MakeWebQuiz to build the quiz
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney
    Partly based on earlier code by Donald Taylor

    Distributed under the terms of the GNU General Public License (GPL)
                  http://www.gnu.org/licenses/

    This file is part of the WebQuiz system.

    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
"""

import argparse
import errno
from difflib import get_close_matches
import glob
import json
import os
import re
import shutil
import shlex
import signal
import subprocess
import sys
import tempfile
from contextlib import chdir, contextmanager
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

# imports of webquiz code
import webquiz_makequiz
import webquiz_author
from webquiz_config import DEFAULT_MATHJS_URL, DEFAULT_MATHJAX_URL, find_user_rcfile, read_settings_file, validate_setting
import webquiz_templates
import webquiz_util

#################################################################################
# read in basic meta data such as author, version, ... and set debugging=False
local_latex = Path(__file__).resolve().parents[1] / "latex"
if (local_latex / "webquiz.ini").is_file():
    os.environ["TEXINPUTS"] = (
        str(local_latex) + os.pathsep + os.environ.get("TEXINPUTS", "") + os.pathsep
    )


def load_metadata():
    """Prefer bundled metadata, while keeping help usable without TeX."""
    def read(path):
        result = webquiz_util.MetaData(path, debugging=False)
        for key in ("version", "description", "repository"):
            if not getattr(result, key, ""):
                raise ValueError(f"missing {key} in {path}")
        return result

    try:
        return read(local_latex / "webquiz.ini"), None
    except (OSError, UnicodeError, ValueError) as error:
        lookup_error = error
    try:
        located = webquiz_util.kpsewhich("webquiz.ini")
        if located:
            return read(located), None
    except (OSError, UnicodeError, ValueError, subprocess.CalledProcessError) as error:
        lookup_error = error
    # An installed script can lose access to its TeX tree. Informational
    # commands should still explain that installation, rather than crashing.
    fallback = SimpleNamespace(
        version="unknown", description="Create online quizzes from LaTeX",
        repository="github.com/WebQuiz/WebQuiz")
    warning = f"Cannot read webquiz.ini ({lookup_error}); check the TeX installation."
    return fallback, warning


metadata, metadata_warning = load_metadata()


# ---------------------------------------------------------------------------------------
def graceful_exit(sig, frame):
    """exit gracefully on SIGINT and SIGTERM"""
    if sig == signal.SIGINT and globals().get("preview_running", False):
        raise KeyboardInterrupt
    if metadata:
        webquiz_util.webquiz_error(
            False, f"program terminated (signal {sig}\n  {frame})"
        )
    else:
        webquiz_util.webquiz_error(False, f"program terminated (signal {sig})")


signal.signal(signal.SIGINT, graceful_exit)
signal.signal(signal.SIGTERM, graceful_exit)


#################################################################################
def preamble_uses_pst2pdf(options, quiz_file, timeout=60):
    r"""Read the effective graphics setting without executing the quiz body.

    A literal source scan cannot resolve included files, macros or later setup
    commands. A single TeX4ht pass evaluates the actual preamble instead. Its
    wrapper, log and caches stay private; no author sidecar is opened for writing.
    The normal make4ht build (including any author's build file) still runs later.
    """
    source = Path(quiz_file).resolve()
    name = re.sub(r'\s', '_', source.stem)
    engine = {'latex': [], 'lua': ['--lua'], 'xelatex': ['--xetex']}[options.engine]
    # Engine selectors supplied through --make4ht retain their normal effect.
    extra = shlex.split(getattr(options, 'make4ht_options', '') or '')
    if any(flag in extra for flag in ('--lua', '-l')):
        engine.append('--lua')
    if any(flag in extra for flag in ('--xetex', '-x')):
        engine.append('--xetex')
    with tempfile.TemporaryDirectory(prefix='webquiz-options-') as temporary:
        directory = Path(temporary)
        # A unique wrapper basename must not hide an author's included file
        # such as webquiz-preamble.tex when this workspace is searched first.
        wrapper = directory / (directory.name + '-preamble.tex')
        marker = directory / 'webquiz-pst2pdf.txt'
        wrapper.write_text(r'''\AddToHook{begindocument/before}{%
\newwrite\WQProbeOut
\immediate\openout\WQProbeOut=webquiz-pst2pdf.txt
\immediate\write\WQProbeOut{\WebQuizSettings{pst2pdf value}}
\immediate\closeout\WQProbeOut
% make4ht requires one page; this empty private page contains no quiz content.
\shipout\hbox{}\csname @@end\endcsname}
\input "\detokenize{''' + source.name + '}"\n', encoding='utf-8')
        builder = directory / 'webquiz-preamble.mk4'
        builder.write_text('settings.latex_par = (settings.latex_par or "") .. " -halt-on-error"\n'
                           'Make:htlatex()\n', encoding='utf-8')
        env = dict(os.environ)
        # TeX4ht writes and immediately reads <jobname>.tmp. Search this
        # workspace first, or an earlier CSS scratch file beside the source
        # can be mistaken for the freshly generated TeX input.
        env.update(TEXINPUTS=str(directory) + os.pathsep + str(source.parent)
                   + os.pathsep + env.get('TEXINPUTS', '') + os.pathsep,
                   TEXMFVAR=str(directory / 'texmf-var'),
                   TEXMFCONFIG=str(directory / 'texmf-config'),
                   VARTEXFONTS=str(directory / 'fonts'))
        command = ['make4ht', '--config', 'webquiz.cfg', *engine,
                   '--build-file', builder.name, '--jobname', name]
        if getattr(options, 'shell_escape', False) or any(flag in extra for flag in ('--shell-escape', '-s')):
            command.append('--shell-escape')
        command.append(wrapper.name)
        try:
            process = subprocess.Popen(command, cwd=directory, env=env, text=True,
                                       encoding='utf-8', errors='replace', stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, start_new_session=os.name != 'nt')
            try:
                output, _ = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                # make4ht starts TeX as a child. Stop the complete probe rather
                # than leaving an infinite TeX loop behind after a timeout.
                try:
                    if os.name == 'nt':
                        subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                    else:
                        os.killpg(process.pid, signal.SIGKILL)
                except (OSError, subprocess.SubprocessError):
                    pass
                try:
                    process.kill()
                except OSError:
                    pass
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.stdout.close()
                webquiz_util.webquiz_error(options.debugging,
                    f'LaTeX preamble did not finish within {timeout:g} seconds for {source.name}')
        except OSError as error:
            webquiz_util.webquiz_error(options.debugging, 'cannot read quiz settings with make4ht', error)
        log = directory / (name + '.log')
        log_text = log.read_text(encoding='utf-8', errors='replace') if log.is_file() else ''
        log_path = webquiz_author.save_build_log(source, output, log_text)
        diagnostic = re.search(r'^! (.+?)(?=\n\s*\n|\Z)', log_text, re.M | re.S)
        if diagnostic:
            webquiz_util.webquiz_error(options.debugging,
                webquiz_author.tex_error(source, log_text, log_path))
        value = marker.read_text(encoding='ascii').strip() if marker.is_file() else ''
        if process.returncode != 0 or value not in ('true', 'false'):
            detail = re.sub(r'\x1b\[[0-9;]*m', '', output).strip()[-2000:]
            webquiz_util.webquiz_error(options.debugging,
                f'cannot read quiz settings from the LaTeX preamble of {source.name}'
                + '\n  Full log: ' + str(log_path) + ('\n' + detail if detail else ''))
        return value == 'true'


#################################################################################
def preprocess_with_pst2pdf(options, quiz_file):
    r"""
    Preprocess the latex file using pst2pdf. As we are preprocessing the file it
    is not enough to have latex pass us a flag that tells us to use pst2pdf.
    Instead, the isolated preamble probe reads the effective setting first.

    INPUT: quiz_file should be the name of the quiz file, WITHOUT the .tex extension
    """
    # pst2pdf interpolates its basename and absolute working directory into
    # shell strings internally. Check both before removing previous products.
    try:
        webquiz_makequiz.validate_quiz_filename(quiz_file)
        directory = Path(quiz_file).absolute().parent
        for part in directory.parts:
            if part != directory.anchor:
                webquiz_makequiz.validate_quiz_filename(part)
    except ValueError as error:
        webquiz_util.webquiz_error(options.debugging,
            'pst2pdf requires a source filename and directory without shell-special characters; '
            'rename or move the source, or use TeX4ht graphics conversion without pst2pdf', error)
    if any(character.isspace() for character in str(directory)):
        webquiz_util.webquiz_error(options.debugging,
            'pst2pdf does not support spaces in the source directory; move the source '
            'or use TeX4ht graphics conversion without the pst2pdf option')
    if any(character.isspace() for character in Path(quiz_file).name):
        webquiz_util.webquiz_error(options.debugging,
            'pst2pdf does not support spaces in the quiz filename; rename the source file '
            'or use TeX4ht graphics conversion without the pst2pdf option')
    options.talk(f"Preprocessing {quiz_file} with pst2pdf")
    source = Path(quiz_file)
    generated = Path(quiz_file + "-pdf.tex")
    fixed = Path(quiz_file + "-pdf-fixed.tex")
    # These are pst2pdf products. A failed run must never reuse old output.
    generated.unlink(missing_ok=True)
    fixed.unlink(missing_ok=True)
    image_pattern = re.compile(re.escape(source.name) + r"-fig-[0-9]+\.svg$")
    if source.is_dir():
        for image in source.iterdir():
            if image_pattern.fullmatch(image.name):
                image.unlink()
    try:
        result = subprocess.run(
            ["pst2pdf", "--svg", "--imgdir", quiz_file, quiz_file + ".tex"],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as err:
        webquiz_util.webquiz_error(
            options.debugging,
            "pst2pdf not found. Install pst2pdf to use the pst2pdf option",
            err,
        )
    except OSError as err:
        webquiz_util.webquiz_error(
            options.debugging, f"error running pst2pdf on {quiz_file}", err
        )
    if not getattr(options, "quiet", 0):
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
    if result.returncode:
        diagnostic = (result.stderr or result.stdout).strip()[-2000:]
        webquiz_util.webquiz_error(
            options.debugging,
            f"pst2pdf failed with exit status {result.returncode} for {quiz_file}\n{diagnostic}",
        )
    try:
        text = generated.read_text(encoding="utf-8")
        # Escape the filename: dots and other regexp characters are literal.
        include = re.compile(
            r"(\\includegraphics\[scale=1\])\{("
            + re.escape(quiz_file)
            + r"-fig-[0-9]+)\}"
        )

        def svg_path(match):
            image = source / (Path(match[2]).name + ".svg")
            if not image.is_file() or not image.stat().st_size:
                raise FileNotFoundError(
                    errno.ENOENT, "pst2pdf did not create a nonempty SVG", str(image)
                )
            return match[1] + "{" + image.as_posix() + "}"

        fixed.write_text(include.sub(svg_path, text), encoding="utf-8")
    except (OSError, UnicodeError) as err:
        webquiz_util.webquiz_error(
            options.debugging, f"incomplete pst2pdf output for {quiz_file}", err
        )


TEX_CLEANUP_SUFFIXES = (
    "4ct", "4tc", "dvi", "idv", "lg", "log", "ps", "pdf", "tmp", "xml", "xref"
)


@contextmanager
def preserve_tex_intermediates(quiz_name, enabled=True):
    """Protect existing TeX sidecars and roll back PST images after a failure.

    Keep recovery copies on the source filesystem, so restoring files is atomic
    even when the quiz is stored on an external volume. A failed restoration
    retains its recovery copy and reports its exact location.
    """
    if not enabled:
        yield set()
        return
    paths = {Path(quiz_name + "." + suffix)
             for suffix in TEX_CLEANUP_SUFFIXES + ("aux", "out", "toc")}
    for pattern in ("-pdf.*", "-pdf-fixed.*"):
        paths.update(Path(name) for name in glob.glob(glob.escape(quiz_name) + pattern))
    paths.update(Path(quiz_name + suffix)
                 for suffix in (".preamble", ".plog", "-tmp.tex", "-pst.tex", "-fig.tex"))
    paths.add(Path(quiz_name) / quiz_name)
    previous = {path for path in paths if path.exists() or path.is_symlink()}
    image_directory = Path(quiz_name)
    image_pattern = re.compile(re.escape(image_directory.name) + r"-fig-[0-9]+\.svg$")

    def pst_images():
        if not image_directory.is_dir():
            return set()
        return {path for path in image_directory.iterdir()
                if image_pattern.fullmatch(path.name)
                and (path.is_file() or path.is_symlink())}

    previous_images = pst_images()
    directory = Path(tempfile.mkdtemp(prefix=".webquiz-originals-", dir=".")).absolute()
    backups = []
    image_backups = []
    completed = False
    try:
        for index, path in enumerate(sorted(previous)):
            if path.is_dir() and not path.is_symlink():
                continue
            backup = directory / ("scratch-" + str(index))
            shutil.copy2(path, backup, follow_symlinks=False)
            backups.append((path, backup))
        for index, path in enumerate(sorted(previous_images)):
            backup = directory / ("svg-" + str(index))
            shutil.copy2(path, backup, follow_symlinks=False)
            image_backups.append((path, backup))
        # Detach symlinks before tools open them for writing. Preserve both the
        # author's link and its target, including a link to an external PDF.
        for path, backup in backups:
            if path.is_symlink():
                working = directory / (backup.name + "-working")
                if path.is_file():
                    shutil.copy2(path, working)
                path.unlink()
                if working.exists():
                    os.replace(working, path)
        yield previous
        completed = True
    finally:
        active_error = sys.exc_info()[0] is not None
        failures = []
        if not completed:
            try:
                new_images = pst_images() - previous_images
            except OSError as error:
                failures.append(f"could not inspect PST images in {image_directory}: {error}")
                new_images = set()
            for path in new_images:
                try:
                    path.unlink()
                except OSError as error:
                    failures.append(f"could not remove new PST image {path}: {error}")
        restores = backups + ([] if completed else image_backups)
        for path, backup in restores:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(backup, path)
            except OSError as error:
                failures.append(f"could not restore {path}; original retained at {backup}: {error}")
        if failures:
            message = "WebQuiz recovery: " + "\n  ".join(failures)
            print(message, file=sys.stderr)
            # Do not let TemporaryDirectory delete the only surviving originals.
            if not active_error:
                raise RuntimeError(message)
        else:
            shutil.rmtree(directory)


class WebQuizSettings:
    r"""
    Class for initialising webquiz. This covers both reading and writing the
    webquizrc file and copying files into the web directories during
    initialisation. The settings themselves are stored in the attribute
    settings, which is a dictionary. The class reads and writes the settings to
    the webquizrc file and the values of the settings are available as items:
        >>> wq = WebQuizSettings()
        >>> wq['webquiz_url']
        ... /WebQuiz
        >>> wq['webquiz_url'] = '/new_url'
    """

    # default of settings for the webquizrc file - a dictionary of dictionaries
    # the 'help' field is for printing descriptions of the settings to help the
    # user - they are also printed in the webquizrc file
    settings = dict(
        check_on={"default": 'button', "can_set_from_latex": True, "help": 'When to check answers: button or change'},
        answer_width={"default": 20, "can_set_from_latex": True, "help": 'Answer field width in characters (1..120)'},
        solution_after={"default": 3, "can_set_from_latex": True, "help": 'Wrong attempts before practice quizzes show solutions (0..99)'},
        menu_style={"default": 'auto', "can_set_from_latex": True, "help": 'Question menu: auto, sidebar or drawer'},
        layout={"default": 'wide', "can_set_from_latex": True, "help": 'Quiz layout: wide or reading'},
        show_progress={"default": True, "can_set_from_latex": True, "help": 'Display current question and answered count'},
        breadcrumbs={
            "default": "",
            "can_set_from_latex": True,
            "help": "Breadcrumbs at the top of quiz page",
        },
        department={
            "default": "",
            "can_set_from_latex": True,
            "help": "Name of department",
        },
        department_url={
            "default": "/",
            "can_set_from_latex": True,
            "help": "URL for department",
        },
        engine={
            "default": "latex",
            "help": "Default TeX engine used to compile web pages",
            "values": dict(latex="", lua="--lua", xelatex="--xetex"),
        },
        hide_side_menu={
            "default": False,
            "can_set_from_latex": True,
            "help": "Do not display the side menu at start of quiz",
        },
        institution={
            "default": "",
            "can_set_from_latex": True,
            "help": "Institution or university",
        },
        institution_url={
            "default": "/",
            "can_set_from_latex": True,
            "help": "URL for institution or university",
        },
        language={
            "default": "english",
            "can_set_from_latex": True,
            "help": "Default language used on web pages",
        },
        feedback={
            "default": True,
            "can_set_from_latex": True,
            "help": "Display questions feedback",
        },
        one_page={
            "default": False,
            "can_set_from_latex": True,
            "help": "Display questions on one page",
        },
        shuffle_questions={
            "default": False,
            "can_set_from_latex": True,
            "help": "Randomly order the quiz questions",
        },
        shuffle_parts={
            "default": False,
            "can_set_from_latex": True,
            "help": "Randomly order multiple choice parts",
        },
        marking_mode={
            "default": "store",
            "can_set_from_latex": True,
            "help": "Mark in the browser (store) or privately at the API (grade)",
        },
        web_directory={
            "default": "",
            "can_set_from_latex": True,
            "help": "Output directory for public HTML and quiz assets (empty: beside the source)",
        },
        api_directory={
            "advanced": True,
            "default": ".webquiz-private",
            "can_set_from_latex": True,
            "help": "Private API configuration and answer directory; do not publish it",
        },
        marking_api={
            "default": "",
            "can_set_from_latex": True,
            "help": "API receiving a POST request containing quiz scores (store) or responses (grade) as JSON",
        },
        store={
            "default": "local",
            "can_set_from_latex": True,
            "help": "Use either the local or session store in javascript",
        },
        submit_button={
            "default": False,
            "can_set_from_latex": True,
            "help": "Add submit button to quiz page",
        },
        time_limit={
            "default": 0,
            "can_set_from_latex": True,
            "help": "Quiz time limit (0 is unlimited)",
        },
        theme={
            "default": "default",
            "can_set_from_latex": True,
            "help": "Default colour theme used on web pages",
        },
        theme_menu={
            "default": True,
            "can_set_from_latex": True,
            "help": "Let readers change the colour theme in their browser",
        },
        version={
            "help": "WebQuiz version number for webquizrc settings",
            "settable": False,
        },
        make4ht={
            "advanced": True,
            "default": "",
            "help": "Build file for make4ht",
        },
        mathjax={
            "advanced": True,
            "default": DEFAULT_MATHJAX_URL,
            "help": "URL for mathjax",
        },
        mathjs={
            "advanced": True,
            "default": DEFAULT_MATHJS_URL,
            "help": "URL for the numerical grading library (mathjs)",
        },
        webquiz_layout={
            "advanced": True,
            "default": "webquiz_layout",
            "can_set_from_latex": True,
            "help": "Name of python module that formats the quizzes",
        },
        webquiz_url={
            "advanced": True,
            "default": "",
            "help": "URL for the webquiz web directory, usually set to the CDN",
        },
        webquiz_www={
            "advanced": True,
            "default": "",
            "help": "Full path to WebQuiz web directory",
        },
    )

    # The CLI chooses debugging after arguments have been parsed.
    debugging = False

    # keep track of whether we have initialised
    have_initialised = False

    def __init__(self, rcfile=None, *, load_personal=True, debugging=False):
        """
        Read an explicitly selected existing rc-file, or the personal rc-file.
        Callers may disable personal configuration for recovery/informational
        commands. Configuration discovery does not require TeX executables.
        """
        self.debugging = debugging
        self.cli_overrides = {}
        self.origins = {}
        # Preserve receiver-only rc entries without making them quiz settings.
        self.receiver_settings = {}
        self.settings = deepcopy(type(self).settings)
        self.settings["version"]["default"] = metadata.version
        for key in self.settings:
            self.settings[key]["value"] = self.settings[key]["default"]
            if not "advanced" in self.settings[key]:
                self.settings[key]["advanced"] = False
            if not "can_set_from_latex" in self.settings[key]:
                self.settings[key]["can_set_from_latex"] = False
            if not "settable" in self.settings[key]:
                self.settings[key]["settable"] = True

        # Discovery is shared with the result receiver and does not need TeX.
        self.user_rcfile = str(find_user_rcfile())

        if rcfile is not None:
            self.read_webquizrc(os.path.expanduser(rcfile), must_exist=True)
        elif load_personal:
            self.read_webquizrc(self.user_rcfile)

        # if webquiz_url has not been set in the settings files then
        # webquiz_url defaults to the versioned CDN. Do not persist an
        # invented @unknown URL if metadata is unavailable during recovery.
        if self["webquiz_url"] == "" and not metadata_warning:
            self["webquiz_url"] = (
                f"https://cdn.jsdelivr.net/gh/WebQuiz/WebQuiz@{self['version']}/"
            )
            self.origins["webquiz_url"] = "default"

    def unknown_setting(self, key):
        names = [name.replace('_', '-') for name in self.settings]
        suggestion = get_close_matches(key.replace('_', '-'), names, n=1)
        return ('unknown setting ' + repr(key)
                + ('; did you mean ' + repr(suggestion[0]) + '?' if suggestion else '')
                + '; use --settings help to list the settings')

    def __getitem__(self, key):
        r"""
        Return the value of the corresponding setting. That is, it returns
            self.settings[key]['value']
        and an error if the key is unknown.
        """
        if key in self.settings:
            return self.settings[key]["value"]

        self.webquiz_error(self.unknown_setting(key))

    def __setitem__(self, key, value):
        r"""
        Set the value of the corresponding setting. This is the equivalent of
            self.settings[key]['value'] = value
        and an error if the key is unknown.
        """
        if key in self.settings:
            try:
                value = validate_setting(key, value, self.settings[key])
            except ValueError as error:
                self.webquiz_error(str(error))
            self.settings[key]["value"] = value
        else:
            self.webquiz_error(self.unknown_setting(key))

    def edit_settings(self):
        r"""
        Change current default values for the WebQuiz settings
        """
        advanced_not_started = True
        for key in self.keys():
            if key not in ["webquiz_www", "version"]:
                if advanced_not_started and self.settings[key]["advanced"]:
                    print(webquiz_templates.advanced_settings)
                    advanced_not_started = False

                skey = "{}".format(self[key])
                setting = input(
                    "{}{}[{}]: ".format(
                        self.settings[key]["help"],
                        " " if len(skey) < 40 else "\n",
                        skey,
                    )
                ).strip()
                if setting != "":
                    if setting == "NONE":
                        setting = ""

                    elif key == "webquiz_url" and not (
                        setting.startswith("/")
                        or urlsplit(setting).scheme in ("http", "https")
                    ):
                        print("  ** prepending '/' to webquiz_url **")
                        setting = "/" + setting

                    elif key == "webquiz_layout":
                        setting = webquiz_util.normalise_formatter_name(setting)

                    elif (
                        key == "engine"
                        and setting not in self.settings["engine"]["values"]
                    ):
                        print(
                            f"setting not changed: {setting} is not a valid TeX engine"
                        )
                        setting = self["engine"]

                    elif isinstance(self.settings[key]["default"], bool):
                        setting = setting.lower()
                        if setting not in ["true", "false"]:
                            print(f"setting not changed: {key} must be True or False")
                            setting = self[key]
                        else:
                            setting = setting == "true"

                    self[key] = setting

        # save the settings, print them and exit
        self.write_webquizrc()
        self.list_settings()

    def keys(self):
        r"""
        Return a list of keys for all settings, ordered alphabetically with the
        advanced options last/
        """
        return sorted(
            self.settings.keys(), key=lambda k: f"{self.settings[k]['advanced']}{k}"
        )

    def write_webquizrc(self, *, interactive=True):
        r"""
        Atomically write settings to the selected rc-file, or the personal
        rc-file when none was loaded. Non-interactive updates fail with a
        diagnostic instead of prompting for or silently choosing another path.
        """
        if not hasattr(self, "rcfile"):
            # when initialising an rcfile will not exist yet
            self.rcfile = self.user_rcfile

        file_not_written = True
        while file_not_written:
            temporary = None
            try:
                destination = Path(self.rcfile).expanduser()
                # Atomic updates retain a personal dotfile symlink rather than
                # replacing it and losing the connection to the user's config.
                if destination.is_symlink():
                    destination = destination.resolve()
                destination.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=destination.parent,
                        prefix="." + destination.name + "-", mode="w", encoding="utf8",
                        delete=False) as rcfile:
                    temporary = Path(rcfile.name)
                    for key in self.keys():
                        # Only save settings in the rcfile if they have changed
                        # Note that changed means changed from the last read
                        # rcfile rather than from the default (of course, the
                        # defaults serve as the "initial rcfile")
                        if (
                            key == "version"
                            or self.settings[key]["default"] != self[key]
                        ):
                            rcfile.write(
                                "# {}\n{:<17} = {}\n".format(
                                    self.settings[key]["help"],
                                    key.replace("_", "-"),
                                    json.dumps(self[key], ensure_ascii=False)
                                    if isinstance(self[key], str) else self[key],
                                )
                            )
                    for key, value in self.receiver_settings.items():
                        rcfile.write("# Result receiver setting; unused by conversion\n"
                                     + key.replace("_", "-") + " = "
                                     + json.dumps(value, ensure_ascii=False) + "\n")

                temporary.chmod(
                    destination.stat().st_mode & 0o777 if destination.exists() else 0o644)
                os.replace(temporary, destination)
                temporary = None

                print(f"\nWebQuiz settings saved in {self.rcfile}\n")
                if interactive:
                    input("Press RETURN to continue... ")
                file_not_written = False

            except (OSError, PermissionError) as err:
                if not interactive:
                    self.webquiz_error(
                        f"could not save settings in {self.rcfile}; use --rcfile to choose another file",
                        err,
                    )
                response = input(
                    webquiz_templates.rc_permission_error.format(
                        error=err, rcfile=self.rcfile, user_rcfile=self.rcfile
                    )
                )
                if response.startswith("2"):
                    self.rcfile = self.user_rcfile
                elif response.startswith("3"):
                    rcfile = input("WebQuiz rc-file: ")
                    print(
                        f"\nTo access this rc-file you will need to use: webquiz --rcfile {rcfile} ..."
                    )
                    self.rcfile = os.path.expanduser(rcfile)
                elif not response.startswith("1"):
                    print("exiting...")
                    sys.exit(1)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)

    def list_settings(self, setting="all"):
        r"""
        List settings, query one value, or persist a NAME=value assignment.
        """
        if setting not in ["all", "verbose", "help"]:
            name, assignment, value = setting.partition("=")
            name = name.strip().lower().replace("-", "_")
            if name not in self.settings:
                self.webquiz_error(self.unknown_setting(name))
            if assignment:
                if not self.settings[name]["settable"]:
                    self.webquiz_error(f"{name} is read-only")
                self[name] = value.strip()
                self.write_webquizrc(interactive=False)
            else:
                print(self[name])

        elif setting == "all":
            if hasattr(self, "rcfile"):
                dash = "-" * len(f"WebQuiz rc-file: {self.rcfile}")
                print(f"{dash}\nWebQuiz rc-file: {self.rcfile}\n{dash}")
            else:
                dash = "-" * len(f"Default WebQuiz settings:")
                print(f"{dash}\nDefault WebQuiz settings:\n{dash}")
            for key in self.keys():
                print("{:<17} = {}".format(key.replace("_", "-"), self[key]))
            print(f"{dash}")

        elif setting == "help":
            for key in self.keys():
                print(
                    "{:<17} {}".format(
                        key.replace("_", "-"), self.settings[key]["help"].lower()
                    )
                )

        else:
            if hasattr(self, "rcfile"):
                print(f"WebQuiz settings from {self.rcfile}:")
            else:
                print("Default WebQuiz settings:")
            for key in self.keys():
                print(
                    "# {}{}\n{:<17} = {:<17}  {}".format(
                        self.settings[key]["help"],
                        " (advanced)" if self.settings[key]["advanced"] else "",
                        key.replace("_", "-"),
                        self[key],
                        "(default)"
                        if self[key] == self.settings[key]["default"]
                        else "",
                    )
                )

    def read_webquizrc(self, rcfile, must_exist=False):
        r"""
        Read the settings from the specified webquizrc file - if it exists, in
        which case set self.rcfile equal to this directory. If the file does
        not exist then return without changing the current settings.
        """
        if os.path.isfile(rcfile):
            try:
                for key, value in read_settings_file(rcfile).items():
                    if key in self.settings:
                        if self.settings[key]["settable"] and value != self[key]:
                            self[key] = value
                        if self.settings[key]["settable"]:
                            self.origins[key] = "rc-file: " + os.path.abspath(rcfile)
                    elif key == "results_directory":
                        self.receiver_settings[key] = value
                    else:
                        self.webquiz_error(self.unknown_setting(key) + " in " + str(rcfile))

                # record the rcfile for later use
                self.rcfile = os.path.abspath(rcfile)

            except OSError as err:
                self.webquiz_error(
                    f"there was a problem reading the rc-file {rcfile}", err
                )

            except Exception as err:
                self.webquiz_error(
                    "there was an error reading the webquizrc file,", err
                )

        elif must_exist:
            # this is only an error if we have been asked to read this file
            self.webquiz_error(f'the rc-file "{rcfile}" does not exist')

    def tex_install(self):
        r"""
        Install the tex files into the standard locations in TEXMFMAIN:
            scripts -> TEXMFMAIN/scripts/webquiz
            doc     -> TEXMFMAIN/doc/latex/webquiz
            latex   -> TEXMFMAIN/tex/latex/webquiz
        It is assumed that this is run from the zipfile installation. There
        is little in the way of error checking or debugging.

        Undocumented feature - useful for debugging initialisation routine
        """
        webquiz_top = os.path.abspath(webquiz_util.webquiz_file(".."))
        texmf = webquiz_util.kpsewhich("-var-value TEXMFMAIN")
        for src, target in [
            (
                "scripts"
                if os.path.isdir(os.path.join(webquiz_top, "scripts"))
                else "webquiz",
                "scripts",
            ),
            ("latex", "tex/latex"),
            ("doc", "doc/latex"),
        ]:
            try:
                webquiz_util.copytree(
                    os.path.join(webquiz_top, src),
                    os.path.join(texmf, target, "webquiz"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "results"),
                )

            except (FileExistsError, FileNotFoundError):
                continue

            except PermissionError as err:
                print(webquiz_templates.insufficient_permissions.format(err))
                sys.exit(1)

        try:
            # add a link to webquiz.py
            texbin = os.path.dirname(shutil.which("pdflatex"))
            if sys.platform.startswith("win"):
                shutil.copyfile(
                    os.path.join(texmf, "scripts", "webquiz", "webquiz.bat"),
                    os.path.join(texbin, "webquiz.bat"),
                )
            else:
                os.symlink(
                    os.path.join(texmf, "scripts", "webquiz", "webquiz.py"),
                    os.path.join(texbin, "webquiz"),
                )
            subprocess.call("mktexlsr", shell=True)

        except (FileExistsError, FileNotFoundError):
            pass

        except PermissionError as err:
            print(webquiz_templates.insufficient_permissions.format(err))
            sys.exit(1)

        except subprocess.CalledProcessError as err:
            self.webquiz_error("There was a problem running mktexlsr", err)

    def tex_uninstall(self):
        """Remove installed WebQuiz files, preserving unrelated executables."""
        texmf = webquiz_util.kpsewhich("-var-value TEXMFMAIN")
        if not texmf or not Path(texmf).is_dir():
            self.webquiz_error("cannot find a valid TEXMFMAIN directory")
        executable = shutil.which("pdflatex")
        launcher = None
        if executable:
            candidate = Path(executable).with_name(
                "webquiz.bat" if sys.platform.startswith("win") else "webquiz"
            )
            expected = (
                Path(texmf)
                / "scripts/webquiz"
                / ("webquiz.bat" if sys.platform.startswith("win") else "webquiz.py")
            )
            if sys.platform.startswith("win"):
                if (
                    candidate.is_file()
                    and expected.is_file()
                    and candidate.read_bytes() == expected.read_bytes()
                ):
                    launcher = candidate
            elif candidate.is_symlink() and candidate.resolve() == expected.resolve():
                launcher = candidate
        try:
            for target in ["scripts", "tex/latex", "doc/latex"]:
                directory = Path(texmf) / target / "webquiz"
                if directory.exists():
                    shutil.rmtree(directory)
            if launcher is not None:
                launcher.unlink()
            for rcfile in {self.user_rcfile, getattr(self, "rcfile", self.user_rcfile)}:
                Path(rcfile).unlink(missing_ok=True)
            subprocess.run(["mktexlsr"], check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            self.webquiz_error("there was a problem uninstalling WebQuiz", error)

    def webquiz_debug(self, msg):
        r"""
        Customised debugging message for the MakeSettings module
        """
        webquiz_util.webquiz_debug(self.debugging, "main: " + msg)

    def webquiz_error(self, msg, err=None):
        r"""
        Customised error messages for the Module
        """
        webquiz_util.webquiz_error(self.debugging, "settings: " + msg, err)


# =====================================================
if __name__ == "__main__":
    if sys.version_info < (3, 12):
        print(
            "WebQuiz requires python 3.12 or later.\n\nPlease update python to the latest version\n"
        )
        sys.exit(1)

    try:
        # Parse informational and configuration-selection arguments before
        # loading user settings, so a broken rc-file cannot block recovery.
        parser = argparse.ArgumentParser(description=metadata.description)

        parser.add_argument(
            "quiz_file", nargs="*", type=str, default=None, help="latex quiz files"
        )

        parser.add_argument(
            "-q",
            "--quiet",
            action="count",
            default=0,
            help="Hide progress (-q), or progress and build summaries (-qq)",
        )

        parser.add_argument(
            "-d",
            "--draft",
            action="store_true",
            default=False,
            help="Use make4ht draft mode",
        )

        parser.add_argument(
            "--shell-escape",
            action="store_true",
            default=False,
            help="Shell escape for tex4ht/make4ht",
        )

        engine = parser.add_mutually_exclusive_group()
        engine.add_argument(
            "--latex",
            action="store_const",
            const="latex",
            default=None,
            dest="engine",
            help=argparse.SUPPRESS,
        )
        engine.add_argument(
            "-l",
            "--lua",
            action="store_const",
            const="lua",
            dest="engine",
            help="Use lualatex to compile the quiz",
        )
        engine.add_argument(
            "-x",
            "--xelatex",
            action="store_const",
            const="xelatex",
            dest="engine",
            help="Use xelatex to compile the quiz",
        )

        parser.add_argument(
            "-r",
            "--rcfile",
            action="store",
            default=None,
            help="Specify location of the webquiz rc-file ",
        )

        parser.add_argument(
            "--webquiz-url",
            metavar="URL",
            help="Use this JavaScript/CSS base URL for this run, overriding rc-file settings",
        )

        parser.add_argument(
            "--marking-mode", choices=("store", "grade"), default=None,
            help="Mark in the browser (store) or privately at the API (grade) for this run")
        parser.add_argument(
            "--marking-api", metavar="URL", default=None,
            help="Result receiver URL for this run")
        parser.add_argument(
            "--web-directory", metavar="DIRECTORY", default=None,
            help="Write public quiz files to this directory for this run")
        parser.add_argument(
            "--api-directory", metavar="DIRECTORY", default=None,
            help="Write private API configuration and answer files here for this run")

        parser.add_argument('--preview', action='store_true',
            help='Build one quiz and open a localhost preview (no web server setup)')
        parser.add_argument('--bundle', action='store_true',
            help='Create QUIZ-upload.zip containing the public quiz files')
        parser.add_argument('--scorm', action='store_true',
            help='Create QUIZ-scorm.zip for Moodle, Canvas and other learning management systems')
        parser.add_argument('--watch', action='store_true', help='Rebuild on source changes while --preview is running')
        parser.add_argument('--local-assets', action='store_true', help='Include matching web and mathematics assets in --bundle or --scorm (downloads once)')
        parser.add_argument('--check-marking', action='store_true', help='With --diagnostics QUIZ, validate private models for the bundled marking API')
        parser.add_argument('--check-build', action='store_true', help=argparse.SUPPRESS)

        settings_parser = parser.add_mutually_exclusive_group()

        settings_parser.add_argument(
            "-e",
            "--edit-settings",
            action="store_true",
            default=False,
            help="Edit default settings for webquiz",
        )
        settings_parser.add_argument(
            "-s",
            "--settings",
            action="store",
            const=None,
            default="",
            nargs="?",
            type=str,
            metavar="NAME[=VALUE]|FILE",
            help="List defaults, query NAME, save NAME=VALUE, or report effective settings for FILE",
        )

        # options suppressed from the help message
        parser.add_argument(
            "-m",
            "--make4ht",
            action="store",
            type=str,
            dest="make4ht_options",
            default=None,
            help=argparse.SUPPRESS,
        )

        parser.add_argument(
            "--webquiz-layout",
            action="store",
            type=str,
            dest="webquiz_layout",
            default=None,
            help=argparse.SUPPRESS,
        )

        install_parser = parser.add_mutually_exclusive_group()
        install_parser.add_argument(
            "--diagnostics",
            action="store_true",
            default=False,
            help="Report the installation; with a quiz file, also test-build it without publishing",
        )

        install_parser.add_argument(
            "--tex-install", action="store_true", default=False, help=argparse.SUPPRESS
        )
        install_parser.add_argument(
            "--tex-uninstall",
            action="store_true",
            default=False,
            help=argparse.SUPPRESS,
        )

        parser.add_argument(
            "-v",
            "--version",
            action="version",
            version=f"%(prog)s version {metadata.version}",
            help=argparse.SUPPRESS,
        )

        parser.add_argument(
            "--debugging", action="store_true", default=False, help=argparse.SUPPRESS
        )

        parser.add_argument(
            "--shorthelp", action="store_true", default=False, help=argparse.SUPPRESS
        )

        # parse the options
        options = parser.parse_args()
        options.prog = parser.prog
        options.report_settings = False
        invocation_directory = Path.cwd()
        if options.watch and not options.preview:
            parser.error('--watch requires --preview')
        if options.local_assets and not (options.bundle or options.scorm):
            parser.error('--local-assets requires --bundle or --scorm')
        if options.scorm:
            for other, conflicting in (('--bundle', options.bundle), ('--preview', options.preview),
                                       ('--marking-api', options.marking_api is not None), ('--check-marking', options.check_marking)):
                if conflicting:
                    parser.error('--scorm cannot be combined with ' + other)
        # A SCORM package never replaces the quiz's ordinary web page.
        options.check_build = options.check_build or options.scorm
        if options.check_marking and not (options.check_build or options.diagnostics and options.quiz_file):
            parser.error('--check-marking requires --diagnostics QUIZ')
        if options.settings != '':
            if options.settings is None:
                # No optional argument: positional files select per-quiz reports.
                options.settings = '' if options.quiz_file else 'all'
                options.report_settings = bool(options.quiz_file)
            else:
                key = options.settings.strip().lower().replace('-', '_')
                query = ('=' in options.settings or key in WebQuizSettings.settings
                         or key in ('all', 'verbose', 'help'))
                if not query:
                    options.quiz_file.insert(0, options.settings)
                    options.settings = ''
                    options.report_settings = True
                elif options.quiz_file:
                    parser.error('--settings cannot combine a setting query or update with quiz filenames')
        if options.diagnostics and len(options.quiz_file) > 1:
            parser.error('--diagnostics accepts at most one quiz file')
        if options.preview and len(options.quiz_file) != 1:
            parser.error('--preview requires exactly one quiz file')
        if options.report_settings and (options.preview or options.bundle or options.scorm):
            other = '--preview' if options.preview else '--bundle' if options.bundle else '--scorm'
            parser.error('--settings cannot be combined with ' + other)
        for flag, enabled in (('--preview', options.preview), ('--bundle', options.bundle),
                              ('--scorm', options.scorm), ('--settings', options.report_settings)):
            if not enabled:
                continue
            for other, conflicting in (('--settings', bool(options.settings)),
                    ('--edit-settings', options.edit_settings), ('--diagnostics', options.diagnostics),
                    ('--tex-install', options.tex_install), ('--tex-uninstall', options.tex_uninstall)):
                if conflicting:
                    parser.error(flag + ' cannot be combined with ' + other)
        if options.bundle and not options.quiz_file:
            parser.error('--bundle requires a quiz file')
        if options.scorm and not options.quiz_file:
            parser.error('--scorm requires a quiz file')

        if options.shorthelp:
            parser.print_usage()
            sys.exit()

        if not options.quiz_file and not any((options.settings, options.edit_settings,
                options.diagnostics, options.tex_install, options.tex_uninstall)):
            parser.print_help()
            sys.exit(1)

        settings = WebQuizSettings(
            rcfile=None if options.diagnostics else options.rcfile,
            load_personal=not options.diagnostics, debugging=options.debugging)

        # Explicit run-only options override document and rc-file settings.
        options.setting_overrides = {
            key: getattr(options, key) for key in (
                "marking_mode", "marking_api", "web_directory", "api_directory")
            if getattr(options, key) is not None}
        for key, value in options.setting_overrides.items():
            settings[key] = value
        settings.cli_overrides = dict(options.setting_overrides)

        if options.diagnostics:
            diagnostic_rcfile = (
                os.path.expanduser(options.rcfile)
                if options.rcfile is not None else settings.user_rcfile)
            try:
                settings = WebQuizSettings(rcfile=options.rcfile, debugging=options.debugging)
            except (Exception, SystemExit):
                print(f"Could not load configuration {diagnostic_rcfile}; showing factory settings.")
                settings = WebQuizSettings(load_personal=False, debugging=options.debugging)
            for key, value in options.setting_overrides.items():
                settings[key] = value
            settings.cli_overrides = dict(options.setting_overrides)
            if options.webquiz_url is not None:
                if not options.webquiz_url.strip():
                    parser.error("--webquiz-url must not be empty")
                settings["webquiz_url"] = options.webquiz_url.strip()
            if metadata_warning:
                print(metadata_warning)
            webquiz_util.webquiz_diagnostics(metadata, settings, show_build_hint=not bool(options.quiz_file))
            if options.quiz_file:
                arguments = []
                for key in ('rcfile', 'webquiz_url', 'webquiz_layout', 'make4ht_options',
                            *options.setting_overrides):
                    value = getattr(options, key)
                    if value is not None:
                        flag = '--make4ht' if key == 'make4ht_options' else '--' + key.replace('_', '-')
                        arguments.append(flag + '=' + str(value))
                if options.engine is not None:
                    arguments.append({'latex': '--latex', 'lua': '--lua', 'xelatex': '--xelatex'}[options.engine])
                for key in ('draft', 'shell_escape', 'debugging', 'check_marking'):
                    if getattr(options, key):
                        arguments.append('--' + key.replace('_', '-'))
                sys.exit(0 if webquiz_author.diagnostic_build(
                    Path(__file__), options.quiz_file[0], arguments=arguments) else 1)
            sys.exit()

        for name in ('engine', 'webquiz_layout', 'webquiz_url'):
            if getattr(options, name) is not None:
                settings.cli_overrides[name] = getattr(options, name)
        if options.make4ht_options is not None:
            settings.cli_overrides['make4ht'] = options.make4ht_options

        # Resolve defaults after loading an explicit rc-file. An actual CLI
        # flag still takes precedence, including an explicitly empty value.
        for option, setting in (("engine", "engine"), ("make4ht_options", "make4ht"),
                                ("webquiz_layout", "webquiz_layout")):
            if getattr(options, option) is None:
                setattr(options, option, settings[setting])

        if options.webquiz_url is not None:
            if not options.webquiz_url.strip():
                parser.error("--webquiz-url must not be empty")
            settings["webquiz_url"] = options.webquiz_url.strip()

        if options.tex_install:
            # install files from zip file into tex distribution and then exit
            settings.tex_install()
            sys.exit()
        elif options.tex_uninstall:
            # install files from zip file into tex distribution and then exit
            settings.tex_uninstall()
            sys.exit()

        # list settings and exit
        if options.settings != "":
            settings.list_settings(options.settings)
            sys.exit()

        # edit settings and exit
        if options.edit_settings:
            settings.edit_settings()
            sys.exit()

        if metadata_warning:
            webquiz_util.webquiz_error(options.debugging, metadata_warning)

        # import the local page formatter
        try:
            options.write_web_page = webquiz_util.load_formatter(options.webquiz_layout)
        except Exception as error:
            webquiz_util.webquiz_error(options.debugging,
                                      f'cannot load quiz formatter {options.webquiz_layout!r}', error)

        # run() is a shorthand for executing system commands depending on the quietness
        # options.talk() is a shorthand for letting the user know what is happening
        if options.quiet == 0:
            options.run = webquiz_author.run_compiler
            options.talk = lambda msg: print(msg)
        elif options.quiet == 1:
            options.run = webquiz_author.run_compiler
            options.talk = lambda msg: None
        else:
            options.run = webquiz_author.run_compiler
            options.talk = lambda msg: None

        completed_builds = []

        # run through the list of quizzes and make them
        for quiz_file in options.quiz_file:
            source = Path(quiz_file).expanduser().absolute()
            if not source.suffix and source.name:
                source = source.with_name(source.name + ".tex")
            if source.name and source.suffix not in (".tex", ".xml"):
                webquiz_util.webquiz_error(
                    options.debugging, f"unrecognised file extension {source.suffix}"
                )
            # Check the full path before entering its directory. A missing
            # parent should give the same useful error as a missing basename.
            if not source.is_file():
                webquiz_util.webquiz_error(
                    options.debugging, f"cannot read file {source}"
                )
            with chdir(source.parent):
                quiz_file = source.name
                quiz_name, ext = os.path.splitext(
                    quiz_file
                )  # extract filename and extension
                # quiz_file is assumed to be a tex file if no extension is given
                if ext == "":
                    ext = ".tex"
                    quiz_file += ext

                # windows likes adding a prefix of '.\\'to filename and this causes havoc with latex
                if os.path.dirname(quiz_file) == ".":
                    quiz_file = os.path.basename(quiz_file)

                if ext not in [".tex", ".xml"]:
                    webquiz_util.webquiz_error(
                        True, f"unrecognised file extension {ext}"
                    )

                try:
                    webquiz_makequiz.validate_quiz_filename(quiz_file)
                except ValueError as error:
                    webquiz_util.webquiz_error(options.debugging, str(error))

                # the quiz name and the quiz_file will be different if pst2pdf is used
                quiz_name = quiz_file
                quiz_name, _ = os.path.splitext(
                    quiz_name
                )  # extract filename and extension

                if options.quiet == 0:
                    print(f"WebQuiz generating web page for {quiz_file}")

                with preserve_tex_intermediates(quiz_name, enabled=ext == ".tex") as previous_files:
                    options.pst2pdf = False
                    if ext == ".tex":
                        options.pst2pdf = preamble_uses_pst2pdf(options, quiz_file)
                        if options.pst2pdf:
                            preprocess_with_pst2pdf(options, quiz_file[:-4])
                            quiz_file = quiz_file[:-4] + "-pdf-fixed.tex"

                    # the file exists and is readable so make the quiz
                    build = webquiz_makequiz.MakeWebQuiz(
                        quiz_name, quiz_file, options, settings, metadata
                    )
                    # The author-selected path survives pst2pdf's private wrapper.
                    build.source_path = source
                    build.invocation_directory = invocation_directory
                    if options.scorm and not options.report_settings:
                        try:
                            package = webquiz_author.write_bundle(build, webquiz_author.scorm_files(
                                build, local_assets=options.local_assets),
                                source.absolute().with_name(source.stem + '-scorm.zip'))
                        except (OSError, ValueError) as error:
                            webquiz_util.webquiz_error(options.debugging,
                                'the SCORM package could not be created: ' + str(error))
                        if options.quiet < 2:
                            print(f'Created {package}.')
                            print('Upload this file to your learning management system as a SCORM package, without unzipping it.')
                    elif options.check_build:
                        pass  # The diagnostic subprocess checks the full build without publishing.
                    elif options.report_settings:
                        webquiz_author.print_effective_settings(build)
                    else:
                        try:
                            bundle = (webquiz_author.write_bundle(build, webquiz_author.public_files(build, local_assets=options.local_assets))
                                      if options.bundle else None)
                        except (OSError, ValueError) as error:
                            webquiz_util.webquiz_error(options.debugging,
                                'quiz built, but upload bundle could not be created: ' + str(error))
                        if options.quiet < 2:
                            webquiz_author.print_build_summary(build, bundle)
                        completed_builds.append(build)

                    # now clean up unless debugging
                    if not options.debugging and source.suffix != ".xml":
                        for ext in TEX_CLEANUP_SUFFIXES:
                            path = Path(quiz_name + "." + ext)
                            if path.is_file() and path not in previous_files:
                                path.unlink()

                        # files created when using pst2pdf
                        if options.pst2pdf:
                            for file in glob.glob(glob.escape(quiz_name) + "-pdf.*"):
                                if Path(file) not in previous_files:
                                    os.remove(file)
                            for file in glob.glob(glob.escape(quiz_name) + "-pdf-fixed.*"):
                                if Path(file) not in previous_files:
                                    os.remove(file)
                            for extention in [
                                ".preamble",
                                ".plog",
                                "-tmp.tex",
                                "-pst.tex",
                                "-fig.tex",
                            ]:
                                if (os.path.isfile(quiz_name + extention)
                                    and Path(quiz_name + extention) not in previous_files):
                                    os.remove(quiz_name + extention)
                            if (os.path.isdir(os.path.join(quiz_name, quiz_name))
                                and Path(quiz_name, quiz_name) not in previous_files):
                                shutil.rmtree(os.path.join(quiz_name, quiz_name))

        if options.preview:
            build = completed_builds[0]
            try:
                files = webquiz_author.public_files(build, preview_assets=True)
                preview_running = True
                command = [sys.executable, str(Path(__file__).resolve()),
                           *[arg for arg in sys.argv[1:] if arg not in ('--preview', '--watch')]] if options.watch else None
                webquiz_author.preview(build, files, watch_command=command)
            except (OSError, ValueError) as error:
                webquiz_util.webquiz_error(options.debugging,
                    'quiz built, but preview could not start: ' + str(error))
            finally:
                preview_running = False

    except Exception as err:
        # there is a small chance that there is an error before the
        # settings.debugging flag has been set
        webquiz_util.webquiz_error(
            settings.debugging if "settings" in globals() else True,
            f"unknown problem.\n\nIf you think this is a bug please report it by creating an issue at\n    {metadata.repository}\n",
            err,
        )
