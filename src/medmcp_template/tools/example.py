"""Example tool — replace with real domain tools after scaffolding.

Each function in this module that is registered in server.py becomes an
LLM-invokable MCP tool. FastMCP derives the tool name, description, and
JSON-schema inputSchema from the function signature and docstring, so:

  - Keep docstrings focused on what the tool does and what it returns.
    Do not embed workflow or output-format instructions in docstrings.
  - Type-annotate every parameter and the return type.
  - For tools with specific output format requirements, include a ``_render``
    key (str) in the return dict. The model treats its value as mandatory
    display instructions for that specific result — use it for any tool whose
    output has non-obvious formatting rules or a required next action.
  - Write files where MedMCP's file convention puts them (``_outputs``, see
    NAMING.md), take an optional ``output_dir`` the user may name, and return
    every path written.
"""

import shutil
from pathlib import Path

from medmcp_template import _outputs


def add_numbers(a: float, b: float) -> dict[str, float]:
    """Add two numbers and return the result.

    Placeholder tool demonstrating the minimal tool signature. Replace with
    a real domain operation (e.g. skull stripping, registration, segmentation).

    Args:
        a: First operand.
        b: Second operand.

    Returns:
        A dict with key ``result`` containing the sum.
    """
    return {"result": a + b}


def process_image(input_path: Path, output_dir: Path | None = None) -> dict[str, str]:
    r"""Skeleton for a real image-processing tool, following MedMCP's file convention.

    It copies the input to show where a derived image goes and what it is called
    (NAMING.md): beside the input, as ``<stem>_desc-example.nii.gz``, with a
    ``.json`` sidecar saying what made it. Replace the copy with the real work.

    Args:
        input_path: Absolute path to the input image (NIfTI, or a DICOM series folder).
        output_dir: A folder the user asked for. Leave empty to write beside the input.

    Returns:
        A dict with ``output_path`` (the file written), ``sidecar_path`` and
        ``_render`` (display instructions for this result).
    """
    out = _outputs.derived_path(input_path, desc="example", output_dir=output_dir)
    shutil.copyfile(input_path, out)
    sidecar = _outputs.write_sidecar(
        out, stack="template", tool="process_image", sources=[input_path]
    )
    return {
        "output_path": str(out),
        "sidecar_path": str(sidecar),
        "_render": (
            "DISPLAY RULES:\n"
            "Report: output_path.\n"
            "NEXT ACTION: Confirm success with the user, then stop."
        ),
    }
