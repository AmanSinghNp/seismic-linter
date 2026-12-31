"""The CLI on awkward input: odd file names, misplaced paths, unwritable projects."""

import io
import json
import sys

import pytest

from seismic_linter import cli
from seismic_linter.caching import ContentCache
from seismic_linter.rules import Violation

LEAKY = "df['x'] = df['v'] - df['v'].mean()\n"


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["seismic-linter", *map(str, args)])
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    return exit_info.value.code


def test_github_output_cannot_be_injected(capsys):
    violation = Violation(
        rule_id="T001",
        message="50% done\r\n::error::fake",
        filename="a,b:c\n::set-output name=x::y.py",
        lineno=3,
        col_offset=0,
        severity="warning",
    )
    cli.print_github([violation], set())
    out = capsys.readouterr().out
    assert out == (
        "::warning file=a%2Cb%3Ac%0A%3A%3Aset-output name=x%3A%3Ay.py,line=3"
        "::T001: 50%25 done%0D%0A::error::fake\n"
    )


def test_github_output_leaves_out_line_zero(capsys):
    violation = Violation("E000", "Analysis failed", "a.py", 0, 0, "error")
    cli.print_github([violation], set())
    assert capsys.readouterr().out == "::error file=a.py::E000: Analysis failed\n"


@pytest.mark.parametrize("option", ["--ignore", "--fail-on"])
def test_path_after_rule_option_is_an_error(monkeypatch, capsys, tmp_path, option):
    (tmp_path / "src").mkdir()
    monkeypatch.chdir(tmp_path)
    assert run(monkeypatch, option, "T001", "src") == 2
    assert "'src' is not a rule ID" in capsys.readouterr().err


def test_rules_separated_by_commas_before_a_path(monkeypatch, capsys, tmp_path):
    (tmp_path / "leak.py").write_text(LEAKY)
    assert run(monkeypatch, "--ignore=T001,T002", tmp_path) == 0
    assert run(monkeypatch, "--ignore=T002", tmp_path) == 1


def test_json_output_without_files(monkeypatch, capsys, tmp_path):
    assert run(monkeypatch, tmp_path, "--output", "json") == 0
    assert json.loads(capsys.readouterr().out) == []


def test_output_that_cannot_encode_icons(monkeypatch, tmp_path):
    (tmp_path / "leak.py").write_text(LEAKY)
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    assert run(monkeypatch, tmp_path) == 1
    sys.stdout.flush()
    assert b"T001" in raw.getvalue()


def test_cache_folder_ignores_itself_in_git(tmp_path):
    cache = ContentCache(tmp_path)
    assert (cache.cache_dir / ".gitignore").read_text() == "*\n"


def test_runs_without_a_cache_when_it_cannot_be_created(monkeypatch, capsys, tmp_path):
    (tmp_path / "leak.py").write_text(LEAKY)
    (tmp_path / ".seismic_cache").write_text("a file, so the folder cannot be made")
    assert run(monkeypatch, tmp_path) == 1
    captured = capsys.readouterr()
    assert "T001" in captured.out
    assert "without a cache" in captured.err
