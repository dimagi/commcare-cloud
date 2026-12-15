import sys
from contextlib import contextmanager

_indents = []


def puts(text='', newline=True):
    """Write text to stdout, indented by the enclosing indent() blocks"""
    prefix = ''.join(_indents)
    if newline:
        text = text.replace('\n', '\n' + prefix) + '\n'
    sys.stdout.write(prefix + text)


@contextmanager
def indent():
    """Indent puts() output by four more spaces inside this block"""
    _indents.append('    ')
    try:
        yield
    finally:
        _indents.pop()
