"""Inspect and inject bone_index[1] + bone_index[2] into HD2 armor units."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import struct
from typing import Mapping, Sequence

from .rules import (
    SLOT_RULES,
    SUPPORTED_SLOTS,
    evaluate_vertex_dismemberment,
    parse_customization_info,
)
from .stingray import (
    BONE_ID,
    GORE_MATERIAL_ID,
    KNOWN_UNSUPPORTED_SWO_PARENTS,
    MATERIAL_ID,
    UNIT_ID,
    BonesData,
    PatchBundle,
    StreamComponent,
    UnitFile,
    _align16,
    _decode_bone_weight_raw,
    murmur32_hash,
)

# Common vanilla Helldiver bone names fallback when no .bones entry is bundled
COMMON_BONE_NAMES: tuple[str, ...] = (
    "root", "boss", "hips", "pelvis", "spine1", "spine2", "chest", "neck", "head",
    "l_clavicle", "l_shoulder", "l_shoulder_twist", "l_elbow", "l_hand", "l_hand_twist",
    "r_clavicle", "r_shoulder", "r_shoulder_twist", "r_elbow", "r_hand", "r_hand_twist",
    "l_thigh", "l_knee", "l_foot", "l_ball", "l_toe",
    "r_thigh", "r_knee", "r_foot", "r_ball", "r_toe",
    "l_index_finger1", "l_index_finger2", "l_index_finger3",
    "l_middle_finger1", "l_middle_finger2", "l_middle_finger3",
    "l_ring_finger1", "l_ring_finger2", "l_ring_finger3",
    "l_pinky_finger1", "l_pinky_finger2", "l_pinky_finger3",
    "l_thumb_finger1", "l_thumb_finger2", "l_thumb_finger3",
    "r_index_finger1", "r_index_finger2", "r_index_finger3",
    "r_middle_finger1", "r_middle_finger2", "r_middle_finger3",
    "r_ring_finger1", "r_ring_finger2", "r_ring_finger3",
    "r_pinky_finger1", "r_pinky_finger2", "r_pinky_finger3",
    "r_thumb_finger1", "r_thumb_finger2", "r_thumb_finger3",
)


def build_bone_hash_map(extra_bones: Sequence[BonesData] = (), extra_names: Sequence[str] = ()) -> dict[int, str]:
    h2n: dict[int, str] = {}
    for nm in COMMON_BONE_NAMES:
        h2n[murmur32_hash(nm)] = nm
    for nm in extra_names:
        h2n[murmur32_hash(nm)] = nm
    for bd in extra_bones:
        for nm, hh in zip(bd.names, bd.bone_hashes):
            h2n[int(hh) & 0xFFFFFFFF] = nm
    return h2n


@dataclass
class UnitReport:
    unit_id: int
    slot: str
    body_type: str
    weight: str
    old_bone_index_groups: int
    new_bone_index_groups: int
    old_stride: int
    new_stride: int
    vertices_total: int
    vertices_flagged: int
    bit_counts: dict[int, int] = field(default_factory=dict)
    remaps_summary: dict[str, int] = field(default_factory=dict)
    added_bones_to_remap: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    status: str = "ok"  # ok | skipped | patched


def _read_vertex_indices(gpu: bytes, ib_off: int, ib_type: int, start_idx: int, count: int) -> list[int]:
    stride = 4 if ib_type == 1 else 2
    fmt = f"<{count}I" if stride == 4 else f"<{count}H"
    return list(struct.unpack_from(fmt, gpu, ib_off + start_idx * stride))


def _material_parent_for(unit: UnitFile, slot_id: int, bundle: PatchBundle | None) -> int | None:
    if bundle is None:
        return None
    mid = unit.material_id_for_slot(slot_id)
    if mid is None or mid == GORE_MATERIAL_ID:
        return None
    ment = bundle.get(mid, MATERIAL_ID)
    if ment is None or len(ment.toc_data) < 32:
        return None
    return struct.unpack_from("<Q", ment.toc_data, 24)[0]


def _check_material_warnings(
    unit: UnitFile,
    bundle: PatchBundle | None,
    *,
    clamped: bool = False,
) -> list[str]:
    warnings: list[str] = []
    if bundle is None:
        return warnings
    seen: set[int] = set()
    for mid in unit.material_ids:
        imid = int(mid)
        if imid in seen or imid == GORE_MATERIAL_ID:
            continue
        seen.add(imid)
        ment = bundle.get(imid, MATERIAL_ID)
        if ment is None or len(ment.toc_data) < 32:
            continue
        parent = struct.unpack_from("<Q", ment.toc_data, 24)[0]
        if parent in KNOWN_UNSUPPORTED_SWO_PARENTS:
            sname = KNOWN_UNSUPPORTED_SWO_PARENTS[parent]
            if clamped:
                warnings.append(
                    f"Material {imid:016x} uses shader '{sname}' ({parent:016x}) with no BI1/BI2 variants; "
                    "clamped cross-cut bone indices directly in bone_index[0]."
                )
            else:
                warnings.append(
                    f"Material {imid:016x} uses shader '{sname}' ({parent:016x}) which has 0 BI1/BI2 variants; "
                    "switch to 'advanced'/'basic+'/'armorlut' OR enable Clamp Unsupported Shaders."
                )
    return warnings


def patch_unit_bytes(
    toc_data: bytes,
    gpu_data: bytes,
    *,
    unit_id: int = 0,
    slot_override: str = "",
    mode: str = "slot_owner",
    enabled_bits: int | None = None,
    skip_gore_sections: bool = True,
    clamp_unsupported_materials: bool = False,
    bone_hash_map: Mapping[int, str] | None = None,
    bundle: PatchBundle | None = None,
    dry_run: bool = False,
) -> tuple[bytes, bytes, UnitReport]:
    """Inspect and optionally patch a single ``.unit`` + ``.gpu_resources`` pair.

    Returns ``(new_toc, new_gpu, report)``. If no vertex requires dismemberment
    protection or the slot is unsupported, returns the original bytes untouched
    with ``report.status == "skipped"``.
    """
    unit = UnitFile.from_bytes(toc_data, gpu_data)
    cust = parse_customization_info(unit.cust_raw)
    slot = slot_override or cust["slot"]
    h2n = dict(bone_hash_map) if bone_hash_map is not None else build_bone_hash_map()

    if unit.composite_ref != 0:
        return toc_data, gpu_data, UnitReport(
            unit_id=unit_id, slot=slot, body_type=cust["body_type"], weight=cust["weight"],
            old_bone_index_groups=0, new_bone_index_groups=0, old_stride=0, new_stride=0,
            vertices_total=0, vertices_flagged=0,
            warnings=["Unit uses CompositeRef (geometry_group); standalone unit patching skipped."],
            status="skipped",
        )
    if slot not in SUPPORTED_SLOTS:
        return toc_data, gpu_data, UnitReport(
            unit_id=unit_id, slot=slot, body_type=cust["body_type"], weight=cust["weight"],
            old_bone_index_groups=0, new_bone_index_groups=0, old_stride=0, new_stride=0,
            vertices_total=0, vertices_flagged=0,
            warnings=[f"Slot '{slot or 'unknown'}' has no dismemberment rules; skipped."],
            status="skipped",
        )

    warnings = _check_material_warnings(unit, bundle, clamped=clamp_unsupported_materials)
    ti_hashes = unit.transform_name_hashes
    available_by_name: dict[str, int] = {}
    for ti_i, hh in enumerate(ti_hashes):
        nm = h2n.get(int(hh) & 0xFFFFFFFF)
        if nm:
            available_by_name[nm] = ti_i

    # Group skinned meshes by stream_index
    meshes_by_stream: dict[int, list[int]] = {}
    for mi_idx, mi in enumerate(unit.mesh_infos):
        if mi.lod_index < 0 or mi.stream_index >= len(unit.stream_infos):
            continue
        si = unit.stream_infos[mi.stream_index]
        has_bw = any(c.type_name() == "bone_weight" for c in si.components)
        has_bi0 = any(c.type_name() == "bone_index" and c.index == 0 for c in si.components)
        if has_bw and has_bi0:
            meshes_by_stream.setdefault(mi.stream_index, []).append(mi_idx)

    if not meshes_by_stream:
        return toc_data, gpu_data, UnitReport(
            unit_id=unit_id, slot=slot, body_type=cust["body_type"], weight=cust["weight"],
            old_bone_index_groups=0, new_bone_index_groups=0, old_stride=0, new_stride=0,
            vertices_total=0, vertices_flagged=0, warnings=warnings, status="skipped",
        )

    # First pass: compute g1/g2 per stream and decide which streams need upgrading
    stream_plans: dict[int, tuple[list[StreamComponent], int, bytes]] = {}
    total_verts = 0
    total_flagged = 0
    bit_counts: dict[int, int] = {}
    remaps_summary: dict[str, int] = {}
    added_bones: list[str] = []
    old_groups_lod0 = 0
    new_groups_lod0 = 0
    old_stride_lod0 = 0
    new_stride_lod0 = 0
    any_changed = False

    new_gpu = bytearray()

    for s_idx, si in enumerate(unit.stream_infos):
        if s_idx not in meshes_by_stream:
            continue
        old_comps = list(si.components)
        old_stride = int(si.vertex_stride)
        old_bi_comps = [c for c in old_comps if c.type_name() == "bone_index"]
        if any(unit.mesh_infos[i].lod_index == 0 for i in meshes_by_stream[s_idx]):
            old_groups_lod0 = len(old_bi_comps)
            old_stride_lod0 = old_stride

        comp_offsets: list[tuple[StreamComponent, int, int]] = []
        off = 0
        for c in old_comps:
            sz = c.size()
            comp_offsets.append((c, off, sz))
            off += sz

        bw_entry = next((e for e in comp_offsets if e[0].type_name() == "bone_weight" and e[0].index == 0), None)
        bi0_entry = next((e for e in comp_offsets if e[0].type_name() == "bone_index" and e[0].index == 0), None)
        if bw_entry is None or bi0_entry is None:
            continue
        bw_c, bw_off, bw_sz = bw_entry
        bi0_c, bi0_off, bi0_sz = bi0_entry
        if bi0_sz < 4:
            continue

        nv_stream = int(si.num_vertices)
        g0_rows: list[list[int]] = [[0, 0, 0, 0] for _ in range(nv_stream)]
        g1_rows: list[list[int]] = [[0, 0, 0, 0] for _ in range(nv_stream)]
        g2_rows: list[int] = [0] * nv_stream
        vb_base = int(si.vb_offset)
        ib_base = int(si.ib_offset)

        for v_idx in range(nv_stream):
            vb_pos = vb_base + v_idx * old_stride + bi0_off
            row = list(gpu_data[vb_pos : vb_pos + 4])
            g0_rows[v_idx] = row
            g1_rows[v_idx] = list(row)

        stream_needs_g12 = False
        stream_clamped = False
        for mi_idx in meshes_by_stream[s_idx]:
            mi = unit.mesh_infos[mi_idx]
            if mi.lod_index < 0 or mi.lod_index >= len(unit.bone_infos):
                continue
            bi = unit.bone_infos[mi.lod_index]
            is_lod0 = (mi.lod_index == 0)

            for sec in mi.sections:
                mid = unit.material_id_for_slot(sec.slot_id)
                if skip_gore_sections and mid == GORE_MATERIAL_ID:
                    continue
                parent = _material_parent_for(unit, sec.slot_id, bundle)
                sec_clamp = bool(clamp_unsupported_materials and parent in KNOWN_UNSUPPORTED_SWO_PARENTS)
                remap_idx = sec.group_index if 0 <= sec.group_index < len(bi.remaps) else sec.material_index
                if remap_idx < 0 or remap_idx >= len(bi.remaps):
                    continue
                used_verts = {
                    sec.vertex_offset + rel_idx
                    for rel_idx in _read_vertex_indices(gpu_data, ib_base, si.ib_type, sec.index_offset, sec.num_indices)
                }
                for v_idx in used_verts:
                    if v_idx < 0 or v_idx >= nv_stream:
                        continue
                    vbase = vb_base + v_idx * old_stride
                    weights = _decode_bone_weight_raw(gpu_data[vbase + bw_off : vbase + bw_off + bw_sz], bw_c.effective_format())
                    bi0 = list(g0_rows[v_idx])
                    bnames = []
                    for k in range(4):
                        rmp = bi.remaps[remap_idx]
                        if bi0[k] < len(rmp) and rmp[bi0[k]] < len(bi.real_indices):
                            ti_i = bi.real_indices[rmp[bi0[k]]]
                            bnames.append(h2n.get(int(ti_hashes[ti_i]) & 0xFFFFFFFF, ""))
                        else:
                            bnames.append("")
                    g2_mask, g1_names = evaluate_vertex_dismemberment(
                        slot,
                        bnames,
                        weights,
                        mode=mode,
                        enabled_bits=enabled_bits,
                        available_bones=available_by_name,
                    )
                    if is_lod0:
                        total_verts += 1
                    if g2_mask == 0:
                        continue
                    new_bi = list(bi0)
                    changed_any = False
                    for k in range(4):
                        if weights[k] <= 0.001 or g1_names[k] == bnames[k]:
                            continue
                        target_name = g1_names[k]
                        ti_target = available_by_name.get(target_name)
                        if ti_target is None:
                            continue
                        existed = (
                            ti_target in bi.real_indices
                            and bi.real_indices.index(ti_target) in bi.remaps[remap_idx]
                        )
                        new_idx = bi.ensure_bone_in_remap(
                            ti_target, remap_idx, unit.transform_matrices, mi.transform_index
                        )
                        if new_idx > 255:
                            warnings.append(f"Remap overflow (>255) for bone '{target_name}' in LOD {mi.lod_index}.")
                            continue
                        if not existed and target_name not in added_bones:
                            added_bones.append(target_name)
                        new_bi[k] = new_idx
                        changed_any = True
                        if is_lod0:
                            suffix = " [clamp]" if sec_clamp else ""
                            rk = f"{bnames[k]} -> {target_name}{suffix}"
                            remaps_summary[rk] = remaps_summary.get(rk, 0) + 1
                    if changed_any:
                        if sec_clamp:
                            g0_rows[v_idx] = new_bi
                            stream_clamped = True
                        else:
                            g1_rows[v_idx] = new_bi
                            g2_rows[v_idx] = g2_mask
                            stream_needs_g12 = True
                        if is_lod0:
                            total_flagged += 1
                            for rule in SLOT_RULES[slot]:
                                if g2_mask & rule.bit:
                                    bit_counts[rule.bit] = bit_counts.get(rule.bit, 0) + 1

        if not (stream_needs_g12 or stream_clamped):
            continue
        any_changed = True

        if stream_needs_g12:
            kept_entries = [
                e for e in comp_offsets
                if not (e[0].type_name() == "bone_index" and e[0].index in (1, 2))
            ]
            new_comps: list[StreamComponent] = []
            bi1_comp = StreamComponent.make_bone_index(1, 28, unit.version)
            bi2_comp = StreamComponent.make_bone_index(2, 24, unit.version)
            for c, _o, _sz in kept_entries:
                new_comps.append(c)
                if c.type_name() == "bone_index" and c.index == 0:
                    new_comps.append(bi1_comp)
                    new_comps.append(bi2_comp)
            new_stride = sum(c.size() for c in new_comps)
            vb_out = bytearray(nv_stream * new_stride)
            for v_idx in range(nv_stream):
                src_base = vb_base + v_idx * old_stride
                dst_pos = v_idx * new_stride
                for c, src_off, src_sz in kept_entries:
                    if c.type_name() == "bone_index" and c.index == 0:
                        vb_out[dst_pos : dst_pos + 4] = bytes(g0_rows[v_idx])
                        dst_pos += 4
                        vb_out[dst_pos : dst_pos + 4] = bytes(g1_rows[v_idx])
                        dst_pos += 4
                        struct.pack_into("<IIII", vb_out, dst_pos, g2_rows[v_idx], 0, 0, 0)
                        dst_pos += 16
                    else:
                        vb_out[dst_pos : dst_pos + src_sz] = gpu_data[src_base + src_off : src_base + src_off + src_sz]
                        dst_pos += src_sz
        else:
            # Clamp-only path: keep exact original layout & stride, update bone_index[0] in place
            new_comps = old_comps
            new_stride = old_stride
            vb_out = bytearray(gpu_data[vb_base : vb_base + nv_stream * old_stride])
            for v_idx in range(nv_stream):
                dst_pos = v_idx * old_stride + bi0_off
                vb_out[dst_pos : dst_pos + 4] = bytes(g0_rows[v_idx])

        if any(unit.mesh_infos[i].lod_index == 0 for i in meshes_by_stream[s_idx]):
            new_groups_lod0 = sum(1 for c in new_comps if c.type_name() == "bone_index")
            new_stride_lod0 = new_stride
        stream_plans[s_idx] = (new_comps, new_stride, bytes(vb_out))

    if not any_changed:
        return toc_data, gpu_data, UnitReport(
            unit_id=unit_id, slot=slot, body_type=cust["body_type"], weight=cust["weight"],
            old_bone_index_groups=old_groups_lod0, new_bone_index_groups=old_groups_lod0,
            old_stride=old_stride_lod0, new_stride=old_stride_lod0,
            vertices_total=total_verts, vertices_flagged=0,
            warnings=warnings, status="skipped",
        )

    if dry_run:
        return toc_data, gpu_data, UnitReport(
            unit_id=unit_id, slot=slot, body_type=cust["body_type"], weight=cust["weight"],
            old_bone_index_groups=old_groups_lod0, new_bone_index_groups=new_groups_lod0,
            old_stride=old_stride_lod0, new_stride=new_stride_lod0,
            vertices_total=total_verts, vertices_flagged=total_flagged,
            bit_counts=bit_counts, remaps_summary=remaps_summary,
            added_bones_to_remap=added_bones, warnings=warnings, status="ok",
        )

    # Assemble new GPU buffer keeping every stream's VB + IB 16-byte aligned
    for s_idx, si in enumerate(unit.stream_infos):
        if s_idx in stream_plans:
            new_comps, new_stride, vb_bytes = stream_plans[s_idx]
            si.components = new_comps
            si.vertex_stride = new_stride
        else:
            vb_bytes = gpu_data[si.vb_offset : si.vb_offset + si.num_vertices * si.vertex_stride]
        ib_bytes = gpu_data[si.ib_offset : si.ib_offset + si.ib_size]

        pad = _align16(len(new_gpu)) - len(new_gpu)
        if pad:
            new_gpu.extend(b"\x00" * pad)
        si.vb_offset = len(new_gpu)
        new_gpu.extend(vb_bytes)
        pad2 = _align16(len(new_gpu)) - len(new_gpu)
        if pad2:
            new_gpu.extend(b"\x00" * pad2)
        si.vb_size = len(new_gpu) - si.vb_offset

        si.ib_offset = len(new_gpu)
        new_gpu.extend(ib_bytes)
        si.ib_size = len(ib_bytes)

    unit.gpu_data = bytes(new_gpu)
    new_toc, out_gpu = unit.to_bytes()
    return new_toc, out_gpu, UnitReport(
        unit_id=unit_id, slot=slot, body_type=cust["body_type"], weight=cust["weight"],
        old_bone_index_groups=old_groups_lod0, new_bone_index_groups=new_groups_lod0,
        old_stride=old_stride_lod0, new_stride=new_stride_lod0,
        vertices_total=total_verts, vertices_flagged=total_flagged,
        bit_counts=bit_counts, remaps_summary=remaps_summary,
        added_bones_to_remap=added_bones, warnings=warnings, status="patched",
    )


def patch_bundle(
    bundle: PatchBundle,
    *,
    slot_override: str = "",
    mode: str = "slot_owner",
    enabled_bits: int | None = None,
    skip_gore_sections: bool = True,
    clamp_unsupported_materials: bool = False,
    extra_bone_names: Sequence[str] = (),
    dry_run: bool = False,
) -> list[UnitReport]:
    """Patch every supported armor ``.unit`` inside ``bundle`` in place."""
    bones_list = []
    for (tid, _fid), ent in bundle.entries.items():
        if tid == BONE_ID and ent.toc_data:
            try:
                bones_list.append(BonesData.from_bytes(ent.toc_data))
            except Exception:
                pass
    h2n = build_bone_hash_map(bones_list, extra_bone_names)

    reports: list[UnitReport] = []
    for (tid, fid), ent in sorted(bundle.entries.items()):
        if tid != UNIT_ID or not ent.toc_data or not ent.gpu_data:
            continue
        new_toc, new_gpu, rep = patch_unit_bytes(
            ent.toc_data,
            ent.gpu_data,
            unit_id=fid,
            slot_override=slot_override,
            mode=mode,
            enabled_bits=enabled_bits,
            skip_gore_sections=skip_gore_sections,
            clamp_unsupported_materials=clamp_unsupported_materials,
            bone_hash_map=h2n,
            bundle=bundle,
            dry_run=dry_run,
        )
        reports.append(rep)
        if not dry_run and rep.status == "patched":
            ent.toc_data = new_toc
            ent.gpu_data = new_gpu
    return reports


def patch_file(
    input_patch: str | Path,
    output_patch: str | Path | None = None,
    **kwargs,
) -> list[UnitReport]:
    """Read a ``.patch_*`` triplet, patch armor units, and write output triplet."""
    bundle = PatchBundle.from_file(input_patch)
    reports = patch_bundle(bundle, **kwargs)
    if not kwargs.get("dry_run", False) and output_patch is not None:
        bundle.write_files(output_patch)
    return reports
