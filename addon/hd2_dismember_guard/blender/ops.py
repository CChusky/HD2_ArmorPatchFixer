"""Blender operators, scene settings, and SDKCE bridge for HD2 Dismember Guard."""
from __future__ import annotations

from pathlib import Path
import sys
from types import ModuleType
from zlib import crc32

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty

from ..core.connections import resolve_slot
from ..core.compact import SM_ID
from ..core.patcher import UnitReport, patch_bundle, patch_file
from ..core.rules import (
    SLOT_RULES,
    SUPPORTED_SLOTS,
    evaluate_vertex_dismemberment,
    infer_slot_from_name,
    parse_customization_info,
)
from ..core.stingray import BONE_ID, MATERIAL_ID, UNIT_ID, PatchBundle, TocEntry, UnitFile
from .i18n import T

REPORT_TEXT_NAME = "HD2_Dismember_Report"


def _resolve_sdkce() -> tuple[ModuleType | None, str]:
    """Resolve active SDKCE module by API, independent of package path."""
    candidates = {}
    for mod in tuple(sys.modules.values()):
        if not isinstance(mod, ModuleType):
            continue
        ns = vars(mod)
        if "Global_TocManager" not in ns or ns.get("__addon_enabled__") is False:
            continue
        tm = ns["Global_TocManager"]
        if not (
            callable(ns.get("TocEntry"))
            and callable(ns.get("LoadEntryLists"))
            and callable(getattr(tm, "GetEntry", None))
            and hasattr(tm, "ActivePatch")
        ):
            continue
        info = ns.get("bl_info") or {}
        official = isinstance(info, dict) and info.get("name") == "Helldivers 2 SDK: Community Edition"
        if not (official or callable(ns.get("SaveMeshMaterials"))):
            continue
        candidates[id(tm)] = mod
    active = [m for m in candidates.values() if m.Global_TocManager.ActivePatch is not None]
    choices = active or list(candidates.values())
    if len(choices) > 1:
        return None, T("Multiple SDKCE instances found; keep only one active")
    if not choices:
        return None, T("Enable HD2SDK Community Edition and open an ActivePatch first")
    return choices[0], ""


def _write_report(reports: list[UnitReport], title: str) -> str:
    lines = [f"=== {title} ==="]
    merging = any(r.merge_action for r in reports)
    patched = sum(bool(r.vertices_flagged or r.lod_bits) for r in reports if r.event_state != "blocked")
    flagged_tot = sum(r.vertices_flagged for r in reports)
    summary = (T("Prevent character breakup") + f" | Torso {sum(r.merge_action == 'Torso' for r in reports)}"
               + f" | Hidden {sum(r.merge_action == 'Hidden' for r in reports)}")
    lines.append(summary if merging else f"Units scanned: {len(reports)} | Skin data: {patched} | Skin vertices (LOD0): {flagged_tot}")
    for r in reports:
        if r.event_state or r.material_state:
            lines.append(f"  {r.unit_id:016x} {r.slot} | events={r.event_state or '-'} | material={r.material_state or '-'} | LOD masks={r.lod_bits} | UV changed={r.visibility_changed}")
    lines.append("")
    for r in reports:
        if r.merge_action:
            lines.append(f"[{r.status}] {r.unit_id:016x} {r.body_type} {r.slot} -> {r.merge_action}")
            lines.extend(f"          WARNING: {warning}" for warning in r.warnings)
            continue
        lines.append(
            f"[{r.status.upper():7s}] unit={r.unit_id:016x} slot={r.slot or '?'} "
            f"bi_groups={r.old_bone_index_groups}->{r.new_bone_index_groups} "
            f"stride={r.old_stride}->{r.new_stride} "
            f"flagged={r.vertices_flagged}/{r.vertices_total}"
        )
        if r.visibility_vertices:
            lines.append(f"          UV0 {r.slot}: {r.visibility_vertices} vertices (all LODs), "
                         + ("shift" if r.visibility_changed else "already protected"))
        if r.bit_counts:
            bits_str = ", ".join(f"bit{b}:{c}" for b, c in sorted(r.bit_counts.items()))
            lines.append(f"          g2 bits: {bits_str}")
        if r.remaps_summary:
            rmp_str = ", ".join(f"{k} ({v})" for k, v in sorted(r.remaps_summary.items(), key=lambda x: -x[1]))
            lines.append(f"          remaps:  {rmp_str}")
        if r.added_bones_to_remap:
            lines.append(f"          added to BoneInfo.remaps: {', '.join(r.added_bones_to_remap)}")
        for w in r.warnings:
            lines.append(f"          WARNING: {w}")

    txt = bpy.data.texts.get(REPORT_TEXT_NAME) or bpy.data.texts.new(REPORT_TEXT_NAME)
    txt.clear()
    txt.write("\n".join(lines) + "\n")
    warn_cnt = sum(len(r.warnings) for r in reports)
    if merging:
        return summary + (f" | {warn_cnt} warn" if warn_cnt else "")
    return f"{patched}/{len(reports)} units, {flagged_tot} verts" + (f", {warn_cnt} warn" if warn_cnt else "")


def _slot_enum_items(_self, _context):
    items = [("AUTO", T("Auto"), T("Read HelldiverCustomizationSlot from each .unit"))]
    for s in SUPPORTED_SLOTS:
        items.append((s, s, f"Fallback for unidentified Units only: {s}"))
    return items


def _on_auto_fix_toggle(self, _context):
    if self.auto_fix_on_save:
        install_sdkce_hook()


class HD2DismemberSettings(bpy.types.PropertyGroup):
    prevent_breakup: BoolProperty(name="Prevent character breakup", default=False, options={"SKIP_SAVE"})
    protect_parts: BoolProperty(name="Protect torso and helmet visibility", default=False)
    input_patch: StringProperty(
        name="Input Patch",
        subtype="FILE_PATH",
        default="",
    )
    output_patch: StringProperty(
        name="Output Patch",
        subtype="FILE_PATH",
        default="",
    )
    unknown_slot: EnumProperty(
        name="Unidentified Units",
        items=_slot_enum_items,
        default=0,
    )
    skip_gore_sections: BoolProperty(
        name="Skip Gore (MGibs)",
        description="Leave gore material sections (0xa781f50f508ed81b) untouched",
        default=True,
    )
    clamp_unsupported_materials: BoolProperty(
        name="Clamp Unsupported Shaders",
        description="For alphaclip+/alphaclip/translucent/basic/emissive/scope (0 BI1/BI2 variants), redirect cross-cut bones directly in bone_index[0]",
        default=False,
    )
    auto_fix_on_save: BoolProperty(
        name="Auto-Fix on Patch Write",
        description="Apply fixes to the SDKCE ActivePatch on write, then verify the output",
        default=True,
        update=_on_auto_fix_toggle,
    )
    last_summary: StringProperty(default="", options={"SKIP_SAVE"})
    preview_lines: StringProperty(default="", options={"SKIP_SAVE"})


def _slot_arg(s: HD2DismemberSettings) -> str:
    return "" if s.unknown_slot == "AUTO" else s.unknown_slot


class HD2_OT_dismember_scan_file(bpy.types.Operator):
    bl_idname = "hd2_dismember.scan_file"
    bl_label = "Scan Patch"
    bl_options = {"REGISTER"}

    def execute(self, context):
        s = context.scene.hd2_dismember
        inp = bpy.path.abspath(s.input_patch).strip()
        if not inp:
            self.report({"ERROR"}, T("No input patch selected"))
            return {"CANCELLED"}
        if not Path(inp).is_file():
            self.report({"ERROR"}, T("Input patch does not exist"))
            return {"CANCELLED"}
        try:
            reports = patch_file(
                inp,
                prevent_breakup=s.prevent_breakup,
                protect_parts=s.protect_parts,
                slot_override=_slot_arg(s),
                skip_gore_sections=s.skip_gore_sections,
                clamp_unsupported_materials=s.clamp_unsupported_materials,
                dry_run=True,
            )
            s.preview_lines = ""
            s.last_summary = _write_report(reports, f"Scan: {Path(inp).name}")
            self.report({"INFO"}, s.last_summary)
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class HD2_OT_dismember_fix_file(bpy.types.Operator):
    bl_idname = "hd2_dismember.fix_file"
    bl_label = "Fix Patch File"
    bl_options = {"REGISTER"}

    def execute(self, context):
        s = context.scene.hd2_dismember
        inp = bpy.path.abspath(s.input_patch).strip()
        if not inp:
            self.report({"ERROR"}, T("No input patch selected"))
            return {"CANCELLED"}
        if not Path(inp).is_file():
            self.report({"ERROR"}, T("Input patch does not exist"))
            return {"CANCELLED"}
        out = bpy.path.abspath(s.output_patch).strip() or (inp + ".dismember_fixed")
        try:
            reports = patch_file(
                inp,
                out,
                prevent_breakup=s.prevent_breakup,
                protect_parts=s.protect_parts,
                slot_override=_slot_arg(s),
                skip_gore_sections=s.skip_gore_sections,
                clamp_unsupported_materials=s.clamp_unsupported_materials,
                dry_run=False,
            )
            s.preview_lines = ""
            s.last_summary = _write_report(reports, f"Fixed -> {Path(out).name}")
            self.report({"INFO"}, f"{s.last_summary} -> {out}")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


def _iter_active_patch_entries(ap):
    """Yield TocEntry objects from SDKCE ActivePatch (TocDict primary, TocEntries/Entries fallback)."""
    toc_dict = getattr(ap, "TocDict", None)
    if isinstance(toc_dict, dict) and toc_dict:
        for by_id in toc_dict.values():
            if isinstance(by_id, dict):
                yield from by_id.values()
        return
    for attr in ("TocEntries", "Entries"):
        seq = getattr(ap, attr, None)
        if seq:
            yield from seq
            return


def _sdkce_active_patch_bundle(sdkce_mod):
    tm = sdkce_mod.Global_TocManager
    ap = tm.ActivePatch
    if ap is None:
        return None, []
    entries = []
    extra_mats = []
    seen_keys = set()
    for ent in _iter_active_patch_entries(ap):
        fid = int(getattr(ent, "FileID", 0))
        tid = int(getattr(ent, "TypeID", 0))
        if tid not in (UNIT_ID, MATERIAL_ID, BONE_ID, SM_ID):
            continue
        tb = bytes(getattr(ent, "TocData", b"") or b"")
        gb = bytes(getattr(ent, "GpuData", b"") or b"")
        sb = bytes(getattr(ent, "StreamData", b"") or b"")
        if tb:
            te = TocEntry(fid, tid, tb, gb, sb)
            entries.append((ent, te))
            seen_keys.add((tid, fid))

    # Also pull referenced materials from loaded archives (read-only) so shader warnings work automatically
    for _orig, te in entries:
        if te.type_id != UNIT_ID or not te.toc_data:
            continue
        try:
            u = UnitFile.from_bytes(te.toc_data, b"")
        except Exception:
            continue
        for mid in u.material_ids:
            imid = int(mid)
            if (MATERIAL_ID, imid) in seen_keys:
                continue
            try:
                m_ent = tm.GetEntry(imid, MATERIAL_ID, SearchAll=False, IgnorePatch=False)
            except TypeError:
                m_ent = tm.GetEntry(imid, MATERIAL_ID)
            if m_ent is None:
                continue
            mtb = bytes(getattr(m_ent, "TocData", b"") or b"")
            if mtb:
                extra_mats.append(TocEntry(imid, MATERIAL_ID, mtb))
                seen_keys.add((MATERIAL_ID, imid))
        if u.bones_ref and (BONE_ID, int(u.bones_ref)) not in seen_keys:
            try:
                b_ent = tm.GetEntry(int(u.bones_ref), BONE_ID, SearchAll=False, IgnorePatch=False)
            except TypeError:
                b_ent = tm.GetEntry(int(u.bones_ref), BONE_ID)
            if b_ent is not None:
                btb = bytes(getattr(b_ent, "TocData", b"") or b"")
                if btb:
                    extra_mats.append(TocEntry(int(u.bones_ref), BONE_ID, btb))
                    seen_keys.add((BONE_ID, int(u.bones_ref)))
    return entries, extra_mats


# SDKCE 3.12.1: evidence_20261226/before.txt (StreamToc.ToFile, TocEntry.SetData)
# and old_save.txt (ActivePatch identity, missed first write and restoration).
_HOOK_STATE = {}
_STATUS = {}


def _patch_key(mod, s):
    tm = mod.Global_TocManager
    ap = tm.ActivePatch
    return (id(tm), id(ap), getattr(ap, "Path", ""), s.prevent_breakup, s.unknown_slot,
            s.skip_gore_sections, s.clamp_unsupported_materials, s.protect_parts)


def _signature(mod, s):
    tm = mod.Global_TocManager
    ap = tm.ActivePatch
    entries = tuple(
        (int(ent.TypeID), int(ent.FileID), crc32(ent.TocData or b""),
         crc32(ent.GpuData or b"") if ent.TypeID == UNIT_ID else 0)
        for ent in _iter_active_patch_entries(ap)
        if ent.TypeID in (UNIT_ID, MATERIAL_ID, BONE_ID, SM_ID)
    )
    stamps = []
    for ext in ("", ".gpu_resources", ".stream"):
        try:
            st = Path(str(ap.Path) + ext).stat()
            stamps.append((st.st_mtime_ns, st.st_size))
        except OSError:
            stamps.append(None)
    return (_patch_key(mod, s), entries, stamps, id(getattr(tm, "ActiveArchive", None)),
            tuple(map(id, getattr(tm, "LoadedArchives", ()))))


def _publish(mod, s, **values):
    _STATUS.clear()
    _STATUS.update(key=_patch_key(mod, s), signature=_signature(mod, s), **values)
    for window in getattr(bpy.context.window_manager, "windows", ()):
        if not window.screen:
            continue
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def active_status(s):
    mod, error = _resolve_sdkce()
    if mod is None:
        return "", {"error": error}
    ap = mod.Global_TocManager.ActivePatch
    if ap is None:
        return "", {}
    name = getattr(ap, "Name", "") or getattr(ap, "Path", "") or "ActivePatch"
    return name, _STATUS if _STATUS.get("key") == _patch_key(mod, s) else {}


def _plan(mod, s):
    pairs, refs = _sdkce_active_patch_bundle(mod)
    bundle = PatchBundle([te for _, te in pairs] + refs)
    reports = patch_bundle(
        bundle, slot_override=_slot_arg(s),
        prevent_breakup=s.prevent_breakup,
        protect_parts=s.protect_parts,
        skip_gore_sections=s.skip_gore_sections,
        clamp_unsupported_materials=s.clamp_unsupported_materials,
    )
    # compare.txt: repeated runs flag the same vertices even when bytes are identical.
    targets = {r.unit_id for r in reports if r.status in ("patched", "present")}
    changes = [(ent, te) for ent, te in pairs if te.type_id == UNIT_ID
               and te.file_id in targets
               and (ent.TocData != te.toc_data or ent.GpuData != te.gpu_data)]
    # TG8_303/dyn.log. Include both companion resources in the SDK transaction.
    existing = {(te.type_id, te.file_id) for _,te in pairs} | {(te.type_id,te.file_id) for te in refs}
    for key,te in bundle.entries.items():
        if key not in existing and te.type_id in (BONE_ID, SM_ID) and te.file_id in targets:
            pairs.append((None,te))
            changes.append((None,te))
    return pairs, reports, targets, changes


def _disk_state(path, pairs, targets, *, verify=False):
    if not path or not Path(path).is_file():
        if verify:
            raise FileNotFoundError(str(path))
        return None
    if verify:
        for ext in (".gpu_resources", ".stream"):
            if not Path(str(path) + ext).is_file():
                raise FileNotFoundError(str(path) + ext)
    if not any(te.type_id == UNIT_ID for _, te in pairs):
        return 0
    # before.txt: StreamToc.ToFile writes three separate buffers. Keep texture slices as views.
    def read_view(suffix):
        file = Path(str(path) + suffix)
        return memoryview(file.read_bytes()) if file.is_file() else memoryview(b"")

    disk = PatchBundle.from_bytes(read_view(""), read_view(".gpu_resources"), read_view(".stream"))
    ready, missing = set(), set()
    for _, te in pairs:
        if te.type_id != UNIT_ID and not (te.type_id in (BONE_ID,SM_ID) and te.file_id in targets):
            continue
        actual = disk.get(te.file_id, te.type_id)
        same = (actual is not None and actual.toc_data == te.toc_data
                and actual.gpu_data == te.gpu_data and actual.stream_data == te.stream_data)
        if verify and not same:
            raise IOError(f"Unit {te.file_id:016x}: SDK file differs from ActivePatch")
        if te.file_id in targets:
            (ready if same else missing).add(te.file_id)
    return len(ready - missing)


def _inspect_active(mod, s, *, apply=False, write=None, path=None, report=False):
    ap = mod.Global_TocManager.ActivePatch
    pairs, reports, targets, changes = _plan(mod, s)
    changed = {te.file_id for _, te in changes}
    snapshots = []
    created = []
    result = None
    try:
        if apply:
            for ent, te in changes:
                if ent is None:
                    ent = mod.TocEntry()
                    ent.FileID, ent.TypeID = te.file_id, te.type_id
                    ent.IsCreated = True
                    ent.SetData(bytearray(te.toc_data), bytearray(te.gpu_data), bytearray(te.stream_data), IsModified=True)
                    if ap.GetEntry(te.file_id, te.type_id) is not None:
                        raise ValueError("Duplicate SDK companion entry")
                    created.append((te.file_id,te.type_id))
                    ap.AddEntry(ent, ReloadUI=False)
                    continue
                snapshots.append((ent, ent.TocData, ent.GpuData, ent.StreamData, ent.IsModified))
                ent.SetData(bytearray(te.toc_data), bytearray(te.gpu_data), ent.StreamData,
                            IsModified=True)
        if write is not None:
            result = write(ap, path)
            _disk_state(ap.Path if path is None else path, pairs, targets, verify=True)
    except Exception:
        for fid, tid in reversed(created):
            ap.RemoveEntry(fid,tid,ReloadUI=False)
        for ent, td, gd, sd, modified in reversed(snapshots):
            ent.SetData(td, gd, sd, IsModified=modified)
        raise

    saved = write is not None and (path is None or Path(path) == Path(ap.Path))
    disk_error = ""
    try:
        disk = len(targets) if saved else _disk_state(ap.Path, pairs, targets)
    except Exception as exc:
        disk, disk_error = None, str(exc)
    action = ("saved" if saved else "exported") if write else ("applied" if apply else "scan")
    ready = len(targets) if apply else len(targets) - len(changed)
    _publish(mod, s, total=len(targets), ready=ready, disk=disk, action=action,
             disk_error=disk_error, changed=len(changed) if apply else 0, reported=report,
             units=len(reports), warnings=sum(len(r.warnings) for r in reports),
             blocked=sum(r.event_state=="blocked" for r in reports),
             checked=sum(r.event_state in ("checked","restored") for r in reports),
             uv=sum(bool(r.visibility_vertices) for r in reports),
             unknown_materials=sum("unknown" in r.material_state and bool(r.lod_bits) for r in reports),
             unsupported=not s.clamp_unsupported_materials and any(
                 "0 BI1/BI2" in w for r in reports for w in r.warnings))
    if report:
        for r in reports:
            if r.unit_id in targets:
                r.status = ("applied" if apply else "pending") if r.unit_id in changed else "present"
        title = f"ActivePatch {ap.Path} | {action} | memory {ready}/{len(targets)} | disk {disk}"
        try:
            s.preview_lines = ""
            s.last_summary = ""
            _write_report(reports, title)
        except Exception as exc:
            print("[HD2 Dismember Guard] report:", exc)
        print("[HD2 Dismember Guard]", title)
    return result


def _intercept(original, mod, ap, path):
    s = getattr(getattr(bpy.context, "scene", None), "hd2_dismember", None)
    if (s is None or mod.Global_TocManager.ActivePatch is not ap
            or _resolve_sdkce()[0] is not mod):
        return original(ap, path)
    if not s.auto_fix_on_save:
        _STATUS.clear()
        return original(ap, path)
    try:
        return _inspect_active(mod, s, apply=True, write=original, path=path, report=True)
    except Exception as exc:
        _publish(mod, s, error=str(exc), action="failed")
        raise


def is_sdkce_hook_active():
    cls = _HOOK_STATE.get("toc_cls")
    return cls is not None and getattr(cls, "ToFile", None) is _HOOK_STATE.get("wrapper")


def _detach():
    if is_sdkce_hook_active():
        _HOOK_STATE["toc_cls"].ToFile = _HOOK_STATE["original"]
    _HOOK_STATE.clear()
    _STATUS.clear()


def _attach(mod):
    if mod is None:
        _detach()
        return False
    ap = mod.Global_TocManager.ActivePatch
    cls = type(ap) if ap is not None else (
        getattr(mod, "StreamToc", None) or getattr(mod, "TocArchive", None))
    if _HOOK_STATE.get("toc_cls") is cls and _HOOK_STATE.get("module") is mod and is_sdkce_hook_active():
        return True
    _detach()
    original = getattr(cls, "ToFile", None)
    if not callable(original):
        return False

    def guarded(archive, path=None):
        if _HOOK_STATE.get("wrapper") is not guarded:
            return original(archive, path)
        return _intercept(original, mod, archive, path)

    cls.ToFile = guarded
    _HOOK_STATE.update(module=mod, toc_cls=cls, original=original, wrapper=guarded)
    return True


def _watch_sdkce():
    try:
        mod, _ = _resolve_sdkce()
        _attach(mod)
        s = getattr(getattr(bpy.context, "scene", None), "hd2_dismember", None)
        if mod is None or mod.Global_TocManager.ActivePatch is None or s is None:
            _STATUS.clear()
        elif _STATUS.get("signature") != _signature(mod, s):
            try:
                _inspect_active(mod, s)
            except Exception as exc:
                _publish(mod, s, error=str(exc))
    except Exception as exc:
        _STATUS.clear()
        print("[HD2 Dismember Guard] SDKCE monitor:", exc)
    return 1.5


@bpy.app.handlers.persistent
def _on_load_post(_dummy=None):
    _STATUS.clear()
    install_sdkce_hook()


def install_sdkce_hook():
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    if not bpy.app.timers.is_registered(_watch_sdkce):
        bpy.app.timers.register(_watch_sdkce, first_interval=0.3, persistent=True)
    return _attach(_resolve_sdkce()[0])


def remove_sdkce_hook():
    if bpy.app.timers.is_registered(_watch_sdkce):
        bpy.app.timers.unregister(_watch_sdkce)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    _detach()


def _run_active_patch(self, context, *, dry_run: bool):
    install_sdkce_hook()
    s = context.scene.hd2_dismember
    mod, err = _resolve_sdkce()
    if mod is None or mod.Global_TocManager.ActivePatch is None:
        self.report({"ERROR"}, err or T("Enable HD2SDK Community Edition and open an ActivePatch first"))
        return {"CANCELLED"}
    try:
        _inspect_active(mod, s, apply=not dry_run, report=True)
        self.report({"INFO"}, T("In memory: {}/{}").format(_STATUS["ready"], _STATUS["total"]))
        return {"FINISHED"}
    except Exception as exc:
        _publish(mod, s, error=str(exc))
        self.report({"ERROR"}, str(exc))
        return {"CANCELLED"}


class HD2_OT_dismember_scan_active(bpy.types.Operator):
    bl_idname = "hd2_dismember.scan_active"
    bl_label = "Scan ActivePatch"
    bl_options = {"REGISTER"}

    def execute(self, context):
        return _run_active_patch(self, context, dry_run=True)


class HD2_OT_dismember_fix_active(bpy.types.Operator):
    bl_idname = "hd2_dismember.fix_active"
    bl_label = "Fix ActivePatch"
    bl_options = {"REGISTER"}

    def execute(self, context):
        return _run_active_patch(self, context, dry_run=False)


def _parse_int_id(val) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        txt = val.strip()
        if not txt:
            return None
        try:
            return int(txt, 16) if txt.lower().startswith("0x") else int(txt, 10)
        except ValueError:
            try:
                return int(txt, 16)
            except ValueError:
                return None
    return None


def _resolve_mesh_slot(obj, slot_override: str, sdkce_mod) -> tuple[str, str]:
    """Resolve ``(slot, source)`` for a mesh object (SDKCE unit -> name -> fallback)."""
    if sdkce_mod is not None:
        tm = sdkce_mod.Global_TocManager
        for prop_key in ("Z_ObjectID", "unit_id"):
            if prop_key not in obj:
                continue
            uid = _parse_int_id(obj.get(prop_key))
            if not uid:
                continue
            try:
                ent = tm.GetEntry(uid, UNIT_ID, SearchAll=False, IgnorePatch=False)
            except TypeError:
                try:
                    ent = tm.GetEntry(uid, UNIT_ID)
                except Exception:
                    ent = None
            except Exception:
                ent = None
            if ent is None:
                continue
            tb = bytes(getattr(ent, "TocData", b"") or b"")
            if not tb:
                continue
            try:
                cust_slot = resolve_slot(parse_customization_info(UnitFile.from_bytes(tb, b"").cust_raw).get("slot", ""), uid)
            except Exception:
                cust_slot = ""
            if cust_slot:
                return cust_slot, "unit"
    inferred = infer_slot_from_name(obj.name)
    if inferred:
        return inferred, "name"
    return slot_override, "fallback"


class HD2_OT_dismember_preview(bpy.types.Operator):
    bl_idname = "hd2_dismember.preview"
    bl_label = "Preview Cut Vertices"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.hd2_dismember
        meshes = [o for o in context.selected_objects if o.type == "MESH"]
        if not meshes:
            self.report({"ERROR"}, T("Select at least one mesh object first"))
            return {"CANCELLED"}

        slot_override = _slot_arg(s)
        sdkce_mod, _ = _resolve_sdkce()
        pv_name = "HD2_DISMEMBER_PREVIEW"

        if context.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception as exc:
                self.report({"ERROR"}, str(exc))
                return {"CANCELLED"}

        seam_entries: list[tuple[bpy.types.Object, str, int, int, dict[int, int], dict[str, int]]] = []
        clean_entries: list[tuple[str, str, int]] = []
        skipped_entries: list[tuple[str, str, str]] = []
        total_flagged = 0

        for obj in meshes:
            # Remove any legacy preview vertex group from earlier plugin versions
            legacy_pv = obj.vertex_groups.get(pv_name)
            if legacy_pv is not None:
                obj.vertex_groups.remove(legacy_pv)

            slot, _src = _resolve_mesh_slot(obj, slot_override, sdkce_mod)
            if not slot:
                skipped_entries.append((obj.name, "?", "unrecognized slot name"))
                continue
            if slot not in SUPPORTED_SLOTS:
                skipped_entries.append((obj.name, slot, "no dismemberment rules"))
                continue

            mesh = obj.data
            vg_names = [g.name for g in obj.vertex_groups]
            avail = {nm: i for i, nm in enumerate(vg_names)}
            flagged_indices: list[int] = []
            remaps: dict[str, int] = {}
            bit_counts: dict[int, int] = {}

            for v in mesh.vertices:
                bnames = []
                ws = []
                for gr in v.groups:
                    if gr.group < len(vg_names) and gr.weight > 0 and vg_names[gr.group] != pv_name:
                        bnames.append(vg_names[gr.group])
                        ws.append(gr.weight)
                # Keep top 4 influences like game vertex buffer
                pairs = sorted(zip(ws, bnames), reverse=True)[:4]
                g2, g1_names = evaluate_vertex_dismemberment(
                    slot,
                    [p[1] for p in pairs],
                    [p[0] for p in pairs],
                    available_bones=avail,
                    waist_bit=32 if slot == "Torso" and "hips" in avail else 0,
                )
                if g2 != 0:
                    flagged_indices.append(v.index)
                    if slot == "Torso" and g2 & 32:
                        bit_counts[32] = bit_counts.get(32, 0) + 1
                    for rule in SLOT_RULES[slot]:
                        if g2 & rule.bit:
                            bit_counts[rule.bit] = bit_counts.get(rule.bit, 0) + 1
                    for orig_b, new_b in zip([p[1] for p in pairs], g1_names):
                        if orig_b != new_b:
                            k = f"{orig_b} -> {new_b}"
                            remaps[k] = remaps.get(k, 0) + 1

            # Clear previous edit-mode selection on this mesh, then select only seam vertices
            n_verts = len(mesh.vertices)
            if n_verts:
                sel = [False] * n_verts
                for vi in flagged_indices:
                    sel[vi] = True
                mesh.vertices.foreach_set("select", sel)
            if len(mesh.edges):
                mesh.edges.foreach_set("select", [False] * len(mesh.edges))
            if len(mesh.polygons):
                mesh.polygons.foreach_set("select", [False] * len(mesh.polygons))
            mesh.update()

            if flagged_indices:
                flagged = len(flagged_indices)
                total_flagged += flagged
                seam_entries.append((obj, slot, flagged, n_verts, bit_counts, remaps))
            else:
                clean_entries.append((obj.name, slot, n_verts))

        lines = [
            f"=== Viewport Preview (selected: {len(meshes)}) ===",
            (
                f"With seams: {len(seam_entries)} | Clean: {len(clean_entries)} | "
                f"Skipped: {len(skipped_entries)} | Flagged verts: {total_flagged}"
            ),
            "",
        ]
        for obj, slot, flg, tot, bits, rmps in seam_entries:
            lines.append(f"[SEAM   ] {obj.name} slot={slot} flagged={flg}/{tot}")
            if bits:
                lines.append("          g2 bits: " + ", ".join(f"bit{b}:{c}" for b, c in sorted(bits.items())))
            if rmps:
                lines.append(
                    "          remaps:  "
                    + ", ".join(f"{k} ({v})" for k, v in sorted(rmps.items(), key=lambda x: -x[1]))
                )
        for nm, slot, tot in clean_entries:
            lines.append(f"[CLEAN  ] {nm} slot={slot} flagged=0/{tot}")
        for nm, slot, reason in skipped_entries:
            lines.append(f"[SKIPPED] {nm} slot={slot} ({reason})")

        txt = bpy.data.texts.get(REPORT_TEXT_NAME) or bpy.data.texts.new(REPORT_TEXT_NAME)
        txt.clear()
        txt.write("\n".join(lines) + "\n")

        s.preview_lines = "\n".join(f"{obj.name} ({slot}): {flg}" for obj, slot, flg, _tot, _b, _r in seam_entries)
        skip_suffix = f", {len(skipped_entries)} skip" if skipped_entries else ""
        s.last_summary = f"Preview: {len(seam_entries)}/{len(meshes)} seam, {total_flagged} verts{skip_suffix}"

        # Enter multi-object Edit Mode on visible seam meshes and highlight seam vertices only
        if seam_entries:
            visible_seam = [obj for obj, *_rest in seam_entries if obj.visible_get()]
            if visible_seam:
                for o in list(context.selected_objects):
                    o.select_set(False)
                for obj in visible_seam:
                    obj.select_set(True)
                context.view_layer.objects.active = visible_seam[0]
                context.tool_settings.mesh_select_mode = (True, False, False)
                bpy.ops.object.mode_set(mode="EDIT")

        if not seam_entries and not clean_entries:
            unknown = [nm for nm, sl, _r in skipped_entries if sl == "?"]
            if unknown:
                self.report({"WARNING"}, f"{s.last_summary} — {T('No slot detected; check Unidentified Units')}")
            else:
                self.report({"INFO"}, s.last_summary)
        elif not seam_entries:
            self.report({"INFO"}, f"{s.last_summary} ({T('No seams found in selected supported meshes')})")
        else:
            self.report({"INFO"}, s.last_summary)
        return {"FINISHED"}


class HD2_OT_dismember_clear_preview(bpy.types.Operator):
    bl_idname = "hd2_dismember.clear_preview"
    bl_label = "Clear Preview"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if context.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        targets = [o for o in context.selected_objects if o.type == "MESH"]
        if not targets and context.active_object is not None and context.active_object.type == "MESH":
            targets = [context.active_object]
        cleared = 0
        for obj in targets:
            mesh = obj.data
            if len(mesh.vertices):
                mesh.vertices.foreach_set("select", [False] * len(mesh.vertices))
            if len(mesh.edges):
                mesh.edges.foreach_set("select", [False] * len(mesh.edges))
            if len(mesh.polygons):
                mesh.polygons.foreach_set("select", [False] * len(mesh.polygons))
            mesh.update()
            pv = obj.vertex_groups.get("HD2_DISMEMBER_PREVIEW")
            if pv is not None:
                obj.vertex_groups.remove(pv)
            cleared += 1
        context.scene.hd2_dismember.preview_lines = ""
        self.report({"INFO"}, T("Cleared preview highlight on {} mesh(es)").format(cleared))
        return {"FINISHED"}


CLASSES = (
    HD2DismemberSettings,
    HD2_OT_dismember_scan_file,
    HD2_OT_dismember_fix_file,
    HD2_OT_dismember_scan_active,
    HD2_OT_dismember_fix_active,
    HD2_OT_dismember_preview,
    HD2_OT_dismember_clear_preview,
)
