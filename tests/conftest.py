"""模擬 GitHub 兩種快取：Raw 忽略查詢字串，Contents API 依完整網址快取。"""
from __future__ import annotations

import http.server
import threading
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def no_launch_rule(tmp_path_factory, monkeypatch):
    """跑測試的電腦可能放了「不開遊戲」的設定，不讓它影響測試。"""
    import game_paths

    monkeypatch.setattr(game_paths, "LAUNCH_RULE", tmp_path_factory.getbasetemp() / "no-launch-rule.json")


@pytest.fixture
def installer_site():
    root = Path(__file__).resolve().parents[1]
    raw = b"https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main"
    api = b"https://api.github.com/repos/Minidoracat/Defilade_zh/contents"
    files = {}
    cache = {}
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/":  # Orca 會對新開的本機連接埠送 GET /，不是安裝腳本的請求
                hits.append(self.path)
            path = self.path.partition("?")[0]
            is_api = path.startswith("/api/")
            mime = "application/vnd.github.raw+json" if is_api else "text/plain"
            status, body = cache.setdefault(self.path if is_api else path, files.get(path, (404, b"")))
            if is_api and self.headers.get("Accept") != mime:
                status, body = 406, b""
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        for name in ("install.ps1", "install.sh"):
            if (root / name).is_file():
                entry = (root / name).read_bytes()
                assert raw in entry and api in entry
                files[f"/{name}"] = 200, entry.replace(raw, base.encode()).replace(api, (base + "/api").encode())
                files[f"/api/scripts/{name}"] = 200, (root / "scripts" / name).read_bytes()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield base, files, hits
        finally:
            server.shutdown()
