"""Worker-local status hints. No display code or device calls in automation."""
from contextlib import contextmanager
from threading import local

_worker = local()


@contextmanager
def bind(display):
    previous = getattr(_worker, 'display', None)
    _worker.display = display
    try:
        yield
    finally:
        _worker.display = previous


def enabled():
    display = getattr(_worker, 'display', None)
    return display is not None and display.visible


def phase(name):
    display = getattr(_worker, 'display', None)
    if display is not None:
        display.phase(name)


@contextmanager
def scoped(name):
    display = getattr(_worker, 'display', None)
    if display is None:
        yield
        return
    previous = display.current
    if name is not None:
        display.phase(name)
    try:
        yield
    finally:
        display.phase(previous)
