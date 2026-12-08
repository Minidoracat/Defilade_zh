"""install.sh（macOS 安裝工具）的情境測試：照 /bin/bash -c "$(curl ...)" 的方式執行。

只在 macOS 跑（CI 的 build-mac 工作）：要用 macOS 內建的 bash 3.2、codesign、pgrep。
"""
from __future__ import annotations

import hashlib
import http.server
import os
import shutil
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="install.sh 只在 macOS 執行")

ROOT = Path(__file__).resolve().parent.parent
DYLIB = "libgodotsteam.macos.template_release.universal.dylib"
LOADER = b"\xcf\xfa\xed\xfe defilade_zh_loader_version"


def _game(tmp_path: Path) -> tuple[Path, Path]:
    game = tmp_path / "Defilade Demo"
    app = game / "Defilade.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Frameworks").mkdir()
    (app / "Contents" / "MacOS" / "Defilade").write_bytes(b"game")
    (app / "Contents" / "Frameworks" / DYLIB).write_bytes(b"original")
    return game, app


def _pkg(path: Path, version: str = "v9.9.9") -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(DYLIB, LOADER)
        zf.writestr("defilade_zh/bootstrap.gd", "")
        zf.writestr("defilade_zh/VERSION", version + "\n")
        zf.writestr("defilade_zh/config.cfg", (ROOT / "mod" / "defilade_zh" / "config.cfg").read_text(encoding="utf-8"))
        zf.writestr("INSTALL.txt", "")
    return path


def _run(tmp_path: Path, *args: str, stdin: str = "", env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    script = (ROOT / "install.sh").read_text(encoding="utf-8")
    return subprocess.run(
        ["/bin/bash", "-c", script, "_", *args],
        input=stdin, capture_output=True, text=True, timeout=120,
        env={**os.environ, "HOME": str(tmp_path / "home"), **(env or {})},
    )


def _lang(game: Path) -> str:
    return next(ln for ln in (game / "defilade_zh" / "config.cfg").read_text(encoding="utf-8").splitlines() if ln.startswith("lang"))


def test_install_update_keeps_lang_refuses_foreign_and_uninstall_cleans(tmp_path: Path) -> None:
    game, app = _game(tmp_path)
    pkg = _pkg(tmp_path / "pkg.zip")
    lib = app / "Contents" / "MacOS" / DYLIB
    cache = tmp_path / "home" / "Library" / "Application Support" / "Godot" / "app_userdata" / "Defilade" / "defilade_zh"
    cache.mkdir(parents=True)

    r = _run(tmp_path, "--game-dir", str(game), "--zip", str(pkg), "--lang", "zh_CN")
    assert r.returncode == 0, r.stdout + r.stderr
    assert lib.read_bytes() == LOADER and _lang(game) == 'lang = "zh_CN"'
    first_inode = lib.stat().st_ino

    r = _run(tmp_path, "--game-dir", str(app), "--zip", str(pkg), "--no-menu")
    assert r.returncode == 0, r.stdout + r.stderr
    assert _lang(game) == 'lang = "zh_CN"'
    # 換新檔不原地覆寫：Apple Silicon 記住的舊簽章對不上新內容，遊戲會被系統結束
    assert lib.stat().st_ino != first_inode

    lib.write_bytes(b"other mod")
    r = _run(tmp_path, "--game-dir", str(game), "--zip", str(pkg), "--no-menu")
    assert r.returncode != 0 and lib.read_bytes() == b"other mod", r.stdout + r.stderr

    lib.write_bytes(LOADER)
    r = _run(tmp_path, "--game-dir", str(game), "--uninstall")
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(p.name for p in game.iterdir()) == ["Defilade.app"]
    assert sorted(p.name for p in (app / "Contents" / "MacOS").iterdir()) == ["Defilade"]
    assert (app / "Contents" / "Frameworks" / DYLIB).read_bytes() == b"original"
    assert not cache.exists()


def test_menu_removes_leftovers(tmp_path: Path) -> None:
    # 只剩 defilade_zh/（載入器被刪掉）時偵測不到已安裝，選單仍要能用 [3] 清掉殘留
    game, app = _game(tmp_path)
    (game / "defilade_zh").mkdir()
    (game / "defilade_zh" / "bootstrap.gd").write_text("", encoding="utf-8")
    r = _run(tmp_path, "--game-dir", str(game), "--zip", str(_pkg(tmp_path / "pkg.zip")), stdin="3\ny\n\nQ\n")
    assert "[3]" in r.stdout, r.stdout + r.stderr
    assert sorted(p.name for p in game.iterdir()) == ["Defilade.app"], r.stdout + r.stderr


def test_menu_without_input_explains_usage(tmp_path: Path) -> None:
    # curl ... | bash 的 stdin 是腳本本身，讀到結尾要說明正確用法，不能卡住或亂選
    game, _ = _game(tmp_path)
    r = _run(tmp_path, "--game-dir", str(game), "--zip", str(_pkg(tmp_path / "pkg.zip")))
    assert r.returncode != 0 and "/bin/bash -c" in r.stderr, r.stdout + r.stderr
    assert sorted(p.name for p in game.iterdir()) == ["Defilade.app"]


@pytest.mark.parametrize("tampered", [False, True])
def test_download_latest_release_checks_sha256(tmp_path: Path, tampered: bool) -> None:
    game, app = _game(tmp_path)
    zip_name = "Defilade_zh-macos-v9.9.9.zip"
    data = _pkg(tmp_path / zip_name).read_bytes()
    digest = hashlib.sha256(data + (b"x" if tampered else b"")).hexdigest()
    files = {
        "/r/tag/v9.9.9": b"release page",
        f"/r/download/v9.9.9/{zip_name}": data,
        # 發布時兩個平台合成一份 SHA256SUMS.txt
        "/r/download/v9.9.9/SHA256SUMS.txt": f"{'0' * 64}  Defilade_zh-win64-v9.9.9.zip\n{digest}  {zip_name}\n".encode(),
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self) -> None:
            self._reply(head=True)

        def do_GET(self) -> None:
            self._reply(head=False)

        def _reply(self, head: bool) -> None:
            if self.path == "/r/latest":
                self.send_response(302)
                self.send_header("Location", "/r/tag/v9.9.9")
                self.end_headers()
                return
            body = files.get(self.path)
            self.send_response(200 if body is not None else 404)
            self.send_header("Content-Length", str(len(body or b"")))
            self.end_headers()
            if body and not head:
                self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        r = _run(tmp_path, "--game-dir", str(game), "--no-menu",
                 env={"DEFILADE_ZH_RELEASES_URL": f"http://127.0.0.1:{server.server_port}/r"})
    finally:
        server.shutdown()
    installed = (app / "Contents" / "MacOS" / DYLIB).exists() or (game / "defilade_zh").exists()
    if tampered:
        assert r.returncode != 0 and not installed, r.stdout + r.stderr
    else:
        assert r.returncode == 0, r.stdout + r.stderr
        assert (game / "defilade_zh" / "VERSION").read_text(encoding="utf-8").strip() == "v9.9.9"


def test_refuses_game_with_library_validation(tmp_path: Path) -> None:
    # 遊戲改用 Hardened Runtime 時 ad-hoc 簽章的載入器載不進去，連 Steam 元件都會失敗，所以不能裝
    game, app = _game(tmp_path)
    exe = app / "Contents" / "MacOS" / "Defilade"
    original = app / "Contents" / "Frameworks" / DYLIB
    original.unlink()  # 假的原版不是 Mach-O，簽章時會被當成沒簽的子元件；簽好再放回
    shutil.copyfile("/usr/bin/true", exe)  # copy2 會連系統檔的 restricted 旗標一起複製而失敗
    exe.chmod(0o755)
    (app / "Contents" / "Info.plist").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>'
        "<key>CFBundleExecutable</key><string>Defilade</string>"
        "<key>CFBundleIdentifier</key><string>test.defilade</string></dict></plist>",
        encoding="utf-8",
    )
    subprocess.run(["codesign", "--force", "--sign", "-", "-o", "runtime", str(app)], check=True, capture_output=True)
    original.write_bytes(b"original")
    r = _run(tmp_path, "--game-dir", str(game), "--zip", str(_pkg(tmp_path / "pkg.zip")), "--no-menu")
    assert r.returncode != 0 and str(app) in r.stderr, r.stdout + r.stderr
    assert sorted(p.name for p in game.iterdir()) == ["Defilade.app"]
    assert sorted(p.name for p in (app / "Contents" / "MacOS").iterdir()) == ["Defilade"]
