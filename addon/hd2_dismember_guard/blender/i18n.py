"""Minimal bilingual EN / zh_HANS translation helper for Blender 4.x/5.x."""
from __future__ import annotations

_ZH: dict[str, str] = {
    "HD2 Dismember": "HD2 断肢防拉丝",
    "Patch File": "补丁文件",
    "Input Patch": "输入补丁",
    "Output Patch": "输出补丁",
    "Rule Options": "规则选项",
    "Mode": "换绑模式",
    "Slot Owner (Vanilla)": "部位归属（原版默认）",
    "Always remap cross-cut weights onto the slot's surviving anchor bone": "始终把跨断口骨骼权重切回当前槽位保留的安全骨",
    "Dominant Side (Custom)": "主权重侧（自定义合并）",
    "Keep whichever side of a cut has higher weight sum per vertex": "按每个顶点哪一侧权重更高来保留，适合合并全身模型",
    "Slot Override": "覆盖槽位",
    "Auto": "自动读取",
    "Read HelldiverCustomizationSlot from each .unit": "从每个 .unit 的 CustomizationInfo 自动读取槽位",
    "Skip Gore (MGibs)": "跳过血肉断面 (MGibs)",
    "Leave gore material sections (0xa781f50f508ed81b) untouched": "保留 gore 材质面段（0xa781f50f508ed81b）不改动",
    "Clamp Unsupported Shaders": "无 BI2 着色器改写 g0 防拉丝",
    "For alphaclip+/alphaclip/translucent/basic/emissive/scope (0 BI1/BI2 variants), redirect cross-cut bones directly in bone_index[0]": "针对 alphaclip+/alphaclip/translucent/basic/emissive/scope（无 BI1/BI2 变体），直接在 bone_index[0] 切回安全骨以防拉丝",
    "Scan Patch": "扫描补丁",
    "Fix Patch File": "修复并输出补丁",
    "SDKCE ActivePatch": "SDK 当前补丁 · 断肢防拉丝",
    "Auto-Fix on Patch Write": "随 SDK 保存自动修复",
    "SDK save connected": "已接入 SDK 保存",
    "SDK save not connected": "尚未接入 SDK 保存",
    "Auto-fix is off": "已关闭自动修复",
    "No active patch": "SDK 尚未加载补丁",
    "Checking current patch...": "正在核对当前补丁…",
    "In memory: {}/{}": "当前补丁已修复 {}/{} 个 Unit",
    "On disk: {}/{}": "磁盘已核实 {}/{} 个 Unit",
    "Still needed: {}": "仍需修复 {} 个 Unit",
    "Cannot verify disk file": "无法核验磁盘补丁",
    "No patch file on disk": "当前路径尚无补丁文件",
    "No applicable fixes detected": "未检出适用的修复项",
    "Write or verification failed": "写入或回读验证失败",
    "Saved and verified · {} changed": "保存并回读通过 · 本次改动 {} 个",
    "Export copy verified": "已核验导出副本",
    "Memory only · {} changed": "仅写入内存 · 本次改动 {} 个",
    "Some shaders ignore BI2": "部分材质不读取 BI2",
    "Review Clamp Unsupported Shaders": "请检查下方的 g0 改写选项",
    "Scanned {} units · {} warnings": "扫描 {} 个 Unit · {} 条提示",
    "Scan ActivePatch": "重新检查",
    "Fix ActivePatch": "修复当前补丁",
    "Viewport Preview": "视口预览",
    "Preview Cut Vertices": "预览断肢接缝顶点",
    "Add/refresh HD2_DISMEMBER_PREVIEW vertex group on active mesh": "在当前选中网格上创建/刷新 HD2_DISMEMBER_PREVIEW 顶点组",
    "Clear Preview Group": "清除预览顶点组",
    "Clear Preview": "清除预览高亮",
    "Last Report": "最近结果",
    "Details saved in text block: {}": "详细报告已写入文本块：{}",
    "No input patch selected": "请先选择输入 .patch_* 文件",
    "Input patch does not exist": "输入补丁文件不存在",
    "Select a mesh object first": "请先选中一个网格物体",
    "Select at least one mesh object first": "请先选择至少一个网格物体",
    "Enable HD2SDK Community Edition and open an ActivePatch first": "请先启用 HD2SDK Community Edition 并打开 ActivePatch",
    "Multiple SDKCE instances found; keep only one active": "检测到多个 SDKCE 实例，请只保留一个启用",
    "No slot detected; set Slot Override first": "未能自动识别部位，请先手动选择覆盖槽位",
    "Meshes with seams:": "有接缝的网格：",
    "No seams found in selected supported meshes": "所选可断肢网格中未检测到接缝顶点",
    "Cleared preview group on {} mesh(es)": "已清除 {} 个网格的预览顶点组",
    "Cleared preview highlight on {} mesh(es)": "已清除 {} 个网格的预览高亮",
}


def is_zh() -> bool:
    try:
        import bpy

        loc = getattr(bpy.context.preferences.view, "language", "") or ""
        return loc.lower().startswith("zh")
    except Exception:
        return False


def T(msg: str) -> str:
    if is_zh():
        return _ZH.get(msg, msg)
    return msg
