#!/usr/bin/env python3
"""
Soundmark launcher — one command to start the whole app.

    python run.py            # start server + open in your browser
    python run.py --window   # start server + open a native desktop window
    python run.py --no-open  # just run the server (open the URL yourself)
    python run.py --port N   # force a specific port

Everything is local: a Flask server bound to 127.0.0.1 and a SQLite database
in your per-user data folder. No internet connection is used at any point.
"""

from __future__ import annotations

import socket
import sys
import threading
import time
import traceback
import webbrowser

HOST = "127.0.0.1"
PREFERRED_PORT = 5001

BANNER = r"""
   ____                       _                       _
  / ___|  ___  _   _ _ __   __| |_ __ ___   __ _ _ __| | __
  \___ \ / _ \| | | | '_ \ / _` | '_ ` _ \ / _` | '__| |/ /
   ___) | (_) | |_| | | | | (_| | | | | | | (_| | |  |   <
  |____/ \___/ \__,_|_| |_|\__,_|_| |_| |_|\__,_|_|  |_|\_\

  On-device audio fingerprinting · nothing leaves your computer
"""

# Set by the server thread if app.run() raises (e.g. import or bind error).
_server_error: dict[str, str] = {}


def _pick_port(preferred: int) -> int:
    """Return a bindable port: try the preferred one, then sensible fallbacks,
    then let the OS hand us any free port. macOS often occupies 5000/5001."""
    for candidate in (preferred, 5002, 5050, 8000, 8080, 0):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((HOST, candidate))
            port = s.getsockname()[1]
            return port
        except OSError:
            continue
        finally:
            s.close()
    return preferred


def _wait_for_server(port: int, timeout: float = 20.0) -> bool:
    """Block until the server accepts connections, it errors, or we time out."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _server_error:
            return False
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            if s.connect_ex((HOST, port)) == 0:
                return True
        time.sleep(0.2)
    return False


def _serve(port: int) -> None:
    # Imported here so --help etc. don't pay the heavy import cost.
    try:
        from app import app
        app.run(host=HOST, port=port, debug=False, use_reloader=False,
                threaded=True)
    except Exception:
        _server_error["tb"] = traceback.format_exc()


def _arg_port(args: list[str]) -> int | None:
    if "--port" in args:
        try:
            return int(args[args.index("--port") + 1])
        except (IndexError, ValueError):
            print("  (ignoring malformed --port; auto-selecting instead)")
    return None


def main() -> None:
    argv = sys.argv[1:]
    args = set(argv)
    print(BANNER)

    if {"-h", "--help"} & args:
        print(__doc__)
        return

    port = _arg_port(argv) or _pick_port(PREFERRED_PORT)
    url = f"http://{HOST}:{port}"

    t = threading.Thread(target=_serve, args=(port,), daemon=True)
    t.start()

    if not _wait_for_server(port):
        print("! The local server failed to start.\n")
        if _server_error.get("tb"):
            print(_server_error["tb"])
        else:
            print("  No error was reported — it may just be slow. Try again, or\n"
                  "  run `python app.py` directly to see detailed output.")
        return

    print(f"  ✓ Ready at {url}\n  Press Ctrl+C to stop.\n")

    if "--no-open" in args:
        print(f"  Open {url} in your browser.\n")
    elif "--window" in args:
        try:
            import webview  # pip install pywebview
            webview.create_window("Soundmark", url, width=520, height=860,
                                  min_size=(420, 640))
            webview.start()
            return  # window closed -> exit
        except ImportError:
            print("  (pywebview not installed — opening in your browser instead.)")
            print("   Install it for a native window:  pip install pywebview\n")
            webbrowser.open(url)
    else:
        webbrowser.open(url)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n  Stopped.")


if __name__ == "__main__":
    main()
