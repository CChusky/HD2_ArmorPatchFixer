"""Blender operators, scene settings, and SDKCE bridge for HD2 Dismember Guard."""
from __future__ import annotations

from pathlib import Path
import sys
from types import ModuleType

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty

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
    patched = sum(1 for r in reports if r.status in ("patched", "ok") and r.vertices_flagged > 0)
    flagged_tot = sum(r.vertices_flagged for r in reports)
    lines.append(f"Units scanned: {len(reports)} | Units needing/receiving g1+g2: {patched} | Flagged verts (LOD0): {flagged_tot}")
    lines.append("")
    for r in reports:
        lines.append(
            f"[{r.status.upper():7s}] unit={r.unit_id:016x} slot={r.slot or '?'} "
            f"bi_groups={r.old_bone_index_groups}->{r.new_bone_index_groups} "
            f"stride={r.old_stride}->{r.new_stride} "
            f"flagged={r.vertices_flagged}/{r.vertices_total}"
        )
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
    return f"{patched}/{len(reports)} units, {flagged_tot} verts" + (f", {warn_cnt} warn" if warn_cnt else "")


def _slot_enum_items(_self, _context):
    items = [("AUTO", T("Auto"), T("Read HelldiverCustomizationSlot from each .unit"))]
    for s in SUPPORTED_SLOTS:
        items.append((s, s, f"Force slot rule: {s}"))
    return items


def _on_auto_fix_toggle(self, _context):
    if self.auto_fix_on_save:
        install_sdkce_hook()


class HD2DismemberSettings(bpy.types.PropertyGroup):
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
    mode: EnumProperty(
        name="Mode",
        items=[
            ("slot_owner", "Slot Owner (Vanilla)", "Always remap cross-cut weights onto the slot's surviving anchor bone"),
            ("dominant", "Dominant Side (Custom)", "Keep whichever side of a cut has higher weight sum per vertex"),
        ],
        default="slot_owner",
    )
    slot_override: EnumProperty(
        name="Slot Override",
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
        description="Saved inside this .blend file: automatically apply dismemberment fixes to disk whenever SDKCE writes the ActivePatch (keeps SDKCE memory untouched)",
        default=False,
        update=_on_auto_fix_toggle,
    )
    last_summary: StringProperty(default="")
    preview_lines: StringProperty(default="")


def _slot_arg(s: HD2DismemberSettings) -> str:
    return "" if s.slot_override == "AUTO" else s.slot_override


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
                mode=s.mode,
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
                mode=s.mode,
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


_HOOK_STATE: dict[str, object] = {
    "sdkce_mod": None,
    "toc_cls": None,
    "orig_to_file": None,
    "load_handler": None,
}


def _restore_entry_snapshot(snap) -> None:
    ent, td, gd, sd, tsz, gsz, ssz, mod = snap
    if callable(getattr(ent, "SetData", None)):
        ent.SetData(bytearray(td), bytearray(gd), bytearray(sd), IsModified=bool(mod))
    else:
        ent.TocData = bytearray(td)
        ent.GpuData = bytearray(gd)
        ent.StreamData = bytearray(sd)
        if tsz is not None and hasattr(ent, "TocDataSize"):
            ent.TocDataSize = tsz
        if gsz is not None and hasattr(ent, "GpuResourceSize"):
            ent.GpuResourceSize = gsz
        if ssz is not None and hasattr(ent, "StreamSize"):
            ent.StreamSize = ssz
        if mod is not None and hasattr(ent, "IsModified"):
            ent.IsModified = mod


def _apply_auto_fix_for_to_file(archive_self, sdkce_mod):
    """Apply dismemberment fixes temporarily while SDKCE writes ActivePatch to disk.

    Returns a list of snapshots to restore in a ``finally:`` block so SDKCE's
    in-memory ActivePatch entries remain untouched.
    """
    scene = getattr(bpy.context, "scene", None)
    s = getattr(scene, "hd2_dismember", None) if scene is not None else None
    if s is None or not s.auto_fix_on_save:
        return []
    if archive_self is not getattr(sdkce_mod.Global_TocManager, "ActivePatch", None):
        return []

    pairs, extra_mats = _sdkce_active_patch_bundle(sdkce_mod)
    if not pairs:
        return []

    bundle = PatchBundle([te for _orig, te in pairs] + extra_mats)
    orig_blobs = {
        (te.type_id, te.file_id): (te.toc_data, te.gpu_data)
        for _orig, te in pairs
    }
    reports = patch_bundle(
        bundle,
        mode=s.mode,
        slot_override=_slot_arg(s),
        skip_gore_sections=s.skip_gore_sections,
        clamp_unsupported_materials=s.clamp_unsupported_materials,
        dry_run=False,
    )

    swapped = []
    try:
        for orig, te in pairs:
            upd = bundle.get(te.file_id, te.type_id)
            old_toc, old_gpu = orig_blobs[(te.type_id, te.file_id)]
            if upd is not None and (upd.toc_data != old_toc or upd.gpu_data != old_gpu):
                snap = (
                    orig,
                    bytes(getattr(orig, "TocData", b"") or b""),
                    bytes(getattr(orig, "GpuData", b"") or b""),
                    bytes(getattr(orig, "StreamData", b"") or b""),
                    getattr(orig, "TocDataSize", None),
                    getattr(orig, "GpuResourceSize", None),
                    getattr(orig, "StreamSize", None),
                    getattr(orig, "IsModified", False),
                )
                swapped.append(snap)
                if callable(getattr(orig, "SetData", None)):
                    orig.SetData(
                        bytearray(upd.toc_data),
                        bytearray(upd.gpu_data),
                        bytearray(upd.stream_data),
                        IsModified=bool(snap[7]),
                    )
                else:
                    orig.TocData = bytearray(upd.toc_data)
                    orig.GpuData = bytearray(upd.gpu_data)
                    if hasattr(orig, "TocDataSize"):
                        orig.TocDataSize = len(upd.toc_data)
                    if hasattr(orig, "GpuResourceSize"):
                        orig.GpuResourceSize = len(upd.gpu_data)
    except Exception:
        for snap in swapped:
            _restore_entry_snapshot(snap)
        raise

    s.preview_lines = ""
    s.last_summary = _write_report(reports, "Auto-Fixed on Patch Write")
    print(f"[HD2 Dismember Guard] Auto-Fixed on Patch Write: {s.last_summary}")
    return swapped


def _hooked_to_file(archive_self, path=None):
    orig = _HOOK_STATE.get("orig_to_file")
    sdkce_mod = _HOOK_STATE.get("sdkce_mod")
    if orig is None:
        return None
    swapped = []
    try:
        if sdkce_mod is not None:
            swapped = _apply_auto_fix_for_to_file(archive_self, sdkce_mod)
        return orig(archive_self, path)
    finally:
        for snap in swapped:
            _restore_entry_snapshot(snap)


def is_sdkce_hook_active() -> bool:
    return _HOOK_STATE.get("orig_to_file") is not None


def _on_load_post(_dummy=None):
    install_sdkce_hook()


def install_sdkce_hook() -> bool:
    """Attach a non-invasive wrapper around SDKCE TocArchive.ToFile (idempotent)."""
    handlers = bpy.app.handlers.load_post
    if _HOOK_STATE.get("load_handler") is None:
        fn = bpy.app.handlers.persistent(_on_load_post)
        _HOOK_STATE["load_handler"] = fn
        if fn not in handlers:
            handlers.append(fn)

    sdkce_mod, _err = _resolve_sdkce()
    if sdkce_mod is None:
        return False

    toc_cls = getattr(sdkce_mod, "TocArchive", None)
    if toc_cls is None:
        ap = getattr(sdkce_mod.Global_TocManager, "ActivePatch", None)
        toc_cls = type(ap) if ap is not None else None
    if toc_cls is None or not callable(getattr(toc_cls, "ToFile", None)):
        return False

    # Already hooked onto this exact class
    if _HOOK_STATE.get("toc_cls") is toc_cls and getattr(toc_cls, "ToFile", None) is _hooked_to_file:
        _HOOK_STATE["sdkce_mod"] = sdkce_mod
        return True

    # If hooked on a previous SDKCE class instance, restore it first
    if _HOOK_STATE.get("orig_to_file") is not None and _HOOK_STATE.get("toc_cls") is not None:
        try:
            setattr(_HOOK_STATE["toc_cls"], "ToFile", _HOOK_STATE["orig_to_file"])
        except Exception:
            pass

    _HOOK_STATE["sdkce_mod"] = sdkce_mod
    _HOOK_STATE["toc_cls"] = toc_cls
    _HOOK_STATE["orig_to_file"] = toc_cls.ToFile
    toc_cls.ToFile = _hooked_to_file
    return True


def remove_sdkce_hook() -> None:
    """Restore SDKCE TocArchive.ToFile and detach the load_post handler."""
    orig = _HOOK_STATE.get("orig_to_file")
    toc_cls = _HOOK_STATE.get("toc_cls")
    if orig is not None and toc_cls is not None and getattr(toc_cls, "ToFile", None) is _hooked_to_file:
        try:
            toc_cls.ToFile = orig
        except Exception:
            pass
    _HOOK_STATE["sdkce_mod"] = None
    _HOOK_STATE["toc_cls"] = None
    _HOOK_STATE["orig_to_file"] = None

    fn = _HOOK_STATE.get("load_handler")
    if fn is not None:
        try:
            bpy.app.handlers.load_post.remove(fn)
        except ValueError:
            pass
        _HOOK_STATE["load_handler"] = None


def _run_active_patch(self, context, *, dry_run: bool):
    install_sdkce_hook()
    s = context.scene.hd2_dismember
    mod, err = _resolve_sdkce()
    if mod is None:
        self.report({"ERROR"}, err)
        return {"CANCELLED"}
    ap = mod.Global_TocManager.ActivePatch
    if ap is None:
        self.report({"ERROR"}, T("Enable HD2SDK Community Edition and open an ActivePatch first"))
        return {"CANCELLED"}
    pairs, extra_mats = _sdkce_active_patch_bundle(mod)
    if not pairs:
        self.report({"WARNING"}, "ActivePatch has no loaded entries")
        return {"CANCELLED"}
    bundle = PatchBundle([te for _orig, te in pairs] + extra_mats)
    orig_blobs = {
        (te.type_id, te.file_id): (te.toc_data, te.gpu_data)
        for _orig, te in pairs
    }
    try:
        reports = patch_bundle(
            bundle,
            mode=s.mode,
            slot_override=_slot_arg(s),
            skip_gore_sections=s.skip_gore_sections,
            clamp_unsupported_materials=s.clamp_unsupported_materials,
            dry_run=dry_run,
        )
        if not dry_run:
            for orig, te in pairs:
                upd = bundle.get(te.file_id, te.type_id)
                old_toc, old_gpu = orig_blobs[(te.type_id, te.file_id)]
                if upd is not None and (upd.toc_data != old_toc or upd.gpu_data != old_gpu):
                    if callable(getattr(orig, "SetData", None)):
                        orig.SetData(
                            bytearray(upd.toc_data),
                            bytearray(upd.gpu_data),
                            bytearray(upd.stream_data),
                            IsModified=True,
                        )
                    else:
                        orig.TocData = bytearray(upd.toc_data)
                        orig.GpuData = bytearray(upd.gpu_data)
                        if hasattr(orig, "TocDataSize"):
                            orig.TocDataSize = len(upd.toc_data)
                        if hasattr(orig, "GpuResourceSize"):
                            orig.GpuResourceSize = len(upd.gpu_data)
                        if hasattr(orig, "IsModified"):
                            orig.IsModified = True
        title = "Scan ActivePatch" if dry_run else "Fixed ActivePatch"
        s.preview_lines = ""
        s.last_summary = _write_report(reports, title)
        self.report({"INFO"}, s.last_summary)
        return {"FINISHED"}
    except Exception as exc:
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
    bl_options = {"REGISTER", "UNDO"}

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
    """Resolve ``(slot, source)`` for a mesh object (override -> SDKCE unit -> name)."""
    if slot_override:
        return slot_override, "override"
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
                cust_slot = parse_customization_info(UnitFile.from_bytes(tb, b"").cust_raw).get("slot", "")
            except Exception:
                cust_slot = ""
            if cust_slot:
                return cust_slot, "unit"
    return infer_slot_from_name(obj.name), "name"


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
                    if gr.group < len(vg_names) and gr.weight > 0.001 and vg_names[gr.group] != pv_name:
                        bnames.append(vg_names[gr.group])
                        ws.append(gr.weight)
                # Keep top 4 influences like game vertex buffer
                pairs = sorted(zip(ws, bnames), reverse=True)[:4]
                g2, g1_names = evaluate_vertex_dismemberment(
                    slot,
                    [p[1] for p in pairs],
                    [p[0] for p in pairs],
                    mode=s.mode,
                    available_bones=avail,
                )
                if g2 != 0:
                    flagged_indices.append(v.index)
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
            f"=== Viewport Preview (selected: {len(meshes)}, mode: {s.mode}) ===",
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
                self.report({"WARNING"}, f"{s.last_summary} — {T('No slot detected; set Slot Override first')}")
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
