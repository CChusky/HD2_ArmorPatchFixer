"""Optional visual breakup prevention. Evidence: NoBreak16/{layout,heads,quick,disasm}.log."""
from __future__ import annotations

import struct
import math
import re
from dataclasses import dataclass

from .connections import append_node, resolve_slot
from .visibility import protect_torso
from .rules import parse_customization_info
from .stingray import UNIT_ID, MeshSection, UnitFile, murmur32_hash
from .stingray import _mat4_inv as inv, _mat4_mul as mul, _st_to_mat4 as matrix, _mat4_to_st as packed
from .compact import transfer
from .chest import BODIES, LINERS

# layout.log U records, matched to the SDK friendlynames and capture.log Unit IDs.
_STOCKY = {0x488D2CB9F60413F2, 0x8CB9F630E5F4AB48, 0x0BF9EDC2F5AE9399, 0x567AE0C12A867B69}
_SLIM = {0x1438B7C93B07407D, 0xD8E994E9CDA395C6, 0xCBBE932B3ED5AB52, 0x4212FD82C0201A13}
_SLOTS = {"Torso", "Helmet", "Hip", "LeftArm", "RightArm", "LeftLeg", "RightLeg",
          "LeftShoulder", "RightShoulder"}


@dataclass(eq=False)
class Part:
    fid: int
    entry: object
    unit: UnitFile
    slot: str
    body: str
    piece: str = ""

    def visible(self, lod=0):
        return any(s.num_indices for m in self.unit.mesh_infos if m.lod_index == lod for s in m.sections)


def _tag(fid, index):
    return murmur32_hash(f"hd2_guard_torso_{fid:016x}_{index}")


def merged(unit, fid):
    return not unit.conn_off and _tag(fid, 0) in unit.section_short_ids


def _layout(si):
    offset, fields = 0, {}
    for c in si.components:
        key = c.type, c.index
        if key in fields:
            raise ValueError("Duplicate vertex attribute")
        fields[key] = (offset, c.size(), c.effective_format())
        offset += c.size()
    if offset != si.vertex_stride or (7, 0) not in fields or fields.get((6, 0), (0, 0))[1] != 4:
        raise ValueError("Unsupported skin layout / 不支持的蒙皮格式")
    return fields


def _data(u, si, sec):
    w = (2, 4)[si.ib_type]
    v = si.vb_offset + si.vertex_stride * sec.vertex_offset
    i = si.ib_offset + w * sec.index_offset
    vb = u.gpu_data[v:v + si.vertex_stride * sec.num_vertices]
    ib = u.gpu_data[i:i + w * sec.num_indices]
    if (sec.vertex_offset + sec.num_vertices > si.num_vertices or
            sec.index_offset + sec.num_indices > si.num_indices or
            len(vb) != si.vertex_stride * sec.num_vertices or len(ib) != w * sec.num_indices or
            sec.num_indices % 3 or max(struct.unpack_from(f"<{sec.num_indices}{'HI'[si.ib_type]}", ib),
                                       default=-1) >= sec.num_vertices):
        raise ValueError("Invalid triangle or vertex range / 顶点或索引越界")
    return vb, ib


def _skin(u, mesh, sec):
    bi = u.bone_infos[mesh.lod_index]
    return [(u.transform_name_hashes[bi.real_indices[k]], bi.bones[k])
            for k in bi.remaps[sec.group_index]]


def _identity(part):
    # heads.log: the two replacements have identical position/UV/skin and triangles,
    # with minor packed normal differences at +16..18.
    u = part.unit
    for m in u.mesh_infos:
        if m.lod_index < 0:
            continue
        si = u.stream_infos[m.stream_index]
        for s in m.sections:
            if not s.num_indices:
                continue
            vb, ib = _data(u, si, s)
            layout = _layout(si)
            data = tuple(vb[j::si.vertex_stride] for key, (start, size, _) in layout.items()
                         if key != (1, 0) for j in range(start, start + size))
            yield (m.lod_index, layout, data, ib, u.material_id_for_slot(s.slot_id),
                   [h for h, _ in _skin(u, m, s)])


def _neutral(vb, si):
    fields = _layout(si)
    offset = fields[6, 0][0]
    for k in (1, 2):
        if (6, k) in fields:
            start, size, _ = fields[6, k]
            if k == 1 and size != 4:
                raise ValueError("Unsupported fallback index")
            for j in range(size):
                vb[start+j::si.vertex_stride] = (vb[offset+j::si.vertex_stride] if k == 1
                                                else bytes(len(vb) // si.vertex_stride))


def _convert(src, dst, vb, ib):
    a, b = _layout(src), _layout(dst)
    def primary(fields):
        return {k: v[1:] for k, v in fields.items() if k not in ((6, 1), (6, 2))}
    if primary(a) != primary(b):
        raise ValueError("Incompatible vertex attributes / 顶点属性不兼容")
    if a != b:
        out = bytearray(len(vb) // src.vertex_stride * dst.vertex_stride)
        for k in primary(a):
            for j in range(a[k][1]):
                out[b[k][0]+j::dst.vertex_stride] = vb[a[k][0]+j::src.vertex_stride]
        vb = out
    if src.ib_type != dst.ib_type:
        count = len(ib) // (2, 4)[src.ib_type]
        ib = struct.pack(f"<{count}{'HI'[dst.ib_type]}",
                         *struct.unpack(f"<{count}{'HI'[src.ib_type]}", ib))
    return vb, ib


def _node(u, src, h, visiting=()):
    # layout.log MEM transform tables, disasm.log 001af5d0/6bb/6c4, binding_check node_and_row.
    if u.transform_name_hashes.count(h) == 1:
        return u.transform_name_hashes.index(h)
    names = src.transform_name_hashes
    if (h in u.transform_name_hashes or names.count(h) != 1 or h in visiting or
            src.version != u.version or len(visiting) >= 255):
        raise ValueError(f"Ambiguous bone / 无法配对骨骼 {h:08x}")
    j, n, raw = names.index(h), len(names), src.transform_raw
    kind, parent = struct.unpack_from("<HH", raw, 16+128*n+4*j)
    if kind != 1 or parent >= n:
        raise ValueError(f"Unsupported bone parent / 缺少有效父骨骼 {h:08x}")
    boss = _node(u, src, names[parent], visiting+(h,))
    if len(u.transform_name_hashes) >= 255 or u.transform_matrices[boss] != src.transform_matrices[parent]:
        raise ValueError(f"Incompatible rig / 骨架不兼容 {h:08x}")
    a, b = 16+64*j, 16+64*(j+n)
    append_node(u, (raw[a:a+64], raw[b:b+64], struct.pack("<HH", 1, boss)), h)
    return len(u.transform_name_hashes)-1


# TG8_303/space.log: auxiliary culling meshes have real, positive LOD values and no material.
_CULL = {murmur32_hash(x+"_culling") for x in (
    "torso","helmet","hips","l_leg","r_leg","l_arm","r_arm","l_shoulder","r_shoulder")}

def auxiliary(u, m):
    return (m.lod_index < 0 or (u.transform_name_hashes[m.transform_index] in _CULL and
            all(not u.material_id_for_slot(s.slot_id) for s in m.sections if s.num_indices)))

def _frame(src, x, u, m):
    # TG8_303/space.log right hand scale 100, right sleeve translation. Keep normals for uniform positive scale only.
    a, b = src.transform_matrices[x.transform_index], u.transform_matrices[m.transform_index]
    if a == b:
        return None
    frame = mul(inv(matrix(b)), matrix(a))
    scale = frame[0][0]
    if (not all(math.isfinite(v) for row in frame for v in row) or scale <= 0 or
            any(abs(frame[r][k] - (scale if r==k else 0)) > 1e-6*scale for r in range(3) for k in range(3))
            or frame[3] != [0,0,0,1]):
        raise ValueError("Unsupported mesh rotation or scale / 不支持非均匀缩放或旋转")
    return frame

def _point(frame, p):
    return tuple(sum(v*w for v,w in zip(row, (*p,1))) for row in frame[:3])

def _combine(target, parts):
    u = target.unit
    # disasm.log 002bf552/55a and 002bf5c8: no connection rows and no alternate cut mask.
    u.conn_raw, u.conn_off = b"", 0
    buffers, slots = {}, {}
    for m in u.mesh_infos:
        if auxiliary(u,m) or not any(s.num_indices for s in m.sections):
            continue
        si = u.stream_infos[m.stream_index]
        bi = u.bone_infos[m.lod_index]
        if m.stream_index not in buffers:
            v, i = si.vb_offset, si.ib_offset
            buffers[m.stream_index] = (
                bytearray(u.gpu_data[v:v + si.num_vertices * si.vertex_stride]),
                bytearray(u.gpu_data[i:i + si.num_indices * (2, 4)[si.ib_type]]))
        vb, ib = buffers[m.stream_index]
        for s in m.sections:
            if s.num_indices:
                _data(u, si, s)
        for part in parts:
            src = part.unit
            meshes = [x for x in src.mesh_infos if not auxiliary(src,x) and any(s.num_indices for s in x.sections)]
            lod = min((x.lod_index for x in meshes), key=lambda n: (abs(m.lod_index - n), n))
            for x in meshes:
                if x.lod_index != lod:
                    continue
                stream = src.stream_infos[x.stream_index]
                frame = _frame(src, x, u, m)
                bounds = struct.unpack_from("<7f", m.unk2)
                other = struct.unpack_from("<7f", x.unk2)
                if frame:
                    lo, hi = _point(frame,other[:3]), _point(frame,other[3:6])
                    other = lo + hi + (max(math.dist((0,0,0),p) for p in (lo,hi)),)
                m.unk2 = struct.pack("<7f", *((min if j < 3 else max)(a, b)
                                               for j, (a, b) in enumerate(zip(bounds, other)))) + m.unk2[28:]
                for sec in x.sections:
                    if not sec.num_indices:
                        continue
                    mid = src.material_id_for_slot(sec.slot_id)
                    if not mid:
                        raise ValueError(f"Missing material on {part.fid:016x}")
                    key = part.fid, sec.slot_id
                    if key not in slots:
                        sid = _tag(target.fid, len(slots))
                        if sid in u.section_short_ids:
                            raise ValueError("Material slot collision")
                        slots[key] = sid
                        u.section_short_ids.append(sid)
                        u.material_ids.append(mid)
                    sid = slots[key]
                    if sid not in m.material_ids:
                        m.material_ids.append(sid)
                    palette = []
                    for h, mat in _skin(src, x, sec):
                        # disasm.log 001af5d0: resolve a named transform, never reuse a donor ordinal.
                        node = _node(u, src, h)
                        # TG8_303/rig.log: preserve B * inverse_bind * position across frames.
                        old = src.transform_matrices[src.transform_name_hashes.index(h)]
                        # hier.log: a sleeve also uses the dormant ear endpoint. Do not attach it to the helmet's live chain.
                        inactive = murmur32_hash(f"hd2_guard_inactive_{h:08x}")
                        if old != u.transform_matrices[node] and inactive in u.transform_name_hashes:
                            previous = u.transform_name_hashes.index(inactive)
                            if u.transform_matrices[previous] == old:
                                node = previous
                        now = u.transform_matrices[node]
                        if frame or old != now:
                            bind = matrix(mat)
                            if old != now:
                                bind = mul(mul(inv(matrix(now)),matrix(old)),bind)
                            mat = packed(mul(bind,inv(frame)) if frame else bind)
                        idx = next((k for k, n in enumerate(bi.real_indices)
                                    if n == node and bi.bones[k] == mat), None)
                        if idx is None:
                            idx = len(bi.bones)
                            bi.bones.append(mat)
                            bi.real_indices.append(node)
                        palette.append(idx)
                    if not palette or len(palette) > 256:
                        raise ValueError("Invalid skin palette")
                    new_v, new_i = _convert(stream, si, *_data(src, stream, sec))
                    if frame:
                        off, size, fmt = _layout(si)[0,0]
                        if (size,fmt) != (12,2):
                            raise ValueError("Unsupported position format")
                        new_v = bytearray(new_v)
                        for pos in range(off,len(new_v),si.vertex_stride):
                            point = _point(frame,struct.unpack_from("<3f",new_v,pos))
                            struct.pack_into("<3f",new_v,pos,*point)
                    m.sections.append(MeshSection(m.material_ids.index(sid), len(vb)//si.vertex_stride,
                                                  sec.num_vertices, len(ib)//(2, 4)[si.ib_type],
                                                  sec.num_indices, len(bi.remaps), sid))
                    bi.remaps.append(palette)
                    vb.extend(new_v)
                    ib.extend(new_i)
    if not slots:
        raise ValueError("No parts to merge")
    gpu = bytearray()
    for i, si in enumerate(u.stream_infos):
        if i in buffers:
            vb, ib = buffers[i]
            _neutral(vb, si)
            si.num_vertices = len(vb)//si.vertex_stride
            si.num_indices = len(ib)//(2, 4)[si.ib_type]
        else:
            vb = u.gpu_data[si.vb_offset:si.vb_offset+si.vb_size]
            ib = u.gpu_data[si.ib_offset:si.ib_offset+si.ib_size]
        si.vb_offset = len(gpu)
        gpu.extend(vb)
        gpu.extend(bytes(-len(gpu) % 16))
        si.vb_size = len(gpu)-si.vb_offset
        si.ib_offset = len(gpu)
        gpu.extend(ib)
        gpu.extend(bytes(-len(gpu) % 16))
        si.ib_size = len(gpu)-si.ib_offset
    u.gpu_data = bytes(gpu)
    return u.to_bytes()


def _hide(part):
    # layout.log MEM mesh table and zero-index placeholders. Keep GPU, rig and other blocks verbatim.
    toc = bytearray(part.entry.toc_data)
    u = part.unit
    for i, m in enumerate(u.mesh_infos):
        start = u.mi_off + struct.unpack_from("<I", toc, u.mi_off+4+i*4)[0]
        if m.sections_offset != 128+4*len(m.material_ids):
            raise ValueError("Unexpected mesh section table")
        for j, sec in enumerate(m.sections):
            pos = start + m.sections_offset + 24*j + 16
            if struct.unpack_from("<I", toc, pos)[0] != sec.num_indices:
                raise ValueError("Unexpected mesh section offset")
            struct.pack_into("<I", toc, pos, 0)
    return bytes(toc), part.entry.gpu_data


def merge_bundle(bundle, dry_run=False):
    from .patcher import UnitReport
    parts = []
    for (tid, fid), e in sorted(bundle.entries.items()):
        if tid != UNIT_ID or not e.toc_data or not e.gpu_data:
            continue
        u = UnitFile.from_bytes(e.toc_data, e.gpu_data)
        info = parse_customization_info(u.cust_raw)
        slot = resolve_slot(info["slot"], fid) or ("Torso" if fid in BODIES else "")
        if slot not in _SLOTS:
            if not slot and any(m.lod_index == 0 and any(s.num_indices for s in m.sections)
                                and any(c.type == 7 for c in u.stream_infos[m.stream_index].components)
                                for m in u.mesh_infos):
                raise ValueError(f"Unknown skinned Unit / 无法识别蒙皮部件 {fid:016x}")
            continue
        if u.composite_ref:
            raise ValueError(f"Unsupported composite armor / 复合护甲不支持合并 {fid:016x}")
        body = info["body_type"] or ("Stocky" if fid in _STOCKY else "Slim" if fid in _SLIM else
                                    "Any" if slot == "Helmet" else "")
        tag = re.search(rb"HelldiverCustomizationPieceType_([A-Za-z0-9_]+)", u.cust_raw)
        piece = tag.group(1).decode() if tag else (
            "Undergarment" if fid in LINERS else "Armor" if fid in BODIES else "")
        parts.append(Part(fid, e, u, slot, body or BODIES.get(fid,""),piece))
    # TG8_303/bones.log: the outer chest and the liner are distinct simultaneous draws.
    by_body = {}
    for p in parts:
        if p.slot=="Torso" and p.visible():
            by_body.setdefault(p.body,[]).append(p)
    targets = []
    for group in by_body.values():
        if len(group)>1:
            if {p.piece for p in group} != {"Armor","Undergarment"} or len(group)!=2:
                raise ValueError("Ambiguous Torso / 同体型有多个无法区分的胸甲")
            targets.append(next(p for p in group if p.piece=="Armor"))
        else:
            targets.extend(group)
    if not targets:
        raise ValueError("No visible Torso / 找不到可见胸腔，未合并")
    if len(set(t.body for t in targets)) != len(targets) or (len(targets) > 1 and
                                                            any(t.body in ("", "Any") for t in targets)):
        raise ValueError("Ambiguous Torso / 同体型有多个胸腔，请拆分补丁")
    donors = [p for p in parts if p not in targets and any(
        not auxiliary(p.unit,m) and any(s.num_indices for s in m.sections) for m in p.unit.mesh_infos)]
    if any(t.body in ("Any", "") for t in targets) and len({p.body for p in donors if p.body not in ("Any", "")}) > 1:
        raise ValueError("Ambiguous body / 共用胸腔无法区分多种体型")
    done = [t for t in targets if merged(t.unit, t.fid)]
    changes, reports = {}, []
    additions = []

    def report(p, action, warnings=None):
        reports.append(UnitReport(p.fid, p.slot, p.body, "", 0, 0, 0, 0, 0, 0,
                                  warnings=warnings or [],
                                  status="present" if done and p.fid not in changes else "ok" if dry_run else "patched",
                                  merge_action=action))

    if done:
        if donors or len(done) != len(targets):
            raise ValueError("Partial merge / 已合并后部件发生改变，请重新加载原补丁")
        for t in done:
            gpu, warnings = protect_torso(t.unit, bundle)
            if gpu != t.entry.gpu_data:
                changes[t.fid] = (t.entry.toc_data, gpu)
            report(t, "Torso", warnings)
            reports[-1].visibility_changed = gpu != t.entry.gpu_data
        for p in parts:
            if p not in targets and not any(s.num_indices for m in p.unit.mesh_infos for s in m.sections) and any(
                    m.lod_index >= 0 and any(s.num_vertices > 3 for s in m.sections) for m in p.unit.mesh_infos):
                report(p, "Hidden")
        if not dry_run:
            for t in done:
                if t.fid in changes:
                    t.entry.gpu_data = changes[t.fid][1]
        return reports
    used = set()
    for target in targets:
        group = [p for p in donors if p.body in ("Any", target.body)
                 or len(targets) == 1 and target.body in ("Any", "")]
        chosen = {}
        for p in group:
            if not p.visible():
                if not any(x.slot == p.slot and x.visible() for x in [target] + group):
                    raise ValueError(f"Missing LOD0 / 缺失近景模型 {p.fid:016x}")
                continue
            key = (p.slot,p.piece)
            if key in chosen:
                if list(_identity(p)) != list(_identity(chosen[key])):
                    raise ValueError(f"Conflicting {p.slot} / 同槽位有不同模型，请拆分补丁")
                continue
            chosen[key] = p
        if not chosen:
            raise ValueError(f"No matching body parts / 无同体型可合并部件 {target.fid:016x}")
        levels = [m.lod_index for m in target.unit.mesh_infos
                  if m.lod_index >= 0 and any(s.num_indices for s in m.sections)]
        if len(levels) != len(set(levels)):
            raise ValueError("Multiple meshes per LOD / 胸腔同一层级有多个网格")
        extra, count = transfer(bundle,target,list(chosen.values()))
        additions.extend(extra)
        toc, _ = _combine(target, list(chosen.values()))
        gpu, warnings = protect_torso(target.unit, bundle)
        changes[target.fid] = toc, gpu
        report(target, "Torso", warnings)
        reports[-1].visibility_changed = gpu != target.unit.gpu_data
        if count:
            reports[-1].event_state = f"merged physics: {count}"
        used.update(p.fid for p in group)
    for p in donors:
        if p.fid not in used:
            raise ValueError(f"Unmatched body / 无法配对体型 {p.fid:016x}")
        changes[p.fid] = _hide(p)
        report(p, "Hidden")
    for fid, data in changes.items():
        check = UnitFile.from_bytes(*data)
        if fid in used:
            if any(s.num_indices for m in check.mesh_infos for s in m.sections):
                raise ValueError("Hidden mesh still draws")
        elif not merged(check, fid):
            raise ValueError("Torso readback failed")
    if not dry_run:
        for entry in additions:
            bundle.put(entry)
        for p in parts:
            if p.fid in changes:
                p.entry.toc_data, p.entry.gpu_data = changes[p.fid]
    return reports
