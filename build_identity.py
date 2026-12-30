"""A reproducible build label, independent of the user's folder or machine."""
import hashlib
from pathlib import Path
import re
import sys


def fingerprint(root):
    digest = hashlib.sha256()
    files = [p for p in root.iterdir() if p.suffix in ('.py', '.npz', '.npy', '.spec', '.ico')]
    for name in ('web', 'widget_art'):
        files.extend(p for p in (root/name).rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    for p in sorted(files):
        digest.update(p.relative_to(root).as_posix().encode() + b'\0')
        digest.update(hashlib.sha256(p.read_bytes()).digest())
    return digest.hexdigest()[:12]


def current(root):
    try:
        if not getattr(sys, 'frozen', False):
            return fingerprint(root)
        value = (root/'build-id.txt').read_text('ascii').strip()
        if re.fullmatch('[a-f0-9]{12}', value):
            return value
    except (OSError, UnicodeError):
        pass
    return 'unknown'
