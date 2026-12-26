# HD2 断肢防拉丝插件（HD2 Dismember Guard）

独立的 Blender 4.x / 5.x 插件，用于为《绝地潜兵 2》自定义护甲模组无损补回缺失的断肢换绑顶点流（`bone_index[1]` 回退骨索引 + `bone_index[2]` `vec4_uint32` 掩码），解决断肢后顶点拉丝问题。

## 原理（已从游戏二进制与 DXBC 着色器实证）

- 原版内衬/肢体 Unit 携带 **3 组** `bone_index` 顶点流：
  - `bone_index[0]`（`vec4_uint8`，`BLENDINDICES0`）：正常状态蒙皮骨索引；
  - `bone_index[1]`（`vec4_uint8`，`BLENDINDICES1`）：断肢后的安全骨索引（如 `head → neck`、`l_thigh/r_thigh → hips`、`l_clavicle/chest → l_shoulder`、`spine1 → hips`、`l_thigh → l_knee`）；
  - `bone_index[2]`（`vec4_uint32`，`BLENDINDICES2`，仅分量 0 非零）：由顶点着色器执行 `any((BLENDINDICES2 & asuint(skin_weight_overrides)) != 0)` 判定是否从 `g0` 切到 `g1`。
- `HD2SDK-CommunityEdition` 默认只导入导出第 0 组，且即使关闭 `Force1Group` 也只能写出 `vec4_uint8`，无法生成 `vec4_uint32` 掩码流。

## Blender 0.3.0 使用方法

1. 启用 HD2SDK Community Edition 和本插件，打开 SDK 补丁。在 3D 视图的 N 面板打开 **HD2 Dismember**，顶部显示当前文件名、保存接入状态、内存与磁盘的匹配数。加载、切换和内容变化后会自动复查，检查过程不写入补丁。
2. **随 SDK 保存自动修复** 默认开启，保留旧场景明确保存的关闭选择。用 SDK 的 **Patch Archive** 写入时，插件在 SDK 序列化前更新当前补丁，成功后保留内存修复并核对磁盘 Unit。保存 .blend 不触发。导出 ZIP 时核对 SDK 的导出副本，原路径磁盘状态单列。
3. 数字的分母为按当前规则能重建的 Unit，分子为与目标字节相同的 Unit。已有相同内容也计入，不能据此追溯由谁写入。跳过项不计入。仅改写 g0 后若已没有跨断口顶点，重新检查可能显示无适用项。着色器提示独立于内容核对。
4. **重新检查** 不写入。**修复当前补丁** 只写内存。手动检查、手动修复及自动保存的明细见 Blender 文本块 HD2_Dismember_Report。SDK 写入或回读失败会报错并回退本次换入的内存数据，磁盘文件可能已部分写入。
5. 独立文件仍可使用「扫描补丁 / 修复并输出补丁」。可选中网格并指定槽位，用「预览断肢接缝顶点」查看受影响顶点。

## 材质模板支持矩阵（已通过 `D3DDisassemble` 逐个反汇编核实）

- **原生自带 `BLENDINDICES1 + BLENDINDICES2`（`g1 + g2`）**：`advanced`（高级，9 变体）、`armorlut`（10 变体）、`basic+` / `basic+OLD_SEAF`（6 变体）、`original`（9 变体），以及原版护甲母材质（`9e0a4db5c90ed6d3`、`4bf423fe007d2dbb`、`5a4597ed9ab5f84f`）。
- **无 `BI1/BI2` 变体（含原版 `base:18235e0c` 均为 `0`）**：`alphaclip+`、`alphaclip`、`translucent`、`basic`、`basic+OLD`、`emissive`、`scope`。
  - 使用这些材质时，光塞 `g1 + g2` 着色器根本不会读。
  - 可在面板勾选「**无 BI2 着色器改写 g0 防拉丝**」：仅对这些面段直接把跨断口骨索引切回本侧安全骨（保持原 stride、不改共享着色器），同样能消除断肢拉丝。

## 注意事项

- 本版已完成原版 B-01 逐顶点对账与 Blender 4.3 烟雾测试，尚未进行自定义护甲实机测试。
