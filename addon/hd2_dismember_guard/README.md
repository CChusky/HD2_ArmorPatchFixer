# HD2 Dismember Guard

## 0.5.0 Chest event checks and layered armor

Normal mode preserves live skin weights and UVs by default. Torso checks use the event node and row order for each affected cut. Missing rows require a verified Unit ID or an unambiguous compatible table in the patch. Reports separate event readiness, material information and UV edits. Existing scene settings still apply.

Prevent character breakup is an optional visual merge. It keeps both armor and liner layers, hides source parts and protects eligible single-tile UV0 material draws from clipping. Matching compact single-state physics chains are transferred. Unsupported state machines and conflicts stop the merge. Keep the original for recovery. The helmet is attached to the chest, so use the matching set. Check post-explosion visibility and texture sampling in game.

## 0.4.3 Vertex ownership follows the Unit

The Unit determines the fallback bones on a cut, regardless of weight ratios. Prevent Breakup remains a separate, opt-in merge. Unidentified Units only supplies missing slots.

## 0.4.2 · Protect torso and helmet visibility

Off by default in normal mode. Preserves separate armor, dismemberment and head binding. Shifts single-tile float32 UV0 V by two tiles on recognized materials to avoid UV mask clipping. The helmet change is preventive. If textures look wrong, reload the original and disable this option. Disabling the option does not undo saved edits.

## Prevent character breakup (0.4.1, experimental, off by default)

Enable under Rule Options and scan before applying or using SDK auto-save. The active patch and file operators merge matching armor parts by body type into Torso, keeping skinning and hiding original draws. This replaces ordinary remapping. Keep an original copy. Turning the option off does not split the model again.

Starting with 0.4.1, verified materials use a two-tile downward UV0 V shift to avoid clipping after a waist cut. Existing merged files can be upgraded. Only float32 V in [0, 1] is shifted. Check warnings and inspect textures in game, as non-repeating samplers may show artifacts.

Visual only. Damage, death and physics still run. Only matching armor in the same patch is included. Helmets become part of the outfit, so swapping gear can leave a duplicate or missing head. Incompatible meshes or ambiguous variants stop the merge.

Standalone Blender 4.x / 5.x add-on that restores Helldivers 2's missing dismemberment vertex streams (`bone_index[1]` fallback + `bone_index[2]` `uint4` bitmask) on custom armor mods so limbs no longer stretch when blown off.

## Why armor mods stretch on dismemberment

Verified directly from vanilla **B-01 Tactical** + 22 vanilla armor archives (211 dismemberable units) and disassembled HLSL/DXBC (`vs_5_0`):

- Vanilla undergarment/limb units carry **3** `bone_index` vertex streams:
  - `bone_index[0]` (`vec4_uint8`, `BLENDINDICES0`): normal skinning indices.
  - `bone_index[1]` (`vec4_uint8`, `BLENDINDICES1`): fallback indices pointing to surviving anchor bones on the same side of the cut (`head -> neck`, `l_thigh/r_thigh -> hips`, `l_clavicle/chest -> l_shoulder`, `spine1 -> hips`, `l_thigh -> l_knee`).
  - `bone_index[2]` (`vec4_uint32`, `BLENDINDICES2`, lane 0 only): 128-bit bitmask tested by `any((BLENDINDICES2 & asuint(skin_weight_overrides)) != 0)`.
- `HD2SDK-CommunityEdition` defaults to `ImportGroup0 = True` and `Force1Group = True`, and always writes `bone_index` as `vec4_uint8` (it cannot emit `vec4_uint32`).

## Using the Blender add-on

Eight verified FS-37 and SC-15 Unit IDs now supply missing slot labels. Existing connection tables are retained and conflicting orders are reported. Missing records are rebuilt from matching stock data only when needed. Arms with no cross-cut weights remain unchanged. Leave Clamp Unsupported Shaders off to preserve normal movement on transparent head-only sections. Unrecognized IDs without slot metadata are still skipped.

The patcher can extend a standard five-row Torso table with hips. On a waist cut, hip and leg influences fall back to spine1, then spine2 or chest if needed. A missing hips node requires a unique compatible Hip transform in the patch with matching body, version and boss matrix. Helmet fallback uses head and recognizes two verified helmets without slot metadata. Dynamic fallback requires both the corresponding event and a compatible shader. The panel checks patch contents. In-game motion needs a separate test.

1. Enable SDKCE and the add-on. Open a patch and check **3D View > Sidebar > HD2 Dismember**. The panel follows the active patch and checks its contents and the file on disk.
2. **Auto-Fix on Patch Write** defaults to on. An explicit off setting saved in a scene is respected. SDKCE **Patch Archive** updates the active entries and verifies the written units. Saving a .blend does not trigger this. ZIP export verifies the SDK staging copy separately.
3. Counts compare unit bytes with the current rules. Matching units include pre-existing fixes. Skipped units are excluded. A clamp-only repair can leave no applicable seams on rescan. Shader warnings are independent.
4. **Scan ActivePatch** is read-only. **Fix ActivePatch** updates memory only. See HD2_Dismember_Report for details after either operation or automatic writes. Failed writes or verification restore replaced entries in memory. Disk files may be incomplete.
5. For standalone files use **Scan Patch** or **Fix Patch File**. Select a mesh and slot for **Preview Cut Vertices**.

## Material shader support (DXBC-verified via `D3DDisassemble`)

- **Supports `BLENDINDICES1 + BLENDINDICES2` (`g1 + g2`) natively**: `advanced` (9), `armorlut` (10), `basic+` / `basic+OLD_SEAF` (6), `original` (9), and vanilla armor shaders (`9e0a4db5c90ed6d3`, `4bf423fe007d2dbb`, `5a4597ed9ab5f84f`).
- **0 `BI1/BI2` variants** (even in vanilla `base:18235e0c`): `alphaclip+`, `alphaclip`, `translucent`, `basic`, `basic+OLD`, `emissive`, `scope`.
  - For these materials, injecting `g1 + g2` has no effect because the vertex shader never reads them.
  - Enable **Clamp Unsupported Shaders** in the panel to redirect cross-cut bones directly in `bone_index[0]` on those sections without changing stride or touching shared shader assets.

## Caveats

- In-game testing of a patched custom armor mod is recommended before distribution (this build has been verified offline against vanilla B-01 Tactical and in Blender 4.3.0).
