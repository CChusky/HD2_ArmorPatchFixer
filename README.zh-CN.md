# 绝地潜兵2 护甲补丁批处理器 (HD2_Armor_Patch_Fixer)

[English](README.md) | 简体中文

![HD2 Dismember Guard — 修复前后对比](docs/banner_dismember_guard.png)

面向《绝地潜兵2》(Helldivers 2) 的无损护甲 `.patch_*` 与 `.zip`（含 Arsenal 格式）模组批量修复工具。无需安装 Blender 或 Python，扫描单个补丁、压缩包或整个文件夹即可修复常见的护甲导出问题：

- 断肢后顶点拉丝（缺少 `bone_index[1]` 回退骨 + `bone_index[2]` 掩码流）；
- 断口顶点绑在无 `BI1/BI2` 变体的着色器上（`alphaclip+` 等）；
- `LOD1..3` 相对 `LOD0` 偏移（例如头盔一拉远就掉到脚下）。

![HD2 护甲补丁批处理器 v0.1.2 深色模式](docs/screenshot_v0.1.2_dark.png)

## 功能

- **断肢防拉丝（默认开启）**：自动重建 `bone_index[1]`（回退骨）+ `bone_index[2]`（`vec4_uint32` 掩码），跳过 `MGibs` 血肉断面。
- **无 BI2 着色器改写 `g0` 防拉丝（默认开启）**：对 `alphaclip+` / `alphaclip` / `translucent` / `basic` / `emissive` / `scope` 等无 `BI1/BI2` 变体的面段，直接在 `bone_index[0]` 切回安全骨，不增加顶点步长。
- **LOD1–3 偏移修复（默认开启）**：仅当 `LOD1..3` 与 `LOD0` 顶点数及索引数相同但包围盒偏移超过 `0.05 m` 时，自动把 `LOD0` 的 VB/IB/`BI[0]` 同步到偏移的 `LOD1..3`。
- **支持直接读取 `.zip` / Arsenal 压缩包**：可直接扫描并修复 `.zip`（含 Arsenal 模组包及多层子目录）内的 `.patch_*` 三件套，保留 `manifest.json`、图标、目录结构与原有压缩方式等其余文件不变；不含补丁的普通 zip 会自动跳过。
- **批量界面 + 命令行**：
  - 界面支持拖放文件到 EXE / `Launch_HD2_ArmorPatchFixer.bat`、添加 `.patch_*` / `.zip` 文件或文件夹、递归扫描、独立输出或原地覆盖（自动备份到同级 `backup_时间戳/`）、只读扫描预览、进度、停止、保存日志、打开输出目录。
  - 命令行支持 `--cli --dry-run`、`-r`、`-o`、`--in-place`、`--mode` 以及各项修复开关。
- **中英文界面**：自动跟随系统语言，右上角一键切换 `中文 / EN`。
- **夜间模式**：启动时跟随 Windows 深色 / 浅色设置，右上角可一键切换 `夜间 / 浅色`；标题栏也随之切换。界面字体自动选择系统可用的中文字体（优先 `Microsoft YaHei UI`）。
- **无损**：其余顶点属性（`color`、`position`、`normal`、`tangent`、`bitangent`、`uv0..N`、`bone_weight`）逐字节保留；`StreamInfo` 与 TOC 偏移重新计算。

## 安装方式

### 方式一：独立 Windows EXE（无需安装 Python）
1. 从 [**Releases**](../../releases) 下载 `HD2_Armor_Patch_Fixer-v*-win64.zip`。
2. 解压后双击 `HD2_Armor_Patch_Fixer.exe`（也可以把 `.patch_*` 文件 / 护甲模组文件夹直接拖到 EXE 上）。
3. 在窗口中添加补丁或文件夹，然后点击「扫描预览」或「开始批量修复」。

### 方式二：从 Python 源码运行
1. 安装 **Python 3.10+**（Windows 官方安装包需包含 Tkinter）。
2. 无需安装任何第三方运行依赖。
3. 双击 `Launch_HD2_ArmorPatchFixer.bat`，或在终端执行：
   ```powershell
   python batch_tool\gui.py
   ```

## 快速上手

### 图形界面（Windows）
- 添加 `.patch_*` / `.zip` 文件或文件夹，选择输出到独立文件夹或原地覆盖，然后点击「扫描预览（不修改）」或「开始批量修复」。
- 选择原地覆盖时，会在写入前自动把原三件套（`.patch_*`、`.gpu_resources`、`.stream`）或 `.zip` 压缩包备份到同级 `backup_时间戳/`。

### 命令行
```powershell
# 只读扫描（不修改文件）
.\HD2_Armor_Patch_Fixer.exe --cli --dry-run "D:\Mods\armor_folder"

# 直接修复 Arsenal / 模组 ZIP 压缩包
.\HD2_Armor_Patch_Fixer.exe --cli -o "D:\Mods\fixed" "D:\Mods\MyArmorMod.zip"

# 批量修复到指定目录（含子文件夹）
.\HD2_Armor_Patch_Fixer.exe --cli -r -o "D:\Mods\fixed" "D:\Mods\armor_folder"

# 原地修复（自动备份到同级 backup_时间戳/）
.\HD2_Armor_Patch_Fixer.exe --cli --in-place "D:\Mods\9ba626afa44a3aa3.patch_0"
```

## Blender 插件（HD2 Dismember Guard）

[下载 Blender 断肢防拉丝插件 HD2 Dismember Guard 0.3.0](https://github.com/CChusky/HD2_ArmorPatchFixer/releases/download/v0.1.2/hd2_dismember_guard_0.3.0.zip)。在 Blender 的插件偏好设置中选择这个 ZIP 安装并启用。

- 打开 **3D 视图 > 侧栏 (N) > HD2 Dismember**。
- **随 SDK 保存自动修复**默认开启。用 SDKCE 的 **Patch Archive** 保存时，插件会修复当前补丁并回读磁盘文件。单独保存 .blend 不会触发。
- 面板分别显示当前内存和磁盘的修复数量。旧场景里手动关闭的选项会保留。手动修复方法及材质提示见[插件说明](addon/hd2_dismember_guard/README.zh-CN.md)。

## 说明

- 同一份已修复过的 `.patch_*` 再次扫描，仍可能显示 `NEEDS`（因为工具按 `bone_index[0]` 重新评估跨断口顶点），但重复执行结果是幂等一致的。
- `alphaclip+` / `alphaclip` 等无 `BI1/BI2` 变体的面段会以警告列出，并改为在 `bone_index[0]` 中钳制安全骨。
- 本工具与同仓库 `addon/hd2_dismember_guard/core/` 下的 HD2 Dismember Guard Blender 插件共享同一套解析与写入核心（插件源码也一并放在 `addon/`）。
- 如果 exe 所在目录带有低完整性 / 受限权限并弹出 `Could not create temporary directory!` 或提示拒绝访问，请把 exe 复制到普通文件夹（如桌面）后重新运行。

## 构建与发布

- 本地构建（需要 `pip install pyinstaller`）：
  ```powershell
  python build_exe.py
  ```
- 推送 `v*` 标签会触发 `.github/workflows/release.yml`，自动构建 `dist/HD2_Armor_Patch_Fixer.exe`，打包 `release/HD2_Armor_Patch_Fixer-<tag>-win64.zip`，上传工作流产物并发布 GitHub Release。
- CI（`.github/workflows/ci.yml`）会在 Ubuntu 与 Windows、Python 3.11 与 3.13 上运行单元测试。

## 运行测试

单元测试完全使用合成的 Stingray 数据，不需要本机安装《绝地潜兵2》：

```bash
python -m unittest discover -s tests -v
```

## 更新日志

### v0.1.2

- 移除了工具界面、CLI 与文档中不需要的额外修复项。
- 新增配套 HD2 Dismember Guard Blender 插件发布包（`hd2_dismember_guard_0.2.5.zip`）与说明。
- 批处理器版本号更新为 0.1.2。

### v0.1.1

- **夜间模式**：启动时读取 Windows `AppsUseLightTheme` 设置自动切换深浅色；右上角新增 `夜间 / 浅色` 切换按钮；原生标题栏随主题切换。
- **字体修复**：标题、全部 ttk 控件、列表与日志统一自动选择支持中文的系统字体（优先 `Microsoft YaHei UI`），不再用 `Segoe UI` 硬编码中文标题。
- **窗口版 `--cli`**：启动时自动附着到调用它的 PowerShell / cmd 控制台，命令行输出可见。
- **勾选框**：修正选中时勾的颜色，深浅色主题下都清晰可见。
- **构建脚本**：目标 exe 正在运行时给出明确提示。

### v0.1.0

- 首个版本：断肢 `bone_index[1]+[2]` 重建、无 BI2 着色器 `g0` 钳制、LOD1–3 偏移修复、批量 GUI / CLI、独立输出与原地备份、中英文界面。

## 版权与使用许可

**版权所有 — 仅限非商业使用，且必须署名**（详见 [LICENSE](LICENSE)）

- 版权所有 © 2026 **CCHusky** & **Aiser**（All Rights Reserved）。
- 允许个人玩家及 Mod 作者免费用于非商业用途（自用、教学或修复免费分享的 Mod），允许在保留全部版权文件的前提下免费转发未修改的官方原版。
- **必须署名**：引用、推荐、制作视频教程或原样转载时，必须清晰署名 **CCHusky 和 Aiser** 并附带原仓库链接。
- **未经书面授权禁止商用与禁止公开发布二改/衍生版本**（不得打包进付费整合包、收费代修服务或擅自修改重分发）。
