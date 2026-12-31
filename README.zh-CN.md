# 绝地潜兵2 护甲补丁批处理器 (HD2_Armor_Patch_Fixer)

## 0.5.0 胸甲断肢检查与多层护甲合并

独立版与 Blender 插件共用同一版本号，两个安装包均可从[同一发布页](https://github.com/CChusky/HD2_ArmorPatchFixer/releases/latest)下载。

普通防拉丝默认保留原始 UV 和活体蒙皮。只对触发了规则的胸甲核对事件节点和表，按已验证的资源 ID 或补丁内唯一兼容的表补齐。报告中的 checked 或 restored 说明事件条件已核对，blocked 表示未处理。材质支持和 UV 改动单独列出。需要单独修改 UV0 时用 --part-visibility，允许改变不支持备用骨骼的材质的活体权重时用 --clamp。

“阻止角色被击碎”默认关闭。开启后外甲和内衬按体型合入胸甲，隐藏源部件，已识别的单格 UV0 会做可见性保护。支持合并已验证的单状态紧凑物理链，复杂状态机或资源冲突会中止导出。此功能只改变显示，不改变伤害和死亡逻辑。保留未处理原件以恢复分件。头盔随胸甲固定，请配套使用。游戏内需观察爆炸后显示和贴图。

## 0.2.3 断肢时按顶点所属 Unit 换绑

普通防拉丝按每个 Unit 的部位确定断开后的备用骨骼，跨断口权重再大也不改变归属。保留独立的「阻止角色被击碎」功能，默认关闭。旧命令行请移除 `--mode` 及其参数。

## 0.2.2 普通防拉丝 · 防止躯干和头盔被裁掉

默认关闭，启用后保留分件、正常断肢及头盔换绑。无需勾选「阻止角色被击碎」。对已识别材质的单格 float32 UV0，V 下移两格，避开按 UV 取位的隐藏判断。报告分别列出 Torso 和 Helmet 的处理量。断腰回放支持躯干修正，头盔是预防性处理，未证实其消失由这一判断触发。若出现贴图异常，重新载入原始副本并关闭该选项，命令行使用 `--no-part-visibility`。关闭不会逆向移动已保存的 UV。

**阻止角色被击碎**（0.2.1，实验性，默认关闭）。勾选后按体型合并同一补丁内的角色部件到胸腔，隐藏原部件，保留蒙皮。命令行使用 `--cli --prevent-breakup`，可加 `--dry-run` 预检。该模式替代普通修复和 LOD 校正。只影响外观，不取消伤害或物理事件。头盔随衣服固定，混搭可能缺头或叠头。建议输出到新目录，恢复分件需原始补丁。不同外观冲突时请分包处理。

从 0.2.1 开始，已验证的材质会将 UV0 的 V 坐标下移两个整格，减少断腰后整身被裁掉的风险。已有合并包也能再次处理。仅处理 UV0 的 V 在 0 至 1 的 float32 网格，无法安全调整时报告警告。若材质不使用重复采样，贴图可能异常。实测请同时检查存活时外观与爆炸后显示。

[English](README.md) | 简体中文

![HD2 Dismember Guard — 修复前后对比](docs/banner_dismember_guard.png)

面向《绝地潜兵2》(Helldivers 2) 的无损护甲 `.patch_*` 与 `.zip`（含 Arsenal 格式）模组批量修复工具。无需安装 Blender 或 Python，扫描单个补丁、压缩包或整个文件夹即可修复常见的护甲导出问题：

- 断肢后顶点拉丝（缺少 `bone_index[1]` 回退骨 + `bone_index[2]` 掩码流）；
- 断口顶点绑在无 `BI1/BI2` 变体的着色器上（`alphaclip+` 等）；
- `LOD1..3` 相对 `LOD0` 偏移（例如头盔一拉远就掉到脚下）。

![HD2 护甲补丁批处理器 v0.1.2 深色模式](docs/screenshot_v0.1.2_dark.png)

## 功能

- **断肢防拉丝（默认开启）**：自动重建 `bone_index[1]`（回退骨）+ `bone_index[2]`（`vec4_uint32` 掩码），跳过 `MGibs` 血肉断面。
- **无 BI2 着色器改写 `g0` 防拉丝（默认关闭）**：对 `alphaclip+` / `alphaclip` / `translucent` / `basic` / `emissive` / `scope` 等无 `BI1/BI2` 变体的面段，直接在 `bone_index[0]` 切回安全骨，不增加顶点步长。
- **LOD1–3 偏移修复（默认开启）**：仅当 `LOD1..3` 与 `LOD0` 顶点数及索引数相同但包围盒偏移超过 `0.05 m` 时，自动把 `LOD0` 的 VB/IB/`BI[0]` 同步到偏移的 `LOD1..3`。
- **支持直接读取 `.zip` / Arsenal 压缩包**：可直接扫描并修复 `.zip`（含 Arsenal 模组包及多层子目录）内的 `.patch_*` 三件套，保留 `manifest.json`、图标、目录结构与原有压缩方式等其余文件不变；不含补丁的普通 zip 会自动跳过。
- **批量界面 + 命令行**：
  - 界面支持拖放文件到 EXE / `Launch_HD2_ArmorPatchFixer.bat`、添加 `.patch_*` / `.zip` 文件或文件夹、递归扫描、独立输出或原地覆盖（自动备份到同级 `backup_时间戳/`）、只读扫描预览、进度、停止、保存日志、打开输出目录。
  - 命令行支持 `--cli --dry-run`、`-r`、`-o`、`--in-place` 以及各项修复开关。
- **中英文界面**：自动跟随系统语言，右上角一键切换 `中文 / EN`。
- **夜间模式**：启动时跟随 Windows 深色 / 浅色设置，右上角可一键切换 `夜间 / 浅色`；标题栏也随之切换。界面字体自动选择系统可用的中文字体（优先 `Microsoft YaHei UI`）。
- **顶点数据**　普通防拉丝默认保留活体权重和 UV。LOD 修复、可见性保护、权重钳制和部件合并可能改动顶点数据，请保留原始补丁。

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

从 [GitHub Releases](https://github.com/CChusky/HD2_ArmorPatchFixer/releases) 选择插件压缩包。当前源码对应 HD2 Dismember Guard 0.5.0。在 Blender 的插件偏好设置中选择 `hd2_dismember_guard_0.5.0.zip` 安装并启用。

- 打开 **3D 视图 > 侧栏 (N) > HD2 Dismember**。
- **随 SDK 保存自动修复**默认开启。用 SDKCE 的 **Patch Archive** 保存时，插件会修复当前补丁并回读磁盘文件。单独保存 .blend 不会触发。
- 面板分别显示当前内存和磁盘的修复数量。旧场景里手动关闭的选项会保留。手动修复方法及材质提示见[插件说明](addon/hd2_dismember_guard/README.zh-CN.md)。

## 说明

- 同一份已修复过的 `.patch_*` 再次扫描，仍可能显示 `NEEDS`（因为工具按 `bone_index[0]` 重新评估跨断口顶点），但重复执行结果是幂等一致的。
- `alphaclip+` / `alphaclip` 等无 `BI1/BI2` 变体的面段会以警告列出。仅显式启用 `--clamp` 后才在 `bone_index[0]` 中钳制安全骨。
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
