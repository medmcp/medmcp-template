"""Tests for domain tools.

Pattern for testing MCP tools: call the plain Python function directly.
No MCP server or subprocess needed — tools are just annotated functions.
"""

from pathlib import Path

import pytest

from medmcp_template.tools.example import add_numbers, process_image


def test_add_numbers_basic() -> None:
    """Tool returns correct sum for positive inputs."""
    assert add_numbers(1.0, 2.0) == {"result": 3.0}


def test_add_numbers_negative() -> None:
    """Tool handles negative operands."""
    assert add_numbers(-5.0, 3.0) == {"result": -2.0}


def test_add_numbers_zero() -> None:
    """Tool handles zero."""
    assert add_numbers(0.0, 0.0) == {"result": 0.0}


def test_process_image_follows_the_convention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The example writes beside its input, with a sidecar, or into a named folder."""
    monkeypatch.setenv("MEDMCP_WORKSPACE", str(tmp_path))
    src = tmp_path / "p01" / "T1w.nii.gz"
    src.parent.mkdir()
    src.write_bytes(b"x")
    result = process_image(src)
    assert result["output_path"] == str(tmp_path / "p01" / "T1w_desc-example.nii.gz")
    assert result["sidecar_path"] == str(tmp_path / "p01" / "T1w_desc-example.json")
    named = process_image(src, tmp_path / "mine")
    assert named["output_path"] == str(tmp_path / "mine" / "T1w_desc-example.nii.gz")
