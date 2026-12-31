"""NoBreak17: verify the visibility update independently of game data."""
import struct
import unittest
from test_merge import unit, bundle
from hd2_dismember_guard.core.stingray import MATERIAL_ID, TocEntry
from hd2_dismember_guard.core.visibility import protect_torso
from hd2_dismember_guard.core.patcher import patch_bundle
from hd2_dismember_guard.core.stingray import UNIT_ID, UnitFile
from test_dismember_guard import _make_cust
from processor import BatchOptions, _process_bundle


class VisibilityTests(unittest.TestCase):
    def setUp(self):
        u = self.u = unit("Torso")
        # This fixture is re-used as a chest. Provide a valid head fallback.
        from hd2_dismember_guard.core.stingray import murmur32_hash
        u.transform_name_hashes[0] = murmur32_hash("neck")
        raw = bytearray(u.transform_raw)
        struct.pack_into("<I",raw,16+132*len(u.transform_name_hashes),u.transform_name_hashes[0])
        u.transform_raw = bytes(raw)
        si = u.stream_infos[0]
        old = si.vertex_stride
        si.components[1].format = 1
        self.rows = si.num_vertices
        self.stride = si.vertex_stride = old+4
        data = bytearray()
        for i in range(si.num_vertices):
            row = u.gpu_data[i*old:(i+1)*old]
            data.extend(row[:12]+struct.pack("<ff",0.25,(i%3)*0.5)+row[16:])
        data.extend(bytes(-len(data)%16))
        u.gpu_data = bytes(data)+u.gpu_data[si.ib_offset:]
        si.ib_offset = si.vb_size = len(data)
        self.b = bundle(u)
        self.b.put(TocEntry(8,MATERIAL_ID,bytes(24)+struct.pack("<Q",0xEF9B3FC2FC1BA61E)))

    def test_all_lods_and_repeat(self):
        gpu, warnings = protect_torso(self.u, self.b)
        self.assertFalse(warnings)
        expected=bytearray(self.u.gpu_data)
        for i in range(self.rows):
            struct.pack_into("<f",expected,16+i*self.stride,(i%3)*0.5-2)
        self.assertEqual(gpu,expected)
        self.u.gpu_data=gpu
        self.assertEqual(protect_torso(self.u,self.b),(gpu,[]))

    def test_unknown_material(self):
        data, warnings=protect_torso(self.u,bundle(self.u))
        self.assertTrue(warnings)
        self.assertEqual(data,self.u.gpu_data)

    def test_normal_helmet_and_torso_keep_separate(self):
        for slot in ("Helmet", "Torso"):
            self.u.cust_raw = _make_cust(slot)
            if slot == "Helmet":
                self.u.conn_raw, self.u.conn_off = b"", 0
            else:
                from hd2_dismember_guard.core.chest import _rows
                self.u.conn_raw = _rows(2)
            b = bundle(self.u)
            b.put(self.b.get(8, MATERIAL_ID))
            original = b.to_bytes()
            self.assertFalse(patch_bundle(b, dry_run=True)[0].visibility_changed)
            report = patch_bundle(b, dry_run=True, protect_parts=True)[0]
            self.assertEqual(original, b.to_bytes())
            self.assertTrue(report.visibility_changed)
            self.assertEqual(report.visibility_vertices, self.rows)
            self.assertFalse(report.merge_action)
            patch_bundle(b, protect_parts=True)
            e = b.get(1, UNIT_ID)
            u = UnitFile.from_bytes(e.toc_data, e.gpu_data)
            self.assertEqual(u.cust_raw, self.u.cust_raw)
            self.assertEqual([m.sections[0].num_indices for m in u.mesh_infos], [3, 3])
            self.assertEqual(struct.unpack_from("<f", e.gpu_data, 16)[0], -2)
            saved = b.to_bytes()
            self.assertFalse(patch_bundle(b, protect_parts=True)[0].visibility_changed)
            self.assertEqual(saved, b.to_bytes())

    def test_visibility_only_reports_a_change(self):
        self.u.cust_raw = _make_cust("Helmet")
        self.u.conn_raw, self.u.conn_off = b"",0
        for bi in self.u.bone_infos:
            bi.real_indices = [2]*len(bi.real_indices)
        b = bundle(self.u)
        b.put(self.b.get(8, MATERIAL_ID))
        off = BatchOptions(protect_parts=False, fix_lod_shifts=False)
        self.assertFalse(_process_bundle(b, off)[-1])
        on = BatchOptions(protect_parts=True, fix_lod_shifts=False)
        result = _process_bundle(b, on)
        self.assertEqual(result[0][0].vertices_flagged, 0)
        self.assertTrue(result[-1])
        self.assertFalse(_process_bundle(b, on)[-1])

    def test_keep_other_slots_and_intentional_tiles(self):
        for slot in ("LeftArm", "Hip", "Helmet"):
            self.u.cust_raw = _make_cust(slot)
            if slot == "Helmet":
                data = bytearray(self.u.gpu_data)
                struct.pack_into("<f", data, 12, 1.25)
                self.u.gpu_data = bytes(data)
            b = bundle(self.u)
            b.put(self.b.get(8, MATERIAL_ID))
            report = patch_bundle(b, protect_parts=True)[0]
            self.assertFalse(report.visibility_changed)
            self.assertEqual(report.visibility_vertices, 0)

    def test_multitile_or_invalid(self):
        for v in (-0.5,1.1,float("nan")):
            data=bytearray(self.u.gpu_data)
            struct.pack_into("<f",data,16,v)
            self.u.gpu_data=bytes(data)
            gpu, warnings=protect_torso(self.u,self.b)
            self.assertTrue(warnings)
            self.assertEqual(gpu,self.u.gpu_data)
