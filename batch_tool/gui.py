"""User-facing GUI & CLI batch fixer for Helldivers 2 armor .patch_* files."""
from __future__ import annotations

import argparse
import locale
import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, scrolledtext, ttk

# Make sibling imports work in both source and PyInstaller frozen modes
_HERE = Path(__file__).resolve().parent
_ADDON = _HERE.parent / "addon"
if _ADDON.is_dir() and str(_ADDON) not in sys.path:
    sys.path.insert(0, str(_ADDON))
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from hd2_dismember_guard import bl_info
from processor import (
    BatchOptions,
    PatchResult,
    discover_patches,
    is_zip_file,
    list_zip_patch_members,
    process_batch,
)

APP_VERSION = ".".join(map(str, bl_info["version"]))

_TEXT = {
    "zh": {
        "title": f"HD2 护甲补丁批处理器 v{APP_VERSION}",
        "inputs": "输入补丁文件 / Arsenal ZIP / 文件夹（支持启动时拖放到此 EXE）",
        "add_files": "添加补丁 / ZIP...",
        "add_folder": "添加文件夹...",
        "remove": "移除选中",
        "clear": "清空列表",
        "recursive": "扫描子文件夹",
        "options": "修复选项",
        "fix_dismember": "断肢防拉丝（重建 bone_index[1]+[2]）",
        "protect_parts": "防止躯干和头盔被裁掉（UV0，保留断肢）",
        "prevent_breakup": "阻止角色被击碎（把所有部件合并到胸腔，隐藏原部件）",
        "merge_hint": "实验性外观合并，含 UV 平移，请检查贴图与警告。恢复分件需原始补丁。",
        "merge_done": "阻止角色被击碎 · {tot} 个文件 · 涉及 {d} 个部件 · {w} 个警告 · {e} 个错误",
        "clamp_ac": "无 BI2 着色器改写 g0 防拉丝（alphaclip+ 等）",
        "skip_gore": "跳过血肉断面 (MGibs)",
        "fix_lod": "修复 LOD1–3 偏移/错位（如头盔拉远掉脚下）",
        "output": "输出方式",
        "out_separate": "输出到独立文件夹（安全，保留原文件）：",
        "browse": "浏览...",
        "out_inplace": "原地覆盖并自动备份到 backup_时间戳/",
        "scan": "扫描预览（不修改）",
        "fix": "开始批量修复",
        "stop": "停止",
        "save_log": "保存日志...",
        "open_out": "打开输出目录",
        "empty_hint": "请先添加至少一个 .patch_*、含补丁的 .zip 或文件夹。",
        "ready": "就绪 — 添加 .patch_*、Arsenal .zip 或文件夹后点击「扫描预览」或「开始批量修复」。",
        "running_scan": "正在扫描...",
        "running_fix": "正在批量修复...",
        "done_scan": "扫描完成：{tot} 个补丁，需修复 {need} 个（断肢 {d} unit / {v} 顶点，LOD {l}，警告 {w}，错误 {e}）",
        "done_fix": "修复完成：{tot} 个补丁，已修复 {need} 个（断肢 {d} unit / {v} 顶点，LOD {l}，警告 {w}，错误 {e}）",
        "confirm_inplace": "即将原地覆盖 {n} 个补丁（自动备份到同级 backup_时间戳/ 文件夹）。\n确定继续吗？",
        "log_saved": "日志已保存到：\n{p}",
        "lang_btn": "EN",
        "theme_to_light": "浅色",
        "theme_to_dark": "夜间",
        "no_triplet": "无 gpu",
    },
    "en": {
        "title": f"HD2 Armor Patch Batch Fixer v{APP_VERSION}",
        "inputs": "Input .patch_* / Arsenal .zip / folders (supports drag-and-drop onto the EXE)",
        "add_files": "Add Patches / ZIP...",
        "add_folder": "Add Folder...",
        "remove": "Remove",
        "clear": "Clear",
        "recursive": "Include subfolders",
        "options": "Fix Options",
        "fix_dismember": "Dismemberment anti-stretch (rebuild bone_index[1]+[2])",
        "protect_parts": "Protect torso and helmet visibility (UV0)",
        "prevent_breakup": "Prevent character breakup (merge all parts into Torso, hide originals)",
        "merge_hint": "Experimental UV shift. Check textures and warnings. Restore from the original.",
        "merge_done": "Prevent character breakup · {tot} files · {d} units · {w} warnings · {e} errors",
        "clamp_ac": "Clamp non-BI2 shaders in g0 (alphaclip+, etc.)",
        "skip_gore": "Skip gore/stump sections (MGibs)",
        "fix_lod": "Fix shifted LOD1–3 meshes (e.g. helmet dropping on zoom-out)",
        "output": "Output Mode",
        "out_separate": "Write to separate folder (safe, keeps originals):",
        "browse": "Browse...",
        "out_inplace": "Overwrite in place (auto-backup to backup_timestamp/)",
        "scan": "Scan (Dry Run)",
        "fix": "Batch Fix",
        "stop": "Stop",
        "save_log": "Save Log...",
        "open_out": "Open Output",
        "empty_hint": "Please add at least one .patch_*, patch-bearing .zip, or folder first.",
        "ready": "Ready — add .patch_*, Arsenal .zip, or folders, then click Scan or Batch Fix.",
        "running_scan": "Scanning...",
        "running_fix": "Fixing...",
        "done_scan": "Scan done: {tot} patch(es), {need} need fix (dismember {d} units / {v} verts, LOD {l}, {w} warn, {e} err)",
        "done_fix": "Fix done: {tot} patch(es), {need} fixed (dismember {d} units / {v} verts, LOD {l}, {w} warn, {e} err)",
        "confirm_inplace": "About to overwrite {n} patch(es) in place (backed up to backup_timestamp/).\nContinue?",
        "log_saved": "Log saved to:\n{p}",
        "lang_btn": "中文",
        "theme_to_light": "Light",
        "theme_to_dark": "Dark",
        "no_triplet": "no gpu",
    },
}


def _detect_lang() -> str:
    try:
        loc = locale.getdefaultlocale()[0] or ""
        return "zh" if loc.lower().startswith("zh") else "en"
    except Exception:
        return "en"


_THEMES = {
    "light": {
        "bg": "#f3f3f3",
        "fg": "#1b1b1b",
        "disabled_fg": "#8a8a8a",
        "field_bg": "#ffffff",
        "field_fg": "#1b1b1b",
        "btn_bg": "#e8e8e8",
        "btn_hover": "#dcdcdc",
        "btn_active": "#cfcfcf",
        "list_bg": "#ffffff",
        "list_fg": "#1b1b1b",
        "log_bg": "#ffffff",
        "log_fg": "#1b1b1b",
        "border": "#b8b8b8",
        "accent": "#0067c0",
        "select_bg": "#cce4f7",
        "select_fg": "#000000",
        "trough": "#d4d4d4",
        "bar": "#0067c0",
        "arrow": "#1b1b1b",
        "check": "#ffffff",
    },
    "dark": {
        "bg": "#1f1f1f",
        "fg": "#e8e8e8",
        "disabled_fg": "#737373",
        "field_bg": "#2b2b2b",
        "field_fg": "#e8e8e8",
        "btn_bg": "#333333",
        "btn_hover": "#3e3e3e",
        "btn_active": "#484848",
        "list_bg": "#2a2a2a",
        "list_fg": "#e8e8e8",
        "log_bg": "#161616",
        "log_fg": "#d6d6d6",
        "border": "#4d4d4d",
        "accent": "#4ea1ff",
        "select_bg": "#264f78",
        "select_fg": "#ffffff",
        "trough": "#3a3a3a",
        "bar": "#4ea1ff",
        "arrow": "#e8e8e8",
        "check": "#111111",
    },
}


def _system_prefers_dark() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            return int(winreg.QueryValueEx(key, "AppsUseLightTheme")[0]) == 0
    except Exception:
        return False


def _pick_ui_font(root: tk.Misc) -> str:
    try:
        available = set(tkfont.families(root))
    except Exception:
        available = set()
    for candidate in (
        "Microsoft YaHei UI",
        "Microsoft YaHei",
        "Noto Sans SC",
        "DengXian",
        "SimHei",
        "Segoe UI",
    ):
        if candidate in available:
            return candidate
    return "Segoe UI"


def _apply_dark_titlebar(root: tk.Misc, dark: bool) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        value = ctypes.c_int(1 if dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE: 20 on Win11, 19 on Win10 1809+
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
    except Exception:
        pass


def _format_result(r: PatchResult) -> list[str]:
    lines: list[str] = []
    if r.status == "error":
        lines.append(f"[ERROR  ] {r.path} -> {r.error}")
        return lines
    tag = {"fixed": "FIXED  ", "ok": "NEEDS  ", "skipped": "SKIPPED"}.get(r.status, r.status.upper())
    parts = [f"units={r.units_scanned}"]
    if r.zip_patches_total:
        parts.insert(0, f"zip={r.zip_patches_changed}/{r.zip_patches_total}")
    if any(u.merge_action for u in r.unit_reports):
        parts.append(f"prevent-breakup={r.dismember_patched}")
    elif r.dismember_patched or r.verts_flagged:
        parts.append(f"dismember={r.dismember_patched}({r.verts_flagged}v)")
    if r.lod_fixed_units:
        parts.append(f"lod_fix={r.lod_fixed_units}")
    if r.warnings_count:
        parts.append(f"warn={r.warnings_count}")
    extra = f" -> {r.output_path}" if r.output_path else ""
    lines.append(f"[{tag}] {r.path.name}  {' '.join(parts)}{extra}")
    if r.backup_dir:
        lines.append(f"          backup: {r.backup_dir}")
    for note in r.inner_notes:
        lines.append(f"          [ZIP]   {note}")
    for er in r.extra_results:
        if er.lod_fixed:
            lines.append(f"          [LOD]   unit={er.unit_id:016x} synced LOD{er.lod_fixed} -> LOD0 (max shift {er.lod_shift_m:.3f} m)")
    for ur in r.unit_reports:
        if ur.event_state or ur.material_state:
            lines.append(f"          [CHECK] {ur.unit_id:016x} {ur.slot} events={ur.event_state or '-'} "
                         f"material={ur.material_state or '-'} LOD masks={ur.lod_bits} UV changed={ur.visibility_changed}")
        if ur.visibility_vertices:
            action = "shift" if ur.visibility_changed else "present"
            lines.append(f"          [UV0]   {ur.unit_id:016x} {ur.slot} {action} vertices={ur.visibility_vertices} (all LODs)")
        if ur.merge_action:
            lines.append(f"          [MERGE] {ur.status} {ur.unit_id:016x} {ur.body_type} {ur.slot} -> {ur.merge_action}")
        if ur.status == "skipped" and ur.slot and ur.vertices_total and not ur.vertices_flagged:
            lines.append(f"          [SCAN]  unit={ur.unit_id:016x} slot={ur.slot} "
                         f"flagged=0/{ur.vertices_total} (LOD0), unchanged")
        if ur.status in ("patched", "ok") and ur.vertices_flagged > 0:
            lines.append(
                f"          [DISM]  unit={ur.unit_id:016x} slot={ur.slot} "
                f"bi={ur.old_bone_index_groups}->{ur.new_bone_index_groups} "
                f"str={ur.old_stride}->{ur.new_stride} flagged={ur.vertices_flagged}/{ur.vertices_total}"
            )
        for w in ur.warnings:
            lines.append(f"          [WARN]  unit={ur.unit_id:016x}: {w}")
    return lines


class BatchApp:
    def __init__(self, root: tk.Tk, initial_paths: list[str]) -> None:
        self.root = root
        self.lang = _detect_lang()
        self.dark = _system_prefers_dark()
        self.patch_paths: list[Path] = []
        self.common_base: Path | None = None
        self.last_output_dir: Path | None = None
        self._msg_q: queue.Queue = queue.Queue()
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None

        self.var_recursive = tk.BooleanVar(value=False)
        self.var_dismember = tk.BooleanVar(value=True)
        self.var_merge = tk.BooleanVar(value=False)
        self.var_parts = tk.BooleanVar(value=False)
        self.var_clamp = tk.BooleanVar(value=False)
        self.var_skip_gore = tk.BooleanVar(value=True)
        self.var_lod = tk.BooleanVar(value=True)
        self.var_inplace = tk.BooleanVar(value=False)
        self.var_outdir = tk.StringVar(value="")
        self.var_status = tk.StringVar(value="")

        self.root.geometry("840x720")
        self.root.minsize(700, 560)
        self._setup_fonts()
        self._build_ui()
        self._apply_theme()
        self._apply_lang()
        self.root.after(80, lambda: _apply_dark_titlebar(self.root, self.dark))

        if initial_paths:
            self._add_inputs(initial_paths)
        self.root.after(100, self._poll_queue)

    def _t(self, key: str) -> str:
        return _TEXT[self.lang][key]

    def _setup_fonts(self) -> None:
        self.ui_font = _pick_ui_font(self.root)
        for name in (
            "TkDefaultFont",
            "TkTextFont",
            "TkHeadingFont",
            "TkMenuFont",
            "TkCaptionFont",
            "TkSmallCaptionFont",
            "TkIconFont",
            "TkTooltipFont",
        ):
            try:
                tkfont.nametofont(name).configure(family=self.ui_font, size=10)
            except Exception:
                pass
        self.font_title = (self.ui_font, 12, "bold")
        self.font_log = (self.ui_font, 9)
        self.style = ttk.Style(self.root)
        try:
            self.style.theme_use("clam")
        except Exception:
            pass

    def _apply_theme(self) -> None:
        c = _THEMES["dark" if self.dark else "light"]
        s = self.style
        self.root.configure(bg=c["bg"])
        s.configure(
            ".",
            background=c["bg"],
            foreground=c["fg"],
            fieldbackground=c["field_bg"],
            bordercolor=c["border"],
            darkcolor=c["bg"],
            lightcolor=c["bg"],
            troughcolor=c["trough"],
            focuscolor=c["accent"],
            font=(self.ui_font, 10),
        )
        s.configure("TFrame", background=c["bg"])
        s.configure("TLabel", background=c["bg"], foreground=c["fg"])
        s.configure(
            "TLabelframe",
            background=c["bg"],
            foreground=c["fg"],
            bordercolor=c["border"],
            lightcolor=c["bg"],
            darkcolor=c["bg"],
            relief="solid",
            borderwidth=1,
        )
        s.configure("TLabelframe.Label", background=c["bg"], foreground=c["fg"])
        s.configure(
            "TButton",
            background=c["btn_bg"],
            foreground=c["fg"],
            bordercolor=c["border"],
            lightcolor=c["btn_bg"],
            darkcolor=c["btn_bg"],
            relief="flat",
            padding=(8, 3),
        )
        s.map(
            "TButton",
            background=[("disabled", c["bg"]), ("pressed", c["btn_active"]), ("active", c["btn_hover"])],
            foreground=[("disabled", c["disabled_fg"])],
            bordercolor=[("active", c["accent"])],
        )
        for cls in ("TCheckbutton", "TRadiobutton"):
            s.configure(
                cls,
                background=c["bg"],
                foreground=c["fg"],
                indicatorbackground=c["field_bg"],
                indicatorforeground=c["check"],
                indicatorcolor=c["field_bg"],
                bordercolor=c["border"],
                focuscolor=c["accent"],
            )
            s.map(
                cls,
                background=[("active", c["bg"])],
                foreground=[("disabled", c["disabled_fg"])],
                indicatorcolor=[("selected", c["accent"]), ("!selected", c["border"])],
                indicatorbackground=[("selected", c["accent"]), ("!selected", c["field_bg"])],
            )
        s.configure(
            "TEntry",
            fieldbackground=c["field_bg"],
            foreground=c["field_fg"],
            insertcolor=c["fg"],
            bordercolor=c["border"],
            lightcolor=c["field_bg"],
            darkcolor=c["field_bg"],
            padding=4,
        )
        s.map(
            "TEntry",
            fieldbackground=[("disabled", c["bg"]), ("readonly", c["bg"])],
            foreground=[("disabled", c["disabled_fg"])],
        )
        s.configure(
            "TCombobox",
            fieldbackground=c["field_bg"],
            background=c["btn_bg"],
            foreground=c["field_fg"],
            arrowcolor=c["arrow"],
            bordercolor=c["border"],
            lightcolor=c["field_bg"],
            darkcolor=c["field_bg"],
            selectbackground=c["select_bg"],
            selectforeground=c["select_fg"],
            padding=4,
        )
        s.map(
            "TCombobox",
            fieldbackground=[("readonly", c["field_bg"]), ("disabled", c["bg"])],
            foreground=[("readonly", c["field_fg"]), ("disabled", c["disabled_fg"])],
            selectbackground=[("readonly", c["field_bg"])],
            selectforeground=[("readonly", c["field_fg"])],
            arrowcolor=[("disabled", c["disabled_fg"])],
        )
        s.configure(
            "TScrollbar",
            background=c["btn_bg"],
            troughcolor=c["trough"],
            bordercolor=c["bg"],
            arrowcolor=c["arrow"],
            lightcolor=c["btn_bg"],
            darkcolor=c["btn_bg"],
        )
        s.map("TScrollbar", background=[("active", c["btn_hover"])])
        s.configure(
            "Horizontal.TProgressbar",
            troughcolor=c["trough"],
            background=c["bar"],
            bordercolor=c["border"],
            lightcolor=c["bar"],
            darkcolor=c["bar"],
        )
        self.root.option_add("*TCombobox*Listbox.background", c["field_bg"])
        self.root.option_add("*TCombobox*Listbox.foreground", c["field_fg"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", c["select_bg"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", c["select_fg"])
        self.listbox.configure(
            background=c["list_bg"],
            foreground=c["list_fg"],
            selectbackground=c["select_bg"],
            selectforeground=c["select_fg"],
            highlightthickness=1,
            highlightbackground=c["border"],
            highlightcolor=c["accent"],
            borderwidth=0,
            relief="flat",
            font=(self.ui_font, 10),
        )
        self.log.configure(
            background=c["log_bg"],
            foreground=c["log_fg"],
            insertbackground=c["fg"],
            selectbackground=c["select_bg"],
            selectforeground=c["select_fg"],
            highlightthickness=1,
            highlightbackground=c["border"],
            highlightcolor=c["accent"],
            borderwidth=0,
            relief="flat",
            font=self.font_log,
        )
        _apply_dark_titlebar(self.root, self.dark)

    def _toggle_theme(self) -> None:
        self.dark = not self.dark
        self._apply_theme()
        self._apply_lang()

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 4}
        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)
        self.lbl_title = ttk.Label(top, font=self.font_title)
        self.lbl_title.pack(side="left")
        self.btn_lang = ttk.Button(top, width=6, command=self._toggle_lang)
        self.btn_lang.pack(side="right")
        self.btn_theme = ttk.Button(top, width=6, command=self._toggle_theme)
        self.btn_theme.pack(side="right", padx=(0, 6))

        # Input section
        self.frm_in = ttk.LabelFrame(self.root)
        self.frm_in.pack(fill="x", **pad)
        in_btns = ttk.Frame(self.frm_in)
        in_btns.pack(fill="x", padx=6, pady=4)
        self.btn_add_files = ttk.Button(in_btns, command=self._on_add_files)
        self.btn_add_files.pack(side="left", padx=(0, 4))
        self.btn_add_folder = ttk.Button(in_btns, command=self._on_add_folder)
        self.btn_add_folder.pack(side="left", padx=4)
        self.btn_remove = ttk.Button(in_btns, command=self._on_remove)
        self.btn_remove.pack(side="left", padx=4)
        self.btn_clear = ttk.Button(in_btns, command=self._on_clear)
        self.btn_clear.pack(side="left", padx=4)
        self.chk_recursive = ttk.Checkbutton(in_btns, variable=self.var_recursive)
        self.chk_recursive.pack(side="right")

        lst_wrap = ttk.Frame(self.frm_in)
        lst_wrap.pack(fill="x", padx=6, pady=(0, 6))
        self.listbox = tk.Listbox(lst_wrap, height=6, selectmode="extended")
        self.listbox.pack(side="left", fill="x", expand=True)
        sb = ttk.Scrollbar(lst_wrap, orient="vertical", command=self.listbox.yview)
        sb.pack(side="right", fill="y")
        self.listbox.config(yscrollcommand=sb.set)

        # Options section
        self.frm_opt = ttk.LabelFrame(self.root)
        self.frm_opt.pack(fill="x", **pad)
        grid = ttk.Frame(self.frm_opt)
        grid.pack(fill="x", padx=6, pady=4)
        self.chk_dism = ttk.Checkbutton(grid, variable=self.var_dismember, command=self._merge_state)
        self.chk_dism.grid(row=0, column=0, sticky="w", padx=(0, 16))
        self.chk_clamp = ttk.Checkbutton(grid, variable=self.var_clamp)
        self.chk_clamp.grid(row=0, column=1, sticky="w")
        self.chk_lod = ttk.Checkbutton(grid, variable=self.var_lod)
        self.chk_lod.grid(row=1, column=0, sticky="w", padx=(0, 16))
        self.chk_gore = ttk.Checkbutton(grid, variable=self.var_skip_gore)
        self.chk_gore.grid(row=2, column=0, sticky="w", padx=(0, 16))
        self.chk_parts = ttk.Checkbutton(grid, variable=self.var_parts)
        self.chk_parts.grid(row=1, column=1, sticky="w")
        self.chk_merge = ttk.Checkbutton(grid, variable=self.var_merge, command=self._merge_state)
        self.chk_merge.grid(row=3, column=0, columnspan=2, sticky="w", pady=(5, 0))
        self.lbl_merge = ttk.Label(grid)
        self.lbl_merge.grid(row=4, column=0, columnspan=2, sticky="w", padx=20)

        # Output section
        self.frm_out = ttk.LabelFrame(self.root)
        self.frm_out.pack(fill="x", **pad)
        r1 = ttk.Frame(self.frm_out)
        r1.pack(fill="x", padx=6, pady=2)
        self.rad_sep = ttk.Radiobutton(r1, variable=self.var_inplace, value=False, command=self._update_out_state)
        self.rad_sep.pack(side="left")
        self.ent_out = ttk.Entry(r1, textvariable=self.var_outdir)
        self.ent_out.pack(side="left", fill="x", expand=True, padx=6)
        self.btn_browse = ttk.Button(r1, command=self._on_browse_out)
        self.btn_browse.pack(side="right")
        r2 = ttk.Frame(self.frm_out)
        r2.pack(fill="x", padx=6, pady=(0, 4))
        self.rad_in = ttk.Radiobutton(r2, variable=self.var_inplace, value=True, command=self._update_out_state)
        self.rad_in.pack(side="left")

        # Actions
        act = ttk.Frame(self.root)
        act.pack(fill="x", **pad)
        self.btn_scan = ttk.Button(act, command=lambda: self._start_run(dry_run=True))
        self.btn_scan.pack(side="left", padx=(0, 6))
        self.btn_fix = ttk.Button(act, command=lambda: self._start_run(dry_run=False))
        self.btn_fix.pack(side="left", padx=6)
        self.btn_stop = ttk.Button(act, command=self._cancel.set, state="disabled")
        self.btn_stop.pack(side="left", padx=6)
        self.btn_open_out = ttk.Button(act, command=self._on_open_out)
        self.btn_open_out.pack(side="right")
        self.btn_save_log = ttk.Button(act, command=self._on_save_log)
        self.btn_save_log.pack(side="right", padx=6)

        self.progress = ttk.Progressbar(self.root, mode="determinate")
        self.progress.pack(fill="x", padx=8, pady=(2, 2))
        self.lbl_status = ttk.Label(self.root, textvariable=self.var_status)
        self.lbl_status.pack(fill="x", padx=8, pady=(0, 2))

        self.log = scrolledtext.ScrolledText(self.root, height=14, font=self.font_log, wrap="none")
        self.log.pack(fill="both", expand=True, padx=8, pady=(2, 8))

    def _apply_lang(self) -> None:
        self.root.title(self._t("title"))
        self.lbl_title.config(text=self._t("title"))
        self.btn_lang.config(text=self._t("lang_btn"))
        self.btn_theme.config(text=self._t("theme_to_light") if self.dark else self._t("theme_to_dark"))
        self.frm_in.config(text=self._t("inputs"))
        self.btn_add_files.config(text=self._t("add_files"))
        self.btn_add_folder.config(text=self._t("add_folder"))
        self.btn_remove.config(text=self._t("remove"))
        self.btn_clear.config(text=self._t("clear"))
        self.chk_recursive.config(text=self._t("recursive"))
        self.frm_opt.config(text=self._t("options"))
        self.chk_dism.config(text=self._t("fix_dismember"))
        self.chk_parts.config(text=self._t("protect_parts"))
        self.chk_merge.config(text=self._t("prevent_breakup"))
        self.lbl_merge.config(text=self._t("merge_hint"))
        self.chk_clamp.config(text=self._t("clamp_ac"))
        self.chk_gore.config(text=self._t("skip_gore"))
        self.chk_lod.config(text=self._t("fix_lod"))
        self.frm_out.config(text=self._t("output"))
        self.rad_sep.config(text=self._t("out_separate"))
        self.btn_browse.config(text=self._t("browse"))
        self.rad_in.config(text=self._t("out_inplace"))
        self.btn_scan.config(text=self._t("scan"))
        self.btn_fix.config(text=self._t("fix"))
        self.btn_stop.config(text=self._t("stop"))
        self.btn_save_log.config(text=self._t("save_log"))
        self.btn_open_out.config(text=self._t("open_out"))
        if not self._worker or not self._worker.is_alive():
            if not self.var_status.get() or self.var_status.get() in (
                _TEXT["zh"]["ready"],
                _TEXT["en"]["ready"],
            ):
                self.var_status.set(self._t("ready"))

    def _toggle_lang(self) -> None:
        self.lang = "en" if self.lang == "zh" else "zh"
        self._apply_lang()

    def _merge_state(self) -> None:
        enabled = self.var_merge.get()
        self.chk_parts.configure(state="disabled" if enabled or not self.var_dismember.get() else "normal")
        for control in (self.chk_dism, self.chk_clamp, self.chk_gore, self.chk_lod):
            control.configure(state="disabled" if enabled else "normal")

    def _update_out_state(self) -> None:
        st = "disabled" if self.var_inplace.get() else "normal"
        self.ent_out.config(state=st)
        self.btn_browse.config(state=st)

    def _add_inputs(self, raw_paths: list[str]) -> None:
        found = discover_patches(raw_paths, recursive=self.var_recursive.get())
        existing = {p.resolve() for p in self.patch_paths}
        for p in found:
            if p.resolve() not in existing:
                self.patch_paths.append(p)
                existing.add(p.resolve())
                if is_zip_file(p):
                    n_inner = len(list_zip_patch_members(p))
                    label = f"{p}  [ZIP: {n_inner} patch]"
                else:
                    gpu_ok = Path(str(p) + ".gpu_resources").is_file()
                    label = str(p) if gpu_ok else f"{p}  [{self._t('no_triplet')}]"
                self.listbox.insert("end", label)
        if len(raw_paths) == 1 and Path(raw_paths[0]).is_dir():
            self.common_base = Path(raw_paths[0])
            if not self.var_outdir.get().strip():
                self.var_outdir.set(str(self.common_base.parent / f"{self.common_base.name}_fixed"))
        elif self.patch_paths and not self.var_outdir.get().strip():
            d = self.patch_paths[0].parent
            self.var_outdir.set(str(d / f"{d.name}_fixed"))

    def _on_add_files(self) -> None:
        files = filedialog.askopenfilenames(
            title=self._t("add_files"),
            filetypes=[
                ("HD2 Patch / ZIP", "*.patch_* *.zip"),
                ("HD2 Patch", "*.patch_*"),
                ("ZIP Archive", "*.zip"),
                ("All", "*.*"),
            ],
        )
        if files:
            self._add_inputs(list(files))

    def _on_add_folder(self) -> None:
        folder = filedialog.askdirectory(title=self._t("add_folder"))
        if folder:
            self._add_inputs([folder])

    def _on_remove(self) -> None:
        for idx in reversed(self.listbox.curselection()):
            self.listbox.delete(idx)
            del self.patch_paths[idx]

    def _on_clear(self) -> None:
        self.listbox.delete(0, "end")
        self.patch_paths.clear()
        self.common_base = None

    def _on_browse_out(self) -> None:
        folder = filedialog.askdirectory(title=self._t("browse"))
        if folder:
            self.var_outdir.set(folder)

    def _on_open_out(self) -> None:
        target = self.last_output_dir or (Path(self.var_outdir.get().strip()) if self.var_outdir.get().strip() else None)
        if target and target.exists():
            os.startfile(str(target))

    def _on_save_log(self) -> None:
        p = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text", "*.txt"), ("All", "*.*")])
        if p:
            Path(p).write_text(self.log.get("1.0", "end"), encoding="utf-8")
            messagebox.showinfo(self._t("title"), self._t("log_saved").format(p=p))

    def _set_running(self, running: bool) -> None:
        st = "disabled" if running else "normal"
        for btn in (self.btn_add_files, self.btn_add_folder, self.btn_remove, self.btn_clear, self.btn_scan, self.btn_fix):
            btn.config(state=st)
        self.btn_stop.config(state="normal" if running else "disabled")
        self.chk_merge.configure(state=st)

    def _start_run(self, *, dry_run: bool) -> None:
        if not self.patch_paths:
            messagebox.showwarning(self._t("title"), self._t("empty_hint"))
            return
        if not dry_run and self.var_inplace.get():
            if not messagebox.askyesno(self._t("title"), self._t("confirm_inplace").format(n=len(self.patch_paths))):
                return

        opts = BatchOptions(
            fix_dismember=self.var_dismember.get(),
            prevent_breakup=self.var_merge.get(),
            protect_parts=self.var_parts.get(),
            skip_gore_sections=self.var_skip_gore.get(),
            clamp_unsupported_materials=self.var_clamp.get(),
            fix_lod_shifts=self.var_lod.get(),
            dry_run=dry_run,
            in_place=self.var_inplace.get(),
            output_dir=self.var_outdir.get().strip(),
            recursive=self.var_recursive.get(),
        )
        paths = list(self.patch_paths)
        self._cancel.clear()
        self.log.delete("1.0", "end")
        self.progress.config(maximum=len(paths), value=0)
        self.var_status.set(self._t("running_scan") if dry_run else self._t("running_fix"))
        self._set_running(True)

        def _work() -> None:
            results = process_batch(
                paths,
                opts,
                common_base=self.common_base,
                on_progress=lambda i, tot, r: self._msg_q.put(("item", i, tot, r)),
                cancel_check=self._cancel.is_set,
            )
            self._msg_q.put(("done", dry_run, results))

        self._worker = threading.Thread(target=_work, daemon=True)
        self._worker.start()

    def _poll_queue(self) -> None:
        try:
            while True:
                msg = self._msg_q.get_nowait()
                if msg[0] == "item":
                    _k, i, tot, r = msg
                    self.progress.config(value=i, maximum=tot)
                    for ln in _format_result(r):
                        self.log.insert("end", ln + "\n")
                    self.log.see("end")
                    if r.output_path is not None:
                        self.last_output_dir = r.output_path.parent
                elif msg[0] == "done":
                    _k, dry_run, results = msg
                    need = sum(1 for r in results if r.status in ("ok", "fixed"))
                    d_u = sum(r.dismember_patched for r in results)
                    verts = sum(r.verts_flagged for r in results)
                    lod_u = sum(r.lod_fixed_units for r in results)
                    warn = sum(r.warnings_count for r in results)
                    err = sum(1 for r in results if r.status == "error")
                    key = "done_scan" if dry_run else "done_fix"
                    if self.var_merge.get():
                        key = "merge_done"
                    summary = self._t(key).format(tot=len(results), need=need, d=d_u, v=verts, l=lod_u, w=warn, e=err)
                    self.var_status.set(summary)
                    self.log.insert("end", "\n" + summary + "\n")
                    self.log.see("end")
                    self._set_running(False)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)


def _safe_print(msg: str) -> None:
    if sys.stdout is not None:
        try:
            print(msg)
        except Exception:
            pass


def _attach_parent_console() -> None:
    """For a --windowed (GUI-subsystem) build, attach to the caller's console.

    Without this, ``--cli`` prints go nowhere when the exe is started from
    PowerShell / cmd, because a GUI-subsystem process has no console by default.
    """
    if sys.platform != "win32" or sys.stdout is not None:
        return
    try:
        import ctypes

        if ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
            sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
    except Exception:
        pass


def _ensure_std_streams() -> None:
    """Guard against None std streams in windowed mode (e.g. bad CLI args)."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _run_cli(args: argparse.Namespace) -> int:
    paths = discover_patches(args.inputs, recursive=args.recursive)
    if not paths:
        _safe_print("No .patch_* files or patch-bearing .zip archives found.")
        return 1
    opts = BatchOptions(
        fix_dismember=not args.no_dismember,
        prevent_breakup=args.prevent_breakup,
        protect_parts=args.part_visibility and not args.no_part_visibility,
        skip_gore_sections=not args.keep_gore,
        clamp_unsupported_materials=args.clamp and not args.no_clamp,
        fix_lod_shifts=not args.no_lod,
        dry_run=args.dry_run,
        in_place=args.in_place,
        output_dir=args.output_dir or "",
        recursive=args.recursive,
    )
    common_base = Path(args.inputs[0]) if len(args.inputs) == 1 and Path(args.inputs[0]).is_dir() else None
    results = process_batch(paths, opts, common_base=common_base)
    errs = 0
    all_lines: list[str] = []
    for r in results:
        for ln in _format_result(r):
            all_lines.append(ln)
            _safe_print(ln)
        if r.status == "error":
            errs += 1
    if not args.dry_run and args.output_dir:
        try:
            rep = Path(args.output_dir) / "HD2_Armor_Patch_Fixer_report.txt"
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text("\n".join(all_lines) + "\n", encoding="utf-8")
        except Exception:
            pass
    return 1 if errs else 0


def main() -> int:
    if "--cli" in sys.argv:
        _attach_parent_console()
    _ensure_std_streams()
    parser = argparse.ArgumentParser(description="HD2 Armor Patch Batch Fixer")
    parser.add_argument("inputs", nargs="*", help=".patch_* files, patch-bearing .zip archives, or folders")
    parser.add_argument("--cli", action="store_true", help="Run headless in terminal")
    parser.add_argument("--dry-run", action="store_true", help="Scan only without writing files")
    parser.add_argument("-r", "--recursive", action="store_true", help="Scan subfolders")
    parser.add_argument("-o", "--output-dir", default="", help="Output directory")
    parser.add_argument("--in-place", action="store_true", help="Overwrite originals (with backup)")
    parser.add_argument("--no-dismember", action="store_true")
    parser.add_argument("--prevent-breakup", action="store_true",
                        help="Prevent character breakup / 阻止角色被击碎 (visual Torso merge, replaces regular fixes)")
    parser.add_argument("--clamp", action="store_true", help="Allow changing live weights for unsupported materials")
    parser.add_argument("--part-visibility", action="store_true", help="Opt in to separate UV0 visibility changes")
    parser.add_argument("--no-clamp", action="store_true")
    parser.add_argument("--no-part-visibility", action="store_true",
                        help="Keep original UV0 in normal dismemberment mode")
    parser.add_argument("--keep-gore", action="store_true")
    parser.add_argument("--no-lod", action="store_true")
    args = parser.parse_args()

    if args.cli:
        return _run_cli(args)

    root = tk.Tk()
    BatchApp(root, args.inputs)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
