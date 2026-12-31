"""Lossless Stingray .patch_* / .unit / .bones parser & vertex-stream rewriter.

Preserves all original vertex attributes (color, position, normal, tangent,
bitangent, uv0..N, bone_weight) as raw bytes so formats such as vec4_1010102
and vec4_half are never re-quantized when injecting bone_index[1] (vec4_uint8)
and bone_index[2] (vec4_uint32).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import ceil
from pathlib import Path
import struct
from typing import Sequence

UNIT_ID = 0xE0A48D0BE9A7453F
BONE_ID = 0x18DEAD01056B72E9
MATERIAL_ID = 0xEAC0B497876ADEDF
TOC_MAGIC = 0xF0000011

GORE_MATERIAL_ID = 12070197922454493211  # 0xa781f50f508ed81b

# Verified material parent hashes via D3DDisassemble on base:18235e0c & patch_154
KNOWN_UNSUPPORTED_SWO_PARENTS = {
    0xC6042E3403385D40: "alphaclip+",
    0xD84D04634A1E2F60: "alphaclip",
    0x84E5DE1CC6B74ADA: "translucent",
    0xD51D2A873865D4E5: "basic",
    0x2F9C50D9129837FE: "basic+OLD",
    0xD3701FC725106C09: "emissive",
    0x4CE07F2F0F432035: "scope",
}
KNOWN_SWO_PARENTS = {
    0xEF9B3FC2FC1BA61E,  # advanced (9 BI2 variants)
    0xF5EBD93181FDF00C,  # armorlut (10 BI2 variants)
    0x7712EE7808E0EC50,  # basic+ / basic+OLD_SEAF (6 BI2 variants)
    0x54AE9CE1A8FAFE8B,  # original (9 BI2 variants)
    0x9E0A4DB5C90ED6D3,  # vanilla armor (10 BI2 variants)
    0x4BF423FE007D2DBB,  # vanilla armor (6 BI2 variants)
    0x5A4597ED9AB5F84F,  # vanilla gore/MGibs (6 BI2 variants)
}


def murmur64_hash(data: bytes | str, seed: int = 0) -> int:
    """Stingray 64-bit MurmurHash64A (matches HD2SDK-CommunityEdition)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    m = 0xC6A4A7935BD1E995
    r = 47
    mask = 0xFFFFFFFFFFFFFFFF
    h = (seed ^ ((m * len(data)) & mask)) & mask
    nblocks = len(data) // 8
    for i in range(nblocks):
        k = struct.unpack_from("<Q", data, i * 8)[0]
        k = (k * m) & mask
        k ^= k >> r
        k = (k * m) & mask
        h ^= k
        h = (h * m) & mask
    rem = data[nblocks * 8 :]
    l = len(rem)
    if l >= 7:
        h ^= rem[6] << 48
    if l >= 6:
        h ^= rem[5] << 40
    if l >= 5:
        h ^= rem[4] << 32
    if l >= 4:
        h ^= rem[3] << 24
    if l >= 3:
        h ^= rem[2] << 16
    if l >= 2:
        h ^= rem[1] << 8
    if l >= 1:
        h ^= rem[0]
        h = (h * m) & mask
    h ^= h >> r
    h = (h * m) & mask
    h ^= h >> r
    return h & mask


def murmur32_hash(data: bytes | str, seed: int = 0) -> int:
    """Stingray 32-bit bone hash = high 32 bits of MurmurHash64A."""
    return (murmur64_hash(data, seed) >> 32) & 0xFFFFFFFF


def _align16(val: int) -> int:
    return (val + 15) & ~15


def _mat4_mul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _mat4_inv(m: list[list[float]]) -> list[list[float]]:
    a = [[float(m[r][c]) for c in range(4)] + [1.0 if r == c else 0.0 for c in range(4)] for r in range(4)]
    for col in range(4):
        piv = max(range(col, 4), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            raise ValueError("singular 4x4 matrix")
        a[col], a[piv] = a[piv], a[col]
        d = a[col][col]
        for j in range(8):
            a[col][j] /= d
        for r in range(4):
            if r == col:
                continue
            f = a[r][col]
            if f != 0.0:
                for j in range(8):
                    a[r][j] -= f * a[col][j]
    return [row[4:] for row in a]


def _st_to_mat4(v: Sequence[float]) -> list[list[float]]:
    return [
        [float(v[0]), float(v[4]), float(v[8]), float(v[12])],
        [float(v[1]), float(v[5]), float(v[9]), float(v[13])],
        [float(v[2]), float(v[6]), float(v[10]), float(v[14])],
        [float(v[3]), float(v[7]), float(v[11]), float(v[15])],
    ]


def _mat4_to_st(m: list[list[float]]) -> list[float]:
    return [
        float(m[0][0]), float(m[1][0]), float(m[2][0]), float(m[3][0]),
        float(m[0][1]), float(m[1][1]), float(m[2][1]), float(m[3][1]),
        float(m[0][2]), float(m[1][2]), float(m[2][2]), float(m[3][2]),
        float(m[0][3]), float(m[1][3]), float(m[2][3]), float(m[3][3]),
    ]


def _half_to_float(u16: int) -> float:
    return struct.unpack("<e", struct.pack("<H", u16 & 0xFFFF))[0]


def _decode_bone_weight_raw(raw: bytes, eff_fmt: int) -> tuple[float, float, float, float]:
    """Decode Stingray bone_weight component into 4 float weights."""
    if eff_fmt == 0 and len(raw) >= 4:
        return (struct.unpack_from("<f", raw, 0)[0], 0.0, 0.0, 0.0)
    if eff_fmt == 29 and len(raw) >= 4:  # vec4_1010102: 3 packed weights, top 2 bits are flags (not w3)
        u32 = struct.unpack_from("<I", raw, 0)[0]
        w0 = (u32 & 1023) / 1023.0
        w1 = ((u32 >> 10) & 1023) / 1023.0
        w2 = ((u32 >> 20) & 1023) / 1023.0
        w3 = max(0.0, 1.0 - (w0 + w1 + w2))
        return (w0, w1, w2, w3 if w3 > 0.005 else 0.0)
    if eff_fmt == 33 and len(raw) >= 4:  # vec2_half
        h0, h1 = struct.unpack_from("<2H", raw, 0)
        return (_half_to_float(h0), _half_to_float(h1), 0.0, 0.0)
    if eff_fmt == 35 and len(raw) >= 8:  # vec4_half
        h = struct.unpack_from("<4H", raw, 0)
        return tuple(_half_to_float(x) for x in h)  # type: ignore[return-value]
    if eff_fmt == 3 and len(raw) >= 16:  # vec4_float
        return struct.unpack_from("<4f", raw, 0)
    if eff_fmt == 2 and len(raw) >= 12:  # vec3_float
        x, y, z = struct.unpack_from("<3f", raw, 0)
        return (x, y, z, max(0.0, 1.0 - x - y - z))
    if eff_fmt == 1 and len(raw) >= 8:  # vec2_float
        x, y = struct.unpack_from("<2f", raw, 0)
        return (x, y, 0.0, 0.0)
    raise ValueError(f"Unsupported bone_weight format {eff_fmt} (len={len(raw)})")


# --------------------------------------------------------------------- MemoryStream
class _MS:
    def __init__(self, data: bytes | bytearray = b""):
        self.buf = bytearray(data)
        self.pos = 0

    def tell(self) -> int:
        return self.pos

    def seek(self, p: int) -> None:
        if p > len(self.buf):
            self.buf.extend(b"\x00" * (p - len(self.buf)))
        self.pos = p

    def read(self, n: int) -> bytes:
        out = bytes(self.buf[self.pos : self.pos + n])
        if len(out) < n:
            raise EOFError(f"short read at {self.pos:#x}: need {n}, got {len(out)}")
        self.pos += n
        return out

    def write(self, b: bytes | bytearray) -> None:
        end = self.pos + len(b)
        if end > len(self.buf):
            self.buf.extend(b"\x00" * (end - len(self.buf)))
        self.buf[self.pos : end] = b
        self.pos = end

    def u8(self) -> int: return self.read(1)[0]
    def u32(self) -> int: return struct.unpack("<I", self.read(4))[0]
    def i32(self) -> int: return struct.unpack("<i", self.read(4))[0]
    def u64(self) -> int: return struct.unpack("<Q", self.read(8))[0]
    def f32(self) -> float: return struct.unpack("<f", self.read(4))[0]
    def wu32(self, v: int) -> None: self.write(struct.pack("<I", int(v) & 0xFFFFFFFF))
    def wi32(self, v: int) -> None: self.write(struct.pack("<i", int(v)))
    def wu64(self, v: int) -> None: self.write(struct.pack("<Q", int(v) & 0xFFFFFFFFFFFFFFFF))


# --------------------------------------------------------------------- PatchBundle
@dataclass
class TocEntry:
    file_id: int
    type_id: int
    toc_data: bytes = b""
    gpu_data: bytes = b""
    stream_data: bytes = b""
    unk1: int = 0
    unk2: int = 0
    unk3: int = 16
    unk4: int = 64


class PatchBundle:
    """Read/write HD2 0xF0000011 TOC + .gpu_resources + .stream triplets."""

    def __init__(self, entries: Sequence[TocEntry] = (), header_unk: bytes = b"\x00" * 56):
        self.header_unk = bytes(header_unk) if len(header_unk) == 56 else (bytes(header_unk) + b"\x00" * 56)[:56]
        self.entries: dict[tuple[int, int], TocEntry] = {
            (int(e.type_id) & 0xFFFFFFFFFFFFFFFF, int(e.file_id) & 0xFFFFFFFFFFFFFFFF): e
            for e in entries
        }

    def get(self, file_id: int, type_id: int) -> TocEntry | None:
        return self.entries.get((int(type_id) & 0xFFFFFFFFFFFFFFFF, int(file_id) & 0xFFFFFFFFFFFFFFFF))

    def put(self, entry: TocEntry) -> None:
        key = (int(entry.type_id) & 0xFFFFFFFFFFFFFFFF, int(entry.file_id) & 0xFFFFFFFFFFFFFFFF)
        self.entries[key] = entry

    @classmethod
    def from_bytes(cls, toc: bytes, gpu: bytes = b"", stream: bytes = b"") -> "PatchBundle":
        if len(toc) < 72:
            raise ValueError("TOC too short")
        magic, num_types, num_files, _pad = struct.unpack_from("<IIII", toc, 0)
        if magic != TOC_MAGIC:
            raise ValueError(f"Unsupported TOC magic: {magic:#x} (expected {TOC_MAGIC:#x})")
        header_unk = toc[16:72]
        pos = 72 + 32 * num_types
        file_descs = []
        for _ in range(num_files):
            (
                fid,
                tid,
                toc_off,
                stream_off,
                gpu_off,
                u1,
                u2,
                toc_sz,
                stream_sz,
                gpu_sz,
                u3,
                u4,
                _idx,
            ) = struct.unpack_from("<QQQQQQQIIIIII", toc, pos)
            pos += 80
            file_descs.append((fid, tid, toc_off, toc_sz, gpu_off, gpu_sz, stream_off, stream_sz, u1, u2, u3, u4))
        out = cls(header_unk=header_unk)
        for fid, tid, toff, tsz, goff, gsz, soff, ssz, u1, u2, u3, u4 in file_descs:
            out.put(
                TocEntry(
                    file_id=fid,
                    type_id=tid,
                    toc_data=toc[toff : toff + tsz] if tsz else b"",
                    gpu_data=gpu[goff : goff + gsz] if gsz and goff + gsz <= len(gpu) else b"",
                    stream_data=stream[soff : soff + ssz] if ssz and soff + ssz <= len(stream) else b"",
                    unk1=u1,
                    unk2=u2,
                    unk3=u3,
                    unk4=u4,
                )
            )
        return out

    @classmethod
    def from_file(cls, patch_path: str | Path) -> "PatchBundle":
        p = Path(patch_path)
        toc = p.read_bytes()
        gp = Path(str(p) + ".gpu_resources")
        sp = Path(str(p) + ".stream")
        gpu = gp.read_bytes() if gp.is_file() else b""
        stm = sp.read_bytes() if sp.is_file() else b""
        return cls.from_bytes(toc, gpu, stm)

    def to_bytes(self) -> tuple[bytes, bytes, bytes]:
        by_type: dict[int, list[TocEntry]] = {}
        for (_tid, _fid), ent in self.entries.items():
            by_type.setdefault(ent.type_id, []).append(ent)
        types_sorted = sorted(by_type.keys())
        num_types = len(types_sorted)
        num_files = sum(len(by_type[t]) for t in types_sorted)

        toc_data_start = _align16(72 + 32 * num_types + 80 * num_files)
        toc_buf = bytearray(toc_data_start)
        gpu_buf = bytearray()
        stm_buf = bytearray()

        struct.pack_into("<IIII", toc_buf, 0, TOC_MAGIC, num_types, num_files, 0)
        toc_buf[16:72] = self.header_unk
        tpos = 72
        fpos = 72 + 32 * num_types
        file_idx = 0
        for tid in types_sorted:
            ents = sorted(by_type[tid], key=lambda e: e.file_id)
            struct.pack_into("<IIQQII", toc_buf, tpos, 0, 0, tid, len(ents), 16, 64)
            tpos += 32
            for e in ents:
                pad_t = _align16(len(toc_buf)) - len(toc_buf)
                if pad_t:
                    toc_buf.extend(b"\x00" * pad_t)
                toff = len(toc_buf)
                toc_buf.extend(e.toc_data)

                pad_g = _align16(len(gpu_buf)) - len(gpu_buf)
                if pad_g:
                    gpu_buf.extend(b"\x00" * pad_g)
                goff = len(gpu_buf)
                gpu_buf.extend(e.gpu_data)

                pad_s = _align16(len(stm_buf)) - len(stm_buf)
                if pad_s:
                    stm_buf.extend(b"\x00" * pad_s)
                soff = len(stm_buf)
                stm_buf.extend(e.stream_data)

                struct.pack_into(
                    "<QQQQQQQIIIIII",
                    toc_buf,
                    fpos,
                    e.file_id,
                    e.type_id,
                    toff,
                    soff if e.stream_data else 0,
                    goff if e.gpu_data else 0,
                    e.unk1,
                    e.unk2,
                    len(e.toc_data),
                    len(e.stream_data),
                    len(e.gpu_data),
                    e.unk3,
                    e.unk4,
                    file_idx,
                )
                fpos += 80
                file_idx += 1
        return bytes(toc_buf), bytes(gpu_buf), bytes(stm_buf)

    def write_files(self, out_path: str | Path) -> tuple[Path, Path, Path]:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        toc, gpu, stm = self.to_bytes()
        gp = Path(str(p) + ".gpu_resources")
        sp = Path(str(p) + ".stream")
        p.write_bytes(toc)
        gp.write_bytes(gpu)
        sp.write_bytes(stm)
        return p, gp, sp


# --------------------------------------------------------------------- .bones
@dataclass
class BonesData:
    names: list[str]
    bone_hashes: list[int]

    @classmethod
    def from_bytes(cls, data: bytes) -> "BonesData":
        ms = _MS(data)
        num_names = ms.u32()
        num_lods = ms.u32()
        ms.read(4 * num_lods)  # unk floats
        hashes = [ms.u32() for _ in range(num_names)]
        ms.read(4 * num_lods)  # lod levels
        raw = bytes(ms.buf[ms.tell() :]).split(b"\x00")
        names = [chunk.decode("utf-8", errors="replace") for chunk in raw[:num_names]]
        return cls(names=names, bone_hashes=hashes)


# --------------------------------------------------------------------- .unit
@dataclass
class StreamComponent:
    type: int = 0
    format: int = 0
    index: int = 0
    unknown: int = 0
    dev_ver: int = 0

    TYPE_NAMES = {
        0: "position",
        1: "normal",
        2: "tangent",
        3: "bitangent",
        4: "uv",
        5: "color",
        6: "bone_index",
        7: "bone_weight",
    }

    def type_name(self) -> str:
        return self.TYPE_NAMES.get(self.type, f"unk_{self.type}")

    def effective_format(self) -> int:
        if self.dev_ver == 10800437:
            old_to_new = {
                17: 21, 18: 22, 19: 23, 20: 24, 21: 25, 22: 26, 23: 27,
                24: 28, 25: 29, 26: 30, 28: 32, 29: 33, 30: 34, 31: 35,
            }
            return old_to_new.get(self.format, self.format)
        return self.format

    def size(self) -> int:
        ef = self.effective_format()
        sizes = {
            0: 4, 1: 8, 2: 12, 3: 16, 4: 4,
            21: 4, 22: 8, 23: 12, 24: 16,
            25: 1, 26: 2, 27: 3, 28: 4, 29: 4, 30: 4,
            32: 2, 33: 4, 34: 6, 35: 8,
        }
        if ef not in sizes:
            raise ValueError(f"Unsupported stream format {self.format} (eff={ef}, ver={self.dev_ver})")
        return sizes[ef]

    @classmethod
    def make_bone_index(cls, index: int, fmt: int, dev_ver: int) -> "StreamComponent":
        f = fmt - 4 if (dev_ver == 10800437 and fmt > 16) else fmt
        return cls(type=6, format=f, index=index, unknown=0, dev_ver=dev_ver)

    @classmethod
    def read(cls, ms: _MS, dev_ver: int) -> "StreamComponent":
        t = ms.u32()
        fmt = ms.u32()
        idx = ms.u32()
        unk = ms.u64()
        return cls(type=t, format=fmt, index=idx, unknown=unk, dev_ver=dev_ver)

    def write(self, ms: _MS) -> None:
        ms.wu32(self.type)
        ms.wu32(self.format)
        ms.wu32(self.index)
        ms.wu64(self.unknown)


@dataclass
class StreamInfo:
    components: list[StreamComponent] = field(default_factory=list)
    component_info_id: int = 0
    vb_id: int = 0
    vb_unk1: int = 0
    num_vertices: int = 0
    vertex_stride: int = 0
    vb_unk2: int = 0
    vb_unk3: int = 0
    ib_id: int = 0
    ib_unk1: int = 0
    num_indices: int = 0
    ib_type: int = 0
    ib_unk2: int = 0
    ib_unk3: int = 0
    vb_offset: int = 0
    vb_size: int = 0
    ib_offset: int = 0
    ib_size: int = 0
    unk_ending: bytes = b"\x00" * 16

    @classmethod
    def read(cls, ms: _MS, dev_ver: int) -> "StreamInfo":
        si = cls()
        si.component_info_id = ms.u64()
        comp_off = ms.tell()
        ms.seek(comp_off + 320)
        num_comps = ms.u64()
        si.vb_id = ms.u64()
        si.vb_unk1 = ms.u64()
        si.num_vertices = ms.u32()
        si.vertex_stride = ms.u32()
        si.vb_unk2 = ms.u64()
        si.vb_unk3 = ms.u64()
        si.ib_id = ms.u64()
        si.ib_unk1 = ms.u64()
        si.num_indices = ms.u32()
        si.ib_type = ms.u32()
        si.ib_unk2 = ms.u64()
        si.ib_unk3 = ms.u64()
        si.vb_offset = ms.u32()
        si.vb_size = ms.u32()
        si.ib_offset = ms.u32()
        si.ib_size = ms.u32()
        si.unk_ending = ms.read(16)
        end_off = _align16(ms.tell())
        ms.seek(comp_off)
        si.components = [StreamComponent.read(ms, dev_ver) for _ in range(num_comps)]
        ms.seek(end_off)
        return si

    def write(self, ms: _MS) -> None:
        ms.wu64(self.component_info_id)
        comp_off = ms.tell()
        ms.write(b"\x00" * 320)
        ms.wu64(len(self.components))
        ms.wu64(self.vb_id)
        ms.wu64(self.vb_unk1)
        ms.wu32(self.num_vertices)
        ms.wu32(self.vertex_stride)
        ms.wu64(self.vb_unk2)
        ms.wu64(self.vb_unk3)
        ms.wu64(self.ib_id)
        ms.wu64(self.ib_unk1)
        ms.wu32(self.num_indices)
        ms.wu32(self.ib_type)
        ms.wu64(self.ib_unk2)
        ms.wu64(self.ib_unk3)
        ms.wu32(self.vb_offset)
        ms.wu32(self.vb_size)
        ms.wu32(self.ib_offset)
        ms.wu32(self.ib_size)
        ms.write(self.unk_ending)
        end_off = _align16(ms.tell())
        ms.seek(comp_off)
        for c in self.components:
            c.write(ms)
        ms.seek(end_off)


@dataclass
class MeshSection:
    material_index: int
    vertex_offset: int
    num_vertices: int
    index_offset: int
    num_indices: int
    group_index: int
    slot_id: int = 0


@dataclass
class MeshInfo:
    unk1: int = 0
    unk2: bytes = b"\x00" * 32
    mesh_id: int = 0
    unk3: int = 0
    transform_index: int = 0
    unk4: int = 0
    lod_index: int = -1
    stream_index: int = 0
    unk6: bytes = b"\x00" * 40
    unk8: int = 0
    material_offset: int = 0
    sections_offset: int = 0
    material_ids: list[int] = field(default_factory=list)
    sections: list[MeshSection] = field(default_factory=list)

    @classmethod
    def read(cls, ms: _MS) -> "MeshInfo":
        mi = cls()
        mi.unk1 = ms.u64()
        mi.unk2 = ms.read(32)
        mi.mesh_id = ms.u32()
        mi.unk3 = ms.u32()
        mi.transform_index = ms.u32()
        mi.unk4 = ms.u32()
        mi.lod_index = ms.i32()
        mi.stream_index = ms.u32()
        mi.unk6 = ms.read(40)
        num_mats = ms.u32()
        mi.material_offset = ms.u32()
        mi.unk8 = ms.u64()
        num_secs = ms.u32()
        mi.sections_offset = ms.u32()
        mi.material_ids = [ms.u32() for _ in range(num_mats)]
        secs = []
        for _ in range(num_secs):
            mat_idx = ms.u32()
            sid = mi.material_ids[mat_idx] if 0 <= mat_idx < len(mi.material_ids) else 0
            secs.append(MeshSection(mat_idx, ms.u32(), ms.u32(), ms.u32(), ms.u32(), ms.u32(), sid))
        mi.sections = secs
        return mi

    def write(self, ms: _MS) -> None:
        ms.wu64(self.unk1)
        ms.write(self.unk2)
        ms.wu32(self.mesh_id)
        ms.wu32(self.unk3)
        ms.wu32(self.transform_index)
        ms.wu32(self.unk4)
        ms.wi32(self.lod_index)
        ms.wu32(self.stream_index)
        ms.write(self.unk6)
        ms.wu32(len(self.material_ids))
        ms.wu32(self.material_offset)
        ms.wu64(self.unk8)
        ms.wu32(len(self.sections))
        ms.wu32(self.material_offset + 4 * len(self.material_ids))
        for sid in self.material_ids:
            ms.wu32(sid)
        for s in self.sections:
            ms.wu32(s.material_index)
            ms.wu32(s.vertex_offset)
            ms.wu32(s.num_vertices)
            ms.wu32(s.index_offset)
            ms.wu32(s.num_indices)
            ms.wu32(s.group_index)


@dataclass
class BoneInfo:
    bones: list[list[float]] = field(default_factory=list)
    real_indices: list[int] = field(default_factory=list)
    remaps: list[list[int]] = field(default_factory=list)

    @classmethod
    def read(cls, ms: _MS) -> "BoneInfo":
        rel = ms.tell()
        nb = ms.u32()
        mat_off = ms.u32()
        real_off = ms.u32()
        fake_off = ms.u32()
        ms.seek(rel + mat_off)
        bones = [[ms.f32() for _ in range(16)] for _ in range(nb)]
        ms.seek(rel + real_off)
        real_indices = [ms.u32() for _ in range(nb)]
        ms.seek(rel + fake_off)
        rstart = ms.tell()
        nremaps = ms.u32()
        roffs = []
        rcnts = []
        for _ in range(nremaps):
            roffs.append(ms.u32())
            rcnts.append(ms.u32())
        remaps = []
        for i in range(nremaps):
            ms.seek(rstart + roffs[i])
            remaps.append([ms.u32() for _ in range(rcnts[i])])
        return cls(bones=bones, real_indices=real_indices, remaps=remaps)

    def write(self, ms: _MS) -> None:
        rel = ms.tell()
        ms.wu32(len(self.real_indices))
        hdr_pos = ms.tell()
        ms.wu32(0)
        ms.wu32(0)
        ms.wu32(0)
        mat_off = ms.tell() - rel
        for mat in self.bones:
            for val in mat:
                ms.write(struct.pack("<f", float(val)))
        real_off = ms.tell() - rel
        for ri in self.real_indices:
            ms.wu32(ri)
        fake_off = ms.tell() - rel
        rstart = ms.tell()
        nremaps = len(self.remaps)
        ms.wu32(nremaps)
        offs = []
        cur = 4 + 8 * nremaps
        for r in self.remaps:
            offs.append(cur)
            cur += 4 * len(r)
        for o, r in zip(offs, self.remaps):
            ms.wu32(o)
            ms.wu32(len(r))
        for r in self.remaps:
            for x in r:
                ms.wu32(x)
        end_pos = ms.tell()
        ms.seek(hdr_pos)
        ms.wu32(mat_off)
        ms.wu32(real_off)
        ms.wu32(fake_off)
        ms.seek(end_pos)

    def ensure_bone_in_remap(
        self,
        ti_index: int,
        remap_index: int,
        transform_matrices: Sequence[Sequence[float]],
        mesh_transform_index: int,
    ) -> int:
        """Return remap-local index for ``ti_index``, appending if missing."""
        while len(self.remaps) <= remap_index:
            self.remaps.append([])
        if ti_index in self.real_indices:
            slot = self.real_indices.index(ti_index)
        else:
            slot = len(self.real_indices)
            self.real_indices.append(ti_index)
            m_mesh = _st_to_mat4(transform_matrices[mesh_transform_index])
            m_bone = _st_to_mat4(transform_matrices[ti_index])
            self.bones.append(_mat4_to_st(_mat4_mul(_mat4_inv(m_bone), m_mesh)))
        rmp = self.remaps[remap_index]
        if slot in rmp:
            return rmp.index(slot)
        rmp.append(slot)
        return len(rmp) - 1


@dataclass
class UnitFile:
    """Lossless .unit container retaining all unparsed sections verbatim."""

    unk_ref1: int = 0
    bones_ref: int = 0
    composite_ref: int = 0
    unk_ref2: int = 0
    state_machine_ref: int = 0
    header_data1: int = 0
    version: int = 0
    lod_group_off: int = 0
    transform_off: int = 0
    light_off: int = 0
    pre_light_off: int = 0
    wwise_off: int = 0
    header_data2: bytes = b"\x00" * 8
    cust_off: int = 0
    unk_h1_off: int = 0
    conn_off: int = 0
    bi_off: int = 0
    si_off: int = 0
    end_off: int = 0
    mi_off: int = 0
    header_unk: int = 0
    mat_off: int = 0
    hdr_tail: bytes = b"\x00" * 12

    wwise_raw: bytes = b""
    pre_light_raw: bytes = b""
    light_raw: bytes = b""
    lod_group_raw: bytes = b""
    transform_raw: bytes = b""
    transform_matrices: list[list[float]] = field(default_factory=list)
    transform_name_hashes: list[int] = field(default_factory=list)
    cust_raw: bytes = b""
    unk_h1_raw: bytes = b""
    conn_raw: bytes = b""
    bone_infos: list[BoneInfo] = field(default_factory=list)
    stream_infos: list[StreamInfo] = field(default_factory=list)
    stream_unk: list[int] = field(default_factory=list)
    stream_unk2: int = 0
    mesh_infos: list[MeshInfo] = field(default_factory=list)
    mesh_unk: list[int] = field(default_factory=list)
    section_short_ids: list[int] = field(default_factory=list)
    material_ids: list[int] = field(default_factory=list)
    end_raw: bytes = b""
    gpu_data: bytes = b""
    header_gap: bytes = b""

    @classmethod
    def from_bytes(cls, toc: bytes, gpu: bytes = b"") -> "UnitFile":
        u = cls()
        u.gpu_data = bytes(gpu)
        ms = _MS(toc)
        u.unk_ref1 = ms.u64()
        u.bones_ref = ms.u64()
        u.composite_ref = ms.u64()
        u.unk_ref2 = ms.u64()
        u.state_machine_ref = ms.u64()
        u.header_data1 = ms.u32()
        u.version = ms.u32()
        u.lod_group_off = ms.u32()
        u.transform_off = ms.u32()
        u.light_off = ms.u32()
        u.pre_light_off = ms.u32()
        u.wwise_off = ms.u32()
        u.header_data2 = ms.read(8)
        u.cust_off = ms.u32()
        u.unk_h1_off = ms.u32()
        u.conn_off = ms.u32()
        u.bi_off = ms.u32()
        u.si_off = ms.u32()
        u.end_off = ms.u32()
        u.mi_off = ms.u32()
        u.header_unk = ms.u64()
        u.mat_off = ms.u32()
        u.hdr_tail = ms.read(12)

        def _next_off(*cands: int) -> int:
            for c in cands:
                if c > 0:
                    return c
            return len(toc)

        if u.wwise_off > 0:
            nxt = _next_off(u.pre_light_off, u.light_off)
            u.wwise_raw = toc[u.wwise_off : nxt]
        if u.pre_light_off > 0:
            # Andrea_FS37_SC15/capture.log: header ends at 0x80, pre_light starts at 0x90.
            if not u.wwise_raw and 0x80 < u.pre_light_off <= u.light_off <= len(toc):
                u.header_gap = toc[0x80:u.pre_light_off]
            u.pre_light_raw = toc[u.pre_light_off : u.light_off]

        nxt_light = _next_off(u.lod_group_off, u.transform_off, u.cust_off, u.unk_h1_off, u.conn_off, u.bi_off, u.si_off, u.mi_off)
        # Note: lod_group_off is often immediately after LightList (no header field gap)
        ms.seek(u.light_off)
        lc = ms.u32()
        ms.read(12)  # light_unk[3]
        ms.read(lc * 92)  # each Light is 92 bytes (4+4+12+4+4*7+20+4+4+32 = 112? verify!)
        # Actually compute light size from transform_off / lod_group_off dynamically
        ms.seek(u.light_off)
        lc = ms.u32()
        light_bytes_end = u.light_off + 16 + lc * 112
        if u.lod_group_off > 0 and u.lod_group_off >= u.light_off:
            u.light_raw = toc[u.light_off : u.lod_group_off]
            nxt_lod = _next_off(u.transform_off, u.cust_off, u.unk_h1_off, u.conn_off, u.bi_off, u.si_off, u.mi_off)
            u.lod_group_raw = toc[u.lod_group_off : nxt_lod]
        else:
            nxt_after_light = _next_off(u.transform_off, u.cust_off, u.unk_h1_off, u.conn_off, u.bi_off, u.si_off, u.mi_off)
            if lc == 0:
                u.light_raw = toc[u.light_off : u.light_off + 16]
                u.lod_group_raw = toc[u.light_off + 16 : nxt_after_light]
            else:
                u.light_raw = toc[u.light_off : min(light_bytes_end, nxt_after_light)]
                u.lod_group_raw = toc[len(u.light_raw) + u.light_off : nxt_after_light]

        if u.transform_off > 0:
            ms.seek(u.transform_off)
            nt = ms.u32()
            ms.read(12)
            ms.read(nt * 64)  # LocalTransform (3*12+12+12+4 = 64 B)
            u.transform_matrices = [[ms.f32() for _ in range(16)] for _ in range(nt)]
            ms.read(nt * 4)   # TransformEntries (2+2 B)
            u.transform_name_hashes = [ms.u32() for _ in range(nt)]
            t_end = _align16(ms.tell())
            u.transform_raw = toc[u.transform_off : t_end]

        if u.cust_off > 0:
            nxt = _next_off(u.unk_h1_off, u.conn_off, u.bi_off, u.si_off, u.mi_off)
            u.cust_raw = toc[u.cust_off : nxt]
        if u.unk_h1_off > 0:
            nxt = _next_off(u.conn_off, u.bi_off, u.si_off, u.mi_off)
            u.unk_h1_raw = toc[u.unk_h1_off : nxt]
        if u.conn_off > 0:
            nxt = _next_off(u.bi_off, u.si_off, u.mi_off)
            u.conn_raw = toc[u.conn_off : nxt]

        ms.seek(u.bi_off)
        nbi = ms.u32()
        bi_offs = [ms.u32() for _ in range(nbi)]
        u.bone_infos = []
        for off in bi_offs:
            ms.seek(u.bi_off + off)
            u.bone_infos.append(BoneInfo.read(ms))

        if u.si_off != 0:
            ms.seek(u.si_off)
            nsi = ms.u32()
            si_offs = [ms.u32() for _ in range(nsi)]
            u.stream_unk = [ms.u32() for _ in range(nsi)]
            u.stream_unk2 = ms.u32()
            u.stream_infos = []
            for off in si_offs:
                ms.seek(u.si_off + off)
                u.stream_infos.append(StreamInfo.read(ms, u.version))

        ms.seek(u.mi_off)
        nmi = ms.u32()
        mi_offs = [ms.u32() for _ in range(nmi)]
        u.mesh_unk = [ms.u32() for _ in range(nmi)]
        u.mesh_infos = []
        for off in mi_offs:
            ms.seek(u.mi_off + off)
            u.mesh_infos.append(MeshInfo.read(ms))

        ms.seek(u.mat_off)
        nmat = ms.u32()
        u.section_short_ids = [ms.u32() for _ in range(nmat)]
        u.material_ids = [ms.u64() for _ in range(nmat)]
        u.end_raw = toc[ms.tell() : u.end_off]
        return u

    def material_id_for_slot(self, slot_id: int) -> int | None:
        if slot_id in self.section_short_ids:
            idx = self.section_short_ids.index(slot_id)
            return int(self.material_ids[idx])
        return None

    def to_bytes(self) -> tuple[bytes, bytes]:
        ms = _MS()
        # Placeholder header (128 bytes? check exact size)
        hdr_size = 5 * 8 + 4 * 2 + 4 * 5 + 8 + 4 * 7 + 8 + 4 + 12
        ms.write(b"\x00" * hdr_size)
        ms.write(self.header_gap)

        if self.wwise_raw:
            self.wwise_off = ms.tell()
            ms.write(self.wwise_raw)
        if self.pre_light_raw:
            self.pre_light_off = ms.tell()
            ms.write(self.pre_light_raw)
        self.light_off = ms.tell()
        ms.write(self.light_raw)
        if self.lod_group_off > 0 or self.lod_group_raw:
            self.lod_group_off = ms.tell()
            ms.write(self.lod_group_raw)
        if self.transform_raw:
            self.transform_off = ms.tell()
            ms.write(self.transform_raw)
            ms.seek(_align16(ms.tell()))
        if self.cust_raw:
            self.cust_off = ms.tell()
            ms.write(self.cust_raw)
        if self.unk_h1_raw:
            self.unk_h1_off = ms.tell()
            ms.write(self.unk_h1_raw)
        if self.conn_raw:
            self.conn_off = ms.tell()
            ms.write(self.conn_raw)

        self.bi_off = ms.tell()
        ms.wu32(len(self.bone_infos))
        bi_offs_pos = ms.tell()
        ms.write(b"\x00" * (4 * len(self.bone_infos)))
        bi_offs = []
        for bi in self.bone_infos:
            bi_offs.append(ms.tell() - self.bi_off)
            bi.write(ms)
        end_pos = ms.tell()
        ms.seek(bi_offs_pos)
        for o in bi_offs:
            ms.wu32(o)
        ms.seek(end_pos)

        if self.si_off != 0 or self.stream_infos:
            ms.seek(_align16(ms.tell()))
            self.si_off = ms.tell()
            nsi = len(self.stream_infos)
            ms.wu32(nsi)
            si_offs_pos = ms.tell()
            ms.write(b"\x00" * (4 * nsi))
            for idx in range(nsi):
                ms.wu32(self.stream_unk[idx] if idx < len(self.stream_unk) else 0)
            ms.wu32(self.stream_unk2)
            si_offs = []
            for si in self.stream_infos:
                si_offs.append(ms.tell() - self.si_off)
                si.write(ms)
            end_pos = ms.tell()
            ms.seek(si_offs_pos)
            for o in si_offs:
                ms.wu32(o)
            ms.seek(end_pos)

        self.mi_off = ms.tell()
        nmi = len(self.mesh_infos)
        ms.wu32(nmi)
        mi_offs_pos = ms.tell()
        ms.write(b"\x00" * (4 * nmi))
        for idx in range(nmi):
            ms.wu32(self.mesh_unk[idx] if idx < len(self.mesh_unk) else self.mesh_infos[idx].mesh_id)
        mi_offs = []
        for mi in self.mesh_infos:
            mi_offs.append(ms.tell() - self.mi_off)
            mi.write(ms)
        end_pos = ms.tell()
        ms.seek(mi_offs_pos)
        for o in mi_offs:
            ms.wu32(o)
        ms.seek(end_pos)

        self.mat_off = ms.tell()
        ms.wu32(len(self.material_ids))
        for sid in self.section_short_ids:
            ms.wu32(sid)
        for mid in self.material_ids:
            ms.wu64(mid)
        ms.write(self.end_raw)
        self.end_off = ms.tell()
        ms.wu64(len(self.mesh_infos))

        # Write header
        ms.seek(0)
        ms.wu64(self.unk_ref1)
        ms.wu64(self.bones_ref)
        ms.wu64(self.composite_ref)
        ms.wu64(self.unk_ref2)
        ms.wu64(self.state_machine_ref)
        ms.wu32(self.header_data1)
        ms.wu32(self.version)
        ms.wu32(self.lod_group_off)
        ms.wu32(self.transform_off)
        ms.wu32(self.light_off)
        ms.wu32(self.pre_light_off)
        ms.wu32(self.wwise_off)
        ms.write(self.header_data2)
        ms.wu32(self.cust_off)
        ms.wu32(self.unk_h1_off)
        ms.wu32(self.conn_off)
        ms.wu32(self.bi_off)
        ms.wu32(self.si_off)
        ms.wu32(self.end_off)
        ms.wu32(self.mi_off)
        ms.wu64(self.header_unk)
        ms.wu32(self.mat_off)
        ms.write(self.hdr_tail)
        return bytes(ms.buf), bytes(self.gpu_data)
