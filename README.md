# Helldivers 2 Armor Patch Batch Fixer (HD2_Armor_Patch_Fixer)

## 0.5.0 Chest event checks and layered armor

HD2 Armor Patch Fixer and HD2 Dismember Guard share one version. Download both packages from the [same release](https://github.com/CChusky/HD2_ArmorPatchFixer/releases/latest).

Normal mode preserves live skin weights and UVs by default. Torso checks use the event node and row order for each affected cut. Missing rows require a verified Unit ID or an unambiguous compatible table in the patch. Reports separate event readiness, material information and UV edits. Use --part-visibility for optional UV0 protection and --clamp to permit live weight changes on unsupported materials.

Prevent character breakup is an optional visual merge. It keeps both armor and liner layers, hides source parts and protects eligible single-tile UV0 material draws from clipping. Matching compact single-state physics chains are transferred. Unsupported state machines and conflicts stop the merge. Keep the original for recovery. The helmet is attached to the chest, so use the matching set. Check post-explosion visibility and texture sampling in game.

## 0.2.3 Vertex ownership follows the Unit

The Unit determines the fallback bones on a cut, regardless of weight ratios. Prevent Breakup remains a separate, opt-in merge. Remove the obsolete `--mode` argument and its value from existing commands.

## 0.2.2 · Protect torso and helmet visibility

Off by default in normal mode. Preserves separate armor, dismemberment and head binding. Shifts single-tile float32 UV0 V by two tiles on recognized materials to avoid UV mask clipping. The helmet change is preventive. If textures look wrong, reload the original and disable this option or pass `--no-part-visibility`. Disabling the option does not undo saved edits.

**Prevent character breakup** (0.2.1, experimental, off by default). Use the checkbox or `--cli --prevent-breakup` with optional `--dry-run`. Merges matching armor in each patch into Torso by body type and hides original parts, replacing regular and LOD fixes. Visual only. Damage and physics are unchanged. Helmets stay with the outfit, so mixing gear can duplicate or remove the head. Keep an original copy to restore separate parts. Split conflicting variants into separate patches.

Starting with 0.2.1, verified materials use a two-tile downward UV0 V shift to avoid clipping after a waist cut. Existing merged files can be upgraded. Only float32 V in [0, 1] is shifted. Check warnings and inspect textures in game, as non-repeating samplers may show artifacts.

English | [简体中文](README.zh-CN.md)

![HD2 Dismember Guard — Before / After](docs/banner_dismember_guard.png)

A standalone, lossless batch fixer for **Helldivers 2** armor `.patch_*` mods and `.zip` (including Arsenal-format) mod archives. It scans a patch, archive, or whole folder and repairs common armor export bugs without requiring Blender or Python to be installed:

- missing dismemberment fallback bone streams;
- cross-cut vertices bound to shaders without `BI1/BI2` variants (`alphaclip+`, etc.);
- `LOD1..3` meshes shifted relative to `LOD0` (for example, a helmet dropping under your feet when zooming out).

![HD2 Armor Patch Fixer v0.1.2 dark mode](docs/screenshot_v0.1.2_dark.png)

## Features

- **Dismemberment anti-stretch (default on)**: rebuilds `bone_index[1]` (fallback bone indices) + `bone_index[2]` (`vec4_uint32` mask), skipping `MGibs` gore sections.
- **Clamp non-BI2 shaders in `g0` (default off)**: for `alphaclip+` / `alphaclip` / `translucent` / `basic` / `emissive` / `scope` sections that have no `BI1/BI2` variants, clamps cross-cut bone indices directly in `bone_index[0]` without changing the vertex stride.
- **LOD1–3 shift repair (default on)**: only when `LOD1..3` share the same vertex count and index count with `LOD0` but the bounding box shifted by more than `0.05 m`, syncs `LOD0`'s VB/IB/`BI[0]` to the shifted LODs.
- **ZIP / Arsenal archive support**: directly scans and repairs `.patch_*` triplets inside `.zip` archives (including Arsenal-format packages and nested folders), while preserving untouched entries such as `manifest.json`, icons, directory layout, and compression method. Unrelated `.zip` files without patches are safely skipped.
- **Batch GUI and CLI**:
  - GUI supports drag-and-drop onto the EXE / `Launch_HD2_ArmorPatchFixer.bat`, adding `.patch_*` / `.zip` files or folders, recursive scanning, separate-output or in-place mode (automatic backup to `backup_<timestamp>/`), scan-only preview, progress, stop, log saving and opening the output folder.
  - CLI supports `--cli --dry-run`, `-r`, `-o`, `--in-place`, and per-fix toggles.
- **Bilingual UI**: follows the system language and switches live between `中文 / EN`.
- **Dark mode**: follows the Windows dark/light setting at startup and can be toggled in the top-right corner (`夜间 / 浅色`); the title bar follows the theme too. Uses a CJK-capable system font (prefers `Microsoft YaHei UI`).
- **Vertex data** — The default anti-stretch pass preserves live weights and UVs. LOD repair, visibility protection, clamping and merging can change vertex data. Keep a copy of the original patch.

## Installation

### Option 1: Standalone Windows EXE (No Python Required)
1. Download `HD2_Armor_Patch_Fixer-v*-win64.zip` from [**Releases**](../../releases).
2. Extract `HD2_Armor_Patch_Fixer.exe` and double-click it (or drag and drop a `.patch_*` file / armor mod folder directly onto the EXE).
3. Add patches or folders in the window, then click **Scan (Dry Run)** (`扫描预览`) or **Batch Fix** (`开始批量修复`).

### Option 2: Run from Python Source
1. Install **Python 3.10+** (standard installer with Tkinter enabled on Windows).
2. No third-party runtime packages are required.
3. Double-click `Launch_HD2_ArmorPatchFixer.bat`, or run:
   ```powershell
   python batch_tool\gui.py
   ```

## Quick Start

### Graphical Interface (Windows)
- Add `.patch_*` / `.zip` files or folders, choose separate output or in-place overwrite, then click **Scan (Dry Run)** or **Batch Fix**.
- When in-place overwrite is selected, the original triplet (`.patch_*`, `.gpu_resources`, `.stream`) or `.zip` archive is backed up to `backup_<timestamp>/` before writing.

### Command Line
```powershell
# Scan only (no files modified)
.\HD2_Armor_Patch_Fixer.exe --cli --dry-run "D:\Mods\armor_folder"

# Fix an Arsenal / mod ZIP archive directly
.\HD2_Armor_Patch_Fixer.exe --cli -o "D:\Mods\fixed" "D:\Mods\MyArmorMod.zip"

# Batch fix to an output directory (including subfolders)
.\HD2_Armor_Patch_Fixer.exe --cli -r -o "D:\Mods\fixed" "D:\Mods\armor_folder"

# In-place fix (automatic backup to backup_<timestamp>/)
.\HD2_Armor_Patch_Fixer.exe --cli --in-place "D:\Mods\9ba626afa44a3aa3.patch_0"
```

## Blender Add-on (HD2 Dismember Guard)

Choose the add-on ZIP from [GitHub Releases](https://github.com/CChusky/HD2_ArmorPatchFixer/releases). This source tree contains HD2 Dismember Guard 0.5.0. Install `hd2_dismember_guard_0.5.0.zip` in Blender's add-on preferences and enable it.

- Open **3D View > Side Panel (N) > HD2 Dismember**.
- **Auto-Fix on Patch Write** is enabled by default. Use SDKCE **Patch Archive** to apply fixes to the current patch and verify the saved file. Saving a .blend does not trigger this.
- Check the separate counts for memory and disk. Existing scenes retain an explicit off setting. See the [add-on guide](addon/hd2_dismember_guard/README.md) for manual fixes and shader warnings.

## Notes

- Re-scanning an already fixed `.patch_*` may still report `NEEDS` because the tool re-evaluates cross-cut vertices from `bone_index[0]`; repeated runs are idempotent.
- Sections such as `alphaclip+` and `alphaclip` without `BI1/BI2` variants produce a warning. Editing `bone_index[0]` requires opting in with `--clamp`.
- The batch tool shares the parser/writer core under `addon/hd2_dismember_guard/core/` with the companion HD2 Dismember Guard Blender add-on source also included in this repository.
- If the EXE is launched from a directory with restrictive integrity/permission settings and reports `Could not create temporary directory!` or access denied, copy it to a normal folder (for example the Desktop) and run it again.

## Building & Releasing

- Local build (requires `pip install pyinstaller`):
  ```powershell
  python build_exe.py
  ```
- Pushing a `v*` tag triggers `.github/workflows/release.yml`, which builds `dist/HD2_Armor_Patch_Fixer.exe`, packages `release/HD2_Armor_Patch_Fixer-<tag>-win64.zip`, uploads the workflow artifact, and publishes a GitHub Release.
- CI (`.github/workflows/ci.yml`) runs the unit tests on Ubuntu and Windows with Python 3.11 and 3.13.

## Running Tests

The unit test suite is self-contained using synthetic Stingray binaries and requires no local Helldivers 2 installation:

```bash
python -m unittest discover -s tests -v
```

## Changelog

### v0.1.2

- Removed an unnecessary extra fix from the tool, GUI, CLI, and documentation.
- Added the companion HD2 Dismember Guard Blender add-on release package (`hd2_dismember_guard_0.2.5.zip`) and documentation.
- Batch fixer version bumped to 0.1.2.

### v0.1.1

- **Dark mode**: follows the Windows `AppsUseLightTheme` setting at startup; adds a `夜间 / 浅色` (`Dark / Light`) toggle in the top-right corner; the native title bar follows the theme.
- **Font fix**: automatically selects a CJK-capable system font (prefers `Microsoft YaHei UI`) for the title, all ttk widgets, lists, and log; no longer hard-codes `Segoe UI` for the Chinese title.
- **CLI in windowed builds**: attaches to the caller's console for `--cli` so output is visible when started from PowerShell / cmd.
- **Checkbox indicator**: fixed the check-mark color so selected state is visible in both themes.
- **Build script**: prints an explicit message if the target EXE is currently running.

### v0.1.0

- Initial release: dismemberment `bone_index[1]+[2]` rebuild, non-BI2 `g0` clamp, LOD1–3 shift repair, batch GUI/CLI, separate and in-place output with backup, bilingual interface.

## License

**All Rights Reserved — Non-Commercial Use Only with Attribution** ([LICENSE](LICENSE))

- Copyright © 2026 **CCHusky** and **Aiser**.
- Free for personal, educational, and non-commercial mod fixing; unmodified copies may be shared free of charge with full copyright notice intact.
- **Attribution required**: Credit **CCHusky and Aiser** and link to this repository when referencing or redistributing unmodified copies.
- **No commercial use & no public derivative redistribution** without prior written permission.
