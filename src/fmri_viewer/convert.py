"""Convert FreeSurfer / GIfTI surface files into formats the browser viewer reads."""

from __future__ import annotations

import gzip
import os
import random
import urllib.request
from functools import lru_cache
from pathlib import Path

import nibabel as nib
import numpy as np

from .catalog import FSAVERAGE_VERTS, FS_MORPH, bids_entities, classify

PKG = Path(__file__).parent
TEMPLATES = PKG / "templates"
CACHE = Path(os.environ.get("FMRI_VIEWER_CACHE", Path.home() / ".cache" / "fmri-viewer"))
TEMPLATEFLOW = "https://templateflow.s3.amazonaws.com/tpl-fsaverage/"
GAP_MM = 4.0  # space between the two inflated hemispheres


# ---------------------------------------------------------------- GIfTI / MGH writers

def gifti_mesh_bytes(coords: np.ndarray, faces: np.ndarray) -> bytes:
    img = nib.gifti.GiftiImage()
    img.add_gifti_data_array(nib.gifti.GiftiDataArray(
        coords.astype(np.float32), intent="NIFTI_INTENT_POINTSET",
        datatype="NIFTI_TYPE_FLOAT32", encoding="GIFTI_ENCODING_B64GZ"))
    img.add_gifti_data_array(nib.gifti.GiftiDataArray(
        faces.astype(np.int32), intent="NIFTI_INTENT_TRIANGLE",
        datatype="NIFTI_TYPE_INT32", encoding="GIFTI_ENCODING_B64GZ"))
    return img.to_bytes()


def mgh_bytes(values: np.ndarray) -> bytes:
    """Per-vertex values (n_vert,) or (n_vert, n_frames) as an uncompressed MGH."""
    v = np.asarray(values, dtype=np.float32)
    if v.ndim == 1:
        v = v[:, None]
    n_vert, n_frames = v.shape
    # MGH header: version, width, height, depth, frames, type(3=float), dof, goodRAS flag
    hdr = np.array([1, n_vert, 1, 1, n_frames, 3, 0], dtype=">i4").tobytes() + b"\x00\x00"
    hdr = hdr.ljust(284, b"\x00")
    # MGH data is stored with the vertex index running fastest, then frames.
    return hdr + np.ascontiguousarray(v.T).astype(">f4").tobytes()


# ---------------------------------------------------------------- meshes

def _separate_hemis(coords: np.ndarray, hemi: str | None) -> np.ndarray:
    """Inflated and spherical surfaces of both hemispheres overlap; move them apart."""
    c = coords.copy()
    if hemi == "L":
        c[:, 0] += -GAP_MM / 2 - c[:, 0].max()
    elif hemi == "R":
        c[:, 0] += GAP_MM / 2 - c[:, 0].min()
    return c


def _needs_separation(surf: str | None) -> bool:
    return bool(surf) and (surf.startswith("inflated") or surf.startswith("sphere") or surf == "infl")


@lru_cache(maxsize=32)
def _mesh_geom(path: str, mtime: float) -> tuple[np.ndarray, np.ndarray]:
    """Vertex coordinates (scanner space, hemispheres moved apart when inflated) and faces."""
    p = Path(path)
    info = classify(p)
    if p.name.endswith(".gii"):
        g = nib.load(p)
        coords = g.agg_data("NIFTI_INTENT_POINTSET")
        faces = g.agg_data("NIFTI_INTENT_TRIANGLE")
        surf = bids_entities(p.name)[1]
    else:
        coords, faces, meta = nib.freesurfer.read_geometry(p, read_metadata=True)
        # FreeSurfer surfaces use "tkregister" coordinates; add c_ras to land in
        # scanner coordinates, which is where the volumes are.
        cras = meta.get("cras") if meta else None
        if cras is not None:
            coords = coords + np.asarray(cras, dtype=np.float64)
        surf = info.get("surf")
    if _needs_separation(surf):
        coords = _separate_hemis(coords, info.get("hemi"))
    return np.asarray(coords, np.float32), np.asarray(faces, np.int32)


def mesh_bytes(path: Path) -> bytes:
    return gifti_mesh_bytes(*_mesh_geom(str(path), path.stat().st_mtime))


def mesh_coords_bytes(path: Path) -> bytes:
    """Raw little-endian float32 x,y,z per vertex (for morphing between surfaces)."""
    return _mesh_geom(str(path), path.stat().st_mtime)[0].astype("<f4").tobytes()


def mesh_nverts(path: Path) -> int:
    if path.name.endswith(".gii"):
        g = nib.load(path)
        return len(g.agg_data("NIFTI_INTENT_POINTSET"))
    with open(path, "rb") as f:
        f.read(3)
        # skip two comment lines
        line = b""
        while not line.endswith(b"\n\n"):
            ch = f.read(1)
            if not ch:
                break
            line += ch
        return int(np.frombuffer(f.read(4), ">i4")[0])


# ---------------------------------------------------------------- templates

TEMPLATE_SURF = {"inflated": "infl", "pial": "pial", "white": "white"}


def _template_file(space: str, kind: str, hemi: str) -> Path:
    """kind: infl | pial | white | sulc"""
    side = "left" if hemi == "L" else "right"
    bundled = TEMPLATES / space / f"{kind}_{side}.gii.gz"
    if bundled.exists():
        return bundled
    if space != "fsaverage":
        raise FileNotFoundError(f"No template {space} {kind}")
    # fsaverage (164k): download once from TemplateFlow. No inflated surface there.
    tf_kind = {"infl": "pial", "pial": "pial", "white": "white", "sulc": "sulc"}[kind]
    ext = "shape.gii" if tf_kind == "sulc" else "surf.gii"
    fname = f"tpl-fsaverage_hemi-{hemi}_den-164k_{tf_kind}.{ext}"
    out = CACHE / "fsaverage" / fname
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part")
        urllib.request.urlretrieve(TEMPLATEFLOW + fname, tmp)
        tmp.rename(out)
    return out


def _load_gii_any(p: Path):
    if p.name.endswith(".gz"):
        with gzip.open(p, "rb") as f:
            return nib.GiftiImage.from_bytes(f.read())
    return nib.load(p)


@lru_cache(maxsize=16)
def _template_geom(space: str, surf: str, hemi: str) -> tuple[np.ndarray, np.ndarray]:
    kind = TEMPLATE_SURF.get(surf, "pial")
    g = _load_gii_any(_template_file(space, kind, hemi))
    coords = g.agg_data("NIFTI_INTENT_POINTSET")
    faces = g.agg_data("NIFTI_INTENT_TRIANGLE")
    if kind == "infl":
        coords = _separate_hemis(coords, hemi)
    return np.asarray(coords, np.float32), np.asarray(faces, np.int32)


def template_mesh_bytes(space: str, surf: str, hemi: str) -> bytes:
    return gifti_mesh_bytes(*_template_geom(space, surf, hemi))


def template_coords_bytes(space: str, surf: str, hemi: str) -> bytes:
    return _template_geom(space, surf, hemi)[0].astype("<f4").tobytes()


def morph_sources(root: Path, key: str) -> dict:
    """URLs of the folded (pial) and inflated coordinates of the same mesh, when both
    exist with the same vertices. Lets the viewer blend between them."""
    if key.startswith("tpl:"):
        _, space, hemi, _surf = key.split(":")
        if (TEMPLATES / space / f"infl_{'left' if hemi == 'L' else 'right'}.gii.gz").exists():
            return {"folded": f"/tplcoords/{space}/{hemi}_pial.f32",
                    "inflated": f"/tplcoords/{space}/{hemi}_inflated.f32"}
        return {}
    p = (root / key).resolve()
    if not p.is_relative_to(root):
        return {}
    name = p.name
    if name[:3] in ("lh.", "rh."):
        folded, inflated = p.with_name(name[:3] + "pial"), p.with_name(name[:3] + "inflated")
    elif name.endswith(".surf.gii"):
        suffix = bids_entities(name)[1]
        folded = p.with_name(name.replace(f"_{suffix}.surf.gii", "_pial.surf.gii"))
        inflated = p.with_name(name.replace(f"_{suffix}.surf.gii", "_inflated.surf.gii"))
    else:
        return {}
    if not (folded.exists() and inflated.exists()):
        return {}
    try:
        if mesh_nverts(folded) != mesh_nverts(inflated):
            return {}
    except Exception:  # noqa: BLE001
        return {}
    rel = lambda q: q.relative_to(root).as_posix()  # noqa: E731
    return {"folded": f"/coords/{rel(folded)}.f32", "inflated": f"/coords/{rel(inflated)}.f32"}


@lru_cache(maxsize=16)
def template_sulc_bytes(space: str, hemi: str) -> bytes:
    g = _load_gii_any(_template_file(space, "sulc", hemi))
    return mgh_bytes(np.asarray(g.darrays[0].data, dtype=np.float32))


# ---------------------------------------------------------------- per-vertex data

@lru_cache(maxsize=16)
def _vdata_cached(path: str, mtime: float, n_vert: int) -> bytes:
    p = Path(path)
    name = p.name
    if name.endswith(".gii"):
        g = nib.load(p)
        arrs = [np.asarray(d.data, dtype=np.float32).ravel() for d in g.darrays]
        vals = np.stack(arrs, axis=1) if len(arrs) > 1 else arrs[0]
    elif name.endswith((".mgh", ".mgz")):
        vals = np.asarray(nib.load(p).get_fdata(), dtype=np.float32)
        vals = vals.reshape(vals.shape[0], -1) if vals.ndim > 1 else vals
        if vals.ndim == 2 and vals.shape[1] == 1:
            vals = vals[:, 0]
    elif name.endswith(".label"):
        idx = nib.freesurfer.read_label(p)
        vals = np.zeros(n_vert, np.float32)
        vals[idx] = 1
    else:
        vals = nib.freesurfer.read_morph_data(p).astype(np.float32)
    return mgh_bytes(vals)


def vdata_bytes(path: Path, n_vert: int = 0) -> bytes:
    return _vdata_cached(str(path), path.stat().st_mtime, n_vert)


def vdata_info(path: Path) -> dict:
    """Number of vertices and frames of per-vertex data."""
    name = path.name
    if name.endswith(".gii"):
        g = nib.load(path)
        return {"n_vert": int(np.asarray(g.darrays[0].data).size), "n_frames": len(g.darrays)}
    if name.endswith((".mgh", ".mgz")):
        sh = nib.load(path).shape
        return {"n_vert": int(sh[0]), "n_frames": int(sh[3]) if len(sh) > 3 else 1}
    if name.endswith(".annot"):
        labels, _, _ = nib.freesurfer.read_annot(path)
        return {"n_vert": int(len(labels)), "n_frames": 1}
    if name.endswith(".label"):
        return {"n_vert": 0, "n_frames": 1}
    with open(path, "rb") as f:
        magic = f.read(3)
        if magic == b"\xff\xff\xff":
            n = int(np.frombuffer(f.read(4), ">i4")[0])
        else:
            f.seek(0)
            n = int(np.frombuffer(f.read(3), "u1").dot([65536, 256, 1]))
    return {"n_vert": n, "n_frames": 1}


# ---------------------------------------------------------------- pairing data with a mesh

def _swap_hemi(name: str) -> str | None:
    if name.startswith("lh."):
        return "rh." + name[3:]
    if name.startswith("rh."):
        return "lh." + name[3:]
    if "hemi-L" in name:
        return name.replace("hemi-L", "hemi-R")
    if "hemi-R" in name:
        return name.replace("hemi-R", "hemi-L")
    return None


def pair(root: Path, rel: str, prefer_surf: str = "inflated") -> dict:
    """Find the mesh to draw per-vertex data on."""
    p = (root / rel).resolve()
    info = classify(p)
    hemi = info.get("hemi")
    h = "lh" if hemi == "L" else "rh"
    out: dict = {"hemi": hemi, "other": None, "mesh": None, "sulc": None}
    other = _swap_hemi(p.name)
    if other and (p.parent / other).exists():
        out["other"] = (p.parent / other).relative_to(root).as_posix()

    vi = vdata_info(p)
    out.update(vi)

    # 1) FreeSurfer subject folder: <subj>/surf/lh.inflated
    subj = p.parent.parent
    if p.parent.name in ("surf", "label") and (subj / "surf").is_dir():
        for s in (prefer_surf, "inflated", "pial", "white"):
            m = subj / "surf" / f"{h}.{s}"
            if m.exists():
                out["mesh"] = {"url": "/mesh/" + m.relative_to(root).as_posix() + ".gii",
                               "name": m.name, "surf": s, "key": m.relative_to(root).as_posix()}
                break
        sulc = subj / "surf" / f"{h}.sulc"
        if sulc.exists():
            out["sulc"] = "/vdata/" + sulc.relative_to(root).as_posix() + ".mgh"
        if out["mesh"]:
            return out

    # 2) fsaverage template, from the name or the number of vertices
    space = info.get("space")
    if not (space and space.startswith("fsaverage")):
        space = FSAVERAGE_VERTS.get(vi["n_vert"])
    if space and space.startswith("fsaverage") and hemi:
        surf = prefer_surf if prefer_surf in TEMPLATE_SURF else "inflated"
        if space == "fsaverage" and surf == "inflated":
            surf = "pial"
        out["mesh"] = {"url": f"/tpl/{space}/{hemi}_{surf}.gii", "name": f"{space} {h}.{surf}",
                       "surf": surf, "key": f"tpl:{space}:{hemi}:{surf}", "template": space}
        out["sulc"] = f"/tpl/{space}/{hemi}_sulc.mgh"
        return out

    # 3) a sibling GIfTI surface with the same number of vertices
    for cand in sorted(p.parent.parent.rglob(f"*hemi-{hemi}*.surf.gii")):
        if mesh_nverts(cand) == vi["n_vert"]:
            out["mesh"] = {"url": "/mesh/" + cand.relative_to(root).as_posix() + ".gii",
                           "name": cand.name, "surf": bids_entities(cand.name)[1],
                           "key": cand.relative_to(root).as_posix()}
            return out
    return out


# ---------------------------------------------------------------- label volumes

@lru_cache(maxsize=8)
def _labelvol_cached(path: str, mtime: float) -> bytes:
    img = nib.load(path)
    data = np.rint(np.asanyarray(img.dataobj))
    data = data.astype(np.int16 if data.size == 0 or data.max() < 32768 else np.int32)
    out = nib.Nifti1Image(data, img.affine)
    out.header.set_xyzt_units("mm", "sec")
    return out.to_bytes()


def labelvol_bytes(path: Path) -> bytes:
    """Label volume as uncompressed integer NIfTI (the viewer's label colors need
    integer values)."""
    return _labelvol_cached(str(path), path.stat().st_mtime)


# ---------------------------------------------------------------- color tables

def _fs_lut() -> dict:
    R, G, B, A, I, labels = [], [], [], [], [], []
    for line in (PKG / "data" / "FreeSurferColorLUT.txt").read_text().splitlines():
        t = line.split()
        if len(t) < 6 or not t[0].isdigit():
            continue
        idx = int(t[0])
        if idx > 14175:
            continue
        I.append(idx)
        labels.append(t[1])
        R.append(int(t[2])); G.append(int(t[3])); B.append(int(t[4]))
        A.append(0 if idx == 0 else 255)
    return {"R": R, "G": G, "B": B, "A": A, "I": I, "labels": labels}


@lru_cache(maxsize=32)
def present_labels(path: str, mtime: float) -> tuple[int, ...]:
    data = np.asanyarray(nib.load(path).dataobj)
    return tuple(int(x) for x in np.unique(np.round(data).astype(np.int64)))


def lut(name: str, path: Path | None = None) -> dict:
    """Color table for a label volume. With a path, keep only labels present in it
    (keeps the table small enough for the GPU)."""
    if name == "freesurfer":
        full = _fs_lut()
        if path is None:
            return full
        keep = set(present_labels(str(path), path.stat().st_mtime)) | {0}
        idx = [i for i, v in enumerate(full["I"]) if v in keep]
        return {k: [full[k][i] for i in idx] for k in full}
    if name == "tissue":
        return {"R": [0, 230, 70, 250], "G": [0, 80, 140, 210], "B": [0, 80, 255, 60],
                "A": [0, 255, 255, 255], "I": [0, 1, 2, 3],
                "labels": ["Background", "Gray matter", "White matter", "CSF"]}
    rng = random.Random(1)
    n = 1001
    return {"R": [rng.randint(40, 255) for _ in range(n)], "G": [rng.randint(40, 255) for _ in range(n)],
            "B": [rng.randint(40, 255) for _ in range(n)], "A": [0] + [255] * (n - 1),
            "I": list(range(n)), "labels": ["0"] + [f"Region {i}" for i in range(1, n)]}
