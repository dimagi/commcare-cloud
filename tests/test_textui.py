import pytest
from unmagic import fixture

from commcare_cloud.textui import indent, puts

capsys = fixture("capsys")


@capsys
def test_puts():
    puts("hello")
    assert capsys().readouterr().out == "hello\n"


@capsys
def test_puts_no_args():
    puts()
    assert capsys().readouterr().out == "\n"


@capsys
def test_indent():
    with indent():
        puts("hello")
    puts("bye")
    assert capsys().readouterr().out == "    hello\nbye\n"


@capsys
def test_nested_indents():
    with indent():
        puts("one")
        with indent():
            puts("two")
        puts("three")
    assert capsys().readouterr().out == "    one\n        two\n    three\n"


@capsys
def test_multi_line_string():
    with indent():
        puts("one\ntwo\n")
    assert capsys().readouterr().out == "    one\n    two\n    \n"


@capsys
def test_newline_false():
    with indent():
        puts("one\ntwo", newline=False)
    assert capsys().readouterr().out == "    one\ntwo"


@capsys
def test_indent_unwinds_on_error():
    with pytest.raises(ValueError):
        with indent():
            raise ValueError
    puts("hello")
    assert capsys().readouterr().out == "hello\n"
