"""Optional surgical unit fixes for common HD2SDK/AutoLods armor export bugs.

``fix_lod_shifts`` is strictly fail-closed: it only copies LOD0 VB/IB/BI onto
LOD1..3 when they share the same vertex count & section index counts AND the
bounding box actually shifts beyond ``shift_threshold`` meters (reordered-but-
equivalent LODs stay untouched).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct

from hd2_dismember_guard.core.stingray import UNIT_ID, PatchBundle, UnitFile


@dataclass
class ExtraFixResult:
    unit_id: int
    lod_fixed: list[int]
    lod_shift_m: float


def _pos_offset(si) -> int | None:
    off = 0
    for c in si.components:
        if c.type_name() == "position" and c.index == 0:
            return off
        off += c.size()
    return None


def _section_bbox(gpu: bytes, si, sec, pos_off: int) -> tuple[list[float], list[float]] | None:
    if sec.num_vertices <= 0:
        return None
    bmin = [1e30, 1e30, 1e30]
    bmax = [-1e30, -1e30, -1e30]
    vb = si.vb_offset
    st = si.vertex_stride
    for vi in range(sec.vertex_offset, sec.vertex_offset + sec.num_vertices):
        x, y, z = struct.unpack_from("<3f", gpu, vb + vi * st + pos_off)
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            return None
        if x < bmin[0]: bmin[0] = x
        if y < bmin[1]: bmin[1] = y
        if z < bmin[2]: bmin[2] = z
        if x > bmax[0]: bmax[0] = x
        if y > bmax[1]: bmax[1] = y
        if z > bmax[2]: bmax[2] = z
    return bmin, bmax


def _bbox_dist(a: tuple[list[float], list[float]], b: tuple[list[float], list[float]]) -> float:
    return max(
        max(abs(a[0][k] - b[0][k]), abs(a[1][k] - b[1][k]))
        for k in range(3)
    )


def fix_lod_shifts(unit: UnitFile, *, shift_threshold: float = 0.05) -> tuple[list[int], float]:
    """Sync shifted LOD1..3 meshes back to LOD0 when vertex/index counts match."""
    by_lod = {mi.lod_index: mi for mi in unit.mesh_infos if 0 <= mi.lod_index <= 3}
    mi0 = by_lod.get(0)
    if mi0 is None or not mi0.sections or mi0.stream_index >= len(unit.stream_infos):
        return [], 0.0
    if 0 >= len(unit.bone_infos):
        return [], 0.0

    si0 = unit.stream_infos[mi0.stream_index]
    pos_off0 = _pos_offset(si0)
    if pos_off0 is None:
        return [], 0.0
    s0_first = mi0.sections[0]
    nv0 = s0_first.num_vertices
    if nv0 <= 0:
        return [], 0.0
    bb0 = _section_bbox(unit.gpu_data, si0, s0_first, pos_off0)
    if bb0 is None:
        return [], 0.0

    ib_sz0 = 4 if si0.ib_type == 1 else 2
    gpu_buf = bytearray(unit.gpu_data)
    st = si0.vertex_stride
    l0_vb_off = si0.vb_offset + s0_first.vertex_offset * st
    l0_vb_bytes = bytes(gpu_buf[l0_vb_off : l0_vb_off + nv0 * st])

    fixed_lods: list[int] = []
    max_shift = 0.0

    for li in (1, 2, 3):
        mil = by_lod.get(li)
        if mil is None or mil.stream_index != mi0.stream_index or li >= len(unit.bone_infos):
            continue
        if len(mil.sections) != len(mi0.sections):
            continue
        sl_first = mil.sections[0]
        if sl_first.num_vertices != nv0:
            continue
        if any(a.num_indices != b.num_indices for a, b in zip(mi0.sections, mil.sections)):
            continue
        # Ensure all sections of this LOD share the same base vertex range as sl_first
        if any(s.vertex_offset != sl_first.vertex_offset or s.num_vertices != nv0 for s in mil.sections):
            continue
        if any(s.vertex_offset != s0_first.vertex_offset or s.num_vertices != nv0 for s in mi0.sections):
            continue

        bbl = _section_bbox(unit.gpu_data, si0, sl_first, pos_off0)
        if bbl is None:
            continue
        dist = _bbox_dist(bb0, bbl)
        if dist <= shift_threshold:
            continue

        # Copy LOD0 VB + every section IB + BI[0] onto LOD li
        dst_vb_off = si0.vb_offset + sl_first.vertex_offset * st
        gpu_buf[dst_vb_off : dst_vb_off + nv0 * st] = l0_vb_bytes
        for s0, sl in zip(mi0.sections, mil.sections):
            if s0.num_indices <= 0:
                continue
            ib0 = bytes(
                gpu_buf[si0.ib_offset + s0.index_offset * ib_sz0 : si0.ib_offset + (s0.index_offset + s0.num_indices) * ib_sz0]
            )
            dst_ib_off = si0.ib_offset + sl.index_offset * ib_sz0
            gpu_buf[dst_ib_off : dst_ib_off + s0.num_indices * ib_sz0] = ib0

        bi0 = unit.bone_infos[0]
        bil = unit.bone_infos[li]
        bil.bones = [list(m) for m in bi0.bones]
        bil.real_indices = list(bi0.real_indices)
        bil.remaps = [list(r) for r in bi0.remaps]
        fixed_lods.append(li)
        if dist > max_shift:
            max_shift = dist

    if fixed_lods:
        unit.gpu_data = bytes(gpu_buf)
    return fixed_lods, max_shift


def apply_extra_fixes_to_bundle(
    bundle: PatchBundle,
    *,
    fix_lod: bool = True,
    dry_run: bool = False,
) -> list[ExtraFixResult]:
    """Run the optional LOD-shift fix across every unit in ``bundle``."""
    results: list[ExtraFixResult] = []
    if not fix_lod:
        return results

    for (tid, fid), ent in sorted(bundle.entries.items()):
        if tid != UNIT_ID or not ent.toc_data or not ent.gpu_data:
            continue
        try:
            unit = UnitFile.from_bytes(ent.toc_data, ent.gpu_data)
        except Exception:
            continue

        lod_fixed, lod_shift = fix_lod_shifts(unit)
        if lod_fixed:
            results.append(
                ExtraFixResult(
                    unit_id=fid,
                    lod_fixed=lod_fixed,
                    lod_shift_m=lod_shift,
                )
            )
            if not dry_run:
                ent.toc_data, ent.gpu_data = unit.to_bytes()
    return results
