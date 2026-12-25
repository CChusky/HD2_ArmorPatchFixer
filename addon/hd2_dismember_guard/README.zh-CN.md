# HD2 断肢防拉丝插件（HD2 Dismember Guard）

独立的 Blender 4.x / 5.x 插件，用于为《绝地潜兵 2》自定义护甲模组无损补回缺失的断肢换绑顶点流（`bone_index[1]` 回退骨索引 + `bone_index[2]` `vec4_uint32` 掩码），解决断肢后顶点拉丝问题。

## 原理（已从游戏二进制与 DXBC 着色器实证）

- 原版内衬/肢体 Unit 携带 **3 组** `bone_index` 顶点流：
  - `bone_index[0]`（`vec4_uint8`，`BLENDINDICES0`）：正常状态蒙皮骨索引；
  - `bone_index[1]`（`vec4_uint8`，`BLENDINDICES1`）：断肢后的安全骨索引（如 `head → neck`、`l_thigh/r_thigh → hips`、`l_clavicle/chest → l_shoulder`、`spine1 → hips`、`l_thigh → l_knee`）；
  - `bone_index[2]`（`vec4_uint32`，`BLENDINDICES2`，仅分量 0 非零）：由顶点着色器执行 `any((BLENDINDICES2 & asuint(skin_weight_overrides)) != 0)` 判定是否从 `g0` 切到 `g1`。
- `HD2SDK-CommunityEdition` 默认只导入导出第 0 组，且即使关闭 `Force1Group` 也只能写出 `vec4_uint8`，无法生成 `vec4_uint32` 掩码流。

## 使用方法

1. 按原有流程用 `HD2SDK-CommunityEdition`（或 `hd2_native_physics`）导出护甲补丁。
2. 打开 **3D 视图 → N 面板 → HD2 Dismember（HD2 断肢防拉丝）**。
3. 使用「扫描补丁 / 修复并输出补丁」（或直接对 `ActivePatch` 操作），插件会无损保留 `color`/`position`/`normal`/`uv`/`bone_weight` 等全部原始字节，仅补回 `g1 + g2` 并重算 `StreamInfo` 与 TOC 偏移。
4. 可选：在网格物体上指定槽位后点击「预览断肢接缝顶点」，在 `HD2_DISMEMBER_PREVIEW` 顶点组里预览将被标记的顶点。

## 材质模板支持矩阵（已通过 `D3DDisassemble` 逐个反汇编核实）

- **原生自带 `BLENDINDICES1 + BLENDINDICES2`（`g1 + g2`）**：`advanced`（高级，9 变体）、`armorlut`（10 变体）、`basic+` / `basic+OLD_SEAF`（6 变体）、`original`（9 变体），以及原版护甲母材质（`9e0a4db5c90ed6d3`、`4bf423fe007d2dbb`、`5a4597ed9ab5f84f`）。
- **无 `BI1/BI2` 变体（含原版 `base:18235e0c` 均为 `0`）**：`alphaclip+`、`alphaclip`、`translucent`、`basic`、`basic+OLD`、`emissive`、`scope`。
  - 使用这些材质时，光塞 `g1 + g2` 着色器根本不会读。
  - 可在面板勾选「**无 BI2 着色器改写 g0 防拉丝**」：仅对这些面段直接把跨断口骨索引切回本侧安全骨（保持原 stride、不改共享着色器），同样能消除断肢拉丝。

## 注意事项

- 本版已完成原版 B-01 逐顶点对账与 Blender 4.3 烟雾测试，尚未进行自定义护甲实机测试。
