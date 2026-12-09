# Where tools write, and what they call it

Every MedMCP stack follows one file convention, so that what belongs together lies
together, names are readable, and the same rules hold for MRI, CT, DICOM, tables
and figures. A stack does not implement it itself: it copies
[`src/medmcp_template/_outputs.py`](src/medmcp_template/_outputs.py) into its own
package as `_outputs.py` and calls it. Change the module here, bump its
`CONVENTION_VERSION`, and copy it outward again.

## The layout

```
<workspace>/
├── .medmcp-workspace/                 workspace state
│   ├── licenses/                      e.g. freesurfer.txt
│   ├── models/<model>/                weights the user supplied or downloaded
│   ├── jobs/                          job records
│   └── <stack>/                       a stack's own data (e.g. nnunet/)
├── BraTS/                             a data folder
│   ├── .medmcp/                       its dataset index and selections
│   └── patient01/
│       ├── FLAIR.nii.gz                                    source
│       ├── FLAIR_label-lesion_desc-lstai_mask.nii.gz       LST-AI
│       ├── FLAIR_label-lesion_desc-lstai_mask.json         what made it
│       ├── FLAIR_label-lesion_desc-flames_mask.nii.gz      FLAMeS, no collision
│       ├── T1w_desc-hdbet.nii.gz                           skull-stripped
│       ├── T1w_desc-hdbet_space-MNI152_desc-ants.nii.gz    then registered
│       └── T1w_to-MNI152_desc-ants_xfm.mat                 its transform
└── results/medmcp/                    everything else
    ├── neuro-ms/BraTS/patient01/FLAIR_lstai_lesion-stats.csv   one case: its folders
    ├── cohort/cohort_filtered.csv     (+ .json)                  a group: directly
    └── stats/cox_edss6.csv            (+ .json)
              correlation.pdf          (+ .json)
```

## The rules

1. **The user's choice wins.** A folder (`output_dir`) or a file name
   (`filename`, `output_path`) the user asked for is used as given. In a named
   folder, files keep the convention's names unless a name was asked for too.
2. **Image derivatives go beside their source.** Anything derived from an image
   that is an image itself (a mask, a label map, a probability map, a registered,
   resampled or skull-stripped image, a transform) is written into the folder
   the source is in. A DICOM series is a folder: its derivatives go beside that
   folder, never into it. A source folder that cannot be written (a read-only
   data drive) sends them to `results/medmcp/derived/<the source folder's path>`,
   and the tool says so.
3. **Everything else goes to `results/medmcp/<stack>/`**: tables, measurements,
   plots, reports, exports. A group's results go there directly
   (`cox_edss6.csv`). One case's results go under the same folders as their
   source and carry its stem
   (`results/medmcp/neuro-ms/BraTS/patient01/FLAIR_lesion-volumes.csv`), so cases
   whose files share a name never overwrite each other.
4. **Every output gets a `.json` sidecar** with BIDS-derivative keys: `Sources`,
   `GeneratedBy` (stack, tool, version), `Parameters`, `Created`. A sidecar that
   is already there (dcm2niix's) is extended, not replaced. A result that is
   itself JSON gets `<stem>_provenance.json`.
5. **Workspace state lives in `.medmcp-workspace/`**; a data folder's index and
   selections stay in that folder's `.medmcp/`. State from before this
   convention (`<workspace>/.medmcp/licenses|models|jobs`, `<workspace>/nnunet`)
   is moved on first use.
6. **A tool produces what it always produced.** The convention fixes names and
   places, not content: a tool that writes one mask per structure still does.

## Names

```
<source stem>[_space-<space>][_<key>-<value>…][_label-<structure>]_desc-<method>[_<suffix>].<ext>
```

| Part | Meaning | Example |
|---|---|---|
| source stem | the source's file name without extension; a DICOM series' folder name; a derivative's whole stem, so a chain stays readable | `FLAIR`, `LIDC-0004`, `T1w_desc-hdbet` |
| `space-` | the space a registered image is in | `space-MNI152` |
| other `key-` | further parts, in order (`to-` for a transform's target) | `to-MNI152` |
| `label-` | the structure of a mask or a one-structure probability map | `label-lesion`, `label-lungUpperLobeRight` |
| `desc-` | the method that made it, lowercase letters and digits | `desc-lstai`, `desc-totalseg` |
| suffix | the kind, when it changed: `mask`, `dseg`, `probseg`, `xfm`, or a word for a map (`thickness`); none for an image that is still the same kind of image | `_mask` |

Values are letters and digits only; words are joined in camelCase, since `_` and
`-` separate the parts. The name is built from the image the result lies on (for
a registration: the image that moved).

- **A label map** (`_dseg`) gets a table beside it that names its labels:
  `X_dseg.tsv` with the columns `index` and `name`. The MedMCP viewer reads it.
- **A set of files made together** (one mask per structure) goes into one folder
  beside the source, `<stem>_desc-<method>/`, whose files keep the method's own
  names (`liver.nii.gz`); its sidecar is `<stem>_desc-<method>.json`.
- **Re-running** the same method writes the same name again and replaces the old
  file and its sidecar.

## In a tool

```python
from medmcp_template import _outputs  # your package's copy

def segment_lesions(flair_path: Path, output_dir: Path | None = None) -> dict[str, str]:
    mask = _outputs.derived_path(
        flair_path, desc="lstai", label="lesion", suffix="mask", output_dir=output_dir
    )
    ...  # write the mask
    _outputs.write_sidecar(
        mask, stack="neuro-ms", tool="segment_lesions", sources=[flair_path],
        parameters={"threshold": 0.5},
    )
    return {"mask_path": str(mask)}
```

| Call | For |
|---|---|
| `derived_path(source, desc=…, suffix=…, label=…, space=…, output_dir=…, filename=…)` | one image derivative |
| `derived_set_folder(source, desc=…, output_dir=…)` | a folder for a set of derivatives |
| `result_path(stack, what, ext, source=…, output_dir=…, filename=…)` | a table, plot, report (with `source`: one case's, under its folders) |
| `write_sidecar(path, stack=…, tool=…, sources=…, parameters=…)` | the sidecar of any output |
| `write_label_table(dseg_path, {1: "liver", …})` | the label names of a label map |
| `state_dir("models", "flames", legacy=[legacy_state("models", "flames")])` | workspace state, moved from its old place |

Return every path a tool wrote, so the model passes them on instead of guessing.
Keep `output_dir` optional (`None` = the convention), and describe the default in
the parameter's docstring as "beside the input" or "results/medmcp/<stack>".

## Exceptions

A tool that must keep another layout does not call the module, and its docstring
says why. Examples: a DICOM to BIDS conversion (its output is a raw BIDS
dataset), FreeSurfer's subject folders (FreeSurfer fixes their inside), a
dataset index (it belongs in that data folder's `.medmcp/`).
