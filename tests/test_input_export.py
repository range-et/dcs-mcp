from pathlib import Path

import pytest

from dcsctl.adapters.bindings import audit_export, export_reference
from dcsctl.cli import main
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.input_export import assignments


def test_conflicts_keep_modifiers_and_decode_entities() -> None:
    source = (
        "<table>"
        + "".join(
            f"<tr><td>{keys}</td><td>A &amp; B</td><td>Test</td><td>{command}</td></tr>"
            for keys, command in [("JOY_BTN1; LAlt + A", "d1"), ("JOY_BTN1", "d2"), ("A", "d3")]
        )
        + "</table>"
    )
    assert assignments(source) == {"JOY_BTN1": ["d1", "d2"], "LAlt + A": ["d1"], "A": ["d3"]}


@pytest.mark.parametrize(
    "source", ["", "x" * 4_000_001, "<tr><td>A</td><td>B</td><td>C</td><td></td></tr>"]
)
def test_invalid_exports(source: str) -> None:
    with pytest.raises(InvalidInputError):
        assignments(source)


def test_export_reports_provenance_and_conflicts(tmp_path: Path) -> None:
    path = tmp_path / "controller.html"
    path.write_text(
        "<tr><td>A</td><td>One</td><td>Test</td><td>d1</td></tr>"
        "<tr><td>A</td><td>Two</td><td>Test</td><td>d2</td></tr>"
    )
    result = audit_export(path)
    assert result["conflicts"] == [{"combo": "A", "commands": ["d1", "d2"]}]
    assert len(str(result["sha256"])) == 64
    assert result["path"] == str(path.resolve())


@pytest.mark.parametrize("data", [b"\xff", b"x" * 4_000_001])
def test_export_rejects_invalid_bytes(tmp_path: Path, data: bytes) -> None:
    path = tmp_path / "bad.html"
    path.write_bytes(data)
    with pytest.raises(InvalidInputError):
        audit_export(path)


def test_printable_reference_is_grouped_and_escapes_markup(tmp_path: Path) -> None:
    path = tmp_path / "Device.html"
    path.write_text(
        "<tr><td>JOY_Y</td><td>Pitch</td><td>Flight</td><td>a1</td></tr>"
        "<tr><td>JOY_BTN3</td><td>[Brake]|&lt;X&gt;</td><td>Ground</td><td>d1</td></tr>"
        "<tr><td></td><td>Unbound</td><td>Ground</td><td>d2</td></tr>"
    )
    report, text = export_reference(path)
    assert text.endswith("Ground: [Brake]|<X> — JOY_BTN3 (d1)")
    assert "Unbound" not in text
    assert report["device"] == "Device"
    _, markdown = export_reference(path, markdown=True)
    assert r"\[Brake\]\|&lt;X&gt;" in markdown
    assert markdown.index("Flight |") < markdown.index("Ground |")


def test_reference_export_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "Device.html"
    path.write_text("<tr><td>JOY_Y</td><td>Pitch</td><td>Flight</td><td>a1</td></tr>")
    assert main(["bindings", "reference-export", str(path), "--markdown"]) == 0
    assert r"| Flight | Pitch | JOY\_Y | a1 |" in capsys.readouterr().out
