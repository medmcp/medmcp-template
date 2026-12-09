"""The file convention (``_outputs.py``): names, places, sidecars, workspace state."""

import json
import os
import stat
from pathlib import Path

import pytest

from medmcp_template import _outputs as o


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace, announced the way a host-native install sees it."""
    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.setenv("MEDMCP_WORKSPACE", str(root))
    return root.resolve()


def _no_mount(*_: object) -> None:
    return None


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


# ── Names ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("FLAIR.nii.gz", ("FLAIR", ".nii.gz")),
        ("scan.v2.nii", ("scan.v2", ".nii")),
        ("aseg.mgz", ("aseg", ".mgz")),
        ("table.csv", ("table", ".csv")),
        ("noext", ("noext", "")),
        (".nii.gz", (".nii", ".gz")),
    ],
)
def test_split_extension(name: str, expected: tuple[str, str]) -> None:
    """Split extension."""
    assert o.split_extension(name) == expected


def test_source_stem_of_files_and_series(tmp_path: Path) -> None:
    """Source stem of files and series."""
    series = tmp_path / "LIDC-0004"
    _touch(series / "1-001.dcm")
    assert o.source_stem(tmp_path / "FLAIR.nii.gz") == "FLAIR"
    assert o.source_stem(series) == "LIDC-0004"
    assert o.source_stem(series / "1-001.dcm") == "LIDC-0004"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("lesion", "lesion"),
        ("lung upper lobe right", "lungUpperLobeRight"),
        ("lung_upper_lobe_right", "lungUpperLobeRight"),
        ("MNI152NLin2009cAsym", "MNI152NLin2009cAsym"),
        ("LST-AI", "LSTAI"),
    ],
)
def test_entity_value(value: str, expected: str) -> None:
    """Entity value."""
    assert o.entity_value(value) == expected


def test_a_trailing_separator_is_not_doubled(tmp_path: Path) -> None:
    """dcm2niix's ``3000534_.nii.gz`` gives ``3000534_desc-…``, not ``3000534__desc-…``."""
    assert o.source_stem(tmp_path / "3000534_.nii.gz") == "3000534"
    assert (
        o.derived_name(tmp_path / "3000534_.nii.gz", desc="totalseg", suffix="dseg")
        == "3000534_desc-totalseg_dseg.nii.gz"
    )
    assert o.source_stem(tmp_path / "scan-.nii.gz") == "scan"
    assert o.source_stem(tmp_path / "___.nii.gz") == "___"


def test_entity_value_needs_letters() -> None:
    """Entity value needs letters."""
    with pytest.raises(ValueError):
        o.entity_value("--")


def test_derived_names_of_the_convention(tmp_path: Path) -> None:
    """Derived names of the convention."""
    flair = tmp_path / "FLAIR.nii.gz"
    assert (
        o.derived_name(flair, desc="LST-AI", label="lesion", suffix="mask")
        == "FLAIR_label-lesion_desc-lstai_mask.nii.gz"
    )
    assert (
        o.derived_name(tmp_path / "T1w.nii.gz", desc="ants", space="MNI152")
        == "T1w_space-MNI152_desc-ants.nii.gz"
    )
    # A chain keeps the whole stem of its input.
    assert (
        o.derived_name(tmp_path / "T1w_desc-hdbet.nii.gz", desc="ants", space="MNI152")
        == "T1w_desc-hdbet_space-MNI152_desc-ants.nii.gz"
    )
    assert (
        o.derived_name(
            tmp_path / "T1w.nii.gz",
            desc="ants",
            entities={"to": "MNI152"},
            suffix="xfm",
            ext=".mat",
        )
        == "T1w_to-MNI152_desc-ants_xfm.mat"
    )
    assert (
        o.derived_name(tmp_path / "aseg.mgz", desc="fs", suffix="dseg") == "aseg_desc-fs_dseg.mgz"
    )


def test_derived_name_of_a_series_is_nifti(tmp_path: Path) -> None:
    """Derived name of a series is nifti."""
    series = tmp_path / "LIDC-0004"
    _touch(series / "1.dcm")
    assert (
        o.derived_name(series, desc="totalseg", label="liver", suffix="mask")
        == "LIDC-0004_label-liver_desc-totalseg_mask.nii.gz"
    )


def test_result_name() -> None:
    """Result name."""
    assert o.result_name("cox edss6", ".csv") == "cox-edss6.csv"
    assert o.result_name("cox_edss6", "csv") == "cox_edss6.csv"
    assert o.result_name("figures", "") == "figures"
    assert (
        o.result_name("lesion-volumes", ".csv", source="/d/p01/FLAIR.nii.gz")
        == "FLAIR_lesion-volumes.csv"
    )


# ── Places ────────────────────────────────────────────────────────────────────


def test_derivatives_go_beside_the_source(ws: Path) -> None:
    """Derivatives go beside the source."""
    flair = _touch(ws / "BraTS" / "patient01" / "FLAIR.nii.gz")
    out = o.derived_path(flair, desc="lstai", label="lesion", suffix="mask")
    assert out == flair.parent / "FLAIR_label-lesion_desc-lstai_mask.nii.gz"


def test_derivatives_of_a_series_go_beside_its_folder(ws: Path) -> None:
    """Derivatives of a series go beside its folder."""
    series = ws / "CT" / "LIDC-0004"
    _touch(series / "1.dcm")
    out = o.derived_path(series, desc="totalseg", suffix="dseg")
    assert out == ws / "CT" / "LIDC-0004_desc-totalseg_dseg.nii.gz"
    assert o.derived_path(series / "1.dcm", desc="totalseg", suffix="dseg") == out


def test_a_named_folder_and_file_win(ws: Path) -> None:
    """A named folder and file win."""
    flair = _touch(ws / "d" / "FLAIR.nii.gz")
    out = o.derived_path(flair, desc="lstai", suffix="mask", output_dir=ws / "mine")
    assert out == ws / "mine" / "FLAIR_desc-lstai_mask.nii.gz"
    assert out.parent.is_dir()
    named = o.derived_path(flair, desc="lstai", output_dir=ws / "mine", filename="lesions.nii.gz")
    assert named == ws / "mine" / "lesions.nii.gz"


def test_never_over_the_source(ws: Path) -> None:
    """Never over the source."""
    flair = _touch(ws / "d" / "FLAIR.nii.gz")
    with pytest.raises(ValueError):
        o.derived_path(flair, desc="x", filename="FLAIR.nii.gz")


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_read_only_source_folder_falls_back(ws: Path) -> None:
    """A read only source folder falls back."""
    folder = ws / "shared" / "p01"
    flair = _touch(folder / "FLAIR.nii.gz")
    folder.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        out = o.derived_path(flair, desc="lstai", suffix="mask")
    finally:
        folder.chmod(stat.S_IRWXU)
    assert out == ws / "results" / "medmcp" / "derived" / "shared" / "p01" / out.name


def test_a_source_outside_the_workspace_falls_back(ws: Path, tmp_path: Path) -> None:
    """A source outside the workspace falls back."""
    flair = _touch(tmp_path / "elsewhere" / "FLAIR.nii.gz")
    folder = o.derived_folder(flair)
    assert folder.is_relative_to(ws / "results" / "medmcp" / "derived")
    assert folder.parts[-1] == "elsewhere"


def test_a_set_folder(ws: Path) -> None:
    """A set folder."""
    ct = _touch(ws / "d" / "ct.nii.gz")
    folder = o.derived_set_folder(ct, desc="totalseg")
    assert folder == ws / "d" / "ct_desc-totalseg"
    assert folder.is_dir()
    assert o.sidecar_path(folder) == ws / "d" / "ct_desc-totalseg.json"


def test_results(ws: Path) -> None:
    """Results."""
    out = o.result_path("stats", "cox_edss6", ".csv")
    assert out == ws / "results" / "medmcp" / "stats" / "cox_edss6.csv"
    assert out.parent.is_dir()
    mine = o.result_path("stats", "cox_edss6", ".csv", output_dir=ws / "mine", filename="a.csv")
    assert mine == ws / "mine" / "a.csv"


def test_case_results_keep_their_folders(ws: Path) -> None:
    """Two cases with the same file name get their own result files."""
    a = _touch(ws / "BraTS" / "patient01" / "FLAIR.nii.gz")
    b = _touch(ws / "BraTS" / "patient02" / "FLAIR.nii.gz")
    out_a = o.result_path("neuro-ms", "lesion-stats", ".csv", source=a)
    out_b = o.result_path("neuro-ms", "lesion-stats", ".csv", source=b)
    root = ws / "results" / "medmcp" / "neuro-ms" / "BraTS"
    assert out_a == root / "patient01" / "FLAIR_lesion-stats.csv"
    assert out_b == root / "patient02" / "FLAIR_lesion-stats.csv"
    assert out_a.parent.is_dir()
    series = ws / "CT" / "LIDC-0004"
    _touch(series / "1.dcm")
    assert o.result_path("dicom", "summary", ".json", source=series) == (
        ws / "results" / "medmcp" / "dicom" / "CT" / "LIDC-0004_summary.json"
    )
    named = o.result_path("neuro-ms", "lesion-stats", ".csv", source=a, output_dir=ws / "mine")
    assert named == ws / "mine" / "FLAIR_lesion-stats.csv"


def test_results_without_a_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Results without a workspace."""
    monkeypatch.delenv("MEDMCP_WORKSPACE", raising=False)
    monkeypatch.setattr(o, "detect_workspace_mount", _no_mount)
    monkeypatch.chdir(tmp_path)
    assert o.results_dir("stats") == tmp_path / "results" / "medmcp" / "stats"


# ── Sidecars and label tables ─────────────────────────────────────────────────


def test_sidecar_paths(tmp_path: Path) -> None:
    """Sidecar paths."""
    assert o.sidecar_path(tmp_path / "a_mask.nii.gz") == tmp_path / "a_mask.json"
    assert o.sidecar_path(tmp_path / "t.csv") == tmp_path / "t.json"
    assert o.sidecar_path(tmp_path / "r.json") == tmp_path / "r_provenance.json"


def test_write_sidecar(ws: Path) -> None:
    """Write sidecar."""
    mask = _touch(ws / "d" / "FLAIR_desc-lstai_mask.nii.gz")
    side = o.write_sidecar(
        mask,
        stack="neuro-ms",
        tool="lst_ai_segment",
        sources=ws / "d" / "FLAIR.nii.gz",
        parameters={"threshold": 0.5, "path": Path("/x")},
        version="1.2.3",
    )
    record = json.loads(side.read_text())
    assert record["GeneratedBy"] == [
        {"Name": "medmcp-neuro-ms", "Tool": "lst_ai_segment", "Version": "1.2.3"}
    ]
    assert record["Sources"] == [str(ws / "d" / "FLAIR.nii.gz")]
    assert record["Parameters"] == {"threshold": 0.5, "path": "/x"}
    assert record["MedMCPConvention"] == o.CONVENTION_VERSION


def test_a_sidecar_already_there_is_kept(ws: Path) -> None:
    """A sidecar already there is kept."""
    img = _touch(ws / "d" / "LIDC-0004.nii.gz")
    (ws / "d" / "LIDC-0004.json").write_text(json.dumps({"EchoTime": 0.01}))
    side = o.write_sidecar(img, stack="dicom", tool="convert", sources=[ws / "d" / "LIDC-0004"])
    record = json.loads(side.read_text())
    assert record["EchoTime"] == 0.01
    assert record["GeneratedBy"][0]["Tool"] == "convert"


def test_label_table(tmp_path: Path) -> None:
    """Label table."""
    dseg = tmp_path / "ct_desc-totalseg_dseg.nii.gz"
    table = o.write_label_table(dseg, {2: "kidney_right", 0: "background", 1: "spleen"})
    assert table == tmp_path / "ct_desc-totalseg_dseg.tsv"
    assert table.read_text() == "index\tname\n1\tspleen\n2\tkidney_right\n"


# ── Workspace state ───────────────────────────────────────────────────────────


def test_state_dir(ws: Path) -> None:
    """State dir."""
    folder = o.state_dir("licenses")
    assert folder == ws / ".medmcp-workspace" / "licenses"
    assert folder.is_dir()


def test_state_dir_moves_the_old_place(ws: Path) -> None:
    """State dir moves the old place."""
    _touch(ws / ".medmcp" / "licenses" / "freesurfer.txt").write_text("key")
    folder = o.state_dir("licenses", legacy=[o.legacy_state("licenses")])
    assert (folder / "freesurfer.txt").read_text() == "key"
    assert not (ws / ".medmcp" / "licenses").exists()


def test_state_dir_leaves_the_old_place_when_both_hold_files(ws: Path) -> None:
    """State dir leaves the old place when both hold files."""
    _touch(ws / ".medmcp" / "jobs" / "old.json")
    _touch(ws / ".medmcp-workspace" / "jobs" / "new.json")
    folder = o.state_dir("jobs", legacy=[o.legacy_state("jobs")])
    assert (folder / "new.json").exists()
    assert (ws / ".medmcp" / "jobs" / "old.json").exists()


def test_state_dir_moves_a_top_level_folder(ws: Path) -> None:
    """State dir moves a top level folder."""
    _touch(ws / "nnunet" / "raw" / "x.json")
    folder = o.state_dir("nnunet", legacy=["nnunet"])
    assert (folder / "raw" / "x.json").exists()
    assert not (ws / "nnunet").exists()


def test_state_dir_needs_a_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    """State dir needs a workspace."""
    monkeypatch.delenv("MEDMCP_WORKSPACE", raising=False)
    monkeypatch.setattr(o, "detect_workspace_mount", _no_mount)
    with pytest.raises(RuntimeError):
        o.state_dir("jobs")


def test_detect_workspace_mount(tmp_path: Path) -> None:
    """Detect workspace mount."""
    ws = tmp_path / "ws"
    (ws / "data").mkdir(parents=True)
    info = tmp_path / "mountinfo"
    info.write_text(
        "1 0 0:1 / / rw - overlay overlay rw\n"
        "2 1 0:2 / /proc rw - proc proc rw\n"
        f"3 1 0:3 / {ws} rw - ext4 /dev/sda rw\n"
        f"4 3 0:4 / {ws}/data ro - ext4 /dev/sdb ro\n"
    )
    assert o.detect_workspace_mount(info) == ws


def test_detect_workspace_mount_skips_unreadable_mounts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mount that cannot even be looked at (another user's) is skipped, not fatal."""
    ws = tmp_path / "ws"
    ws.mkdir()
    info = tmp_path / "mountinfo"
    info.write_text(
        f"3 1 0:3 / {ws} rw - ext4 /dev/sda rw\n"
        "4 1 0:4 / /home/other/private rw - ext4 /dev/sdb rw\n"
    )
    real_is_dir = Path.is_dir

    def is_dir(self: Path) -> bool:
        if str(self).startswith("/home/other"):
            raise PermissionError(13, "Permission denied", str(self))
        return real_is_dir(self)

    monkeypatch.setattr(Path, "is_dir", is_dir)
    assert o.detect_workspace_mount(info) == ws
