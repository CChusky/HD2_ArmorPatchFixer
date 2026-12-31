"""UV0 visibility protection for merged and separate armor. Evidence in NoBreak17 and test19."""
import hashlib
import struct

from .stingray import GORE_MATERIAL_ID, MATERIAL_ID

# vs.log DATA identifies the inline variant by payload and the two parent templates by ID.
_INLINE = "5f3f5ba392d291d7c4ae867b7c1fedc57379ec3551166d30ccf6a6ea9ed6cc88"
_PARENTS = {0xEF9B3FC2FC1BA61E, 0xC6042E3403385D40}


def _supported(bundle, mid):
    entry = bundle.get(mid, MATERIAL_ID)
    if entry is None or len(entry.toc_data) < 32:
        return False
    if entry.gpu_data:
        return hashlib.sha256(entry.gpu_data).hexdigest() == _INLINE
    return struct.unpack_from("<Q", entry.toc_data, 24)[0] in _PARENTS


def protect_torso(unit, bundle):
    gpu, warnings, _ = protect_visibility(unit, bundle, separate=False)
    return gpu, warnings


def protect_visibility(unit, bundle, *, separate=True):
    # engine.log 8374bb, 81a689/75b; vs.log DXBC +0x41790, lines 365-374.
    # Both mask words are gated off for uint(1-V) >= 2. Shift referenced vertices
    # together by two periods. Do not translate other UV sets or non-render LODs.
    from .merge import _layout, _data, auxiliary
    known, warnings, plans = {}, set(), {}
    for mesh in unit.mesh_infos:
        if auxiliary(unit, mesh):
            continue
        si = unit.stream_infos[mesh.stream_index]
        for sec in mesh.sections:
            if not sec.num_indices:
                continue
            mid = unit.material_id_for_slot(sec.slot_id)
            if separate and mid == GORE_MATERIAL_ID:
                plans.setdefault(mesh.stream_index, []).append((sec, False))
                continue
            if mid not in known:
                known[mid] = mid is not None and _supported(bundle, mid)
            if not known[mid]:
                warnings.add(f"Unverified material / 未验证材质 {mid or 0:016x}")
            plans.setdefault(mesh.stream_index, []).append((sec, known[mid]))

    gpu = None
    protected = 0
    for stream, entries in plans.items():
        if not any(valid for _, valid in entries):
            continue
        si = unit.stream_infos[stream]
        try:
            uv = _layout(si).get((4, 0))
        except ValueError:
            warnings.add("Unsupported vertex layout / 顶点格式不支持 UV0 保护")
            continue
        if not uv or uv[1:] != (8, 1):
            warnings.add("Unsupported UV0 / UV0 不是两个 float32 分量，已跳过可见性调整")
            continue
        if any(m.stream_index == stream and auxiliary(unit, m) for m in unit.mesh_infos):
            warnings.add("Shared auxiliary stream / 与辅助网格共用顶点流，未调整 UV0")
            continue
        selected, excluded = set(), set()
        try:
            for sec, valid in entries:
                _, ib = _data(unit, si, sec)
                indices = struct.unpack(f"<{sec.num_indices}{'HI'[si.ib_type]}", ib)
                pool = selected if valid else excluded
                pool.update(sec.vertex_offset + i for i in indices)
        except (IndexError, ValueError, struct.error):
            if not separate:
                raise
            warnings.add("Invalid draw range / 绘制范围异常，跳过 UV0 保护")
            continue
        if not selected:
            continue
        if not selected.isdisjoint(excluded):
            warnings.add("Mixed material vertices / 与未验证材质共用顶点，未调整 UV0")
            continue
        base = si.vb_offset + uv[0] + 4
        offsets = (base+i*si.vertex_stride for i in selected)
        values = [(pos, struct.unpack_from("<f", unit.gpu_data, pos)[0]) for pos in offsets]
        # test19/uv.log and shader.log +0xa6b10: the reported armor uses bit 0.
        # Keep intentional masks on other tiles and never expose gore sections.
        if separate and not all(0 <= struct.unpack_from("<f", unit.gpu_data, pos-4)[0] < 1
                                for pos, _ in values):
            warnings.add("Multi-tile U / 原模型有其他 U 分区，保留原可见性")
            continue
        if all(-2.0 <= y <= -1.0 for _, y in values):
            protected += len(values)
            continue
        if not all(0.0 <= y <= 1.0 for _, y in values):
            warnings.add("Multi-tile UV0 / UV0 超出单格，未调整可见性")
            continue
        if gpu is None:
            gpu = bytearray(unit.gpu_data)
        protected += len(values)
        for pos, y in values:
            struct.pack_into("<f", gpu, pos, y-2.0)
    return (bytes(gpu) if gpu is not None else unit.gpu_data), sorted(warnings), protected
