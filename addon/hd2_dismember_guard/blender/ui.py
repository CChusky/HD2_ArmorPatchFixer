"""Sidebar panel UI for HD2 Dismember Guard."""
from __future__ import annotations

import bpy

from .i18n import T
from .ops import REPORT_TEXT_NAME, is_sdkce_hook_active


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
        box.label(text=T("Rule Options"), icon="MOD_ARMATURE")
        box.prop(s, "mode", text=T("Mode"))
        box.prop(s, "slot_override", text=T("Slot Override"))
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
        box.label(text=T("SDKCE ActivePatch"), icon="MODIFIER")
        box.prop(s, "auto_fix_on_save", text=T("Auto-Fix on Patch Write"))
        if s.auto_fix_on_save and not is_sdkce_hook_active():
            box.label(text=T("SDKCE hook waiting for ActivePatch/SDKCE"), icon="INFO")
        row = box.row(align=True)
        row.operator("hd2_dismember.scan_active", text=T("Scan ActivePatch"), icon="VIEWZOOM")
        row.operator("hd2_dismember.fix_active", text=T("Fix ActivePatch"), icon="EXPORT")

        box = layout.box()
        box.label(text=T("Viewport Preview"), icon="EDITMODE_HLT")
        row = box.row(align=True)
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
