"""Small local web server: serves the viewer page and the data folder."""

from __future__ import annotations

import json
import mimetypes
import shutil
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import nibabel as nib

from . import catalog, convert

STATIC = Path(__file__).parent / "static"


class State:
    root: Path | None = None


def _safe(rel: str) -> Path:
    """Resolve a path relative to the data folder; refuse anything outside it."""
    if State.root is None:
        raise PermissionError("No folder opened")
    p = (State.root / unquote(rel).lstrip("/")).resolve()
    if p != State.root and not p.is_relative_to(State.root):
        raise PermissionError("Outside the data folder")
    return p


def _rel(p: Path) -> str:
    return p.relative_to(State.root).as_posix()


def volume_info(p: Path) -> dict:
    img = nib.load(p)
    hdr = img.header
    shape = [int(s) for s in img.shape]
    zooms = [round(float(z), 3) for z in hdr.get_zooms()]
    out = {"shape": shape, "voxel_mm": zooms[:3], "dtype": str(img.get_data_dtype()),
           "n_frames": shape[3] if len(shape) > 3 else 1}
    if len(shape) > 3 and len(zooms) > 3 and zooms[3] > 0:
        out["tr"] = zooms[3]
    return out


def sidecar(p: Path) -> dict:
    """BIDS JSON sidecar next to a data file, if any."""
    name = p.name
    for e in catalog.VOLUME_EXT + (".surf.gii", ".func.gii", ".shape.gii", ".label.gii", ".gii"):
        if name.endswith(e):
            side = p.with_name(name[: -len(e)] + ".json")
            if side.exists():
                try:
                    meta = json.loads(side.read_text())
                except (OSError, ValueError):
                    return {}
                out = {"sidecar": meta}
                if "RepetitionTime" in meta:
                    out["tr"] = meta["RepetitionTime"]
                return out
            break
    return {}


class Handler(BaseHTTPRequestHandler):
    server_version = "fmri-viewer"

    def log_message(self, fmt, *args):  # quiet
        pass

    # ------------------------------------------------------------ helpers
    def _send(self, body: bytes, ctype: str = "application/octet-stream", status=200):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status=200):
        self._send(json.dumps(obj).encode(), "application/json", status)

    def _file(self, p: Path, ctype: str | None = None):
        if not p.is_file():
            return self._json({"error": "not found"}, 404)
        ctype = ctype or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        size = p.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(p, "rb") as f:
            shutil.copyfileobj(f, self.wfile, 1 << 20)

    # ------------------------------------------------------------ routes
    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        path = unquote(u.path)
        try:
            if path in ("/", "/index.html"):
                return self._file(STATIC / "index.html", "text/html; charset=utf-8")
            if path.startswith("/static/"):
                p = (STATIC / path[len("/static/"):]).resolve()
                if not p.is_relative_to(STATIC.resolve()):
                    return self._json({"error": "forbidden"}, 403)
                ctype = "text/javascript" if p.suffix == ".js" else None
                return self._file(p, ctype)
            if path == "/api/config":
                return self._json({"root": str(State.root) if State.root else None,
                                   "name": State.root.name if State.root else None})
            if path == "/api/list":
                d = _safe(q.get("dir", ""))
                return self._json({"dir": _rel(d), "entries": catalog.list_dir(State.root, _rel(d))})
            if path == "/api/info":
                p = _safe(q["path"])
                c = catalog.classify(p)
                out = {"path": _rel(p), "name": p.name, "size": p.stat().st_size, **c}
                if catalog.volume_ext(p.name) and c["kind"] not in ("surfdata",):
                    try:
                        out.update(volume_info(p))
                    except Exception as e:  # noqa: BLE001
                        out["error"] = str(e)
                elif c["kind"] in ("surfdata", "surffunc", "surfatlas", "surflabel"):
                    try:
                        out.update(convert.vdata_info(p))
                    except Exception as e:  # noqa: BLE001
                        out["error"] = str(e)
                out.update(sidecar(p))
                return self._json(out)
            if path == "/api/presets":
                return self._json(catalog.build_presets(State.root, _rel(_safe(q.get("dir", "")))))
            if path == "/api/pair":
                p = _safe(q["path"])
                return self._json(convert.pair(State.root, _rel(p), q.get("surf", "inflated")))
            if path.startswith("/api/lut/"):
                lp = _safe(q["path"]) if q.get("path") else None
                return self._json(convert.lut(path.rsplit("/", 1)[1], lp))
            if path == "/api/search":
                return self._json(self._search(q.get("q", "")))
            if path.startswith("/raw/"):
                return self._file(_safe(path[len("/raw/"):]))
            if path.startswith("/labelvol/"):   # /labelvol/<rel>.nii
                p = _safe(path[len("/labelvol/"):-len(".nii")])
                return self._send(convert.labelvol_bytes(p))
            if path == "/api/morph":
                return self._json(convert.morph_sources(State.root, q.get("key", "")))
            if path.startswith("/coords/"):     # /coords/<rel>.f32
                return self._send(convert.mesh_coords_bytes(_safe(path[len("/coords/"):-len(".f32")])))
            if path.startswith("/tplcoords/"):  # /tplcoords/<space>/<hemi>_<surf>.f32
                _, _, space, fname = path.split("/", 3)
                hemi, surf = fname[:-len(".f32")].split("_", 1)
                if space not in ("fsaverage5", "fsaverage6") or hemi not in ("L", "R"):
                    return self._json({"error": "unknown template"}, 404)
                return self._send(convert.template_coords_bytes(space, surf, hemi))
            if path.startswith("/mesh/"):       # /mesh/<rel>.gii
                p = _safe(path[len("/mesh/"):-len(".gii")])
                return self._send(convert.mesh_bytes(p))
            if path.startswith("/vdata/"):      # /vdata/<rel>.mgh
                p = _safe(path[len("/vdata/"):-len(".mgh")])
                return self._send(convert.vdata_bytes(p, int(q.get("n", 0))))
            if path.startswith("/tpl/"):        # /tpl/<space>/<hemi>_<surf>.gii | _sulc.mgh
                _, _, space, fname = path.split("/", 3)
                hemi, rest = fname.split("_", 1)
                if space not in ("fsaverage5", "fsaverage6", "fsaverage") or hemi not in ("L", "R"):
                    return self._json({"error": "unknown template"}, 404)
                if rest == "sulc.mgh":
                    return self._send(convert.template_sulc_bytes(space, hemi))
                return self._send(convert.template_mesh_bytes(space, rest[:-4], hemi))
            return self._json({"error": "not found"}, 404)
        except PermissionError as e:
            return self._json({"error": str(e)}, 403)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            try:
                return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
            except Exception:  # noqa: BLE001
                pass

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        if u.path == "/api/root":
            p = Path(body.get("path", "")).expanduser()
            if not p.is_dir():
                return self._json({"error": f"Not a folder: {p}"}, 400)
            State.root = p.resolve()
            return self._json({"root": str(State.root), "name": State.root.name})
        return self._json({"error": "not found"}, 404)

    def _search(self, text: str) -> dict:
        text = text.lower().strip()
        if not text or State.root is None:
            return {"entries": []}
        out = []
        for f in catalog.walk(State.root, State.root, max_files=50000, max_depth=12):
            if text in f.name.lower():
                c = catalog.classify(f)
                if text in f.name.lower() or text in c["title"].lower():
                    out.append({"name": f.name, "path": _rel(f), "type": "file",
                                "size": f.stat().st_size, **c})
                if len(out) >= 300:
                    break
        return {"entries": out}


def make_server(host: str, port: int) -> ThreadingHTTPServer:
    ThreadingHTTPServer.daemon_threads = True
    return ThreadingHTTPServer((host, port), Handler)
