"""本機遊戲更新分析：Steam 更新完後傾印、反編譯、抽取，和基準比對，判斷要補譯還是要改程式，結果交給 game-watch workflow 開 issue。

排程（Windows 工作排程每 15 分鐘）：.venv\\Scripts\\pythonw.exe scripts\\game_watch.py tick
手動：uv run scripts/game_watch.py run --target demo [--force] [--no-post]
每個 build 的結果放 temp/watch/<appid>/<buildid>/（傾印、反編譯、pot、facts.json、report.md，只留本機）。
基準是 data/game_builds.json 記的 build：裝的正好是那一版時安靜分析一次存成基準，不發 issue。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import polib
import zstandard

import build
import dump
import extract
import gdc_const
from game_paths import GameInstall, find_game_installs
from steam_watch import MAX_BODY, is_newer, load_builds

ROOT = Path(__file__).resolve().parent.parent
WATCH = ROOT / "temp" / "watch"
GDRE = Path(os.environ.get("GDRE_TOOLS", str(ROOT / "tools" / "gdre" / "gdre_tools.exe")))
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GDC_ERRORS = (ValueError, struct.error, zstandard.ZstdError)  # 壞掉或格式變了的 .gdc 會丟的例外
# 改用這些 API 畫字時，要另找切字前的顯示點。
TEXT_APIS = ("draw_char", "draw_char_outline", "add_string", "shaped_text_add_string")
# 模組讀的遊戲變數：改名或刪掉時不會報錯。font_patch.gd 讀不到時介面退回系統字型、macOS 的 FPV OSD 中文變方框；credit.gd 讀不到時主選單不顯示中文化署名與新版提示（update.gd 跟著 credit.gd 掛）
GAME_VARS = {
    "scripts/ui/menu_style.gdc": ("_fonts",),
    "scripts/weapons/fpv_pilot.gdc": ("current", "_font"),
    "scripts/ui/tester_menu.gdc": ("TesterMenu", "_mark", "_main_page"),
}
MAX_TRIES = 3
KEEP_LATEST = 2


@dataclass
class Check:
    name: str
    ok: bool | None  # None：略過（缺基準）
    detail: str
    items: list[str] = field(default_factory=list)


class AnalysisError(RuntimeError):
    def __init__(self, stage: str, msg: str) -> None:
        super().__init__(f"{stage}：{msg}")
        self.stage, self.msg = stage, msg


def log(msg: str) -> None:
    WATCH.mkdir(parents=True, exist_ok=True)
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    with (WATCH / "watch.log").open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    print(line)  # pythonw 沒有 stdout，print 會直接略過


def read_manifest(text: str) -> tuple[str, bool]:
    """appmanifest_<appid>.acf → (buildid, 已裝好)。StateFlags 4 才是更新完成；更新中會是 6、1026 之類。"""
    bid = re.search(r'"buildid"\s+"(\d+)"', text)
    flags = re.search(r'"StateFlags"\s+"(\d+)"', text)
    return (bid.group(1) if bid else ""), bool(flags and flags.group(1) == "4")


def manifest_of(inst: GameInstall) -> Path:
    return inst.path.parent.parent / f"appmanifest_{inst.app_id}.acf"


def game_running() -> bool:
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq Defilade.exe", "/NH"],
        capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW,
    ).stdout
    return "defilade.exe" in out.lower()


def engine_version(log_text: str) -> str | None:
    """傾印 log 第一行 "Godot Engine v4.7.1.stable.defilade…" → "4.7.1-stable"（和 build.GODOT_TAG 同格式）。"""
    m = re.search(r"Godot Engine v(\d+(?:\.\d+)+)\.([a-z]+\d*)", log_text)
    return f"{m.group(1)}-{m.group(2)}" if m else None


def parse_selfcheck(log_text: str) -> tuple[int, int, list[str]] | None:
    """修補器的掛載後自檢 → (檢查檔數, 失敗數, 失敗清單)；log 沒有自檢那行回 None。"""
    m = re.search(r"\[Defilade_zh\] 腳本自檢 (\d+) 檔，失敗 (\d+)", log_text)
    if not m:
        return None
    bad = re.search(r"修補後無法編譯，下次開機改用原版: ([^\r\n]+)", log_text)
    return int(m.group(1)), int(m.group(2)), [s.strip() for s in bad.group(1).split(",")] if bad else []


def run_selfcheck(game_dir: Path, work: Path) -> dict:
    """掛上中文化 headless 開機一次，讀自檢結果。user:// 改到 work/appdata，不碰玩家自己的快取與設定。"""
    appdata = work / "appdata"
    shutil.rmtree(appdata, ignore_errors=True)
    appdata.mkdir(parents=True)
    log_file = work / "selfcheck.log"
    log_file.unlink(missing_ok=True)
    env = os.environ | {
        "DEFILADE_ZH_MODE": "selfcheck",  # 載入器看到有設模式就強制啟用；bootstrap 不認得這個模式，照一般流程跑
        "DEFILADE_ZH_LANG": "zh_TW",
        "APPDATA": str(appdata),
        "LOCALAPPDATA": str(appdata),
        "DEFILADE_ZH_LOADER_LOG": str(work / "selfcheck_loader.log"),
    }
    with dump.mod_in_game(game_dir) as installed:
        mod = game_dir / "defilade_zh"
        if installed:
            bundle = json.loads((mod / "messages_zh_TW.json").read_text(encoding="utf-8"))
            ver = mod / "VERSION"
            target = f"已安裝的 {ver.read_text(encoding='utf-8').strip()}" if ver.exists() else "已安裝的版本"
        else:
            target = "repo 工作目錄的版本"
            bundle, pats = build.compile_lang_bundle(ROOT, "zh_TW")
            (mod / "messages_zh_TW.json").write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
            (mod / "patterns_zh_TW.json").write_text(json.dumps(pats, ensure_ascii=False), encoding="utf-8")
        try:
            subprocess.run(
                [str(game_dir / "Defilade.exe"), "--headless", "--quit-after", "300", "--log-file", str(log_file)],
                cwd=str(game_dir), env=env, timeout=180, check=False,
            )
        except subprocess.TimeoutExpired as e:
            raise RuntimeError("自檢開機超過 180 秒沒有結束") from e
        finally:
            shutil.rmtree(appdata, ignore_errors=True)  # 只有疊加包快取，用完就刪
    text = log_file.read_text(encoding="utf-8", errors="replace") if log_file.exists() else ""
    return {"target": target, "files": bundle["sinks"]["files"], "result": parse_selfcheck(text)}


def gdc_facts(dump_dir: Path, hooks: dict[str, list], others: list[Path] = (), file_calls: dict[str, dict] | None = None) -> dict:
    """整包 .gdc 的雜湊、讀不懂的檔、含 split(" ") 的函式、用到的其他文字繪製 API、切字掛鉤與逐檔呼叫的檔不見與對不上、模組讀的遊戲變數不見。
    others 是另一版的傾印：sinks.json 兩版共用，只在另一版才有的檔不算不見。"""
    hashes: dict[str, str] = {}
    parse_fail: list[str] = []
    split_funcs: list[str] = []
    text_apis: list[str] = []
    game_vars: list[str] = []
    patchable: list[str] = []
    for p in sorted(dump_dir.rglob("*.gdc")):
        rel = p.relative_to(dump_dir).as_posix()
        raw = p.read_bytes()
        hashes[rel] = hashlib.sha256(raw).hexdigest()
        try:
            g = gdc_const.parse_gdc(raw)
        except GDC_ERRORS:
            parse_fail.append(rel)
            continue
        split_funcs += [f"{rel}:{fn}" for fn in gdc_const.split_space_funcs(g)]
        text_apis += [f"{rel}:{n}" for n in TEXT_APIS if n in g.ids]
        required = GAME_VARS.get(rel, ())
        if rel == "scripts/ui/language.gdc":  # 試玩版沒有原生語言選單
            required = ("current", "use")
        game_vars += [f"{rel}: 找不到 {n}" for n in required if n not in g.ids]
        calls = gdc_const.SINK_CALLS
        if rel in hooks or rel in (file_calls or {}) or (any(n in g.ids for n in calls) and gdc_const.find_call_spans(g, calls)):
            patchable.append(rel)
    game_vars += [
        f"{rel}: 檔案不見了" for rel in GAME_VARS
        if rel not in hashes and not any((o / rel).exists() for o in others)
    ]
    hook_missing: list[str] = []
    hook_skips: list[str] = []
    file_calls = file_calls or {}
    for rel in sorted(set(hooks) | set(file_calls)):
        p = dump_dir / rel
        if not p.exists():
            if not any((o / rel).exists() for o in others):
                hook_missing.append(rel)
            continue
        try:
            g = gdc_const.parse_gdc(p.read_bytes())
            _, skipped = gdc_const.find_hook_points(g, [tuple(h) for h in hooks.get(rel, [])])
        except GDC_ERRORS:
            continue  # 讀不懂的檔已列在 parse_fail
        hook_skips += [f"{rel}: {s}" for s in skipped]
        hook_skips += [f"{rel}: 找不到 {n}() 的文字引數" for n, k in file_calls.get(rel, {}).items() if not gdc_const.find_call_spans(g, {n: k})]
    return {
        "hashes": hashes, "parse_fail": parse_fail, "split_funcs": split_funcs,
        "patchable": patchable,
        "text_apis": text_apis, "hook_missing": hook_missing, "hook_skips": hook_skips, "game_vars": game_vars,
    }


def _pot_keys(pot: polib.POFile) -> set[tuple[str, str]]:
    return {(e.msgctxt or "", e.msgid) for e in pot if not e.obsolete}


def _unknown_rows(audit: Path) -> set[tuple[str, str]]:
    if not audit.exists():
        return set()
    rows = (ln.split("\t") for ln in audit.read_text(encoding="utf-8").splitlines()[1:])
    return {(r[0], r[3]) for r in rows if len(r) >= 4 and r[1] == "unknown"}


def _out_of_scope(rel_gdc: str) -> bool:
    rel = rel_gdc[:-1]  # .gdc → .gd
    return not (
        rel.startswith("scripts/ui/") or rel in extract.NON_UI_PLAYER_FILES
        or rel in extract.DISPLAY_FUNCS or rel in extract.EXCLUDED_FILES
    )


def text_checks(
    repo_pot: polib.POFile, new_pot: polib.POFile, new_audit: Path, new_dump: Path,
    new_facts: dict, base: Path | None, complete: bool,
) -> tuple[list[Check], list[str]]:
    """回傳 (檢查結果, 新增原文全文)。全文只寫進本機 report.md，公開的 issue 只列各來源檔的條數。"""
    repo_keys, new_keys = _pot_keys(repo_pot), _pot_keys(new_pot)
    added = new_keys - repo_keys
    by_file: Counter[str] = Counter()
    added_text: list[str] = []
    for e in new_pot:
        if (e.msgctxt or "", e.msgid) in added:
            by_file[e.occurrences[0][0] if e.occurrences else "（不明）"] += 1
            added_text.append(f"[{e.msgctxt}] {e.msgid!r}")
    checks = [Check("新增原文", not added, f"{len(added)} 條", [f"{f}：{n} 條" for f, n in by_file.most_common()])]

    base_unknown = _unknown_rows(base / "audit.tsv") if base else set()
    new_unknown = sorted(_unknown_rows(new_audit) - base_unknown)
    unk_files = Counter(f for f, _ in new_unknown)
    checks.append(Check("新的待分類字串", not new_unknown, f"{len(new_unknown)} 條（extract 分不出是不是顯示文字）",
                        [f"{f}：{n} 條" for f, n in unk_files.most_common()]))

    if base:
        base_hashes = json.loads((base / "facts.json").read_text(encoding="utf-8"))["hashes"]
        known = {mid for _, mid in new_keys}
        scope: list[str] = []
        for rel in sorted(set(new_facts["hashes"]) - set(base_hashes)):
            if rel in new_facts["parse_fail"] or not _out_of_scope(rel):
                continue
            shown = [
                s for s in gdc_const.extract_string_constants((new_dump / rel).read_bytes())
                if not extract.should_skip_literal(s) and extract.looks_displayed(s)
                and s not in known and s.upper() not in known
            ]
            if shown:
                scope.append(f"{rel}：{len(shown)} 個像顯示文字的字串")
        checks.append(Check("抽取範圍外的新檔", not scope, f"{len(scope)} 個新檔", scope))
    else:
        checks.append(Check("抽取範圍外的新檔", None, "略過：沒有基準傾印"))

    if complete:
        removed = len(repo_keys - new_keys)
        checks.append(Check("移除的原文（參考）", True, f"{removed} 條：發版前 extract 會標成過時，不需要另外處理"))
    else:
        checks.append(Check("移除的原文（參考）", None, "略過：另一版沒有基準，比不出來"))
    return checks, added_text


def _source_counts(pot: polib.POFile) -> Counter[str]:
    # occurrence 是「路徑:行號」或「路徑:鍵名」（units.json:tos），polib 只拆得掉數字行號
    return Counter(f.split(":")[0] for e in pot if not e.obsolete for f, _ in e.occurrences)


def lost_sources(repo_pot: polib.POFile, new_pot: polib.POFile, dump_dir: Path) -> list[str]:
    """repo 的 pot 有原文、這版檔案也還在，卻一條都抽不到的來源檔。
    資料檔格式一變，extract 的解析會靜默回空，玩家端也會靜默變回英文，其他檢查都看不出來。"""
    new = _source_counts(new_pot)
    return sorted(
        f for f in _source_counts(repo_pot)
        if not new[f] and (dump_dir / (f + "c" if f.endswith(".gd") else f)).exists()
    )


def code_checks(
    repo_sinks: dict, new_sinks: dict, new_facts: dict, base_facts: dict | None,
    engine: str | None, selfcheck: dict, lost: list[str], complete: bool,
) -> list[Check]:
    # 另一版沒有基準傾印時，只在另一版才有的修補檔看起來像「不見了」「少了」，不能算
    hooks_bad = ([f"{r}: 檔案不見了" for r in new_facts["hook_missing"]] if complete else []) + new_facts["hook_skips"]
    checks = [
        Check("遊戲引擎版本", engine == build.GODOT_TAG,
              f"遊戲 {engine or '（log 裡找不到）'}，中文斷行資料對應 {build.GODOT_TAG}"),
        Check(".gdc 格式", not new_facts["parse_fail"],
              f"{len(new_facts['parse_fail'])}／{len(new_facts['hashes'])} 個讀不懂（位元組碼格式可能變了）",
              new_facts["parse_fail"]),
        Check("切字函式掛鉤", not hooks_bad, f"{len(hooks_bad)} 個對不上", hooks_bad),
        Check("模組讀的遊戲變數", not new_facts["game_vars"],
              f"{len(new_facts['game_vars'])} 個對不上（介面中文退回系統字型，macOS 的 FPV 中文變方框，主選單不顯示中文化署名）",
              new_facts["game_vars"]),
    ]
    repo_files, new_files = set(repo_sinks["files"]), set(new_sinks["files"])
    gone = sorted(repo_files - new_files) if complete else []
    diff = [f"+ {f}" for f in sorted(new_files - repo_files)] + [f"− {f}" for f in gone]
    checks.append(Check("要修補的檔案清單", not diff,
                        f"多 {len(new_files - repo_files)}、少 {len(gone)}（多的是新的自繪介面）", diff))
    checks.append(Check("抽不到原文的來源檔", not lost,
                        f"{len(lost)} 個（檔案還在卻一條原文都抽不到：格式可能變了）", lost))
    if base_facts:
        hooked = {f"{rel}:{h[0]}" for rel, hs in repo_sinks["hooks"].items() for h in hs}
        new_split = sorted(set(new_facts["split_funcs"]) - set(base_facts["split_funcs"]) - hooked)
        checks.append(Check("新的自繪換行函式", not new_split,
                            f"{len(new_split)} 個新出現的 split(\" \") 函式，可能要掛切字", new_split))
    else:
        checks.append(Check("新的自繪換行函式", None, "略過：沒有基準傾印"))
    base_apis = set(base_facts["text_apis"]) if base_facts else set()
    new_apis = sorted(set(new_facts["text_apis"]) - base_apis)
    checks.append(Check("修補器沒處理的文字繪製 API", not new_apis, f"{len(new_apis)} 處", new_apis))
    res = selfcheck["result"]
    if res is None:
        checks.append(Check("掛上中文化後的自檢", False, f"{selfcheck['target']}：log 沒有自檢結果（掛載或開機出錯）"))
    else:
        n, m, bad = res
        expected = len(set(selfcheck["files"]).intersection(new_facts["patchable"]))
        checks.append(Check("掛上中文化後的自檢", m == 0 and n >= expected,
                            f"{selfcheck['target']}：檢查 {n} 檔，預期至少 {expected} 檔，失敗 {m}", bad))
    return checks


def _table(checks: list[Check]) -> str:
    rows = ["| 檢查 | 結果 | 說明 |", "|---|---|---|"]
    for c in checks:
        mark = "略過" if c.ok is None else ("✅" if c.ok else "❌")
        rows.append(f"| {c.name} | {mark} | {c.detail} |")
    for c in checks:
        if c.ok is False and c.items:
            shown = "\n".join(f"- `{x}`" for x in c.items[:150])
            more = f"\n- …另外 {len(c.items) - 150} 項" if len(c.items) > 150 else ""
            rows.append(f"\n<details><summary>{c.name}明細（{len(c.items)} 項）</summary>\n\n{shown}{more}\n\n</details>")
    return "\n".join(rows)


def _clip(body: str) -> str:
    if len(body) <= MAX_BODY:
        return body
    return body[: MAX_BODY - 80] + "\n\n…（太長，截斷；完整內容在維護者本機的 report.md）"


def render(
    name: str, appid: str, buildid: str, base_label: str, engine: str | None,
    text: list[Check], code: list[Check], changed_sinks: list[str], extract_cmd: str, complete: bool,
) -> dict:
    head = f"比對基準：{base_label}；新版：{name} build {buildid}。"
    text_md = None
    if any(c.ok is False for c in text):
        text_md = _clip("\n".join([
            head + "數字相對 repo 目前的 pot，會累計；同一個遊戲較舊的補譯 issue 可以一起關。",
            *([] if complete else [
                "",
                "> ⚠ 另一版沒有基準傾印：下面的 extract 指令只含這一版，照跑會把另一版獨有的原文標成過時。"
                "先在有另一版的電腦跑 `game_watch.py run` 補傾印，再把兩組 `--dump-dir`／`--decompiled-dir` 一起帶上。",
            ]),
            "",
            _table(text),
            "",
            "### 處理步驟",
            "1. 直接用這次的傾印與反編譯抽取（在維護者電腦上）：",
            f"   ```\n   {extract_cmd}\n   ```",
            "2. 有「新的待分類字串」或「抽取範圍外的新檔」時，先補 `scripts/extract.py` 的分類規則再抽一次。",
            "3. `translate_batch.py export` → 三模型各自翻譯 → `diff` → 在 diff 檔裁定 → `merge` → `verify.py`、`pytest`、`build.py` → 實機巡檢。",
            "4. 發版的 commit 一併把 `data/game_builds.json` 的 buildid 改成這一版。",
        ]))
    code_md = None
    if any(c.ok is False for c in code):
        ref = ""
        if changed_sinks:
            ref = (f"\n<details><summary>參考：內容有變動的修補檔（{len(changed_sinks)}）</summary>\n\n"
                   + "\n".join(f"- `{f}`" for f in changed_sinks) + "\n\n</details>\n")
        code_md = _clip("\n".join([
            head,
            "",
            _table(code),
            ref,
            "### 處理方式",
            "- 遊戲引擎版本：改 `scripts/build.py` 的 `GODOT_TAG` 與 ICU 資料雜湊、`scripts/extract.py` 的 `BYTECODE`，確認 gdre_tools 支援新版。",
            "- .gdc 格式、切字函式掛鉤、逐檔呼叫（`file_calls`）、修補清單、自繪換行函式：改 `data/sinks.json`；動到修補演算法時 `scripts/gdc_const.py` 與 "
            "`mod/defilade_zh/patcher.gd` 要同步，並把 `PATCH_FORMAT` 加一。",
            "- 文字繪製 API：單行及多行的繪製、量測見 `data/sinks.json` 的 `calls`；新增時同步 `SINK_CALLS`。",
            "- 抽不到原文的來源檔：資料檔（電台、教學、書、名單）或腳本的格式變了，改 `scripts/extract.py` 對應的解析，否則玩家會看到英文。",
            "- 模組讀的遊戲變數：在新版反編譯碼找出改名後的變數，改 `mod/defilade_zh/font_patch.gd`（字型）或 `mod/defilade_zh/credit.gd`（主選單署名與新版提示）與 `scripts/game_watch.py` 的 `GAME_VARS`。",
            "- 自檢失敗：玩家端這些檔已自動退回原版（顯示英文），修好後發新版。",
            "- 發版的 commit 一併把 `data/game_builds.json` 的 buildid 改成這一版。",
        ]))
    n_text = sum(c.ok is not None for c in text)
    n_code = sum(c.ok is not None for c in code)
    summary = (f"本機分析完成（基準：{base_label}；遊戲引擎 {engine or '不明'}）。"
               f"文本 {n_text} 項、程式 {n_code} 項檢查。")
    return {"appid": appid, "buildid": buildid, "summary": summary, "text": text_md, "code": code_md}


def failure_report(appid: str, buildid: str, stage: str, msg: str, tries: int) -> dict:
    """分析連續失敗：多半是遊戲更新讓載入器、傾印或反編譯失效，當成程式問題開 issue。"""
    body = "\n".join([
        f"本機分析在「{stage}」連續失敗 {tries} 次，沒辦法判斷這次更新要補譯還是改程式。",
        "",
        f"```\n{msg[-3000:]}\n```",
        "",
        "可能是遊戲更新讓載入器（hid.dll 攔截點）、bootstrap 的傾印模式或 gdre_tools 失效。",
        f"修好後重跑：`uv run scripts/game_watch.py run --target {'full' if appid == '5246700' else 'demo'} --force`",
    ])
    return {"appid": appid, "buildid": buildid, "summary": f"本機分析在「{stage}」連續失敗 {tries} 次。",
            "text": None, "code": _clip(body)}


def sanitize(text: str, game_dir: Path | None = None) -> str:
    """公開前拿掉本機路徑、使用者名稱與電腦名稱。"""
    for p, tag in ((ROOT, "<repo>"), (game_dir, "<game>"), (Path.home(), "<home>")):
        if p:
            # 例外訊息裡的 repr 路徑是雙反斜線（'D:\\github\\…'）；長的先換
            for form in sorted({str(p), p.as_posix(), str(p).replace("\\", "\\\\")}, key=len, reverse=True):
                text = re.sub(re.escape(form), tag, text, flags=re.I)
    for var, tag in (("USERNAME", "<user>"), ("COMPUTERNAME", "<host>")):
        v = os.environ.get(var, "")
        if len(v) >= 3:
            text = re.sub(rf"(?i)(?<![\w-]){re.escape(v)}(?![\w-])", tag, text)
    return text


def work_dir(appid: str, buildid: str) -> Path:
    return WATCH / appid / buildid


def pick_base(appid: str, builds: dict) -> tuple[Path, str] | None:
    """自己 appid 已支援的那版優先，沒有就用另一個 appid 的（正式版第一次出現時用試玩版）。"""
    for a in [appid] + [x for x in builds if x != appid]:
        b = builds[a]["buildid"]
        if b and (work_dir(a, b) / "facts.json").exists():
            return work_dir(a, b), f"{builds[a]['name']} build {b}"
    return None


def _step(stage: str, fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except AnalysisError:
        raise
    except Exception as e:  # noqa: BLE001 — 任何失敗都記成這個階段，下一輪重試
        raise AnalysisError(stage, f"{type(e).__name__}: {e}") from e


def _run_extract(work: Path, pairs: list[tuple[Path, Path]]) -> str:
    cmd = [
        sys.executable, str(ROOT / "scripts" / "extract.py"), "--skip-decompile", "--no-merge",
        "--pot", str(work / "defilade.pot"), "--audit", str(work / "audit.tsv"), "--sinks-out", str(work / "sinks.json"),
    ]
    for d, c in pairs:
        cmd += ["--dump-dir", str(d), "--decompiled-dir", str(c)]
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=os.environ | {"PYTHONUTF8": "1"}, creationflags=NO_WINDOW)
    (work / "extract.log").write_text(r.stdout + r.stderr, encoding="utf-8")
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-2000:])
    shown = " ".join(f"--dump-dir {d.relative_to(ROOT).as_posix()} --decompiled-dir {c.relative_to(ROOT).as_posix()}"
                     for d, c in pairs)
    return f"uv run scripts/extract.py --skip-decompile {shown}"


def analyze(appid: str, game_dir: Path, buildid: str, builds: dict) -> dict:
    work = work_dir(appid, buildid)
    work.mkdir(parents=True, exist_ok=True)
    _step("傾印", dump.run_dump, game_dir, work / "dump", log_dir=work)
    engine = engine_version((work / "dump_run.log").read_text(encoding="utf-8", errors="replace"))
    _step("反編譯", extract.decompile_dump, work / "dump", work / "decompiled", GDRE, extract.BYTECODE)

    # 兩版共用一份譯文：抽取時併上另一個 appid 的基準，「新增原文」才不會把另一版獨有的算進來
    pairs = [(work / "dump", work / "decompiled")]
    other = next((a for a in builds if a != appid), None)
    other_b = builds[other]["buildid"] if other else None
    if other_b and (work_dir(other, other_b) / "decompiled").exists():
        pairs.append((work_dir(other, other_b) / "dump", work_dir(other, other_b) / "decompiled"))
    complete = all(a == appid or builds[a]["buildid"] is None or len(pairs) == 2 for a in builds)
    extract_cmd = _step("抽取", _run_extract, work, pairs)

    repo_sinks = json.loads((ROOT / "data" / "sinks.json").read_text(encoding="utf-8"))
    facts = _step("比對", gdc_facts, work / "dump", repo_sinks["hooks"], [d for d, _ in pairs[1:]], repo_sinks.get("file_calls", {}))
    (work / "facts.json").write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    selfcheck = _step("自檢", run_selfcheck, game_dir, work)

    base = pick_base(appid, builds)
    base_dir, base_label = base if base else (None, "無基準")
    base_facts = json.loads((base_dir / "facts.json").read_text(encoding="utf-8")) if base_dir else None
    repo_pot, new_pot = polib.pofile(str(ROOT / "data" / "defilade.pot")), polib.pofile(str(work / "defilade.pot"))
    text, added_text = text_checks(repo_pot, new_pot, work / "audit.tsv", work / "dump", facts, base_dir, complete)
    new_sinks = json.loads((work / "sinks.json").read_text(encoding="utf-8"))
    code = code_checks(repo_sinks, new_sinks, facts, base_facts, engine, selfcheck,
                       lost_sources(repo_pot, new_pot, work / "dump"), complete)
    changed = sorted(
        f for f in repo_sinks["files"]
        if base_facts and f in base_facts["hashes"] and base_facts["hashes"][f] != facts["hashes"].get(f)
    )
    report = render(builds[appid]["name"], appid, buildid, base_label, engine, text, code, changed, extract_cmd, complete)
    full = [f"# {builds[appid]['name']} build {buildid}", "", report["summary"], "",
            "## 文本", "", _table(text), "", "## 程式", "", _table(code), "", "## 新增原文全文", ""]
    (work / "report.md").write_text("\n".join(full + added_text) + "\n", encoding="utf-8")
    return report


def dispatch(report: dict, game_dir: Path) -> None:
    """交給 game-watch workflow 開 issue（由 github-actions[bot] 寫，維護者才收得到通知）。"""
    clean = {k: sanitize(v, game_dir) if isinstance(v, str) else v for k, v in report.items()}
    r = subprocess.run(
        ["gh", "workflow", "run", "game-watch.yml", "--json"],
        input=json.dumps({"report": json.dumps(clean, ensure_ascii=False)}, ensure_ascii=False),
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", creationflags=NO_WINDOW,
    )
    if r.returncode:
        raise RuntimeError(f"gh workflow run 失敗：{r.stderr.strip()}")


def _write_json(path: Path, data: dict) -> None:
    # 先寫暫存再換名：寫到一半當掉也不會留下讀不了的 json，卡住之後每一輪
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def process(inst: GameInstall, builds: dict, force: bool = False, post: bool = True) -> dict | None:
    """分析一個安裝（已分析過就沿用結果），需要時送出報告。回傳 result.json 的內容；這輪不處理回 None。"""
    appid = str(inst.app_id)
    man = manifest_of(inst)
    if not man.exists():
        return None
    state = read_manifest(man.read_text(encoding="utf-8", errors="replace"))
    buildid, ready = state
    if not ready or not buildid:
        return None
    work = work_dir(appid, buildid)
    if force:
        shutil.rmtree(work, ignore_errors=True)
    res_path, err_path = work / "result.json", work / "error.json"
    if res_path.exists():
        res = json.loads(res_path.read_text(encoding="utf-8"))
    else:
        errs = json.loads(err_path.read_text(encoding="utf-8")) if err_path.exists() else {"count": 0}
        if errs["count"] >= MAX_TRIES:
            return None
        log(f"分析 {appid} build {buildid}")
        work.mkdir(parents=True, exist_ok=True)
        try:
            report = analyze(appid, inst.path, buildid, builds)
        except Exception as e:  # noqa: BLE001 — 排程沒有主控台，失敗要記下來
            stage, msg = (e.stage, e.msg) if isinstance(e, AnalysisError) else ("分析", f"{type(e).__name__}: {e}")
            errs = {"count": errs["count"] + 1, "stage": stage, "message": msg}
            _write_json(err_path, errs)
            log(f"{appid} build {buildid} 在「{stage}」失敗（第 {errs['count']} 次）：{msg}")
            if errs["count"] < MAX_TRIES:
                return None
            report = failure_report(appid, buildid, stage, msg, errs["count"])
        if read_manifest(man.read_text(encoding="utf-8", errors="replace")) != state:
            log(f"{appid} 分析途中 Steam 又更新了，結果作廢")
            shutil.rmtree(work, ignore_errors=True)
            return None
        res = {"report": report, "post": is_newer(buildid, builds[appid]["buildid"]), "posted": False}
        _write_json(res_path, res)
        log(f"{appid} build {buildid} 分析完成：文本{'需要' if report['text'] else '不需要'}補譯，"
            f"程式{'需要' if report['code'] else '不需要'}修改")
    if post and res["post"] and not res["posted"]:
        try:
            dispatch(res["report"], inst.path)
        except Exception as e:  # noqa: BLE001 — 下一輪重送
            log(f"{appid} build {buildid} 送出報告失敗：{e}")
            return res
        res["posted"] = True
        _write_json(res_path, res)
        log(f"{appid} build {buildid} 已送出報告")
    return res


def cleanup(builds: dict) -> None:
    """每個 appid 保留 data/game_builds.json 指到的基準與最新 2 版，其他刪掉（一版約 200 MB）。"""
    for appid, info in builds.items():
        app_dir = WATCH / appid
        if not app_dir.exists():
            continue
        dirs = sorted((d for d in app_dir.iterdir() if d.is_dir() and d.name.isdigit()), key=lambda d: int(d.name))
        keep = {info["buildid"]} | {d.name for d in dirs[-KEEP_LATEST:]}
        for d in dirs:
            if d.name not in keep:
                shutil.rmtree(d, ignore_errors=True)


def take_lock():
    """排程和手動 run 共用一把鎖：同時分析同一版會互刪工作目錄。拿不到回 None；鎖跟著回傳的檔案物件，程式結束才放。"""
    import msvcrt  # 只有 Windows 有；放在這裡，其他平台照樣能 import 這個模組跑測試

    WATCH.mkdir(parents=True, exist_ok=True)
    fh = (WATCH / ".lock").open("w")
    try:
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        fh.close()
        return None
    return fh


def tick() -> int:
    lock = take_lock()
    if lock is None or game_running():
        return 0  # 上一輪或手動分析還在跑；遊戲開著時不分析
    builds = load_builds()
    for inst in find_game_installs("all"):
        try:
            process(inst, builds)
        except Exception as e:  # noqa: BLE001 — pythonw 沒有 stderr，不寫進 log 就是靜默失敗；另一個安裝照常處理
            log(f"{inst.app_id} 處理失敗：{type(e).__name__}: {e}")
    cleanup(builds)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="本機遊戲更新分析")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tick", help="排程用：有更新完的新 build 就分析並送出報告")
    r = sub.add_parser("run", help="手動分析目前安裝的版本")
    r.add_argument("--target", choices=["demo", "full"], default="demo")
    r.add_argument("--force", action="store_true", help="刪掉這一版的舊結果重新分析")
    r.add_argument("--no-post", action="store_true", help="這次不送出報告（新 build 的結果下一輪排程仍會送出）")
    args = ap.parse_args()
    if args.cmd == "tick":
        try:
            return tick()
        except Exception as e:  # noqa: BLE001 — 同上，排程沒有主控台
            log(f"排程失敗：{type(e).__name__}: {e}")
            return 1
    if game_running():
        print("[ERROR] 遊戲正在執行，關掉再跑。", file=sys.stderr)
        return 1
    lock = take_lock()
    if lock is None:
        print("[ERROR] 排程或另一個 run 正在分析，等它跑完再試（見 temp/watch/watch.log）。", file=sys.stderr)
        return 1
    installs = find_game_installs(args.target)
    if not installs:
        print("[ERROR] 找不到遊戲安裝目錄。", file=sys.stderr)
        return 1
    res = process(installs[0], load_builds(), force=args.force, post=not args.no_post)
    if res is None:
        print("[ERROR] 沒有分析：Steam 還沒更新完、找不到 appmanifest，或已連續失敗（見 temp/watch/watch.log）", file=sys.stderr)
        return 1
    rep = res["report"]
    print(rep["summary"])
    print(f"文本：{'需要補譯' if rep['text'] else '不需要'}；程式：{'需要修改' if rep['code'] else '不需要'}")
    print(f"報告：{work_dir(rep['appid'], rep['buildid']) / 'report.md'}")
    print(f"送出：{'已送出' if res['posted'] else '不送出（是已支援的 build）' if not res['post'] else '還沒送出'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
