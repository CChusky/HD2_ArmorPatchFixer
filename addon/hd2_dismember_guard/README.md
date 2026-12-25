# HD2 Dismember Guard

Standalone Blender 4.x / 5.x add-on that restores Helldivers 2's missing dismemberment vertex streams (`bone_index[1]` fallback + `bone_index[2]` `uint4` bitmask) on custom armor mods so limbs no longer stretch when blown off.

## Why armor mods stretch on dismemberment

Verified directly from vanilla **B-01 Tactical** + 22 vanilla armor archives (211 dismemberable units) and disassembled HLSL/DXBC (`vs_5_0`):

- Vanilla undergarment/limb units carry **3** `bone_index` vertex streams:
  - `bone_index[0]` (`vec4_uint8`, `BLENDINDICES0`): normal skinning indices.
  - `bone_index[1]` (`vec4_uint8`, `BLENDINDICES1`): fallback indices pointing to surviving anchor bones on the same side of the cut (`head -> neck`, `l_thigh/r_thigh -> hips`, `l_clavicle/chest -> l_shoulder`, `spine1 -> hips`, `l_thigh -> l_knee`).
  - `bone_index[2]` (`vec4_uint32`, `BLENDINDICES2`, lane 0 only): 128-bit bitmask tested by `any((BLENDINDICES2 & asuint(skin_weight_overrides)) != 0)`.
- `HD2SDK-CommunityEdition` defaults to `ImportGroup0 = True` and `Force1Group = True`, and always writes `bone_index` as `vec4_uint8` (it cannot emit `vec4_uint32`).

## Usage

1. Export your armor patch normally with `HD2SDK-CommunityEdition` (or `hd2_native_physics`).
2. Open **3D View > N Panel > HD2 Dismember**.
3. Use **Scan Patch** / **Fix Patch File** (or **Scan ActivePatch** / **Fix ActivePatch**) to rebuild `bone_index[1]` and `bone_index[2]` losslessly while keeping all other vertex attributes (`color`, `position`, `normal`, `uv0..N`, `bone_weight`) byte-identical.
4. Optional: select a mesh, set **Slot Override**, and click **Preview Cut Vertices** to visualize flagged vertices via `HD2_DISMEMBER_PREVIEW`.

## Material shader support (DXBC-verified via `D3DDisassemble`)

- **Supports `BLENDINDICES1 + BLENDINDICES2` (`g1 + g2`) natively**: `advanced` (9), `armorlut` (10), `basic+` / `basic+OLD_SEAF` (6), `original` (9), and vanilla armor shaders (`9e0a4db5c90ed6d3`, `4bf423fe007d2dbb`, `5a4597ed9ab5f84f`).
- **0 `BI1/BI2` variants** (even in vanilla `base:18235e0c`): `alphaclip+`, `alphaclip`, `translucent`, `basic`, `basic+OLD`, `emissive`, `scope`.
  - For these materials, injecting `g1 + g2` has no effect because the vertex shader never reads them.
  - Enable **Clamp Unsupported Shaders** in the panel to redirect cross-cut bones directly in `bone_index[0]` on those sections without changing stride or touching shared shader assets.

## Caveats

- In-game testing of a patched custom armor mod is recommended before distribution (this build has been verified offline against vanilla B-01 Tactical and in Blender 4.3.0).
