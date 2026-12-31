"""Regression cases for the connection tables in binding_check/verified.log."""
import struct
import unittest

from test_dismember_guard import _make_synthetic_unit, _make_cust
from hd2_dismember_guard.core.patcher import patch_unit_bytes
from hd2_dismember_guard.core.stingray import UnitFile, PatchBundle, UNIT_ID, TocEntry, murmur32_hash

def table(*names):
    raw = struct.pack("<I", len(names)) + b"".join(
        struct.pack("<III", murmur32_hash(n), 0, 4 if n in ("hips", "head") else 0)
        for n in names)
    return raw + bytes(-len(raw) % 16)

TORSO = table("l_shoulder", "r_shoulder", "l_thigh", "r_thigh", "head")
ROW = ((0, 0, 1), (0, 1, 0, 0), (.75, .25, 0, 0))

def sample(slot, names, remap, conn=b""):
    unit = UnitFile.from_bytes(*_make_synthetic_unit(slot=slot, bone_names=names,
                               remap_names=remap, vert_rows=[ROW]*3))
    unit.conn_raw = conn
    unit.conn_off = 0
    return unit

def changed(u, **kw):
    t, g, report = patch_unit_bytes(*u.to_bytes(), **kw)
    assert report.status == "patched"
    assert (t, g) == patch_unit_bytes(t, g, **kw)[:2]
    return UnitFile.from_bytes(t, g), report

class TestConnections(unittest.TestCase):
    def test_known_unit_ignores_conflicting_settings(self):
        u = sample("Torso", ("boss","l_shoulder","l_clavicle"), ("l_shoulder","l_clavicle"), TORSO)
        baseline = patch_unit_bytes(*u.to_bytes())
        t, g, report = patch_unit_bytes(*u.to_bytes(), mode="dominant", slot_override="LeftArm")
        self.assertEqual(report.slot, "Torso")
        self.assertEqual((t, g), baseline[:2])
        si = UnitFile.from_bytes(t, g).stream_infos[0]
        start = si.vb_offset + si.vertex_stride - 20
        self.assertEqual(g[start:start+2], bytes([1, 1]))
        stale = bytearray(g)
        stale[start:start+2] = bytes([0, 0])
        self.assertEqual(patch_unit_bytes(t, bytes(stale))[:2], (t, g))

    def test_sub_millipercent_lanes(self):
        from hd2_dismember_guard.core.rules import evaluate_vertex_dismemberment
        mask, names = evaluate_vertex_dismemberment("Hip", ["l_foot", "l_ball", "r_foot"],
                                                    [1/1024, 1023/1024, 0])
        self.assertEqual((mask,names),(2,["l_thigh","l_thigh","r_foot"]))
        self.assertEqual(evaluate_vertex_dismemberment("Hip", ["l_foot","hips"],
                                                       [1/1024,1023/1024]),(2,["l_thigh","hips"]))

    def test_missing_slot_and_table(self):
        from hd2_dismember_guard.core.connections import resolve_slot
        uid = 0x488D2CB9F60413F2
        names = ("boss","l_shoulder","r_shoulder","l_thigh","r_thigh","head","neck","hips","spine1")
        u = sample("Torso", names, ("head","hips"))
        u.cust_raw = b""
        u.cust_off = 0
        u.header_gap = bytes(16)
        u.pre_light_raw = bytes(16)
        v, report = changed(u, unit_id=uid, mode="dominant", slot_override="Hip")
        self.assertEqual(report.slot, "Torso")
        self.assertEqual(v.conn_raw[:4], struct.pack("<I", 6))
        self.assertEqual(v.conn_raw[64:76], table("hips")[4:])
        self.assertEqual(v.header_gap, u.header_gap)
        self.assertFalse(v.cust_raw)
        self.assertEqual(resolve_slot("RightArm", uid), "RightArm")
        self.assertEqual(resolve_slot("", 17), "")
        self.assertEqual(patch_unit_bytes(*u.to_bytes(), unit_id=17)[2].status, "skipped")
        u.conn_raw = table("head")
        self.assertEqual(patch_unit_bytes(*u.to_bytes(), unit_id=uid)[:2], u.to_bytes())

    def test_hip_rows_and_opaque_tail(self):
        u = sample("Hip", ("boss","hips","l_knee","r_knee","l_thigh"), ("l_knee","hips"))
        u.cust_raw = b""
        u.cust_off = 0
        for uid, flag in ((0xD8E994E9CDA395C6,2), (0x8CB9F630E5F4AB48,4)):
            v, report = changed(u,unit_id=uid)
            self.assertEqual(report.slot,"Hip")
            self.assertEqual(struct.unpack_from("<I", v.conn_raw, 12)[0],flag)
        u.conn_raw = v.conn_raw + bytes(range(16))
        self.assertEqual(changed(u,unit_id=uid)[0].conn_raw, u.conn_raw)

    def test_verified_arm_without_cross_weights(self):
        u = sample("LeftArm", ("boss","l_shoulder","l_hand"), ("l_shoulder","l_hand"))
        u.cust_raw = b""
        u.cust_off = 0
        t,g,report = patch_unit_bytes(*u.to_bytes(),unit_id=0x0BF9EDC2F5AE9399)
        self.assertEqual((t,g),u.to_bytes())
        self.assertEqual((report.slot,report.vertices_flagged,report.warnings),("LeftArm",0,[]))

    def test_waist_and_leg(self):
        u = sample("Torso", ("boss","hips","l_thigh","spine1"), ("hips","l_thigh"), TORSO)
        v, report = changed(u)
        self.assertEqual(report.bit_counts, {4:3,32:3})
        self.assertEqual(v.conn_raw[4:64], TORSO[4:])
        self.assertEqual(v.conn_raw[64:76], table("hips")[4:])
        self.assertEqual(report.added_bones_to_remap, ["spine1"])
        self.assertEqual(v.transform_raw, u.transform_raw)
        self.assertEqual(patch_unit_bytes(*u.to_bytes(), dry_run=True)[:2], u.to_bytes())
        self.assertEqual(changed(u, enabled_bits=4)[0].conn_raw, TORSO)

    def test_helmet_and_missing_slot(self):
        for slot, uid in [("Helmet", 0), ("", 0x59C8AA2ADC6C60FE)]:
            u = sample(slot, ("boss","head","attach_intelpad","chest"), ("attach_intelpad","chest"))
            if not slot:
                u.cust_raw = b""
                self.assertEqual(patch_unit_bytes(*u.to_bytes(),unit_id=7)[2].status, "skipped")
            v, report = changed(u,unit_id=uid)
            self.assertEqual(v.conn_raw, table("head"))
            self.assertEqual(report.bit_counts, {1:3})
            self.assertEqual(report.added_bones_to_remap, ["head"])

    def test_donor(self):
        u = sample("Torso", ("boss","l_thigh","spine1"), ("l_thigh","spine1"), TORSO)
        hip = sample("Hip", ("boss","hips","spine1"), ("hips","spine1"), table("hips"))
        raw = bytearray(hip.transform_raw)
        struct.pack_into("<HH",raw,16+128*3+4,1,0)
        hip.transform_raw = bytes(raw)
        def patch():
            return changed(u, bundle=PatchBundle([TocEntry(77, UNIT_ID, *hip.to_bytes())]))
        v, report = patch()
        self.assertEqual(v.transform_name_hashes, u.transform_name_hashes+[murmur32_hash("hips")])
        self.assertEqual(report.bit_counts, {4:3,32:3})
        hip.cust_raw = _make_cust("Hip", "Stocky")
        v, report = patch()
        self.assertEqual(v.transform_raw, u.transform_raw)
        self.assertEqual(v.conn_raw, TORSO)
        self.assertNotIn(32, report.bit_counts)

    def test_bad_table_no_mutation(self):
        for raw in (table("hips"), struct.pack("<I", 999), TORSO+b"foreign"):
            u = sample("Torso", ("boss","hips","spine1"), ("hips","spine1"), raw)
            t,g = u.to_bytes()
            self.assertEqual(patch_unit_bytes(t,g)[:2], (t,g))
