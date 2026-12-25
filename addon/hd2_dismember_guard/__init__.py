"""HD2 Dismember Guard — rebuild bone_index[1] & bone_index[2] (BLENDINDICES2) for Helldivers 2 armor mods."""

bl_info = {
    "name": "HD2 Dismember Guard",
    "author": "Project",
    "version": (0, 2, 5),
    "blender": (4, 0, 0),
    "location": "3D View > Sidebar > HD2 Dismember",
    "description": "Restore Helldivers 2 dismemberment vertex streams (bone_index[1] fallback + bone_index[2] uint4 bitmask) to prevent armor stretching",
    "category": "Animation",
}

_registered = False


def register():
    global _registered
    if _registered:
        return
    import bpy
    from .blender.ops import CLASSES, HD2DismemberSettings, install_sdkce_hook
    from .blender.ui import UI_CLASSES

    for cls in (*CLASSES, *UI_CLASSES):
        bpy.utils.register_class(cls)
    bpy.types.Scene.hd2_dismember = bpy.props.PointerProperty(type=HD2DismemberSettings)
    install_sdkce_hook()
    _registered = True


def unregister():
    global _registered
    if not _registered:
        return
    import bpy
    from .blender.ops import CLASSES, remove_sdkce_hook
    from .blender.ui import UI_CLASSES

    remove_sdkce_hook()
    if hasattr(bpy.types.Scene, "hd2_dismember"):
        del bpy.types.Scene.hd2_dismember
    for cls in reversed((*CLASSES, *UI_CLASSES)):
        bpy.utils.unregister_class(cls)
    _registered = False
