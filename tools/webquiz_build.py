#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     webquiz_build.py | Shared WebQuiz documentation and theme builds
# ------------------------------------------------------------------------------
#     Copyright (C) Andrew Mathas, University of Sydney
#
#     Distributed under the terms of the GNU General Public License (GPL),
#     version 3 or any later version.
#                   https://www.gnu.org/licenses/
#
#     This file is part of the WebQuiz system.
#
#     <andrew.mathas@gmail.com>
# ------------------------------------------------------------------------------
#

"""Documentation builds shared by check_release and setup.py docs.

Build dependencies stay here; the quiz converter does not import this module.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.webquiz_process import run_foreground
BADGES_BEGIN = "<!-- BEGIN WEBQUIZ BADGES -->"
BADGES_END = "<!-- END WEBQUIZ BADGES -->"
MANUAL_URL = "https://webquiz.github.io/WebQuiz/webquiz-online-manual.html"
# A Markdown link, which previewers follow, around an HTML image, which can float right.
MANUAL_BADGE = (
    '[<img align="right" alt="Online manual" '
    'src="https://img.shields.io/badge/Online%20manual-blue?style=for-the-badge">]'
    f"({MANUAL_URL})"
)


def source_header(filename, description, prefix):
    """Identify generated public files without changing their rendered content."""
    lines = [
        "-" * 78,
        f"    {filename} | {description}",
        "-" * 78,
        "    Copyright (C) Andrew Mathas, University of Sydney",
        "",
        "    Distributed under the terms of the GNU General Public License (GPL),",
        "    version 3 or any later version.",
        "                  https://www.gnu.org/licenses/",
        "",
        "    This file is part of the WebQuiz system.",
        "",
        "    <andrew.mathas@gmail.com>",
        "-" * 78,
    ]
    return "\n".join(prefix + (" " + line if line else "") for line in lines) + "\n"


def source_snippet(filename, description, content):
    return (
        source_header(filename, description, "#")
        + "\n# WebQuizBodyStart\n"
        + content.rstrip()
        + "\n# WebQuizBodyEnd\n"
    )


def snippet_body(text):
    """Read marked generated content while still accepting older plain snippets."""
    start, end = "# WebQuizBodyStart", "# WebQuizBodyEnd"
    lines = text.splitlines()
    if start not in lines and end not in lines:
        return text.rstrip()
    if lines.count(start) != 1 or lines.count(end) != 1:
        raise ValueError("Generated snippet needs exactly one body range")
    first, last = lines.index(start), lines.index(end)
    if first >= last:
        raise ValueError("Generated snippet body markers are reversed")
    return "\n".join(lines[first + 1 : last]).rstrip()


def metadata(root):
    values = {}
    for line in (
        (Path(root) / "latex/webquiz.ini").read_text(encoding="utf-8").splitlines()
    ):
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip().replace(" ", "_")] = value.strip()
    return values


def python_requirement(root):
    data = tomllib.loads((Path(root) / "pyproject.toml").read_text(encoding="utf-8"))
    requirement = data["project"]["requires-python"]
    match = re.fullmatch(r">=([\d.]+)", requirement)
    return match[1] + "+" if match else requirement


def badges(root):
    values = metadata(root)
    python = python_requirement(root)
    python_url = quote(python, safe="")
    repository = "https://" + values.get(
        "repository", "github.com/WebQuiz/WebQuiz"
    ).removeprefix("https://")
    return "\n".join(
        [
            BADGES_BEGIN,
            f"[![version](https://img.shields.io/github/v/tag/WebQuiz/WebQuiz?color=success&label=WebQuiz)]({repository})",
            "[![CTAN](https://img.shields.io/ctan/v/webquiz?color=blue)](https://ctan.org/pkg/webquiz)",
            "[![LaTeX](https://img.shields.io/badge/LaTeX-008080?logo=latex&logoColor=white)](https://www.latex-project.org/)",
            f"[![Python {python}](https://img.shields.io/badge/Python-{python_url}-important?logo=python&logoColor=white)](https://www.python.org/)",
            "[![GPL-3.0-or-later](https://img.shields.io/badge/license-GPLv3%2B-blueviolet)](https://www.gnu.org/licenses/gpl-3.0.en.html)",
            "![GitHub Release Date](https://img.shields.io/github/release-date/WebQuiz/WebQuiz?label=released&color=red)",
            BADGES_END,
        ]
    )


def with_manual_badge(text):
    """Float the online manual badge right, inside the first heading after the badges.

    Inside the heading, the badge stays clickable in previewers such as MacDown,
    whose positioned headings cover a float placed before them.
    """
    before, marker, after = text.partition(BADGES_END)
    lines = after.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("# "):
            lines[index] = line.split(" " + MANUAL_BADGE)[0] + " " + MANUAL_BADGE
            break
    return before + marker + "\n".join(lines)


def expected_readme(root, usage=None):
    root = Path(root)
    top = (root / "doc/README-top.md").read_text(encoding="utf-8").rstrip()
    bottom = (root / "doc/README-bottom.md").read_text(encoding="utf-8").rstrip()
    for key, value in {
        "PYTHON": python_requirement(root),
        "COPYRIGHT": metadata(root)["copyright"],
    }.items():
        bottom = bottom.replace("@" + key + "@", value)
    if usage is None:
        usage = (root / "doc/webquiz.usage").read_text(encoding="utf-8")
    usage = snippet_body(usage)
    notice = ""
    first_comment = re.match(r"\A(<!--[\s\S]*?-->)\s*", top)
    if first_comment and all(
        value in first_comment[1] for value in ("WebQuiz", "GNU General Public License")
    ):
        notice = first_comment[1] + "\n\n"
        top = top[first_comment.end() :]
    bottom_comment = re.match(r"\A(<!--[\s\S]*?-->)\s*", bottom)
    if bottom_comment and all(
        value in bottom_comment[1]
        for value in ("WebQuiz", "GNU General Public License")
    ):
        bottom = bottom[bottom_comment.end() :]
    return with_manual_badge(
        notice
        + badges(root)
        + "\n\n"
        + top
        + "\n\n```text\n"
        + usage
        + "\n```\n\n"
        + bottom
        + "\n"
    )


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return  # Retain mtimes so unchanged generated sources do not force rebuilds.
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as file:
        temporary = Path(file.name)
        file.write(text)
    try:
        temporary.chmod(path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def refresh_badges(root):
    path = Path(root) / "README.md"
    source = path.read_text(encoding="utf-8")
    if source.count(BADGES_BEGIN) != 1 or source.count(BADGES_END) != 1:
        raise ValueError("README.md needs exactly one marked badge block")
    before, _, rest = source.partition(BADGES_BEGIN)
    _, _, after = rest.partition(BADGES_END)
    atomic_write(path, with_manual_badge(before + badges(root) + after))


def build_environment(root):
    root = Path(root).resolve()
    # The build directory comes first. Otherwise a TEXINPUTS setting can make
    # LaTeX read an old doc/webquiz.aux instead of the one it has just written.
    paths = [
        ".",
        str(root / "latex"),
        str(root / "doc"),
        os.environ.get("TEXINPUTS", ""),
        "",
    ]
    return {
        **os.environ,
        "TEXINPUTS": os.pathsep.join(paths),
        "PYTHONDONTWRITEBYTECODE": "1",
        "COLUMNS": "80",
        "NO_COLOR": "1",
    }


def run(command, root=ROOT, cwd=None):
    try:
        return subprocess.run(
            [str(arg) for arg in command],
            cwd=cwd or root,
            env=build_environment(root),
            check=True,
            capture_output=True,
            text=True,
            errors="replace",
        )
    except subprocess.CalledProcessError as error:
        raise RuntimeError(
            f"{command[0]} failed (exit {error.returncode}):\n"
            + ((error.stdout or "") + (error.stderr or ""))[-7000:]
        ) from error


def image_command(root, arguments):
    return [
        "uv",
        "run",
        "--no-project",
        "--script",
        str(Path(root) / "tools/check_images.py"),
        *arguments,
    ]


def build_images(root=ROOT, arguments=()):
    # A subprocess preserves the uv environment, process-pool pickling, and lazy
    # Selenium imports. The standalone entry point remains useful for debugging.
    try:
        status = run_foreground(
            image_command(root, arguments), cwd=root, check=False
        ).returncode
        return 130 if status in (130, -2) else status
    except KeyboardInterrupt:
        print('Image check interrupted.', file=sys.stderr, flush=True)
        return 130
    except OSError as error:
        print(f"Unable to run image tool (uv is required): {error}", file=sys.stderr)
        return 1


def expected_lists(root):
    root = Path(root)
    outputs = {}
    for name, macro, pattern, prefix, title in [
        ("languages", "WebQuizLanguages", "latex/webquiz-*.lang", "webquiz-", True),
        ("themes", "WebQuizThemes", "css/webquiz-*.scss", "webquiz-", False),
    ]:
        names = sorted(path.stem.removeprefix(prefix) for path in root.glob(pattern))
        if not names:
            raise ValueError("No " + name + " found")
        if title:
            names = [name.capitalize() for name in names]
        values = (
            ", ".join(names[:-1]) + ",, " + names[-1] if len(names) > 1 else names[0]
        )
        outputs["webquiz." + name] = (
            source_header("webquiz." + name, "Generated WebQuiz " + name + " list", "%")
            + "% Generated from "
            + pattern
            + "; do not edit.\n"
            + "\\newcommand\\"
            + macro
            + "{"
            + values
            + "}\n"
        )
    return outputs


def generate_lists(root):
    for name, text in expected_lists(root).items():
        atomic_write(Path(root) / "doc" / name, text)


def expected_usage(root):
    result = run([sys.executable, Path(root) / "webquiz/webquiz.py", "--help"], root)
    return source_snippet(
        "webquiz.usage",
        "Generated WebQuiz command-line help",
        result.stdout.replace("webquiz.py", "webquiz"),
    )


def generate_usage(root):
    atomic_write(Path(root) / "doc/webquiz.usage", expected_usage(root))


def default_settings(root):
    # Read class defaults without constructing settings, so personal rc files
    # (including private marking APIs) cannot leak into the published manual.
    code = """import importlib.util, json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
spec = importlib.util.spec_from_file_location('webquiz_cli', sys.argv[1] + '/webquiz.py')
module = importlib.util.module_from_spec(spec)
# Read the source directly: cached bytecode can be older than an edit that
# preserves the file's length and timestamp granularity.
exec(compile(Path(spec.origin).read_text(encoding='utf-8'), spec.origin, 'exec'), module.__dict__)
print(json.dumps({key.replace('_', '-'): item.get('default', module.metadata.version if key == 'version' else '')
                  for key, item in module.WebQuizSettings.settings.items()}))
"""
    result = run([sys.executable, "-c", code, Path(root) / "webquiz"], root)
    return json.loads(result.stdout)


def expected_settings(root):
    values = default_settings(root)
    width = max(map(len, values))
    return source_snippet(
        "webquiz.settings",
        "Generated WebQuiz default settings",
        "WebQuiz default settings\n"
        + "\n".join(
            key.ljust(width) + " = " + str(values[key]) for key in sorted(values)
        ),
    )


def generate_settings(root):
    atomic_write(Path(root) / "doc/webquiz.settings", expected_settings(root))


def expected_manpage(root, text):
    # Feed Pandoc the body only: web badge images do not belong in a Unix man page.
    body = text.split(BADGES_END, 1)[1].lstrip().replace(" " + MANUAL_BADGE, "")
    with tempfile.TemporaryDirectory(prefix="webquiz-manpage-") as directory:
        source = Path(directory) / "README.md"
        output = Path(directory) / "webquiz.1"
        source.write_text(body, encoding="utf-8")
        run(
            [
                "pandoc",
                "-f",
                "gfm",
                "-s",
                "-t",
                "man",
                "--metadata=title:WEBQUIZ",
                "--metadata=section:1",
                source,
                "-o",
                output,
            ],
            root,
        )
        # Publish only after conversion succeeds, retaining any previous man page.
        text_man = output.read_text(encoding="utf-8")
        first, separator, rest = text_man.partition("\n")
        notice = source_header("webquiz.1", "WebQuiz command-line manual", r".\"")
        # Keep the roff preprocessor hint on the first line when Pandoc emits it.
        if first.startswith("'") and separator:
            text_man = first + separator + notice + rest
        else:
            text_man = notice + text_man
        return text_man


def expected_sources(root=ROOT):
    """Derive every generated documentation file without editing the checkout."""
    outputs = expected_lists(root)
    outputs["webquiz.usage"] = expected_usage(root)
    outputs["webquiz.settings"] = expected_settings(root)
    outputs["README.md"] = expected_readme(root, usage=outputs["webquiz.usage"])
    outputs["webquiz.1"] = expected_manpage(root, outputs["README.md"])
    return outputs


def generate_readme(root):
    root = Path(root)
    text = expected_readme(root)
    text_man = expected_manpage(root, text)
    # All conversions must succeed before any existing output is replaced.
    refresh_badges(root)
    atomic_write(root / "doc/webquiz.1", text_man)
    atomic_write(root / "doc/README.md", text)


def generate_sources(root=ROOT):
    generate_lists(root)
    generate_usage(root)
    generate_settings(root)
    generate_readme(root)


def sass_executable():
    """Prefer Dart Sass, including conventional pnpm locations after PATH."""
    directories = os.get_exec_path() + [
        str(Path.home() / "Library/pnpm"),
        str(Path.home() / ".local/share/pnpm"),
    ]
    candidates = [shutil.which("sass", path=folder) for folder in directories]
    for candidate in dict.fromkeys(candidates):
        if candidate is None:
            continue
        try:
            version = subprocess.run(
                [candidate, "--version"], capture_output=True, text=True, timeout=5
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if version.returncode == 0 and "Ruby" not in version.stdout:
            return candidate
    return None


def validate_themes(root=ROOT):
    """Compile in a temporary directory and compare the actual shipped bytes."""
    root = Path(root).resolve()
    compiler = sass_executable()
    if compiler is None:
        raise RuntimeError('Dart Sass is required to verify release themes')
    sources = sorted((root / 'css').glob('webquiz-*.scss'))
    if not sources or not (root / 'css/webquiz.scss').is_file():
        raise ValueError('Theme sources are missing')
    stale = []
    with tempfile.TemporaryDirectory(prefix='webquiz-theme-verify-') as directory:
        for source in sources:
            output = Path(directory) / source.with_suffix('.css').name
            run([compiler, '--style', 'compressed', '--no-source-map', source, output], root)
            target = source.with_suffix('.css')
            if not target.is_file() or target.read_bytes() != output.read_bytes():
                stale.append(target.name)
    if stale:
        raise ValueError('CSS differs from its Sass source: ' + ', '.join(stale) + '; run ./check_release --themes')
    return str(len(sources)) + ' themes match their Sass sources'


def build_themes(root=ROOT):
    root = Path(root)
    compiler = sass_executable()
    if compiler is None:
        raise RuntimeError(
            "Dart Sass is required to build themes; install it with pnpm add -g sass"
        )
    map_option = "--no-source-map"
    for source in sorted((root / "css").glob("webquiz-*.scss")):
        with tempfile.TemporaryDirectory(prefix="webquiz-sass-") as directory:
            css = Path(directory) / source.with_suffix(".css").name
            run([compiler, "--style", "compressed", map_option, source, css], root)
            atomic_write(source.with_suffix(".css"), css.read_text(encoding="utf-8"))
        example = (
            root
            / "doc/examples"
            / ("theme-" + source.stem.removeprefix("webquiz-") + ".tex")
        )
        if not example.exists():
            template = (root / "doc/examples/theme-default.tex").read_text(
                encoding="utf-8"
            )
            atomic_write(
                example,
                template.replace("default", source.stem.removeprefix("webquiz-")),
            )
    generate_lists(root)


def latex_diagnostics(log):
    """Errors, unresolved references and requests for another LaTeX pass."""
    return [
        line
        for line in Path(log).read_text(encoding="utf-8", errors="replace").splitlines()
        if re.search(
            r"^!|undefined (?:references|citations)|(?:Reference|Citation).*undefined|"
            r"Rerun to get|Label\(s\) may have changed|multiply-defined labels",
            line,
        )
    ]


def build_pdf(root=ROOT, online=False):
    name = "webquiz-online-manual" if online else "webquiz"
    print(f"Building {name}.pdf\n    LaTeX may need several passes…", flush=True)
    doc = Path(root).resolve() / "doc"
    command = ["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error"]
    if (doc / ".latexmkrc").is_file():
        command.extend(["-r", doc / ".latexmkrc"])
    # TeX4ht references and failed printable builds must never modify the
    # working manual. Resolve source-relative inputs through TEXINPUTS and
    # keep every compiler output in the private build directory.
    with tempfile.TemporaryDirectory(prefix="." + name + "-pdf-", dir=doc) as directory:
        build = Path(directory)
        # Hide any old references in doc/ from the first pass as well.
        (build / (name + ".aux")).write_text("\\relax\n", encoding="utf-8")
        run([*command, doc / (name + ".tex")], root, build)
        outputs = [
            (build / (name + suffix), doc / (name + suffix))
            for suffix in (".log", ".fls", ".pdf")
        ]
        for output, _ in outputs:
            if output.suffix != ".fls" and not output.is_file():
                raise RuntimeError("Manual build did not produce " + output.name)
        diagnostics = latex_diagnostics(build / (name + ".log"))
        if diagnostics:
            raise RuntimeError(
                f"{name}.pdf was not replaced because of unresolved LaTeX diagnostics:\n"
                + "\n".join(diagnostics[:10])
            )
        for output, destination in outputs:
            if output.is_file():
                output.replace(destination)


def check_examples(root=ROOT):
    root = Path(root)
    manual = (root / "doc/webquiz.tex").read_text(encoding="utf-8")
    used = set(
        re.findall(
            r"\\ScreenShot(?:\[[^\]]*\])?\{[^\n]*?\}(?:\[[^\]]*\])?\{([^}]+)\}", manual
        )
    )
    if "\\ShowcaseThemes" in manual:
        used.update(
            "theme-" + path.stem.removeprefix("webquiz-")
            for path in (root / "css").glob("webquiz-*.scss")
        )
    used = {name for name in used if not any(char in name for char in ("\\", "#"))}
    images = {
        path.stem
        for path in (root / "doc/examples").glob("*.png")
        if not re.search(r"-(?:good|test|diff)$", path.stem)
    }
    missing = sorted(used - images)
    unused = sorted(images - used)
    print("Missing images: " + (", ".join(missing) or "none"))
    print("Unused images: " + (", ".join(unused) or "none"))
    return 1 if missing else 0


def main(argv=None, root=ROOT, *, show_diffs=False, image_workers=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-a",
        "--all",
        action="store_true",
        help="rebuild generated sources, themes, images and both manuals",
    )
    parser.add_argument(
        "-p",
        "--pdf",
        action="store_true",
        help="build the main PDF with existing supporting files",
    )
    parser.add_argument(
        "-e", "--examples", "--images", dest="images", action="store_true"
    )
    parser.add_argument("-t", "--themes", action="store_true")
    parser.add_argument(
        "-g",
        "--generated",
        action="store_true",
        help="regenerate lists, usage, default settings, README and man page",
    )
    parser.add_argument(
        "-m", "--man-page", "--readme", dest="readme", action="store_true"
    )
    parser.add_argument("-l", "--languages", action="store_true")
    parser.add_argument("-s", "--settings", action="store_true")
    parser.add_argument("-u", "--usage", action="store_true")
    parser.add_argument("-o", "--online-manual", action="store_true")
    parser.add_argument("-c", "--check-examples", action="store_true")
    parser.add_argument(
        "-f",
        "--fast",
        action="store_true",
        help="skip the online manual and use cached example images",
    )
    parser.add_argument("-q", "--quiet", action="store_true")
    options = parser.parse_args(argv)
    actions = (
        "all",
        "pdf",
        "images",
        "themes",
        "generated",
        "readme",
        "languages",
        "settings",
        "usage",
        "online_manual",
        "check_examples",
    )
    if not any(getattr(options, action) for action in actions):
        options.all = True
    try:
        if options.all or options.generated:
            generate_sources(root)
        else:
            if options.languages:
                generate_lists(root)
            if options.usage:
                generate_usage(root)
            if options.settings:
                generate_settings(root)
            if options.readme:
                generate_readme(root)
        if options.all or options.themes:
            build_themes(root)
        if options.all or options.images:
            args = (
                ([] if options.fast else ["--force"])
                + ["--diff"]
                + ([] if show_diffs else ["--no-open"])
                + (["--quiet"] if options.quiet else [])
            )
            if image_workers is not None:
                args += ['--workers', str(image_workers)]
            image_status = build_images(root, args)
            if image_status:
                return 130 if image_status in (130, -2) else 1
        if options.online_manual or (options.all and not options.fast):
            build_pdf(root, online=True)
        if options.all or options.pdf:
            build_pdf(root)
        if options.check_examples:
            return check_examples(root)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1
    if not options.quiet:
        print("Documentation tasks completed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
