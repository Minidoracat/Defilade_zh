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


def _game(parent: Path, folder: str = "Defilade Demo") -> tuple[Path, Path]:
    game = parent / folder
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
    script = (ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")
    return subprocess.run(
        ["/bin/bash", "-c", script, "_", *args],
        input=stdin, capture_output=True, text=True, timeout=120,
        env={**os.environ, "HOME": str(tmp_path / "home"), **(env or {})},
    )


def _lang(game: Path) -> str:
    return next(ln for ln in (game / "defilade_zh" / "config.cfg").read_text(encoding="utf-8").splitlines() if ln.startswith("lang"))


def test_cached_launcher(tmp_path: Path, installer_site) -> None:
    base, files, hits = installer_site
    path = "/api/scripts/install.sh"
    game, _ = _game(tmp_path)
    pkg = _pkg(tmp_path / "local file.zip")

    def run(*args: str):
        return subprocess.run(
            ["/bin/bash", "-c", f'/bin/bash -c "$(curl -fsSL {base}/install.sh)" _ "$@"', "_", *args],
            env={**os.environ, "HOME": str(tmp_path / "home")}, input="L\n1\nQ\n",
            capture_output=True, text=True, timeout=30,
        )

    real = files[path]
    files[path] = 200, b"echo older\n# Defilade_zh install.sh EOF\n"
    first = run()
    assert first.returncode == 0 and "older" in first.stdout, first.stderr

    files[path] = real
    menu = run("--game-dir", str(game), "--zip", str(pkg))
    assert menu.returncode == 0 and "安裝來源：" in menu.stdout and pkg.name in menu.stdout and str(game) in menu.stdout, menu.stdout + menu.stderr
    assert hits[::2] == ["/install.sh"] * 2
    assert hits[1] != hits[3] and all(p.startswith(path + "?ref=main&t=") for p in hits[1::2]), hits

    for status, suffix in [(200, b""), (503, b"\n# Defilade_zh install.sh EOF")]:
        files[path] = status, b"echo ran-unexpectedly" + suffix
        bad = run()
        assert bad.returncode != 0 and "ran-unexpectedly" not in bad.stdout, bad.stdout + bad.stderr
        assert hits[-1].startswith(path + "?"), hits

    files["/scripts/install.sh"] = real
    for status in (403, 429):
        files[path] = status, b"rate limited"
        backup = run("--game-dir", str(game), "--zip", str(pkg))
        assert backup.returncode == 0 and pkg.name in backup.stdout, backup.stdout + backup.stderr
        assert hits[-1] == "/scripts/install.sh"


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
    assert cache.exists()  # --game-dir 看不到其他安裝，共用快取要保留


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


# down_then_ok／tampered_then_ok：第一個來源（鏡像）連不上或給錯的檔，要換下一個來源裝好
@pytest.mark.parametrize("case", ["ok", "tampered", "missing", "menu_missing", "down_then_ok", "tampered_then_ok"])
def test_download_latest_release_checks_sha256(tmp_path: Path, case: str) -> None:
    game, app = _game(tmp_path, "Defilade")
    version = "v9.9.9"
    zip_name = f"Defilade_zh-macos-{version}.zip"
    data = _pkg(tmp_path / zip_name, version).read_bytes()
    digest = hashlib.sha256(data + (b"x" if case == "tampered" else b"")).hexdigest()
    files = {
        "/r/tag/v9.9.9": b"release page",
        # 發布時兩個平台合成一份 SHA256SUMS.txt
        f"/r/download/{version}/SHA256SUMS.txt": f"{'0' * 64}  Defilade_zh-win64-{version}.zip\n{digest}  {zip_name}\n".encode(),
        "/b/tag/v9.9.9": b"release page",
        "/b/download/v9.9.9/SHA256SUMS.txt": f"{'0' * 64}  {zip_name}\n".encode(),
        f"/b/download/v9.9.9/{zip_name}": data,
    }
    if case not in ("missing", "menu_missing"):
        files[f"/r/download/{version}/{zip_name}"] = data

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self) -> None:
            self._reply(head=True)

        def do_GET(self) -> None:
            self._reply(head=False)

        def _reply(self, head: bool) -> None:
            if self.path in ("/r/latest", "/b/latest"):
                self.send_response(302)
                self.send_header("Location", self.path[:2] + "/tag/v9.9.9")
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
    good = f"http://127.0.0.1:{server.server_port}/r"
    first = {"down_then_ok": "http://127.0.0.1:9/b ", "tampered_then_ok": f"http://127.0.0.1:{server.server_port}/b "}.get(case, "")
    try:
        env = {"DEFILADE_ZH_RELEASES_URL": first + good}
        if case == "menu_missing":
            r = _run(tmp_path, "--game-dir", str(game), stdin="L\n1\n1\n2\n\nQ\n", env=env)
            last = r.stdout.rsplit("Defilade 中文化安裝工具", 1)[-1]
            assert r.returncode == 0 and "v9.9.9" in last and "[R]" in last and "[1]" not in last, r.stdout + r.stderr
            assert not (game / "defilade_zh").exists()
            return
        r = _run(tmp_path, "--game-dir", str(game), "--no-menu", env=env)
    finally:
        server.shutdown()
    installed = (app / "Contents" / "MacOS" / DYLIB).exists() or (game / "defilade_zh").exists()
    if case in ("ok", "down_then_ok", "tampered_then_ok"):
        assert r.returncode == 0, r.stdout + r.stderr
        assert (game / "defilade_zh" / "VERSION").read_text(encoding="utf-8").strip() == version
    else:
        assert r.returncode != 0 and not installed, r.stdout + r.stderr
    if case == "missing":
        # 404 要說這一版還沒有 macOS 安裝檔（訊息帶版本），不是叫人檢查網路
        assert "v9.9.9" in r.stderr, r.stdout + r.stderr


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
    assert r.returncode != 0 and str(app) in r.stdout, r.stdout + r.stderr
    assert sorted(p.name for p in game.iterdir()) == ["Defilade.app"]
    assert sorted(p.name for p in (app / "Contents" / "MacOS").iterdir()) == ["Defilade"]


def test_menu_versions_and_paths(tmp_path: Path) -> None:
    demo, demo_app, full, full_app = _steam_games(tmp_path)
    for game, app, version in ((full, full_app, "v0.9.9"), (demo, demo_app, "v0.10.0")):
        (app / "Contents/MacOS" / DYLIB).write_bytes(LOADER)
        mod = game / "defilade_zh"
        mod.mkdir()
        (mod / "bootstrap.gd").touch()
        (mod / "VERSION").write_text(version)
        (mod / "config.cfg").write_text('lang = "zh_TW"')

    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self) -> None:
            hits.append(self.path)
            if self.path == "/latest":
                self.send_response(302)
                self.send_header("Location", "/tag/v0.10.0")
            else:
                self.send_response(200 if self.path == "/tag/v0.10.0" else 404)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = {"DEFILADE_ZH_RELEASES_URL": f"http://127.0.0.1:{server.server_port}"}

        def menu(keys: str, *args: str) -> str:
            hits.clear()
            r = _run(tmp_path, *args, stdin=keys, env=env)
            assert r.returncode == 0, r.stdout + r.stderr
            return r.stdout

        try:
            out = menu("L\n1\nL\n2\nL\n3\nQ\n")
            assert hits == ["/latest", "/tag/v0.10.0"]
            assert "\x1b" not in out
            assert "Latest patch: v0.10.0" in out and "Installed v0.9.9  New version available" in out
            assert "補丁最新版：v0.10.0" in out and "补丁最新版：v0.10.0" in out
            assert "已安裝 v0.9.9  有新版" in out and "已安装 v0.10.0  已是最新版" in out
            assert "补丁语言：繁体中文" in out and str(full) not in out and str(demo) not in out

            other, _ = _game(demo.parent, "Defilade")
            (other.parents[1] / "appmanifest_5246700.acf").write_text('"installdir" "Defilade"\n')
            out = menu("Q\n")
            assert str(other) in out and str(full) in out and str(demo) not in out
            out = menu("L\n1\n1\nT\n2\nQ\n")
            assert "[1] 安裝中文化 v0.10.0" in out and "[1] 更新到 v0.10.0" in out
            assert hits.count("/latest") == 1 and "先選 [2] 再選 [4]" in out

            for version, label in (("v0.11.0", "本機版本較新"), ("v0.10.0-dev", "版本不明")):
                path = demo / "defilade_zh/VERSION"
                path.write_text(version)
                out = menu("L\n1\n1\n\nQ\n", "--target", "demo")
                assert label in out and "可能會降版" in out and "更新到" not in out
                assert hits.count("/latest") == 1 and path.read_text() == version

            out = menu("Q\n", "--zip", str(_pkg(tmp_path / "pkg.zip")))
            assert not hits and "pkg.zip" in out
            env["DEFILADE_ZH_RELEASES_URL"] += "/down"
            out = menu("L\n1\nR\nL\n2\n1\nQ\n", "--target", "demo")
            assert hits == ["/down/latest", "/down/latest"] and "[R] 重新查詢" in out
            last = out.rsplit("Defilade 汉化安装工具", 1)[-1]
            assert "[2] 切换补丁语言" in last and "[1]" not in last and "可用按键" in last
        finally:
            server.shutdown()


@pytest.mark.parametrize(("flags", "allowed"), [("0x2(adhoc)", True), ("0x0(none)", False)])
def test_installs_only_on_adhoc_signed_game(tmp_path: Path, flags: str, allowed: bool) -> None:
    # 正式版若改用 Developer ID 簽章或公證，加了檔案後系統會不會拒絕開啟還沒實測，先不裝。
    # 測試機做不出 Developer ID 簽章，所以換掉 PATH 上的 codesign
    game, app = _game(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "codesign").write_text(
        f"#!/bin/sh\necho 'CodeDirectory v=20500 size=1 flags={flags} hashes=1+0 location=embedded' >&2\n", encoding="utf-8")
    (bin_dir / "codesign").chmod(0o755)
    r = _run(tmp_path, "--game-dir", str(game), "--zip", str(_pkg(tmp_path / "pkg.zip")), "--no-menu",
             env={"PATH": f"{bin_dir}:{os.environ['PATH']}"})
    if allowed:
        assert r.returncode == 0, r.stdout + r.stderr
    else:
        assert r.returncode != 0 and str(app) in r.stdout, r.stdout + r.stderr
        assert sorted(p.name for p in game.iterdir()) == ["Defilade.app"]


def test_installs_from_unzipped_folder_and_uninstalls_after_game_layout_change(tmp_path: Path) -> None:
    game, app = _game(tmp_path)
    folder = tmp_path / "Defilade_zh-macos-v9.9.9"
    with zipfile.ZipFile(_pkg(tmp_path / "pkg.zip")) as zf:
        zf.extractall(folder)  # Safari 預設會把下載的 zip 自動解開成資料夾
    r = _run(tmp_path, "--game-dir", str(game), "--zip", str(folder), "--no-menu")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (app / "Contents" / "MacOS" / DYLIB).read_bytes() == LOADER
    # 遊戲改版把原版搬走時載入器找不到它，Steam 元件會壞：不能再裝，但一定要能移除
    (app / "Contents" / "Frameworks" / DYLIB).unlink()
    r = _run(tmp_path, "--game-dir", str(game), "--zip", str(folder), "--no-menu")
    assert r.returncode != 0, r.stdout + r.stderr
    r = _run(tmp_path, "--game-dir", str(game), "--uninstall")
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(p.name for p in game.iterdir()) == ["Defilade.app"]
    assert sorted(p.name for p in (app / "Contents" / "MacOS").iterdir()) == ["Defilade"]


def _steam_games(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    steam = tmp_path / "home" / "Library" / "Application Support" / "Steam"
    external = tmp_path / "External Drive" / "SteamLibrary"
    for lib, app_id, folder in ((steam, "5592220", "Defilade Demo"), (external, "5246700", "Defilade")):
        (lib / "steamapps" / "common").mkdir(parents=True)
        (lib / "steamapps" / f"appmanifest_{app_id}.acf").write_text(
            f'"AppState"\n{{\n\t"appid"\t\t"{app_id}"\n\t"installdir"\t\t"{folder}"\n}}\n', encoding="utf-8")
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{steam}"\n\t}}\n'
        f'\t"1"\n\t{{\n\t\t"path"\t\t"{external}"\n\t}}\n}}\n', encoding="utf-8")
    demo, demo_app = _game(steam / "steamapps" / "common")
    full, full_app = _game(external / "steamapps" / "common", "Defilade")
    return demo, demo_app, full, full_app


def test_demo_menu_skips_picker_when_home_is_a_symlink(tmp_path: Path) -> None:
    demo, _, full, _ = _steam_games(tmp_path)
    alias = tmp_path / "home alias"
    alias.symlink_to(tmp_path / "home", target_is_directory=True)
    r = _run(tmp_path, "--target", "demo", "--zip", str(_pkg(tmp_path / "pkg.zip")),
             stdin="1\n2\n\nQ\n", env={"HOME": str(alias)})
    assert r.returncode == 0 and "[T]" not in r.stdout, r.stdout + r.stderr
    assert _lang(demo) == 'lang = "zh_TW"' and not (full / "defilade_zh").exists()


def test_demo_release_skips_full_game_but_allows_removal(tmp_path: Path) -> None:
    demo, _, full, full_app = _steam_games(tmp_path)
    pkg = str(_pkg(tmp_path / "pkg.zip", "v0.2.5"))
    for target in (["--target", "full"], ["--game-dir", str(full)], ["--game-dir", str(full_app), "--target", "demo"]):
        r = _run(tmp_path, "--no-menu", "--zip", pkg, *target)
        assert r.returncode != 0 and "v0.2.5" in r.stdout
    r = _run(tmp_path, "--no-menu", "--zip", pkg)
    assert r.returncode == 0 and _lang(demo) == 'lang = "auto"'
    assert not (full / "defilade_zh").exists() and not (full_app / "Contents/MacOS" / DYLIB).exists()
    mod = full / "defilade_zh"
    mod.mkdir()
    (mod / "VERSION").write_text("v0.2.5", encoding="utf-8")
    r = _run(tmp_path, "--uninstall", "--target", "full")
    assert r.returncode == 0 and not mod.exists() and (demo / "defilade_zh").exists()


@pytest.mark.parametrize("version", ["v0.3.1", "v0.1.0-dev"])
def test_menu_selects_one_game_across_libraries(tmp_path: Path, version: str) -> None:
    demo, demo_app, full, full_app = _steam_games(tmp_path)
    pkg = str(_pkg(tmp_path / "pkg.zip", version))
    cache = tmp_path / "home/Library/Application Support/Godot/app_userdata/Defilade/defilade_zh"
    cache.mkdir(parents=True)
    (cache / "update_skip").write_bytes(b"v1")
    r = _run(tmp_path, "--zip", pkg, "--target", "demo", "--lang", "zh_CN")
    assert r.returncode == 0 and _lang(demo) == 'lang = "zh_CN"' and not (full / "defilade_zh").exists()
    r = _run(tmp_path, "--zip", pkg, stdin="L\n3\n2\nT\n1\n1\n0\n1\n2\n\n1\ny\n\n3\n\n\nT\n2\n2\n4\n\nQ\n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "[1] Full game" in r.stdout and "[2] Defilade Demo" in r.stdout and "No patch needed" in r.stdout
    assert "This could downgrade" in r.stdout
    assert f"Remove the patch and its settings from Full game  {full}" in r.stdout
    assert _lang(full) == 'lang = "zh_TW"' and _lang(demo) == 'lang = "en"'
    r = _run(tmp_path, "--zip", pkg, stdin="2\n3\ny\n\nQ\n")
    assert r.returncode == 0 and not (demo / "defilade_zh").exists()
    assert not (demo_app / "Contents/MacOS" / DYLIB).exists() and _lang(full) == 'lang = "zh_TW"'
    assert (cache / "update_skip").read_bytes() == b"v1"
    r = _run(tmp_path, "--target", "full", "--uninstall")
    assert r.returncode == 0 and not (full_app / "Contents/MacOS" / DYLIB).exists()
    assert not cache.exists()


def test_finds_games_in_every_steam_library_and_skips_ones_it_cannot_install(tmp_path: Path) -> None:
    demo, demo_app, full, full_app = _steam_games(tmp_path)
    (full_app / "Contents" / "MacOS" / DYLIB).write_bytes(b"other mod")
    r = _run(tmp_path, "--repo", "example/fork", "--zip", str(_pkg(tmp_path / "pkg.zip")), "--no-menu")
    # 正式版那一份不能裝（其他模組的檔案），試玩版照裝
    assert r.returncode == 0, r.stdout + r.stderr
    assert (demo_app / "Contents" / "MacOS" / DYLIB).read_bytes() == LOADER and (demo / "defilade_zh").is_dir()
    assert (full_app / "Contents" / "MacOS" / DYLIB).read_bytes() == b"other mod" and not (full / "defilade_zh").exists()
