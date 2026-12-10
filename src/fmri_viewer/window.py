"""Standalone desktop window (pywebview) around the local viewer page."""

from __future__ import annotations

import base64
from pathlib import Path

import webview

from .server import State

try:  # pywebview >= 5
    FOLDER = webview.FileDialog.FOLDER
    SAVE = webview.FileDialog.SAVE
except AttributeError:  # older releases
    FOLDER = webview.FOLDER_DIALOG
    SAVE = webview.SAVE_DIALOG


class Api:
    """Functions the page can call as `window.pywebview.api.<name>()`."""

    def __init__(self, base_url: str):
        self._base = base_url

    def _win(self):
        return webview.windows[0]

    def choose_folder(self):
        start = str(State.root) if State.root else str(Path.home())
        res = self._win().create_file_dialog(FOLDER, directory=start)
        if not res:
            return None
        return res[0] if isinstance(res, (list, tuple)) else res

    def save_image(self, data_url: str):
        res = self._win().create_file_dialog(SAVE, directory=str(Path.home() / "Desktop"),
                                             save_filename="brain-viewer.png")
        if not res:
            return None
        path = res[0] if isinstance(res, (list, tuple)) else res
        if not path.lower().endswith(".png"):
            path += ".png"
        Path(path).write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
        return path

    def open_window(self, path: str, title: str = "Report"):
        webview.create_window(title, self._base + path.lstrip("/"), width=1100, height=850)


def run_window(url: str, debug: bool = False) -> None:
    webview.create_window("Brain Viewer", url, js_api=Api(url), width=1440, height=900,
                          min_size=(1000, 650), background_color="#f6f7f9")
    webview.start(debug=debug)
