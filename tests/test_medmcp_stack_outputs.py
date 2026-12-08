"""The shared output convention (medmcp_stack.outputs).

Shared byte-for-byte with every stack, like the module it tests: it uses only
tmp_path and synthetic bytes, and names no stack package.
"""

import json
import os
from pathlib import Path

import pytest

from medmcp_stack import outputs
from medmcp_stack.outputs import (
    CONVENTION_VERSION,
    WORKSPACE_ENV,
    OutputLocationError,
    derived_name,
    describe_input,
    find_bids_root,
    find_license,
    find_model,
    guard_output,
    image_output_path,
    inputs_unchanged,
    is_medmcp_derived,
    jobs_dir,
    read_sidecar,
    resolve_data_root,
    results_dir,
    sidecar_path,
    split_extension,
    write_sidecar,
)

STACK = "medmcp-example"


@pytest.fixture(autouse=True)
def _no_workspace(monkeypatch: pytest.MonkeyPatch) -> None:  # pyright: ignore[reportUnusedFunction]
    monkeypatch.delenv(WORKSPACE_ENV, raising=False)


def _touch(path: Path, data: bytes = b"synthetic") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _bids(root: Path) -> Path:
    _touch(root / "dataset_description.json", b'{"Name": "x", "BIDSVersion": "1.9.0"}')
    return root


# --------------------------------------------------------------------------- naming


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a.nii.gz", ("a", ".nii.gz")),
        ("a.NII.GZ", ("a", ".NII.GZ")),
        ("a.nii", ("a", ".nii")),
        ("brain.mgz", ("brain", ".mgz")),
        ("table.csv", ("table", ".csv")),
        ("noext", ("noext", "")),
    ],
)
def test_split_extension(name: str, expected: tuple[str, str]) -> None:
    """Compound image extensions stay whole; others split at the last dot."""
    assert split_extension(name) == expected


def test_derived_name_without_space() -> None:
    """Without a space the name is <stem>_desc-<method>_<kind><ext>."""
    assert derived_name("/d/scan.nii.gz", method="lstai", kind="mask") == (
        "scan_desc-lstai_mask.nii.gz"
    )


def test_derived_name_with_space_and_ext() -> None:
    """A space entity precedes desc, and the extension can be changed."""
    name = derived_name("t1.mgz", method="synthmorph", kind="T1w", space="MNI152", ext=".nii.gz")
    assert name == "t1_space-MNI152_desc-synthmorph_T1w.nii.gz"


def test_derived_name_keeps_bids_suffix() -> None:
    """A stem ending in a BIDS suffix is kept as it is."""
    assert derived_name("sub-01_FLAIR.nii.gz", method="lstai", kind="mask") == (
        "sub-01_FLAIR_desc-lstai_mask.nii.gz"
    )


@pytest.mark.parametrize(
    ("kwargs", "word"),
    [
        ({"method": "lst-ai", "kind": "mask"}, "method"),
        ({"method": "lstai", "kind": "mask", "space": "MNI_152"}, "space"),
        ({"method": "lstai", "kind": "prob seg"}, "kind"),
        ({"method": "", "kind": "mask"}, "method"),
    ],
)
def test_derived_name_rejects_invalid_labels(kwargs: dict[str, str], word: str) -> None:
    """Labels that are not alphanumeric raise a ValueError naming the label."""
    with pytest.raises(ValueError, match=f"{word} .* not a valid BIDS label"):
        derived_name("a.nii.gz", **kwargs)


def test_derived_name_suggests_a_label() -> None:
    """The error suggests the label with the invalid characters removed."""
    with pytest.raises(ValueError, match="'lstai'"):
        derived_name("a.nii.gz", method="lst-ai", kind="mask")


# ---------------------------------------------------------------------- image paths


def test_image_next_to_source(tmp_path: Path) -> None:
    """Outside BIDS, an image result goes next to its source."""
    src = _touch(tmp_path / "data" / "scan.nii.gz")
    out = image_output_path(src, stack=STACK, method="lstai", kind="mask")
    assert out == (tmp_path / "data" / "scan_desc-lstai_mask.nii.gz").resolve()


def test_image_in_bids_goes_to_derivatives(tmp_path: Path) -> None:
    """Inside BIDS, it mirrors sub/ses/datatype under derivatives/<stack>/."""
    root = _bids(tmp_path / "ds")
    src = _touch(root / "sub-01" / "ses-1" / "anat" / "sub-01_ses-1_FLAIR.nii.gz")
    out = image_output_path(src, stack=STACK, method="lstai", kind="mask")
    expected = (
        root / "derivatives" / STACK / "sub-01" / "ses-1" / "anat"
    ).resolve() / "sub-01_ses-1_FLAIR_desc-lstai_mask.nii.gz"
    assert out == expected
    assert out.parent.is_dir()
    assert not (root / "sub-01" / "ses-1" / "anat" / out.name).exists()


def test_image_from_a_derivative_lands_in_own_derivatives(tmp_path: Path) -> None:
    """A result of another derivative goes to the top dataset's derivatives/<stack>/."""
    root = _bids(tmp_path / "ds")
    other = _bids(root / "derivatives" / "other")
    src = _touch(other / "sub-02" / "anat" / "sub-02_desc-x_T1w.nii.gz")
    assert find_bids_root(src) == (root, Path("sub-02/anat"))
    out = image_output_path(src, stack=STACK, method="seg", kind="dseg")
    assert out.parent == (root / "derivatives" / STACK / "sub-02" / "anat").resolve()


def test_not_bids_without_subject_folder(tmp_path: Path) -> None:
    """A file outside a sub-* folder, or with no dataset_description.json, is not BIDS."""
    root = _bids(tmp_path / "ds")
    assert find_bids_root(_touch(root / "sourcedata" / "a.nii.gz")) is None
    assert find_bids_root(_touch(tmp_path / "loose" / "a.nii.gz")) is None


def test_explicit_image_output_wins(tmp_path: Path) -> None:
    """A user-given file path or folder wins over the defaults."""
    root = _bids(tmp_path / "ds")
    src = _touch(root / "sub-01" / "anat" / "sub-01_T1w.nii.gz")
    chosen = tmp_path / "mine" / "seg.nii.gz"
    assert image_output_path(src, stack=STACK, method="a", kind="dseg", output=chosen) == (
        chosen.resolve()
    )
    folder = tmp_path / "folder"
    folder.mkdir()
    out = image_output_path(src, stack=STACK, method="a", kind="dseg", output=folder)
    assert out == folder.resolve() / "sub-01_T1w_desc-a_dseg.nii.gz"


def test_invalid_stack_name(tmp_path: Path) -> None:
    """A stack name that is not a plain folder name is refused."""
    src = _touch(tmp_path / "a.nii.gz")
    with pytest.raises(ValueError, match="stack name"):
        image_output_path(src, stack="../x", method="a", kind="mask")


# -------------------------------------------------------------------- results paths


def test_data_root_with_dataset_index(tmp_path: Path) -> None:
    """The nearest ancestor holding .medmcp/ is the data root."""
    (tmp_path / "study" / ".medmcp").mkdir(parents=True)
    src = _touch(tmp_path / "study" / "sub-01" / "a.nii.gz")
    assert resolve_data_root(src) == tmp_path / "study"
    assert resolve_data_root(src.parent) == tmp_path / "study"


def test_data_root_without_dataset_index(tmp_path: Path) -> None:
    """Without a dataset index the data root is the input's own folder."""
    src = _touch(tmp_path / "loose" / "table.csv")
    assert resolve_data_root(src) == tmp_path / "loose"
    assert resolve_data_root(src.parent) == tmp_path / "loose"


def test_data_root_explicit(tmp_path: Path) -> None:
    """An explicit data root is used as given."""
    assert resolve_data_root(tmp_path / "x.csv", tmp_path / "root") == tmp_path / "root"


def test_workspace_state_is_not_a_dataset_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The workspace's legacy .medmcp/ state folder does not make it a data root."""
    (tmp_path / ".medmcp" / "licenses").mkdir(parents=True)
    monkeypatch.setenv(WORKSPACE_ENV, str(tmp_path))
    src = _touch(tmp_path / "loose" / "a.csv")
    assert resolve_data_root(src) == tmp_path / "loose"


def test_results_dir(tmp_path: Path) -> None:
    """Tables and plots go to <data>/results/medmcp/<stack>/."""
    (tmp_path / "study" / ".medmcp").mkdir(parents=True)
    src = _touch(tmp_path / "study" / "sub-01" / "a.nii.gz")
    out = results_dir(src, stack=STACK)
    assert out == (tmp_path / "study" / "results" / "medmcp" / STACK).resolve()
    assert out.is_dir()


def test_explicit_results_dir_wins(tmp_path: Path) -> None:
    """A user-given results folder wins."""
    src = _touch(tmp_path / "study" / "a.csv")
    out = results_dir(src, stack=STACK, output=tmp_path / "chosen")
    assert out == (tmp_path / "chosen").resolve()


# ------------------------------------------------------------------------- sidecars


def test_sidecar_path() -> None:
    """The sidecar replaces the extension with .json; a .json output gets .medmcp.json."""
    assert sidecar_path("/d/x_desc-a_mask.nii.gz") == Path("/d/x_desc-a_mask.json")
    assert sidecar_path("/d/stats.csv") == Path("/d/stats.json")
    assert sidecar_path("/d/stats.json") == Path("/d/stats.medmcp.json")


def test_sidecar_round_trip(tmp_path: Path) -> None:
    """A written sidecar reads back with every recorded field."""
    src = _touch(tmp_path / "scan.nii.gz", b"image bytes")
    derived = _touch(tmp_path / "scan_desc-a_mask.nii.gz")
    side = write_sidecar(
        derived,
        stack=STACK,
        stack_version="1.2.3",
        tool="segment",
        method="a",
        inputs=[src],
        parameters={"threshold": 0.5, "path": tmp_path},
    )
    assert side == (tmp_path / "scan_desc-a_mask.json").resolve()
    data = read_sidecar(derived)
    assert data is not None
    assert data == json.loads(side.read_text())
    record = data["medmcp"]
    assert record["convention"] == CONVENTION_VERSION
    assert (record["stack"], record["stack_version"], record["tool"], record["method"]) == (
        STACK,
        "1.2.3",
        "segment",
        "a",
    )
    assert record["parameters"] == {"threshold": 0.5, "path": str(tmp_path)}
    assert record["created"].endswith("Z")
    assert record["inputs"] == [describe_input(src)]
    assert record["inputs"][0]["size"] == len(b"image bytes")
    assert len(record["inputs"][0]["sha256"]) == 64
    assert data["GeneratedBy"] == [{"Name": STACK, "Version": "1.2.3"}]
    assert data["Sources"] == [str(src)]
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]


def test_large_input_is_not_hashed(tmp_path: Path) -> None:
    """Inputs above the hash limit are recorded by path, size and mtime only."""
    src = _touch(tmp_path / "big.nii.gz", b"0123456789")
    entry = describe_input(src, hash_limit=5)
    assert set(entry) == {"path", "size", "mtime_ns"}


def _record(tmp_path: Path, src: Path, hash_limit: int = outputs.DEFAULT_HASH_LIMIT) -> Path:
    derived = tmp_path / "out_desc-a_mask.nii.gz"
    return write_sidecar(
        derived,
        stack=STACK,
        stack_version="1",
        tool="t",
        method="a",
        inputs=[src],
        hash_limit=hash_limit,
    )


def test_inputs_unchanged(tmp_path: Path) -> None:
    """The recorded inputs, untouched, count as unchanged."""
    src = _touch(tmp_path / "in.nii.gz", b"abcdef")
    side = _record(tmp_path, src)
    assert inputs_unchanged(side, [src])
    assert inputs_unchanged(tmp_path / "out_desc-a_mask.nii.gz", [src])


def test_inputs_changed_size(tmp_path: Path) -> None:
    """A changed size counts as changed."""
    src = _touch(tmp_path / "in.nii.gz", b"abcdef")
    side = _record(tmp_path, src)
    src.write_bytes(b"abcdefg")
    assert not inputs_unchanged(side, [src])


def test_inputs_changed_bytes_same_size_and_mtime(tmp_path: Path) -> None:
    """New bytes with the same size and mtime are caught by the hash."""
    src = _touch(tmp_path / "in.nii.gz", b"abcdef")
    stat = src.stat()
    side = _record(tmp_path, src)
    src.write_bytes(b"ABCDEF")
    os.utime(src, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert not inputs_unchanged(side, [src])


def test_inputs_unhashed_compare_by_mtime(tmp_path: Path) -> None:
    """Unhashed inputs are compared by size and mtime."""
    src = _touch(tmp_path / "in.nii.gz", b"abcdef")
    stat = src.stat()
    side = _record(tmp_path, src, hash_limit=0)
    assert inputs_unchanged(side, [src])
    os.utime(src, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert not inputs_unchanged(side, [src])


def test_inputs_different_set_or_missing_sidecar(tmp_path: Path) -> None:
    """Different input sets or a missing sidecar count as changed."""
    src = _touch(tmp_path / "in.nii.gz")
    other = _touch(tmp_path / "other.nii.gz")
    side = _record(tmp_path, src)
    assert not inputs_unchanged(side, [src, other])
    assert not inputs_unchanged(side, [other])
    assert not inputs_unchanged(tmp_path / "nothing.json", [src])


def test_is_medmcp_derived(tmp_path: Path) -> None:
    """Derived files and their sidecars are recognised; the user's files are not."""
    src = _touch(tmp_path / "in.nii.gz")
    derived = _touch(tmp_path / "out_desc-a_mask.nii.gz")
    side = _record(tmp_path, src)
    assert is_medmcp_derived(derived)
    assert is_medmcp_derived(side)
    assert not is_medmcp_derived(src)
    plain = _touch(tmp_path / "sub-01_T1w.json", b'{"RepetitionTime": 2.0}')
    assert not is_medmcp_derived(plain)
    assert not is_medmcp_derived(_touch(tmp_path / "broken.json", b"{not json"))


# ---------------------------------------------------------------------------- guard


def test_guard_inside_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A path inside the workspace passes the guard."""
    monkeypatch.setenv(WORKSPACE_ENV, str(tmp_path / "ws"))
    (tmp_path / "ws").mkdir()
    assert guard_output(tmp_path / "ws" / "a" / "b.csv") == (tmp_path / "ws" / "a" / "b.csv")


def test_guard_outside_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A path outside the workspace is refused, naming the variable."""
    (tmp_path / "ws").mkdir()
    monkeypatch.setenv(WORKSPACE_ENV, str(tmp_path / "ws"))
    with pytest.raises(OutputLocationError, match=r"outside the workspace.*MEDMCP_WORKSPACE"):
        guard_output(tmp_path / "elsewhere" / "x.csv")


def test_guard_dotdot_escape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A '..' escape from the workspace is refused."""
    (tmp_path / "ws").mkdir()
    monkeypatch.setenv(WORKSPACE_ENV, str(tmp_path / "ws"))
    with pytest.raises(OutputLocationError, match="outside the workspace"):
        guard_output(tmp_path / "ws" / ".." / "x.csv")


def test_guard_symlink_escape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A symlink escape from the workspace is refused, also for default outputs."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "outside").mkdir()
    (ws / "link").symlink_to(tmp_path / "outside", target_is_directory=True)
    monkeypatch.setenv(WORKSPACE_ENV, str(ws))
    with pytest.raises(OutputLocationError, match="outside the workspace"):
        guard_output(ws / "link" / "x.csv")
    src = _touch(ws / "link" / "scan.nii.gz")
    with pytest.raises(OutputLocationError, match="outside the workspace"):
        image_output_path(src, stack=STACK, method="a", kind="mask")


def test_guard_applies_to_explicit_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A user-given output outside the workspace is refused too."""
    ws = tmp_path / "ws"
    src = _touch(ws / "scan.nii.gz")
    monkeypatch.setenv(WORKSPACE_ENV, str(ws))
    with pytest.raises(OutputLocationError, match="outside the workspace"):
        results_dir(src, stack=STACK, output=tmp_path / "out")


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a non-root POSIX user")
def test_read_only_data_folder(tmp_path: Path) -> None:
    """A read-only data folder raises and suggests an output folder; never redirects."""
    data = tmp_path / "ro"
    src = _touch(data / "scan.nii.gz")
    data.chmod(0o555)
    try:
        with pytest.raises(OutputLocationError, match=r"not writable.*Pass an output folder"):
            image_output_path(src, stack=STACK, method="a", kind="mask")
        with pytest.raises(OutputLocationError, match="not writable"):
            results_dir(src, stack=STACK)
        chosen = f"{tmp_path / 'w'}{os.sep}"  # a new folder, marked by the trailing separator
        out = image_output_path(src, stack=STACK, method="a", kind="mask", output=chosen)
        assert out == (tmp_path / "w").resolve() / "scan_desc-a_mask.nii.gz"
    finally:
        data.chmod(0o755)


# ------------------------------------------------------------------ workspace state


def test_licence_found_in_state_folder(tmp_path: Path) -> None:
    """A licence in .medmcp-workspace/ is preferred, without a note."""
    lic = _touch(tmp_path / ".medmcp-workspace" / "licenses" / "tool.txt")
    _touch(tmp_path / ".medmcp" / "licenses" / "tool.txt")
    assert find_license("tool.txt", tmp_path) == outputs.StateLookup(lic.resolve(), None)


def test_legacy_licence_fallback_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A legacy licence is found with a note to move it; contents never appear."""
    secret = b"SECRET-LICENCE-CONTENT"
    legacy = _touch(tmp_path / ".medmcp" / "licenses" / "tool.txt", secret)
    monkeypatch.setenv(WORKSPACE_ENV, str(tmp_path))
    found = find_license("tool.txt")
    assert found.path == legacy.resolve()
    assert found.note is not None
    assert ".medmcp-workspace" in found.note and "move" in found.note
    assert secret.decode() not in found.note


def test_model_lookup_and_missing(tmp_path: Path) -> None:
    """Models fall back to the legacy folder; missing ones return no path."""
    folder = tmp_path / ".medmcp" / "models" / "net"
    folder.mkdir(parents=True)
    assert find_model("net", tmp_path).path == folder.resolve()
    assert find_model("absent", tmp_path) == outputs.StateLookup(None, None)
    with pytest.raises(ValueError, match="relative path"):
        find_model("../escape", tmp_path)


def test_jobs_dir(tmp_path: Path) -> None:
    """Job files live in .medmcp-workspace/jobs/<stack>/."""
    out = jobs_dir(STACK, tmp_path)
    assert out == tmp_path.resolve() / ".medmcp-workspace" / "jobs" / STACK
    assert out.is_dir()


def test_state_needs_a_workspace() -> None:
    """Without a workspace the state helpers say how to set one."""
    with pytest.raises(OutputLocationError, match=WORKSPACE_ENV):
        find_license("tool.txt")
