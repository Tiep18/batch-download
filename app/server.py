"""Localhost-only FastAPI launcher for Windows."""

from __future__ import annotations

import socket
import threading
import webbrowser
from pathlib import Path

import uvicorn

from app.api import create_app


def find_available_port(host: str = "127.0.0.1", start_port: int = 8765) -> int:
    """Find the first available TCP port on `host` starting from `start_port`."""
    if not 1 <= start_port <= 65535:
        raise ValueError(f"start_port phải nằm trong khoảng 1..65535 (nhận được {start_port}).")
    for port in range(start_port, 65536):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"Không tìm thấy port khả dụng từ {start_port} đến 65535 trên {host}.")


def main() -> None:
    """Create the FastAPI app, find an open localhost port, open the browser, and run uvicorn."""
    host = "127.0.0.1"
    port = find_available_port(host=host, start_port=8765)
    app = create_app(
        output_dir=Path("output"),
        secrets_dir=Path(".secrets"),
        frontend_dist_dir=Path("frontend/dist"),
    )
    url = f"http://{host}:{port}"
    timer = threading.Timer(1.0, webbrowser.open, args=(url,))
    timer.daemon = True
    timer.start()
    try:
        uvicorn.run(app, host=host, port=port)
    finally:
        timer.cancel()


if __name__ == "__main__":
    main()
