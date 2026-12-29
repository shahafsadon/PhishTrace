from pathlib import Path

import pytest

from app.cli import main


def test_cli_report(samples: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(samples / "credentials.txt")]) == 0
    output = capsys.readouterr().out
    assert "Risk score: 60/100" in output
    assert "[Context] Account pressure alongside a numeric link (+10)" in output
    assert "Classification: High" in output
    assert "Likely phishing" in output
    assert "Evidence: 192[.]0[.]2[.]30" in output
    assert "Limitations:" in output
    assert "http://" not in output


@pytest.mark.parametrize("file", ["empty.txt", "malformed.txt", "missing.txt"])
def test_error_has_no_traceback(
    samples: Path, file: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(samples / file)]) == 2
    error = capsys.readouterr().err
    assert "Error:" in error
    assert "Traceback" not in error


def test_no_control_sequences_in_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "test.txt"
    file.write_bytes(b"Urgent \x1b[31m text https://192.0.2.1/path")
    assert main([str(file)]) == 0
    assert "\x1b" not in capsys.readouterr().out
