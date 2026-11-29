"""Placeholder package for the medmcp template.

Replace this module with your package's real code after scaffolding a new
repo from the template. See the top-level ``README.md`` and
``scripts/rename.sh`` for the rename workflow.
"""

from importlib.metadata import PackageNotFoundError, version

# pyproject.toml is the only place the version is written; this reads it back
# from the installed distribution (as the core does with medmcp.__version__).
try:
    __version__ = version("medmcp-template")
except PackageNotFoundError:  # a source tree that is not installed
    __version__ = "0.0.0+local"
