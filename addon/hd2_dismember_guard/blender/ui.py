"""Sidebar panel UI for HD2 Dismember Guard."""
from __future__ import annotations

import bpy

from .i18n import T
from .ops import REPORT_TEXT_NAME, active_status, is_sdkce_hook_active


class HD2_PT_dismember_panel(bpy.types.Panel):
    bl_label = "HD2 Dismember"
    bl_idname = "HD2_PT_dismember_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "HD2 Dismember"

    def draw(self, context):
        layout = self.layout
        s = context.scene.hd2_dismember

        box = layout.box()
        box.label(text=T("SDKCE ActivePatch"), icon="MODIFIER")
        name, status = active_status(s)
        if name:
            box.label(text=name, icon="FILE")
        box.prop(s, "auto_fix_on_save", text=T("Auto-Fix on Patch Write"))
        if s.auto_fix_on_save:
            if is_sdkce_hook_active():
                box.label(text=T("SDK save connected"), icon="LINKED")
            else:
                box.label(text=T("SDK save not connected"), icon="ERROR")
        else:
            box.label(text=T("Auto-fix is off"), icon="INFO")
        if status.get("error"):
            if status.get("action") == "failed":
                box.label(text=T("Write or verification failed"), icon="ERROR")
            box.label(text=status["error"], icon="ERROR")
        elif not name:
            box.label(text=T("No active patch"), icon="INFO")
        elif not status:
            box.label(text=T("Checking current patch..."), icon="TIME")
        else:
            total = status["total"]
            ready = status["ready"]
            disk = status["disk"]
            if total:
                box.label(text=T("In memory: {}/{}").format(ready, total),
                          icon="CHECKMARK" if ready == total else "ERROR")
                if ready < total:
                    box.label(text=T("Still needed: {}").format(total - ready))
                if disk is not None:
                    box.label(text=T("On disk: {}/{}").format(disk, total),
                              icon="CHECKMARK" if disk == total else "ERROR")
                elif status["disk_error"]:
                    box.label(text=T("Cannot verify disk file"), icon="ERROR")
                else:
                    box.label(text=T("No patch file on disk"), icon="INFO")
            else:
                box.label(text=T("No applicable fixes detected"), icon="INFO")
            if status["action"] == "saved":
                box.label(text=T("Saved and verified · {} changed").format(status["changed"]), icon="FILE_TICK")
            elif status["action"] == "exported":
                box.label(text=T("Export copy verified"), icon="EXPORT")
            elif status["action"] == "applied":
                box.label(text=T("Memory only · {} changed").format(status["changed"]), icon="INFO")
            if status.get("checked") or status.get("blocked"):
                box.label(text=T("Torso routes {} · blocked {}").format(status["checked"], status["blocked"]),
                          icon="ERROR" if status["blocked"] else "INFO")
            if status.get("unknown_materials"):
                box.label(text=T("Unverified materials on {} units").format(status["unknown_materials"]), icon="ERROR")
            if status.get("uv"):
                box.label(text=T("UV protection on {} units").format(status["uv"]))
            if status["unsupported"]:
                box.label(text=T("Some shaders ignore BI2"), icon="ERROR")
                box.label(text=T("Review Clamp Unsupported Shaders"))
            box.label(text=T("Scanned {} units · {} warnings").format(status["units"], status["warnings"]))
            if status["action"] != "scan" or status.get("reported"):
                box.label(text=REPORT_TEXT_NAME, icon="TEXT")
        row = box.row(align=True)
        row.enabled = bool(name)
        row.operator("hd2_dismember.scan_active", text=T("Scan ActivePatch"), icon="VIEWZOOM")
        row.operator("hd2_dismember.fix_active", text=T("Fix ActivePatch"), icon="EXPORT")

        box = layout.box()
        box.label(text=T("Rule Options"), icon="MOD_ARMATURE")
        box.prop(s, "prevent_breakup", text=T("Prevent character breakup"))
        if s.prevent_breakup:
            box.label(text=T("Merge parts into Torso, hide originals"), icon="ARMATURE_DATA")
            box.label(text=T("Experimental UV shift · check textures"))
            box.label(text=T("Active patch parts only. Visual effect only."))
            box.label(text=T("Apply or auto-save changes the patch"), icon="ERROR")
            box.label(text=T("Reload the original to undo"))
        box = box.column()
        box.enabled = not s.prevent_breakup
        box.prop(s, "protect_parts", text=T("Protect torso and helmet visibility"))
        if s.protect_parts and not s.prevent_breakup:
            box.label(text=T("UV0 shift · parts stay separate"))
        box.prop(s, "unknown_slot", text=T("Unidentified Units"))
        box.prop(s, "skip_gore_sections", text=T("Skip Gore (MGibs)"))
        box.prop(s, "clamp_unsupported_materials", text=T("Clamp Unsupported Shaders"))

        box = layout.box()
        box.label(text=T("Patch File"), icon="FILE_FOLDER")
        box.prop(s, "input_patch", text=T("Input Patch"))
        box.prop(s, "output_patch", text=T("Output Patch"))
        row = box.row(align=True)
        row.operator("hd2_dismember.scan_file", text=T("Scan Patch"), icon="VIEWZOOM")
        row.operator("hd2_dismember.fix_file", text=T("Fix Patch File"), icon="CHECKMARK")

        box = layout.box()
        box.label(text=T("Viewport Preview"), icon="EDITMODE_HLT")
        row = box.row(align=True)
        row.enabled = not s.prevent_breakup
        row.operator("hd2_dismember.preview", text=T("Preview Cut Vertices"), icon="VERTEXSEL")
        row.operator("hd2_dismember.clear_preview", text=T("Clear Preview"), icon="X")

        if s.last_summary:
            box = layout.box()
            box.label(text=T("Last Report"), icon="TEXT")
            box.label(text=s.last_summary)
            if s.preview_lines:
                col = box.column(align=True)
                col.label(text=T("Meshes with seams:"), icon="ERROR")
                lines = [ln for ln in s.preview_lines.splitlines() if ln.strip()]
                limit = 16
                for ln in lines[:limit]:
                    col.label(text=ln)
                if len(lines) > limit:
                    col.label(text=f"... (+{len(lines) - limit})")
            box.label(text=T("Details saved in text block: {}").format(REPORT_TEXT_NAME))


UI_CLASSES = (HD2_PT_dismember_panel,)
