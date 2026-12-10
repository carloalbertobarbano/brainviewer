"""Command line entry point: `fmri-viewer [FOLDER]`."""

from __future__ import annotations

import argparse
import socket
import threading
import webbrowser
from pathlib import Path

from .server import State, make_server


def _free_port(host: str, preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("No free port")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="fmri-viewer",
                                 description="View MRI / fMRI files (NIfTI, MGZ, GIfTI, FreeSurfer).")
    ap.add_argument("folder", nargs="?", help="Folder with your data (you can also choose it in the window).")
    ap.add_argument("--browser", action="store_true",
                    help="Open in your web browser instead of a standalone window.")
    ap.add_argument("--server-only", "--no-browser", dest="server_only", action="store_true",
                    help="Only start the local server; open the printed address yourself.")
    ap.add_argument("--port", type=int, default=8765, help="Port to use (default 8765, or any free one).")
    ap.add_argument("--debug", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.folder:
        root = Path(args.folder).expanduser()
        if not root.is_dir():
            ap.error(f"Not a folder: {root}")
        State.root = root.resolve()

    host = "127.0.0.1"
    port = _free_port(host, args.port)
    server = make_server(host, port)
    url = f"http://{host}:{port}/"

    if not (args.browser or args.server_only):
        try:
            from .window import run_window
        except Exception as e:  # noqa: BLE001  (no GUI toolkit available)
            print(f"  Could not open a window ({e}); using the browser instead.")
        else:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                run_window(url, debug=args.debug)  # returns when the window is closed
            finally:
                server.shutdown()
                server.server_close()
            return

    print(f"\n  fMRI viewer is running at {url}")
    if State.root:
        print(f"  Folder: {State.root}")
    print("  Keep this terminal open while you use the viewer. Press Ctrl+C to stop.\n", flush=True)
    if args.browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
