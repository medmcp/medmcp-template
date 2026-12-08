"""Where a MedMCP stack writes its outputs, and how it records what it wrote.

The convention (version :data:`CONVENTION_VERSION`):

* **Image results** (masks, segmentations, registered images) go next to the source
  image, named ``<stem>_[space-<space>_]desc-<method>_<kind><ext>``. When the source
  is inside a BIDS dataset they go to ``<bids_root>/derivatives/<stack>/`` instead,
  mirroring ``sub-*/[ses-*/]<datatype>/``; the raw BIDS tree is never written.
  See :func:`image_output_path`.
* **Tables, plots, selections, statistics** go to ``<data>/results/medmcp/<stack>/``,
  where ``<data>`` is the nearest ancestor of the main input holding a dataset index
  (``.medmcp/``), else the input's own folder. See :func:`results_dir`.
* **Every derived file** gets a JSON sidecar of the same name with a ``.json``
  extension, recording who made it from what (:func:`write_sidecar`). A stack can
  tell from it whether a result is still current (:func:`inputs_unchanged`); the
  cohort index can tell MedMCP's files from the user's (:func:`is_medmcp_derived`).
* **An output path the user gives always wins** over these defaults.
* **Path guard**: when ``MEDMCP_WORKSPACE`` is set, no output may resolve outside
  it (``..`` and symlinks included), and a folder that cannot be written is an
  error that asks for an output folder; nothing is redirected silently. When the
  variable is not set there is no workspace guard (local development); folders
  must still be writable.
* **Workspace state** (licences, model weights, job files) lives in
  ``<workspace>/.medmcp-workspace/``; the legacy ``<workspace>/.medmcp/`` is still
  read for licences and models, with a note asking the user to move the file.

Nothing here depends on chat ids or titles: every location derives from the input
paths, the stack name and the workspace.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

__all__ = [
    "CONVENTION_VERSION",
    "DATASET_INDEX_DIRNAME",
    "DEFAULT_HASH_LIMIT",
    "LEGACY_STATE_DIRNAME",
    "SIDECAR_KEY",
    "WORKSPACE_ENV",
    "WORKSPACE_STATE_DIRNAME",
    "OutputLocationError",
    "StateLookup",
    "derived_name",
    "describe_input",
    "find_bids_root",
    "find_license",
    "find_model",
    "guard_output",
    "image_output_path",
    "inputs_unchanged",
    "is_medmcp_derived",
    "jobs_dir",
    "licenses_dir",
    "models_dir",
    "read_sidecar",
    "resolve_data_root",
    "results_dir",
    "sidecar_path",
    "split_extension",
    "workspace_root",
    "workspace_state_dir",
    "write_sidecar",
]

CONVENTION_VERSION = 1
"""Bumped when the layout or the sidecar schema changes incompatibly."""

SIDECAR_KEY = "medmcp"
"""Top-level sidecar key that marks a file as MedMCP-derived."""

WORKSPACE_ENV = "MEDMCP_WORKSPACE"
"""Environment variable naming the workspace root; unset means no workspace guard."""

WORKSPACE_STATE_DIRNAME = ".medmcp-workspace"
LEGACY_STATE_DIRNAME = ".medmcp"
DATASET_INDEX_DIRNAME = ".medmcp"

DEFAULT_HASH_LIMIT = 2 * 1024**3
"""Inputs up to this many bytes are SHA-256 hashed in a sidecar; larger ones are not."""

# Multi-part and common single-part image extensions. Anything else falls back to
# the last suffix, so ``scan.foo`` still splits into ``scan`` + ``.foo``.
_KNOWN_EXTENSIONS = (
    ".nii.gz",
    ".mgz",
    ".mgh",
    ".nii",
    ".nrrd",
    ".nhdr",
    ".mha",
    ".mhd",
    ".dcm",
    ".tif",
    ".tiff",
    ".png",
    ".tsv.gz",
    ".csv.gz",
)

_LABEL_RE = re.compile(r"[0-9A-Za-z]+")
_STACK_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_SIDECAR_MAX_BYTES = 16 * 1024**2  # never parse a "sidecar" larger than this
_HASH_CHUNK = 8 * 1024**2


class OutputLocationError(ValueError):
    """An output location the convention refuses: outside the workspace, or not writable."""


@dataclass(frozen=True)
class StateLookup:
    """Result of looking up a licence or model in the workspace state folder.

    Attributes:
        path: The file or folder found, or ``None`` when it is in neither location.
        note: A message for the user when it was found only in the legacy folder
            (asking them to move it), else ``None``. Never contains file contents.
    """

    path: Path | None
    note: str | None = None


# --------------------------------------------------------------------------- naming


def _check_label(value: str, what: str) -> str:
    if not _LABEL_RE.fullmatch(value):
        cleaned = re.sub(r"[^0-9A-Za-z]", "", value)
        hint = f" — for example {cleaned!r}" if cleaned else ""
        raise ValueError(
            f"{what} {value!r} is not a valid BIDS label: use letters and digits only, "
            f"no '-', '_', '.' or spaces{hint}"
        )
    return value


def _check_stack(stack: str) -> str:
    if not _STACK_RE.fullmatch(stack) or stack in {".", ".."}:
        raise ValueError(
            f"stack name {stack!r} is not usable as a folder name: use letters, digits, "
            "'-', '_' or '.', starting with a letter or digit"
        )
    return stack


def split_extension(path: str | os.PathLike[str]) -> tuple[str, str]:
    """Split a file name into stem and extension, keeping ``.nii.gz`` whole.

    Args:
        path: A file path or name.

    Returns:
        ``(stem, extension)``, e.g. ``("sub-01_FLAIR", ".nii.gz")``. The extension
        is ``""`` when the name has none.
    """
    name = Path(path).name
    lower = name.lower()
    for ext in _KNOWN_EXTENSIONS:
        if lower.endswith(ext) and len(name) > len(ext):
            return name[: -len(ext)], name[-len(ext) :]
    suffix = Path(name).suffix
    return (name[: -len(suffix)], suffix) if suffix else (name, "")


def derived_name(
    source: str | os.PathLike[str],
    *,
    method: str,
    kind: str,
    space: str | None = None,
    ext: str | None = None,
) -> str:
    """Return the file name of an image derived from ``source``.

    The name is ``<stem>_[space-<space>_]desc-<method>_<kind><ext>``. The source
    stem is kept as it is, including a BIDS suffix it already ends in
    (``sub-01_FLAIR`` gives ``sub-01_FLAIR_desc-lstai_mask.nii.gz``).

    Args:
        source: The source image.
        method: The method label (BIDS ``desc``), letters and digits only.
        kind: BIDS-style suffix: ``mask``, ``dseg``, ``probseg``, or a modality
            such as ``T1w`` for a registered image. Letters and digits only.
        space: Optional BIDS ``space`` label (e.g. ``MNI152NLin2009cAsym``).
        ext: Extension of the result, with its leading dot; defaults to the source's.

    Returns:
        The file name, without a folder.

    Raises:
        ValueError: A label is not alphanumeric, or ``ext`` lacks its leading dot.
    """
    stem, source_ext = split_extension(source)
    _check_label(method, "method")
    _check_label(kind, "kind")
    entities = f"space-{_check_label(space, 'space')}_" if space is not None else ""
    if ext is None:
        ext = source_ext
    elif ext and not ext.startswith("."):
        raise ValueError(f"extension {ext!r} must start with '.', e.g. '.nii.gz'")
    return f"{stem}_{entities}desc-{method}_{kind}{ext}"


# ---------------------------------------------------------------------- locations


def _absolute(path: str | os.PathLike[str]) -> Path:
    """Absolute, ``..`` folded, ``~`` expanded; symlinks kept (an input link stays a link)."""
    return Path(os.path.abspath(Path(path).expanduser()))


def find_bids_root(source: str | os.PathLike[str]) -> tuple[Path, Path] | None:
    """Locate the BIDS dataset a file belongs to.

    A BIDS dataset is the nearest ancestor holding ``dataset_description.json``
    under which the file sits in a ``sub-*`` folder. A file already inside that
    dataset's ``derivatives/<name>/`` (with or without its own
    ``dataset_description.json``) belongs to the top dataset too, so results of
    results still land in ``<root>/derivatives/<stack>/``.

    Args:
        source: The file.

    Returns:
        ``(bids_root, relative_folder)`` where ``relative_folder`` is the file's
        folder relative to the subject level (``sub-01/ses-1/anat``), or ``None``
        when the file is not in a BIDS dataset.
    """
    path = _absolute(source)
    for ancestor in path.parents:
        if not (ancestor / "dataset_description.json").is_file():
            continue
        rel = path.relative_to(ancestor).parts[:-1]
        if rel and rel[0] == "derivatives" and len(rel) > 2 and rel[2].startswith("sub-"):
            return ancestor, Path(*rel[2:])
        if rel and rel[0].startswith("sub-"):
            outer = ancestor.parent
            top = outer.parent
            if outer.name == "derivatives" and (top / "dataset_description.json").is_file():
                return top, Path(*rel)
            return ancestor, Path(*rel)
    return None


def workspace_root() -> Path | None:
    """Return the workspace from ``MEDMCP_WORKSPACE`` (resolved), or ``None`` if unset."""
    value = os.environ.get(WORKSPACE_ENV, "").strip()
    return Path(value).expanduser().resolve() if value else None


def guard_output(path: str | os.PathLike[str], *, user_given: bool = False) -> Path:
    """Check that an output location may be written, and return it resolved.

    The path is resolved (``..`` and every existing symlink followed). When
    ``MEDMCP_WORKSPACE`` is set the result must lie inside the workspace. The
    nearest existing folder on the way must be writable. Nothing is created.

    Args:
        path: The file or folder about to be written.
        user_given: Whether the user chose this path (changes only the advice in
            the error message).

    Returns:
        The resolved path; write to this, not to ``path``.

    Raises:
        OutputLocationError: The path resolves outside the workspace, or its
            folder cannot be written.
    """
    resolved = Path(path).expanduser().resolve()
    workspace = workspace_root()
    if workspace is not None and not resolved.is_relative_to(workspace):
        raise OutputLocationError(
            f"refusing to write {resolved} (from {os.fspath(path)!r}): it is outside the "
            f"workspace {workspace} ({WORKSPACE_ENV}). Pass an output path inside the "
            "workspace, or move the input into it."
        )
    existing = resolved
    while not existing.exists():
        existing = existing.parent
    folder = existing if existing.is_dir() else existing.parent
    if not os.access(folder, os.W_OK | os.X_OK) or (
        existing.is_file() and not os.access(existing, os.W_OK)
    ):
        advice = (
            "Choose an output location you can write to."
            if user_given
            else "Pass an output folder (the tool's output argument) to write elsewhere."
        )
        raise OutputLocationError(f"cannot write {resolved}: {folder} is not writable. {advice}")
    return resolved


def image_output_path(
    source: str | os.PathLike[str],
    *,
    stack: str,
    method: str,
    kind: str,
    space: str | None = None,
    ext: str | None = None,
    output: str | os.PathLike[str] | None = None,
    create_parents: bool = True,
) -> Path:
    """Return where an image derived from ``source`` is written.

    Defaults (only when ``output`` is ``None``): next to the source, or in
    ``<bids_root>/derivatives/<stack>/sub-*/[ses-*/]<datatype>/`` when the source is
    in a BIDS dataset; named by :func:`derived_name`.

    Args:
        source: The source image.
        stack: The stack's name, e.g. ``medmcp-neuro-ms``; names the derivatives folder.
        method: Method label (BIDS ``desc``).
        kind: BIDS-style suffix (``mask``, ``dseg``, ``probseg``, ``T1w`` ...).
        space: Optional BIDS ``space`` label.
        ext: Result extension; defaults to the source's.
        output: A path the user gave. It wins: an existing folder (or one written
            with a trailing separator) receives the default file name; anything
            else is used as the file path.
        create_parents: Create the containing folder.

    Returns:
        The resolved file path, already checked by :func:`guard_output`.

    Raises:
        ValueError: A label or the stack name is invalid.
        OutputLocationError: The location is outside the workspace or not writable.
    """
    _check_stack(stack)
    name = derived_name(source, method=method, kind=kind, space=space, ext=ext)
    if output is not None:
        out_text = os.fspath(output)
        out = Path(out_text).expanduser()
        if out.is_dir() or out_text.endswith(("/", os.sep)):
            out = out / name
        target, user_given = out, True
    else:
        found = find_bids_root(source)
        if found is not None:
            root, rel = found
            target = root / "derivatives" / stack / rel / name
        else:
            target = _absolute(source).parent / name
        user_given = False
    resolved = guard_output(target, user_given=user_given)
    if create_parents:
        resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved


def _is_dataset_index(folder: Path, workspace: Path | None) -> bool:
    index = folder / DATASET_INDEX_DIRNAME
    if not index.is_dir():
        return False
    # The workspace's own .medmcp/ is legacy state (licences, jobs), not a dataset
    # index, unless the workspace folder itself was indexed as a dataset.
    if workspace is not None and folder.resolve() == workspace:
        return (index / "dataset_summary.json").is_file()
    return True


def resolve_data_root(
    input_path: str | os.PathLike[str],
    data_root: str | os.PathLike[str] | None = None,
) -> Path:
    """Return the data folder that results for ``input_path`` belong to.

    Args:
        input_path: The main input (a file or a folder).
        data_root: An explicit data root; returned (absolute) as given when set.

    Returns:
        The nearest ancestor of the input (the input itself if it is a folder)
        holding a ``.medmcp/`` dataset index, not searching above the workspace;
        else the input's own folder (its parent if it is a file).
    """
    if data_root is not None:
        return _absolute(data_root)
    path = _absolute(input_path)
    start = path if path.is_dir() else path.parent
    workspace = workspace_root()
    for folder in (start, *start.parents):
        if _is_dataset_index(folder, workspace):
            return folder
        if workspace is not None and folder.resolve() == workspace:
            break
    return start


def results_dir(
    input_path: str | os.PathLike[str],
    *,
    stack: str,
    data_root: str | os.PathLike[str] | None = None,
    output: str | os.PathLike[str] | None = None,
    create: bool = True,
) -> Path:
    """Return the folder for tables, plots, selections and statistics.

    Args:
        input_path: The main input.
        stack: The stack's name.
        data_root: Explicit data root (see :func:`resolve_data_root`).
        output: A folder the user gave; it wins over the default
            ``<data>/results/medmcp/<stack>/``.
        create: Create the folder.

    Returns:
        The resolved folder, already checked by :func:`guard_output`.

    Raises:
        ValueError: The stack name is invalid.
        OutputLocationError: The folder is outside the workspace or not writable.
    """
    _check_stack(stack)
    if output is not None:
        target, user_given = Path(output).expanduser(), True
    else:
        root = resolve_data_root(input_path, data_root)
        target, user_given = root / "results" / "medmcp" / stack, False
    resolved = guard_output(target, user_given=user_given)
    if create:
        resolved.mkdir(parents=True, exist_ok=True)
    return resolved


# ------------------------------------------------------------------------ sidecars


def sidecar_path(derived: str | os.PathLike[str]) -> Path:
    """Return the sidecar of a derived file: same name, ``.json`` for the extension.

    ``x_desc-lstai_mask.nii.gz`` gives ``x_desc-lstai_mask.json``. A derived file
    that is itself ``.json`` gets ``<stem>.medmcp.json`` so the two never collide.
    """
    path = Path(derived)
    stem, ext = split_extension(path)
    if ext.lower() == ".json":
        return path.with_name(f"{stem}.medmcp.json")
    return path.with_name(f"{stem}.json")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def describe_input(
    path: str | os.PathLike[str], *, hash_limit: int = DEFAULT_HASH_LIMIT
) -> dict[str, Any]:
    """Describe an input file for a sidecar.

    Args:
        path: The input file.
        hash_limit: Files up to this many bytes get a ``sha256``; larger ones are
            recorded by path, size and mtime only.

    Returns:
        ``{"path", "size", "mtime_ns"[, "sha256"]}`` with the absolute path.
    """
    abs_path = _absolute(path)
    stat = abs_path.stat()
    entry: dict[str, Any] = {
        "path": str(abs_path),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }
    if abs_path.is_file() and stat.st_size <= hash_limit:
        entry["sha256"] = _sha256(abs_path)
    return entry


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write_sidecar(
    derived: str | os.PathLike[str],
    *,
    stack: str,
    stack_version: str,
    tool: str,
    method: str,
    inputs: Iterable[str | os.PathLike[str]] = (),
    parameters: Mapping[str, Any] | None = None,
    hash_limit: int = DEFAULT_HASH_LIMIT,
) -> Path:
    """Write the JSON sidecar of a derived file, atomically.

    The sidecar holds the MedMCP record under ``"medmcp"`` (convention version,
    stack, stack version, tool, method, parameters, UTC creation time, inputs with
    size, mtime and, below ``hash_limit``, SHA-256) and the BIDS keys
    ``GeneratedBy`` and ``Sources``.

    Args:
        derived: The derived file (it need not exist yet).
        stack: The stack's name.
        stack_version: The stack's version (e.g. the package ``__version__``).
        tool: The MCP tool that produced the file.
        method: The method (free text; the label in the file name is ``desc``).
        inputs: The files the result was computed from.
        parameters: The parameters that shaped the result; must be JSON-serialisable
            (paths and other objects are written as strings).
        hash_limit: See :func:`describe_input`.

    Returns:
        The sidecar path.

    Raises:
        OutputLocationError: The sidecar location is outside the workspace or not
            writable.
    """
    target = guard_output(sidecar_path(derived))
    described = [describe_input(p, hash_limit=hash_limit) for p in inputs]
    record: dict[str, Any] = {
        SIDECAR_KEY: {
            "convention": CONVENTION_VERSION,
            "stack": stack,
            "stack_version": stack_version,
            "tool": tool,
            "method": method,
            "parameters": dict(parameters or {}),
            "created": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "inputs": described,
        },
        "GeneratedBy": [{"Name": stack, "Version": stack_version}],
        "Sources": [entry["path"] for entry in described],
    }
    _atomic_write_text(target, json.dumps(record, indent=2, default=str) + "\n")
    return target


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        if not path.is_file() or path.stat().st_size > _SIDECAR_MAX_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return cast("dict[str, Any]", data) if isinstance(data, dict) else None


def _is_record(data: Mapping[str, Any] | None) -> bool:
    if data is None:
        return False
    block = data.get(SIDECAR_KEY)
    return isinstance(block, dict) and "convention" in block


def read_sidecar(path: str | os.PathLike[str]) -> dict[str, Any] | None:
    """Read a MedMCP sidecar.

    Args:
        path: The sidecar itself, or the derived file it belongs to.

    Returns:
        The parsed sidecar, or ``None`` when there is none or it is not MedMCP's.
    """
    candidate = Path(path)
    data = _load_json(candidate) if candidate.suffix.lower() == ".json" else None
    if not _is_record(data):
        data = _load_json(sidecar_path(candidate))
    return data if _is_record(data) else None


def is_medmcp_derived(path: str | os.PathLike[str]) -> bool:
    """Whether ``path`` is a MedMCP-derived file or a MedMCP sidecar.

    True when the file has a sidecar carrying the ``"medmcp"`` record, or is such a
    sidecar. The cohort index uses this to keep derived files apart from the
    user's data.
    """
    return read_sidecar(path) is not None


def inputs_unchanged(
    sidecar: str | os.PathLike[str] | Mapping[str, Any],
    current_inputs: Sequence[str | os.PathLike[str]],
) -> bool:
    """Whether the inputs recorded in a sidecar are the ones given now, unchanged.

    The same set of paths must be given; each must still exist with the recorded
    size, and either the recorded SHA-256 (when one was recorded) or, failing
    that, the recorded mtime. A stack can reuse its earlier result when this is
    True.

    Args:
        sidecar: A sidecar (or its derived file) path, or a sidecar already read.
        current_inputs: The inputs of the run about to happen.

    Returns:
        True only when every input matches; False when anything differs or the
        sidecar is missing or unreadable.
    """
    data = read_sidecar(sidecar) if not isinstance(sidecar, Mapping) else dict(sidecar)
    if not _is_record(data):
        return False
    assert data is not None
    recorded_raw = cast("dict[str, Any]", data[SIDECAR_KEY]).get("inputs")
    if not isinstance(recorded_raw, list):
        return False
    recorded: dict[str, dict[str, Any]] = {}
    for item in cast("list[Any]", recorded_raw):
        if not isinstance(item, dict) or "path" not in item:
            return False
        entry = cast("dict[str, Any]", item)
        recorded[str(entry["path"])] = entry
    current = {str(_absolute(p)) for p in current_inputs}
    if current != set(recorded) or len(current) != len(current_inputs):
        return False
    for path_text, entry in recorded.items():
        path = Path(path_text)
        try:
            stat = path.stat()
        except OSError:
            return False
        if stat.st_size != entry.get("size"):
            return False
        if "sha256" in entry:
            if _sha256(path) != entry["sha256"]:
                return False
        elif stat.st_mtime_ns != entry.get("mtime_ns"):
            return False
    return True


# ----------------------------------------------------------------- workspace state


def _workspace(workspace: str | os.PathLike[str] | None) -> Path:
    if workspace is not None:
        return Path(workspace).expanduser().resolve()
    found = workspace_root()
    if found is None:
        raise OutputLocationError(
            f"no workspace: set {WORKSPACE_ENV} to the workspace folder, or pass workspace="
        )
    return found


def workspace_state_dir(
    workspace: str | os.PathLike[str] | None = None, *, create: bool = False
) -> Path:
    """Return ``<workspace>/.medmcp-workspace/``.

    Args:
        workspace: The workspace; defaults to ``MEDMCP_WORKSPACE``.
        create: Create the folder.

    Raises:
        OutputLocationError: No workspace given and ``MEDMCP_WORKSPACE`` unset.
    """
    folder = _workspace(workspace) / WORKSPACE_STATE_DIRNAME
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def licenses_dir(workspace: str | os.PathLike[str] | None = None, *, create: bool = False) -> Path:
    """Return ``<workspace>/.medmcp-workspace/licenses/``."""
    folder = workspace_state_dir(workspace) / "licenses"
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def models_dir(workspace: str | os.PathLike[str] | None = None, *, create: bool = False) -> Path:
    """Return ``<workspace>/.medmcp-workspace/models/``."""
    folder = workspace_state_dir(workspace) / "models"
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def jobs_dir(
    stack: str, workspace: str | os.PathLike[str] | None = None, *, create: bool = True
) -> Path:
    """Return ``<workspace>/.medmcp-workspace/jobs/<stack>/``."""
    folder = workspace_state_dir(workspace) / "jobs" / _check_stack(stack)
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def _lookup(kind: str, name: str, workspace: str | os.PathLike[str] | None) -> StateLookup:
    rel = Path(name)
    if not name or rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"{kind[:-1]} name {name!r} must be a relative path without '..'")
    root = _workspace(workspace)
    current = root / WORKSPACE_STATE_DIRNAME / kind / rel
    if current.exists():
        return StateLookup(current)
    legacy = root / LEGACY_STATE_DIRNAME / kind / rel
    if legacy.exists():
        return StateLookup(
            legacy,
            f"Found {name} in the legacy folder {legacy.parent}. MedMCP now keeps "
            f"{kind} in {current.parent}; please move it there.",
        )
    return StateLookup(None)


def find_license(name: str, workspace: str | os.PathLike[str] | None = None) -> StateLookup:
    """Find a licence file, in ``.medmcp-workspace/licenses/`` first, then the legacy folder.

    Only the location is returned; the licence is never read or logged here.

    Args:
        name: File name (or relative path) of the licence, e.g. ``freesurfer.txt``.
        workspace: The workspace; defaults to ``MEDMCP_WORKSPACE``.

    Returns:
        A :class:`StateLookup`; its ``note`` asks the user to move a legacy file.
    """
    return _lookup("licenses", name, workspace)


def find_model(name: str, workspace: str | os.PathLike[str] | None = None) -> StateLookup:
    """Find model weights (file or folder), in ``.medmcp-workspace/models/`` first.

    Falls back to the legacy ``<workspace>/.medmcp/models/`` with a note, as
    :func:`find_license` does.
    """
    return _lookup("models", name, workspace)
