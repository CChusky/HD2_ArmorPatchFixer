"""Transfer verified single-state physics. TG8_303/dyn.log, combine0.log and hier.log."""
import hashlib
import struct

from .connections import append_node
from .stingray import BONE_ID, BonesData, TocEntry, murmur32_hash

SM_ID = 0xA486D4045106165C
# TG8_303/combine0.log: fixed header through +0x11f except offsets and slot counts.
_HEADER = '724e50cb795ea4b48b5a6a2c3f30dc9d3846d51adf6657b088d18cf1811b4337'

def _decode(raw):
    if len(raw) < 296:
        raise ValueError("Truncated physics state")
    n, table = struct.unpack_from("<II", raw, 68)
    hdr = bytearray(raw[:288])
    for k in (48, 56, 68, 72, 240):
        struct.pack_into("<I", hdr, k, 0)
    if (hashlib.sha256(hdr).hexdigest() != _HEADER or not 0 < n <= 255 or
            table != 296+4*n or len(raw) != table+56*n or
            struct.unpack_from("<I", raw, 240)[0] != n or
            struct.unpack_from("<III", raw, 48) != (table-8, 4, table-4) or
            raw[288:table] != struct.pack(f"<{n}I", *range(n)) + bytes(8)):
        raise ValueError("Unsupported physics state / 原物理状态机不兼容，保留分件")
    return [raw[i:i+56] for i in range(table, len(raw), 56)]

def _transplant(dest, owners):
    # TG8_303/hier.log: identical hashes can denote a dormant bone in one Unit and an active chain in another.
    fixed = {dest.transform_name_hashes[i] for bi in dest.bone_infos for i in bi.real_indices}
    installed = {}
    def install(src, key, path=()):
        ns = src.transform_name_hashes
        nt = dest.transform_name_hashes
        if ns.count(key)!=1 or nt.count(key)>1 or key in path or len(path)>100:
            raise ValueError(f"Ambiguous physics transform {key:08x}")
        k, n = ns.index(key), len(ns)
        raw = src.transform_raw
        a, b = 16+64*k, 16+64*(k+n)
        local, world = raw[a:a+64], raw[b:b+64]
        if key in installed:
            if installed[key] != (local,world):
                raise ValueError(f"Conflicting physics transform {key:08x}")
            return nt.index(key)
        if key in nt:
            j = nt.index(key)
            if src.transform_matrices[k] == dest.transform_matrices[j] and key not in owners:
                return j
            if key in fixed:
                raise ValueError(f"Physics would replace target skin bone {key:08x}")
        kind, parent = struct.unpack_from("<HH", raw, 16+128*n+4*k)
        if kind != 1 or parent >= n:
            raise ValueError(f"Missing physics parent {key:08x}")
        boss = install(src, ns[parent], path+(key,))
        if len(nt) >= 255:
            raise ValueError("Too many physics transforms")
        if key in nt:
            # Preserve indices and parent links for old unused descendants. Only the appended chain is addressable by name.
            old = nt.index(key)
            free = murmur32_hash(f"hd2_guard_inactive_{key:08x}")
            if free in nt or free in owners:
                raise ValueError("Physics bone name collision")
            buf = bytearray(dest.transform_raw)
            struct.pack_into("<I",buf,16+132*len(nt)+4*old,free)
            dest.transform_raw=bytes(buf)
            nt[old]=free
        append_node(dest,(local,world,struct.pack("<HH",1,boss)),key)
        installed[key]=(local,world)
        return len(nt)-1
    for key, src in owners.items():
        install(src,key)

def transfer(bundle, target, donors):
    sources = [p for p in donors if p.unit.state_machine_ref]
    if not sources:
        return [], 0
    u, fid = target.unit, target.fid
    if u.state_machine_ref or u.bones_ref or bundle.get(fid,SM_ID) or bundle.get(fid,BONE_ID):
        raise ValueError("Existing Torso physics / 胸甲已有物理资源，未覆盖")
    names, owners, records, keys = {}, {}, [], set()
    fmt = None
    for part in sources:
        src = part.unit
        bones, sm = bundle.get(src.bones_ref,BONE_ID), bundle.get(src.state_machine_ref,SM_ID)
        if not bones or not sm or src.version != u.version:
            raise ValueError("Missing local physics resources / 缺少配套物理资源")
        data = bones.toc_data
        n, levels = struct.unpack_from("<II",data)
        if not 0 < n <= 255 or levels != 6 or len(data) < 56+4*n:
            raise ValueError("Unsupported physics bones layout")
        if fmt is not None and data[8:32] != fmt:
            raise ValueError("Physics LOD mismatch")
        fmt = data[8:32]
        bd = BonesData.from_bytes(data)
        if (len(bd.names)!=n or data[32+4*n:56+4*n]!=struct.pack("<6I",*([n]*6)) or
                b"".join(nm.encode()+b"\0" for nm in bd.names)!=data[56+4*n:]):
            raise ValueError("Invalid physics bone names or LOD counts")
        for h,name in zip(bd.bone_hashes,bd.names):
            if murmur32_hash(name)!=h or names.setdefault(h,name)!=name:
                raise ValueError(f"Conflicting bone {name}")
        raw = sm.toc_data
        for rec in _decode(raw):
            index = struct.unpack_from("<I",rec)[0]
            key = struct.unpack_from("<Q",rec,40)[0]
            if index>=n or key in keys or bd.bone_hashes[index] in owners:
                raise ValueError("Duplicate or invalid physics slot")
            h = bd.bone_hashes[index]
            owners[h]=src
            keys.add(key)
            records.append((h,rec[4:]))
    _transplant(u,owners)
    # TG8_303/dyn.log: +0x44 is count, +0x48 table. The first word of each record indexes .bones.
    used = [key for key in names if key in u.transform_name_hashes]
    if not set(owners).issubset(used) or len(used)>255:
        raise ValueError("Missing merged physics transforms")
    n = len(used)
    bones = (struct.pack("<II",n,6)+fmt+struct.pack(f"<{n}I",*used)+struct.pack("<6I",*([n]*6))
             + b"".join(names[h].encode()+b"\0" for h in used))
    n = len(records)
    blob = bytearray(raw[:288])
    blob.extend(struct.pack(f"<{n}I",*range(n))+bytes(8))
    struct.pack_into("<III",blob,48,len(blob)-8,4,len(blob)-4)
    struct.pack_into("<II",blob,68,n,len(blob))
    struct.pack_into("<I",blob,240,n)
    for h,tail in records:
        blob.extend(struct.pack("<I",used.index(h))+tail)
    back = BonesData.from_bytes(bones).bone_hashes
    if [(back[struct.unpack_from("<I",r)[0]],r[4:]) for r in _decode(blob)] != records:
        raise ValueError("Merged physics readback mismatch")
    u.bones_ref = u.state_machine_ref = fid
    return [TocEntry(fid,BONE_ID,bones),TocEntry(fid,SM_ID,bytes(blob))], len(records)
