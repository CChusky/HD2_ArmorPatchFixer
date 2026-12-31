"""Unit & regression tests for HD2 Dismember Guard."""
from __future__ import annotations

import pathlib
import struct
import sys
import tempfile
import unittest

_ROOT = pathlib.Path(__file__).resolve().parent
_REPO = _ROOT.parent
_ADDON = _REPO / "addon"
_BATCH = _REPO / "batch_tool"
for _p in (_ROOT, _ADDON, _BATCH):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from hd2_dismember_guard.core.patcher import build_bone_hash_map, patch_bundle, patch_file, patch_unit_bytes
from hd2_dismember_guard.core.rules import evaluate_vertex_dismemberment, infer_slot_from_name, parse_customization_info
from hd2_dismember_guard.core.stingray import (
    BONE_ID,
    GORE_MATERIAL_ID,
    MATERIAL_ID,
    UNIT_ID,
    BoneInfo,
    BonesData,
    MeshInfo,
    MeshSection,
    PatchBundle,
    StreamComponent,
    StreamInfo,
    TocEntry,
    UnitFile,
    _align16,
    _decode_bone_weight_raw,
    murmur32_hash,
)


def _ident_st() -> list[float]:
    return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def _make_cust(slot: str, body: str = "Slim", weight: str = "Medium") -> bytes:
    return (
        f"HelldiverCustomizationBodyType_{body}\x00"
        f"HelldiverCustomizationSlot_{slot}\x00"
        f"HelldiverCustomizationWeight_{weight}\x00"
    ).encode("ascii")


def _make_synthetic_unit(
    *,
    slot: str = "Torso",
    bone_names: tuple[str, ...] = ("root", "hips", "spine1", "chest", "neck", "head", "l_thigh", "r_thigh"),
    remap_names: tuple[str, ...] = ("hips", "spine1", "chest", "neck", "head", "l_thigh", "r_thigh"),
    vert_rows: list[tuple[tuple[float, float, float], tuple[int, int, int, int], tuple[float, float, float, float]]] = (),
    lod1_vert_rows: list[tuple[tuple[float, float, float], tuple[int, int, int, int], tuple[float, float, float, float]]] | None = None,
    lod1_remap_names: tuple[str, ...] | None = None,
    bw_fmt: int = 35,  # 35=vec4_half, 29=vec4_1010102
    mat_id: int = 0x1122334455667788,
) -> tuple[bytes, bytes]:
    hashes = [murmur32_hash(n) for n in bone_names]
    nt = len(bone_names)
    t_buf = bytearray()
    t_buf.extend(struct.pack("<4I", nt, 0, 0, 0))
    t_buf.extend(b"\x00" * (64 * nt))
    for _ in range(nt):
        t_buf.extend(struct.pack("<16f", *_ident_st()))
    t_buf.extend(b"\x00" * (4 * nt))
    t_buf.extend(struct.pack(f"<{nt}I", *hashes))
    pad = _align16(len(t_buf)) - len(t_buf)
    t_buf.extend(b"\x00" * pad)

    bi0 = BoneInfo(
        bones=[_ident_st() for _ in remap_names],
        real_indices=[bone_names.index(n) for n in remap_names],
        remaps=[list(range(len(remap_names)))],
    )
    bone_infos = [bi0]

    # Build components: position(2), uv(33), bone_weight(bw_fmt), bone_index(28, idx=0)
    comps = [
        StreamComponent(0, 2, 0),
        StreamComponent(4, 33, 0),
        StreamComponent(7, bw_fmt, 0),
        StreamComponent(6, 28, 0),
    ]
    stride = sum(c.size() for c in comps)

    def _pack_bw(ws):
        if bw_fmt == 35:
            return struct.pack("<4e", *ws)
        if bw_fmt == 29:
            q0 = min(1023, int(round(ws[0] * 1023)))
            q1 = min(1023, int(round(ws[1] * 1023)))
            q2 = min(1023, int(round(ws[2] * 1023)))
            u32 = q0 | (q1 << 10) | (q2 << 20) | (3 << 30)
            return struct.pack("<I", u32)
        raise ValueError(bw_fmt)

    all_rows = list(vert_rows)
    lod0_nv = len(all_rows)
    lod0_tris = [0, 1 % lod0_nv, 2 % lod0_nv]
    ib_vals = list(lod0_tris)
    mesh_infos = [
        MeshInfo(
            mesh_id=0x1111,
            transform_index=0,
            lod_index=0,
            stream_index=0,
            material_ids=[0xAAAA],
            sections=[MeshSection(0, 0, lod0_nv, 0, len(lod0_tris), 0, 0xAAAA)],
        )
    ]

    if lod1_vert_rows:
        r1 = lod1_remap_names or remap_names
        bone_infos.append(
            BoneInfo(
                bones=[_ident_st() for _ in r1],
                real_indices=[bone_names.index(n) for n in r1],
                remaps=[list(range(len(r1)))],
            )
        )
        v_off = len(all_rows)
        all_rows.extend(lod1_vert_rows)
        i_off = len(ib_vals)
        lod1_tris = [0, 1 % len(lod1_vert_rows), 2 % len(lod1_vert_rows)]
        ib_vals.extend(lod1_tris)
        mesh_infos.append(
            MeshInfo(
                mesh_id=0x2222,
                transform_index=0,
                lod_index=1,
                stream_index=0,
                material_ids=[0xAAAA],
                sections=[MeshSection(0, v_off, len(lod1_vert_rows), i_off, len(lod1_tris), 0, 0xAAAA)],
            )
        )

    vb = bytearray()
    for pos, bi_q, ws in all_rows:
        vb.extend(struct.pack("<3f", *pos))
        vb.extend(struct.pack("<2e", 0.25, 0.75))
        vb.extend(_pack_bw(ws))
        vb.extend(bytes(bi_q))
    while len(vb) % 16:
        vb.append(0)
    ib = struct.pack(f"<{len(ib_vals)}H", *ib_vals)
    gpu = bytes(vb) + ib

    si = StreamInfo(
        components=comps,
        num_vertices=len(all_rows),
        vertex_stride=stride,
        num_indices=len(ib_vals),
        ib_type=0,
        vb_offset=0,
        vb_size=len(vb),
        ib_offset=len(vb),
        ib_size=len(ib),
    )

    u = UnitFile(
        bones_ref=0x9999,
        version=10800438,
        light_raw=b"\x00" * 16,
        transform_raw=bytes(t_buf),
        transform_matrices=[_ident_st() for _ in range(nt)],
        transform_name_hashes=hashes,
        cust_raw=_make_cust(slot),
        # Chest302/template.log. Tests of BI encoding require a routable torso.
        conn_raw=(struct.pack("<I",5)+b"".join(struct.pack("<III",murmur32_hash(n),0,f)
                  for n,f in zip(("l_shoulder","r_shoulder","l_thigh","r_thigh","head"),(0,0,2,2,0)))
                  if slot == "Torso" else b""),
        bone_infos=bone_infos,
        stream_infos=[si],
        stream_unk=[0x1111],
        mesh_infos=mesh_infos,
        mesh_unk=[m.mesh_id for m in mesh_infos],
        section_short_ids=[0xAAAA],
        material_ids=[mat_id],
        gpu_data=gpu,
    )
    return u.to_bytes()


class DismemberRuleTests(unittest.TestCase):
    def test_torso_combined_bits_and_anchors(self) -> None:
        g2, g1 = evaluate_vertex_dismemberment(
            "Torso",
            ["l_thigh", "r_thigh", "hips", "head"],
            [0.3, 0.3, 0.2, 0.2],
        )
        # 4 (left_leg) | 8 (right_leg) | 16 (head) = 28
        self.assertEqual(g2, 4 | 8 | 16)
        self.assertEqual(g1, ["hips", "hips", "hips", "neck"])

    def test_unit_owns_vertex_even_for_legacy_mode(self) -> None:
        for slot, foreign, owner in (
            ("Torso", "l_shoulder", "l_clavicle"),
            ("LeftArm", "l_clavicle", "l_shoulder"),
            ("Hip", "l_knee", "l_thigh"),
            ("LeftLeg", "l_thigh", "l_knee"),
            ("Helmet", "neck", "head"),
        ):
            for weight in (0.2, 0.5, 0.8, 1.0):
                for legacy in ({}, {"mode": "dominant"}, {"mode": "slot_owner"}):
                    with self.subTest(slot=slot, weight=weight, legacy=legacy):
                        mask, names = evaluate_vertex_dismemberment(
                            slot, [foreign, owner], [weight, 1 - weight], **legacy)
                        self.assertTrue(mask)
                        self.assertEqual(names, [owner, owner])

    def test_hip_and_limbs_rules(self) -> None:
        g2_h, g1_h = evaluate_vertex_dismemberment("Hip", ["spine1", "l_knee", "hips", ""], [0.4, 0.2, 0.4, 0.0])
        self.assertEqual(g2_h, 1 | 2)
        self.assertEqual(g1_h[:3], ["hips", "l_thigh", "hips"])

        g2_la, g1_la = evaluate_vertex_dismemberment("LeftArm", ["chest", "l_clavicle", "l_shoulder", ""], [0.2, 0.3, 0.5, 0.0])
        self.assertEqual(g2_la, 1)
        self.assertEqual(g1_la[:3], ["l_shoulder", "l_shoulder", "l_shoulder"])

        g2_rl, g1_rl = evaluate_vertex_dismemberment("RightLeg", ["r_thigh", "r_knee", "", ""], [0.15, 0.85, 0.0, 0.0])
        self.assertEqual(g2_rl, 1)
        self.assertEqual(g1_rl[:2], ["r_knee", "r_knee"])

    def test_fmt29_ignores_flag_top_bits(self) -> None:
        # Real bytes from B-01 leg_undergarment_r v=1300: top 2 bits = 3 (0xc0)
        raw = bytes.fromhex("fc0b00c0")
        w0, w1, w2, w3 = _decode_bone_weight_raw(raw, 29)
        self.assertAlmostEqual(w0, 0.997, places=2)
        self.assertAlmostEqual(w1, 0.002, places=2)
        self.assertEqual(w2, 0.0)
        self.assertEqual(w3, 0.0)

    def test_parse_cust_info(self) -> None:
        info = parse_customization_info(_make_cust("RightArm", "Stocky", "Heavy"))
        self.assertEqual(info, {"body_type": "Stocky", "slot": "RightArm", "weight": "Heavy"})

    def test_murmur32_matches_sdkce_high32_murmur64a(self) -> None:
        # Verified directly against HD2SDK-CommunityEdition utils/hashing.py & real Skaven patch_0
        self.assertEqual(murmur32_hash("hips"), 0x668F6A68)
        self.assertEqual(murmur32_hash("head"), 0x8C5570C9)
        self.assertEqual(murmur32_hash("l_thigh"), 0x8E1C9DE6)

    def test_infer_slot_from_name(self) -> None:
        self.assertEqual(infer_slot_from_name("Torso_Armor_Stocky_lod0"), "Torso")
        self.assertEqual(infer_slot_from_name("Hip_Armor_Slim_lod0"), "Hip")
        self.assertEqual(infer_slot_from_name("LeftArm_Undergarment_Slim_lod0"), "LeftArm")
        self.assertEqual(infer_slot_from_name("RightLeg_Undergarment_Any_lod0"), "RightLeg")
        self.assertEqual(infer_slot_from_name("Helmet_Armor_Any_lod0.001"), "Helmet")
        self.assertEqual(infer_slot_from_name("LeftShoulder_Armor_Slim_lod0"), "LeftShoulder")
        self.assertEqual(infer_slot_from_name("RightShoulder_Armor_Stocky_lod0"), "RightShoulder")
        # Avoid false positives on short token "hip"
        self.assertEqual(infer_slot_from_name("Whip_Prop_lod0"), "")
        self.assertEqual(infer_slot_from_name("Ship_Hull_lod0"), "")
        self.assertEqual(infer_slot_from_name("Skaven_Tail"), "")


class DismemberPatcherTests(unittest.TestCase):
    def test_lossless_upgrade_idempotent_and_shared_lod_isolation(self) -> None:
        # LOD0 remap: ['hips', 'spine1', 'chest', 'neck', 'head', 'l_thigh', 'r_thigh']
        # LOD1 remap reversed: ['r_thigh', 'l_thigh', 'head', 'neck', 'chest', 'spine1', 'hips']
        toc, gpu = _make_synthetic_unit(
            slot="Torso",
            vert_rows=[
                ((0.0, 0.0, 1.0), (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),  # pure hips -> untouched
                ((0.0, 0.0, 1.6), (3, 4, 0, 0), (0.2, 0.8, 0.0, 0.0)),  # neck + head -> bit 16
                ((0.1, 0.0, 0.9), (5, 6, 0, 0), (0.5, 0.5, 0.0, 0.0)),  # l_thigh + r_thigh -> bit 12
            ],
            lod1_vert_rows=[
                ((0.0, 0.0, 1.0), (6, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),  # pure hips in LOD1
                ((0.0, 0.0, 1.6), (2, 3, 0, 0), (0.9, 0.1, 0.0, 0.0)),  # head + neck in LOD1
                ((0.1, 0.0, 0.9), (0, 1, 0, 0), (0.5, 0.5, 0.0, 0.0)),  # r_thigh + l_thigh in LOD1
            ],
            lod1_remap_names=("r_thigh", "l_thigh", "head", "neck", "chest", "spine1", "hips"),
            bw_fmt=29,
        )
        nt, ng, rep = patch_unit_bytes(toc, gpu, unit_id=0x1234, enabled_bits=31)
        self.assertEqual(rep.status, "patched")
        self.assertEqual(rep.old_bone_index_groups, 1)
        self.assertEqual(rep.new_bone_index_groups, 3)
        self.assertEqual(rep.new_stride - rep.old_stride, 20)
        self.assertEqual(rep.vertices_flagged, 2)
        self.assertEqual(rep.bit_counts, {4: 1, 8: 1, 16: 1})

        up = UnitFile.from_bytes(nt, ng)
        si = up.stream_infos[0]
        self.assertEqual([(c.type_name(), c.effective_format(), c.index) for c in si.components if c.type_name() == "bone_index"], [( "bone_index", 28, 0), ("bone_index", 28, 1), ("bone_index", 24, 2)])
        # Check vertex offsets inside upgraded buffer: pos(12)+uv(4)+bw(4)+bi0(4)=24, bi1@24, bi2@28, stride=44
        self.assertEqual(si.vertex_stride, 44)
        def _row(v):
            b = si.vb_offset + v * 44
            return (
                list(ng[b + 20 : b + 24]),
                list(ng[b + 24 : b + 28]),
                struct.unpack_from("<4I", ng, b + 28),
            )
        # LOD0 vertices must NOT be corrupted by LOD1's reversed remap!
        self.assertEqual(_row(0), ([0, 0, 0, 0], [0, 0, 0, 0], (0, 0, 0, 0)))
        self.assertEqual(_row(1), ([3, 4, 0, 0], [3, 3, 0, 0], (16, 0, 0, 0)))
        self.assertEqual(_row(2), ([5, 6, 0, 0], [0, 0, 0, 0], (12, 0, 0, 0)))
        # LOD1 vertices use LOD1's own remap (hips=6, neck=3)
        self.assertEqual(_row(3), ([6, 0, 0, 0], [6, 0, 0, 0], (0, 0, 0, 0)))
        self.assertEqual(_row(4), ([2, 3, 0, 0], [3, 3, 0, 0], (16, 0, 0, 0)))
        self.assertEqual(_row(5), ([0, 1, 0, 0], [6, 6, 0, 0], (12, 0, 0, 0)))

        # Idempotent: running again yields identical bytes
        nt2, ng2, rep2 = patch_unit_bytes(nt, ng, unit_id=0x1234, enabled_bits=31)
        self.assertEqual(rep2.status, "patched")
        self.assertEqual(nt2, nt)
        self.assertEqual(ng2, ng)

    def test_auto_appends_missing_anchor_bone_to_remap(self) -> None:
        # Omit 'neck' from remap (exists in TransformInfo bone_names!)
        toc, gpu = _make_synthetic_unit(
            slot="Torso",
            bone_names=("root", "hips", "neck", "head"),
            remap_names=("head",),
            vert_rows=[
                ((0, 0, 1.6), (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),
                ((0, 0, 1.6), (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),
                ((0, 0, 1.6), (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),
            ],
        )
        nt, ng, rep = patch_unit_bytes(toc, gpu, unit_id=0x5678)
        self.assertEqual(rep.status, "patched")
        self.assertEqual(rep.added_bones_to_remap, ["neck"])
        up = UnitFile.from_bytes(nt, ng)
        self.assertEqual(len(up.bone_infos[0].remaps[0]), 2)

    def test_warns_on_unsupported_shader_parent_and_bundle_roundtrip(self) -> None:
        toc, gpu = _make_synthetic_unit(
            slot="LeftLeg",
            bone_names=("root", "l_thigh", "l_knee"),
            remap_names=("l_thigh", "l_knee"),
            vert_rows=[
                ((0, 0, 0.5), (0, 1, 0, 0), (0.3, 0.7, 0.0, 0.0)),
                ((0, 0, 0.4), (1, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),
                ((0, 0, 0.4), (1, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),
            ],
            mat_id=0x5555,
        )
        # Material whose parent is alphaclip (d84d04634a1e2f60, lacks skin_weight_overrides)
        mat_toc = struct.pack("<3Q", 0x122, 0x20, 0) + struct.pack("<Q", 0xD84D04634A1E2F60) + b"\x00" * 16
        bundle = PatchBundle([
            TocEntry(0x9999, UNIT_ID, toc, gpu),
            TocEntry(0x5555, MATERIAL_ID, mat_toc),
        ])
        with tempfile.TemporaryDirectory() as td:
            p_in = pathlib.Path(td) / "in.patch_0"
            p_out = pathlib.Path(td) / "out.patch_0"
            bundle.write_files(p_in)
            reps = patch_file(p_in, p_out)
            self.assertEqual(len(reps), 1)
            self.assertEqual(reps[0].status, "patched")
            self.assertTrue(any("alphaclip" in w for w in reps[0].warnings))
            reloaded = PatchBundle.from_file(p_out)
            u_ent = reloaded.get(0x9999, UNIT_ID)
            self.assertIsNotNone(u_ent)
            up = UnitFile.from_bytes(u_ent.toc_data, u_ent.gpu_data)
            self.assertEqual(len([c for c in up.stream_infos[0].components if c.type_name() == "bone_index"]), 3)

    def test_clamp_unsupported_alphaclip_plus_keeps_stride_and_rewrites_g0(self) -> None:
        toc, gpu = _make_synthetic_unit(
            slot="Torso",
            bone_names=("root", "hips", "spine1", "chest", "neck", "head"),
            remap_names=("hips", "spine1", "chest", "neck", "head"),
            vert_rows=[
                ((0, 0, 1.0), (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),  # hips
                ((0, 0, 1.6), (3, 4, 0, 0), (0.2, 0.8, 0.0, 0.0)),  # neck(3) + head(4)
                ((0, 0, 1.6), (4, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),  # head(4)
            ],
            mat_id=0x7777,
        )
        # alphaclip+ parent (c6042e3403385d40) has 0 BI1/BI2 variants
        mat_toc = struct.pack("<3Q", 0x122, 0x20, 0) + struct.pack("<Q", 0xC6042E3403385D40) + b"\x00" * 16
        bundle = PatchBundle([
            TocEntry(0x8888, UNIT_ID, toc, gpu),
            TocEntry(0x7777, MATERIAL_ID, mat_toc),
        ])
        reps = patch_bundle(bundle, clamp_unsupported_materials=True)
        self.assertEqual(len(reps), 1)
        rep = reps[0]
        self.assertEqual(rep.status, "patched")
        self.assertEqual(rep.old_stride, rep.new_stride)  # no wasted g1/g2 stream!
        self.assertEqual(rep.old_bone_index_groups, 1)
        self.assertEqual(rep.new_bone_index_groups, 1)
        self.assertTrue(any("alphaclip+" in w and "clamped" in w for w in rep.warnings))
        u_ent = bundle.get(0x8888, UNIT_ID)
        up = UnitFile.from_bytes(u_ent.toc_data, u_ent.gpu_data)
        si = up.stream_infos[0]
        # pos(12) + uv(4) + bw(8) + bi0(4) = 28 -> bi0 @ 24
        b1 = si.vb_offset + 1 * 28 + 24
        b2 = si.vb_offset + 2 * 28 + 24
        self.assertEqual(list(u_ent.gpu_data[b1 : b1 + 4]), [3, 3, 0, 0])  # head(4) -> neck(3)
        self.assertEqual(list(u_ent.gpu_data[b2 : b2 + 4]), [3, 0, 0, 0])  # head(4) -> neck(3)


if __name__ == "__main__":
    unittest.main()
