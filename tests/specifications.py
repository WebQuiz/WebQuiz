"""Shared encrypted specification fixtures and HTML/key pairing for tests."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_codec as codec


class QuizScript(str):
    """Opaque public data plus the separate key belonging to its HTML page."""
    def __new__(cls, text, key=None):
        instance = super().__new__(cls, text)
        instance.key = key
        return instance


def encode_specifications(data):
    text, key = codec.encode_specifications(data)
    return QuizScript(text, key)


def decode_specifications(script, key=None):
    return codec.decode_specifications(str(script), key=key if key is not None else getattr(script, 'key', None))


def read_script(path, html_path=None):
    path = Path(path)
    page = Path(html_path) if html_path is not None else path.parent.parent / (path.parent.name + '.html')
    key = codec.extract_specifications_key(page.read_text(encoding='utf-8')) if page.is_file() else None
    return QuizScript(path.read_text(encoding='ascii').strip(), key)


def read_specifications(path, html_path=None, key=None):
    return codec.read_specifications(Path(path), html_path=html_path, key=key)
