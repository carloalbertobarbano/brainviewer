"""Recognise neuroimaging files from their names (BIDS, fMRIPrep, FreeSurfer) and
describe them in plain language."""

from __future__ import annotations

import os
import re
from pathlib import Path

# ---------------------------------------------------------------- extensions

VOLUME_EXT = (".nii.gz", ".nii", ".mgz", ".mgh")
GIFTI_EXT = ".gii"
FS_SURFACES = {
    "pial": "Outer cortical surface (pial)",
    "white": "Inner cortical surface (gray/white boundary)",
    "inflated": "Inflated cortex",
    "midthickness": "Mid-thickness cortical surface",
    "graymid": "Mid-thickness cortical surface",
    "smoothwm": "Smoothed white surface (processing step)",
    "orig": "Original white surface (processing step)",
    "orig.premesh": "Original white surface (processing step)",
    "white.preaparc": "White surface before atlas (processing step)",
    "pial.T1": "Pial surface from T1 (processing step)",
    "sphere": "Sphere (used for registration)",
    "sphere.reg": "Registered sphere (used for registration)",
}
FS_MORPH = {
    "thickness": ("Cortical thickness", "mm"),
    "sulc": ("Sulcal depth", ""),
    "curv": ("Curvature", ""),
    "curv.pial": ("Curvature of pial surface", ""),
    "area": ("Surface area per vertex", "mm²"),
    "area.mid": ("Surface area per vertex (mid)", "mm²"),
    "area.pial": ("Surface area per vertex (pial)", "mm²"),
    "volume": ("Gray matter volume per vertex", "mm³"),
    "jacobian_white": ("Surface distortion (registration)", ""),
    "w-g.pct.mgh": ("Gray/white contrast", "%"),
}
ANNOT_NAMES = {
    "aparc": "Desikan-Killiany atlas",
    "aparc.a2009s": "Destrieux atlas",
    "aparc.DKTatlas": "DKT atlas",
    "aparc.DKTatlas40": "DKT atlas",
    "BA_exvivo": "Brodmann areas",
    "BA_exvivo.thresh": "Brodmann areas (thresholded)",
}
FS_LABEL_VOLS = ("aseg", "aparc+aseg", "aparc.a2009s+aseg", "aparc.DKTatlas+aseg",
                 "wmparc", "ribbon")
FS_ANAT_VOLS = ("T1", "T2", "FLAIR", "orig", "nu", "brain", "norm", "brainmask",
                "rawavg", "conformed", "orig_nu", "antsdn.brain", "brain.finalsurfs",
                "001", "002", "003")
FS_MASK_VOLS = ("mask", "filled", "filled.auto", "lh.ribbon", "rh.ribbon")
FSAVERAGE_VERTS = {10242: "fsaverage5", 40962: "fsaverage6", 163842: "fsaverage"}

HIDDEN = {".DS_Store", "Thumbs.db"}


def volume_ext(name: str) -> str | None:
    for e in VOLUME_EXT:
        if name.endswith(e):
            return e
    return None


def bids_entities(name: str) -> tuple[dict, str]:
    """Split a BIDS-like file name into entities and suffix."""
    stem = name
    for e in VOLUME_EXT + (".surf.gii", ".func.gii", ".shape.gii", ".label.gii",
                           ".gii", ".tsv", ".json", ".html", ".svg", ".txt"):
        if stem.endswith(e):
            stem = stem[: -len(e)]
            break
    parts = stem.split("_")
    ents, suffix = {}, ""
    for p in parts:
        if "-" in p:
            k, v = p.split("-", 1)
            ents[k] = v
        else:
            suffix = p
    return ents, suffix


def space_group(space: str | None) -> str:
    if not space:
        return "native"
    s = space.lower()
    if "mni" in s:
        return "mni"
    if s.startswith("fsaverage"):
        return space
    return "native"


def _hemi(name: str, ents: dict) -> str | None:
    if name.startswith("lh."):
        return "L"
    if name.startswith("rh."):
        return "R"
    h = ents.get("hemi")
    if h in ("L", "R"):
        return h
    return None


def _space_label(space: str | None) -> str:
    if not space:
        return ""
    if space.startswith("MNI"):
        return "MNI"
    if space == "T1w":
        return "subject"
    return space


def _bids_title(ents: dict, suffix: str) -> str:
    bits = []
    if "task" in ents:
        bits.append(ents["task"])
    if "run" in ents:
        bits.append(f"run {int(ents['run']) if ents['run'].isdigit() else ents['run']}")
    return " · ".join(bits)


def classify(path: Path) -> dict:
    """Return kind, title, description and display hints for one file."""
    name = path.name
    ents, suffix = bids_entities(name)
    hemi = _hemi(name, ents)
    space = ents.get("space")
    parent = path.parent.name
    info: dict = {"kind": "other", "title": name, "desc": "", "viewable": False,
                  "hemi": hemi, "space": space}

    vext = volume_ext(name)
    # ---- surface data in FreeSurfer "surf" folders: lh.thickness, lh.w-g.pct.mgh ...
    if hemi and name[:3] in ("lh.", "rh."):
        rest = name[3:]
        if rest in FS_SURFACES:
            info.update(kind="surface", title=f"{_hemi_word(hemi)} · {FS_SURFACES[rest]}",
                        surf=rest, space="fsnative", viewable=True,
                        desc="A 3D mesh of the cortex. Shown in 3D, and as outlines on slices.")
            return info
        if rest in FS_MORPH or rest.endswith(".crv"):
            label, unit = FS_MORPH.get(rest, (f"Curvature measure ({rest[:-4]})", ""))
            info.update(kind="surfdata", title=f"{_hemi_word(hemi)} · {label}",
                        unit=unit, space="fsnative", viewable=True,
                        desc="One value per point of the cortex. Shown on the 3D cortex.")
            return info
        if rest.endswith(".annot"):
            atlas = ANNOT_NAMES.get(rest[:-6], rest[:-6])
            info.update(kind="surfatlas", title=f"{_hemi_word(hemi)} · Cortical regions ({atlas})",
                        space="fsnative", viewable=True,
                        desc="Atlas of named cortical regions, painted on the 3D cortex.")
            return info
        if rest.endswith(".label"):
            info.update(kind="surflabel", title=f"{_hemi_word(hemi)} · Region: {rest[:-6]}",
                        space="fsnative", viewable=True,
                        desc="A region of the cortex, painted on the 3D cortex.")
            return info

    # ---- GIfTI
    if name.endswith(GIFTI_EXT):
        hw = _hemi_word(hemi) + " · " if hemi else ""
        sp = f" ({_space_label(space)})" if space else ""
        if name.endswith(".surf.gii") or suffix in FS_SURFACES:
            info.update(kind="surface", title=f"{hw}{FS_SURFACES.get(suffix, 'Surface mesh')}{sp}",
                        surf=suffix, viewable=True,
                        desc="A 3D mesh of the cortex.")
        elif name.endswith(".label.gii") or suffix == "dseg":
            info.update(kind="surfatlas", title=f"{hw}Cortical regions{sp}", viewable=True,
                        desc="Atlas of named cortical regions, painted on the 3D cortex.")
        elif suffix == "bold":
            t = _bids_title(ents, suffix)
            info.update(kind="surffunc", title=f"fMRI on cortex · {t} · {hw[:-3] if hw else ''}{sp}".replace("·  ", ""),
                        viewable=True,
                        desc="fMRI signal over time, one value per point of the cortex.")
        else:
            info.update(kind="surfdata", title=f"{hw}{suffix or 'Surface values'}{sp}", viewable=True,
                        desc="Values painted on the 3D cortex.")
        return info

    # ---- volumes
    if vext:
        stem = name[: -len(vext)]
        sp = _space_label(space)
        sp_txt = f" ({sp})" if sp else ""
        is_bids = "_" in stem and (ents or suffix)
        if "_xfm" in name or suffix in ("xfm", "trans", "warp") or "warp" in stem.lower():
            info.update(kind="transform", title=f"Spatial transform{sp_txt}",
                        desc="Maps one space onto another. Not an image to look at.")
            return info
        if not is_bids or path.parent.name in ("mri", "orig"):
            # FreeSurfer-style names
            if stem in FS_LABEL_VOLS or stem.startswith(("aseg", "aparc")):
                nice = {"aseg": "Brain structures (aseg)", "aparc+aseg": "Brain regions (aparc+aseg)",
                        "aparc.a2009s+aseg": "Brain regions, detailed (Destrieux)",
                        "wmparc": "White matter regions", "ribbon": "Cortical ribbon"}.get(
                    stem, f"Segmentation ({stem})")
                info.update(kind="labels", title=nice, lut="freesurfer", space="fsnative",
                            viewable=True,
                            desc="Each voxel is labelled with a brain region. Click on the image to see names.")
                return info
            if stem in FS_MASK_VOLS:
                info.update(kind="mask", title=f"Mask ({stem})", space="fsnative", viewable=True,
                            desc="A binary mask (inside / outside).")
                return info
            if stem in FS_ANAT_VOLS or parent == "orig":
                nice = {"T1": "T1 anatomy (intensity-normalised)", "orig": "T1 anatomy (conformed)",
                        "brain": "Brain only (skull removed)", "brainmask": "Brain only (skull removed)",
                        "norm": "Brain only, bias corrected", "nu": "T1 anatomy, bias corrected",
                        "rawavg": "T1 anatomy (raw average)"}.get(stem, f"Anatomy ({stem})")
                info.update(kind="anat", title=nice, space="fsnative", viewable=True,
                            desc="Structural MRI scan.")
                return info
            info.update(kind="volume", title=stem, viewable=True, desc="3D image.")
            return info
        # BIDS / fMRIPrep names
        if suffix in ("T1w", "T2w", "FLAIR", "PDw", "T2starw", "inplaneT2", "angio"):
            desc = ents.get("desc", "")
            extra = {"preproc": "", "noskull": ", brain only", "skull": ", with skull",
                     "brain": ", brain only"}.get(desc, f", {desc}" if desc else "")
            info.update(kind="anat", title=f"{suffix[:-1] if suffix.endswith('w') else suffix} anatomy{extra}{sp_txt}",
                        viewable=True, desc="Structural MRI scan.")
            return info
        if suffix in ("boldref", "sbref"):
            info.update(kind="anat", title=f"fMRI reference image{(' · ' + _bids_title(ents, suffix)) if _bids_title(ents, suffix) else ''}{sp_txt}",
                        viewable=True, desc="Average fMRI image (no time). Useful to check alignment.")
            return info
        if suffix == "bold" and ents.get("desc") in ("tsnr", "mean", "std", "stdev", "variance"):
            what = {"tsnr": "signal quality (tSNR)", "mean": "mean signal"}.get(ents["desc"], ents["desc"])
            t = _bids_title(ents, suffix)
            info.update(kind="stat", title=f"fMRI {what}{(' · ' + t) if t else ''}{sp_txt}", viewable=True,
                        desc="One 3D map summarising the fMRI run. Higher tSNR = cleaner signal.")
            return info
        if suffix == "bold":
            info.update(kind="func", title=f"fMRI · {_bids_title(ents, suffix)}{sp_txt}",
                        viewable=True,
                        desc="fMRI time series: one 3D brain image per time point. Use the time slider; click a voxel to see its signal over time.")
            return info
        if suffix == "dseg":
            lut = "freesurfer" if "aseg" in ents.get("desc", "") or "aparc" in ents.get("desc", "") else "tissue"
            if "atlas" in ents:
                lut = "random"
            info.update(kind="labels", title=f"Tissue types (gray / white / CSF){sp_txt}" if lut == "tissue"
                        else f"Brain regions{sp_txt}", lut=lut, viewable=True,
                        desc="Each voxel is labelled. Click on the image to see names.")
            return info
        if suffix == "probseg":
            tissue = {"GM": "gray matter", "WM": "white matter", "CSF": "cerebrospinal fluid"}.get(
                ents.get("label", ""), ents.get("label", "tissue"))
            info.update(kind="prob", title=f"Probability of {tissue}{sp_txt}", viewable=True,
                        desc="Values from 0 to 1: how likely each voxel belongs to this tissue.")
            return info
        if suffix == "mask":
            info.update(kind="mask", title=f"Brain mask{sp_txt}", viewable=True,
                        desc="A binary mask (inside / outside).")
            return info
        if suffix in ("statmap", "zmap", "tmap", "stat") or ents.get("stat"):
            info.update(kind="stat", title=f"Statistical map{sp_txt}", viewable=True,
                        desc="Statistical values; shown as a colored overlay.")
            return info
        info.update(kind="volume", title=f"{suffix or stem}{sp_txt}", viewable=True, desc="3D image.")
        return info

    # ---- everything else
    low = name.lower()
    if low.endswith((".html", ".svg", ".png", ".jpg", ".jpeg", ".pdf")):
        info.update(kind="report", title=name, desc="Report or figure. Opens in a new window.")
    elif low.endswith((".tsv", ".csv")):
        info.update(kind="table", title=name, desc="Table of values.")
    elif low.endswith(".json"):
        info.update(kind="json", title=name, desc="Metadata (text).")
    return info


def _hemi_word(h: str | None) -> str:
    return {"L": "Left", "R": "Right"}.get(h or "", "")


# ---------------------------------------------------------------- listing

def list_dir(root: Path, rel: str) -> list[dict]:
    d = (root / rel).resolve()
    out = []
    try:
        items = sorted(os.scandir(d), key=lambda e: (not e.is_dir(), e.name.lower()))
    except OSError:
        return out
    for e in items:
        if e.name.startswith(".") or e.name in HIDDEN:
            continue
        p = Path(e.path)
        relp = p.relative_to(root).as_posix()
        if e.is_dir():
            out.append({"name": e.name, "path": relp, "type": "dir"})
        else:
            c = classify(p)
            try:
                size = e.stat().st_size
            except OSError:
                size = 0
            out.append({"name": e.name, "path": relp, "type": "file", "size": size, **c})
    return out


def walk(root: Path, start: Path, max_files: int = 5000, max_depth: int = 6) -> list[Path]:
    files: list[Path] = []
    base_depth = len(start.parts)
    for dirpath, dirnames, filenames in os.walk(start):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        if len(Path(dirpath).parts) - base_depth >= max_depth:
            dirnames[:] = []
        for f in sorted(filenames):
            if f.startswith("."):
                continue
            files.append(Path(dirpath) / f)
            if len(files) >= max_files:
                return files
    return files


SUB_RE = re.compile(r"^sub-[A-Za-z0-9]+$")


def scope_dirs(root: Path, rel: str) -> list[Path]:
    """Folders to scan for quick views. If the folder belongs to a subject
    (sub-XX), also include sibling pipelines' folders for the same subject,
    e.g. <dataset>/BOLD/sub-01 and <dataset>/Recon/sub-01."""
    d = (root / rel).resolve()
    parts = d.parts
    sub_idx = next((i for i in range(len(parts) - 1, -1, -1) if SUB_RE.match(parts[i])), None)
    if sub_idx is None:
        return [d]
    sub = parts[sub_idx]
    subj_dir = Path(*parts[: sub_idx + 1])
    dirs = [subj_dir]
    pipeline_dir = subj_dir.parent          # e.g. <ds>/BOLD
    dataset_dir = pipeline_dir.parent       # e.g. <ds>
    try:
        if dataset_dir.resolve().is_relative_to(root.resolve()):
            for sib in sorted(dataset_dir.iterdir()):
                cand = sib / sub
                if sib.is_dir() and cand.is_dir() and cand != subj_dir:
                    dirs.append(cand)
    except OSError:
        pass
    # derivatives/<pipeline>/sub-XX layout
    deriv = dataset_dir if dataset_dir.name == "derivatives" else dataset_dir / "derivatives"
    if deriv.is_dir():
        for sib in sorted(deriv.iterdir()):
            cand = sib / sub
            if cand.is_dir() and cand not in dirs:
                dirs.append(cand)
    return dirs


def subject_of(root: Path, rel: str) -> str | None:
    for p in reversed((root / rel).parts):
        if SUB_RE.match(p):
            return p
    return None


# ---------------------------------------------------------------- presets

def find_subjects(root: Path, start: Path, max_depth: int = 4, limit: int = 2000) -> list[dict]:
    """sub-XX folders below `start` (first occurrence of each subject)."""
    seen: dict[str, str] = {}
    base = len(start.parts)
    for dirpath, dirnames, _ in os.walk(start):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        keep = []
        for d in dirnames:
            if SUB_RE.match(d):
                seen.setdefault(d, (Path(dirpath) / d).relative_to(root).as_posix())
            else:
                keep.append(d)
        dirnames[:] = keep if len(Path(dirpath).parts) - base < max_depth - 1 else []
        if len(seen) >= limit:
            break
    return [{"name": k, "path": v} for k, v in sorted(seen.items())]


def build_presets(root: Path, rel: str) -> dict:
    if subject_of(root, rel) is None:
        subs = find_subjects(root, (root / rel).resolve())
        if subs:
            return {"subject": None, "subjects": subs, "groups": [], "reports": []}
    dirs = scope_dirs(root, rel)
    files: list[Path] = []
    for d in dirs:
        files += walk(root, d)
    entries = []
    for f in files:
        c = classify(f)
        if c["viewable"]:
            entries.append({"path": f.relative_to(root).as_posix(), "name": f.name, **c})

    def pick(pred, prefer=()):
        cands = [e for e in entries if pred(e)]
        for p in prefer:
            for e in cands:
                if p(e):
                    return e
        return cands[0] if cands else None

    def native(e):
        return space_group(e.get("space")) == "native"

    t1 = pick(lambda e: e["kind"] == "anat" and native(e) and "boldref" not in e["name"]
              and "sbref" not in e["name"],
              prefer=(lambda e: "desc-preproc_T1w" in e["name"],
                      lambda e: e["name"] == "T1.mgz",
                      lambda e: e["name"] == "orig.mgz",
                      lambda e: e["name"].endswith("_T1w.nii.gz") and "space-" not in e["name"]))
    # Prefer FreeSurfer volume when FreeSurfer surfaces are present (same grid).
    fs_t1 = pick(lambda e: e["name"] in ("T1.mgz", "orig.mgz", "brain.mgz"),
                 prefer=(lambda e: e["name"] == "T1.mgz",))
    seg = pick(lambda e: e["kind"] == "labels" and native(e),
               prefer=(lambda e: e["name"] == "aparc+aseg.mgz",
                       lambda e: e["name"] == "aseg.mgz",
                       lambda e: e["name"].endswith("_dseg.nii.gz")))
    probs = [e for e in entries if e["kind"] == "prob" and native(e)]
    t1_mni = pick(lambda e: e["kind"] == "anat" and space_group(e.get("space")) == "mni"
                  and "boldref" not in e["name"],
                  prefer=(lambda e: "desc-noskull" in e["name"], lambda e: "desc-brain" in e["name"]))

    def fs_surf(h, s):
        return pick(lambda e: e["kind"] == "surface" and e["name"] == f"{h}.{s}")

    def fs_data(h, s):
        return pick(lambda e: e["name"] == f"{h}.{s}")

    groups = []
    anat_items = []
    if t1:
        anat_items.append({"title": "Anatomy (T1)", "desc": "The structural brain scan.",
                           "items": [{"path": t1["path"]}], "view": "multi"})
    seg_base = fs_t1 if (seg and fs_t1 and seg["name"].endswith(".mgz")) else t1
    if seg_base and seg:
        anat_items.append({"title": "Brain regions", "desc": "Anatomy with each region colored. Click to see its name.",
                           "items": [{"path": seg_base["path"]}, {"path": seg["path"], "opacity": 0.45}],
                           "view": "multi"})
    if t1 and probs:
        order = {"GM": 0, "WM": 1, "CSF": 2}
        probs.sort(key=lambda e: order.get(bids_entities(e["name"])[0].get("label", ""), 9))
        cmaps = ["red", "blue", "green"]
        anat_items.append({"title": "Tissue maps", "desc": "Gray matter (red), white matter (blue), CSF (green).",
                           "items": [{"path": t1["path"]}] + [
                               {"path": p["path"], "colormap": cmaps[i % 3], "opacity": 0.5}
                               for i, p in enumerate(probs[:3])],
                           "view": "multi"})
    if t1_mni:
        anat_items.append({"title": "Anatomy in MNI space", "desc": "The scan warped to the standard MNI template.",
                           "items": [{"path": t1_mni["path"]}], "view": "multi"})
    if anat_items:
        groups.append({"group": "Anatomy", "presets": anat_items})

    surf_items = []
    base = fs_t1 or t1
    sl = [fs_surf(h, s) for h in ("lh", "rh") for s in ("white", "pial")]
    if base and all(sl):
        surf_items.append({"title": "Cortical surfaces on anatomy",
                           "desc": "White (yellow) and pial (red) surfaces drawn on the slices. Check they follow the cortex.",
                           "items": [{"path": base["path"]}] + [
                               {"path": s["path"], "color": [255, 220, 0] if s["name"].endswith("white") else [255, 60, 60]}
                               for s in sl],
                           "view": "multi"})
    for meas, title, desc in (("thickness", "Cortical thickness (3D)", "Thickness of the cortex in mm, on the inflated brain."),
                              ("aparc.annot", "Cortical regions (3D)", "Desikan-Killiany atlas regions on the cortex."),
                              ("sulc", "Folding pattern (3D)", "Sulcal depth: dark = sulci (valleys), light = gyri (crests).")):
        pair = [fs_data(h, meas) for h in ("lh", "rh")]
        if all(pair):
            surf_items.append({"title": title, "desc": desc,
                               "items": [{"path": p["path"]} for p in pair], "view": "3d"})
    pial = [fs_surf(h, "pial") for h in ("lh", "rh")]
    if all(pial):
        surf_items.append({"title": "Cortex (3D)", "desc": "The pial surface of both hemispheres.",
                           "items": [{"path": p["path"]} for p in pial], "view": "3d"})
    if surf_items:
        groups.append({"group": "Cortical surface", "presets": surf_items})

    # fMRI runs: group volume + surface versions of the same run
    runs: dict[tuple, dict] = {}
    for e in entries:
        if e["kind"] not in ("func", "surffunc"):
            continue
        ents, _ = bids_entities(e["name"])
        key = (ents.get("task", ""), ents.get("run", ""), ents.get("acq", ""), ents.get("ses", ""))
        runs.setdefault(key, {"vol": [], "surf": {}})
        if e["kind"] == "func":
            runs[key]["vol"].append(e)
        else:
            runs[key]["surf"].setdefault(e.get("space") or "surface", []).append(e)
    func_items = []
    for key in sorted(runs):
        task, run, acq, ses = key
        r = runs[key]
        title = " · ".join(x for x in (task, f"run {int(run)}" if run.isdigit() else run, acq, ses) if x) or "fMRI"
        variants = []
        for v in sorted(r["vol"], key=lambda e: e["name"]):
            label = f"Volume ({_space_label(v.get('space')) or 'native'})"
            variants.append({"label": label, "items": [{"path": v["path"]}], "view": "multi"})
        for sp, lst in sorted(r["surf"].items()):
            lst = sorted(lst, key=lambda e: e.get("hemi") or "")
            variants.append({"label": f"Cortex ({sp})", "items": [{"path": e["path"]} for e in lst], "view": "3d"})
        if variants:
            func_items.append({"title": title, "desc": "fMRI run. Pick how to show it:", "variants": variants})
    if func_items:
        groups.append({"group": "fMRI runs", "presets": func_items})

    reports = [e for e in (classify(f) | {"path": f.relative_to(root).as_posix(), "name": f.name}
                           for f in files if f.suffix == ".html" and f.stat().st_size > 1000)
               if SUB_RE.match(Path(e["name"]).stem or "")]
    return {"subject": subject_of(root, rel), "scope": [d.relative_to(root).as_posix() for d in dirs
                                                        if d.is_relative_to(root)],
            "groups": groups, "reports": [{"title": f"Quality report ({r['name']})", "path": r["path"]}
                                          for r in reports]}
