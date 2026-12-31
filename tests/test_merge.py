"""Visual Torso merge regression cases. Real captures: NoBreak16/layout.log."""
import struct
import unittest

from test_dismember_guard import _make_synthetic_unit, _make_cust
from hd2_dismember_guard.core.patcher import patch_bundle
from hd2_dismember_guard.core.stingray import UNIT_ID, PatchBundle, TocEntry, UnitFile, murmur32_hash
from processor import BatchOptions, _process_bundle


def unit(slot, body="Slim", mat=8, extra=False):
    names = ("root", "hips", "head") + (("hand",) if extra else ())
    rows = [((0, 0, i), (0, 1, 0, 0), (0.75, 0.25, 0, 0)) for i in range(3)]
    u = UnitFile.from_bytes(*_make_synthetic_unit(
        slot=slot, bone_names=names, remap_names=(names[-1], "hips"),
        vert_rows=rows, lod1_vert_rows=rows, mat_id=mat))
    u.cust_raw = _make_cust(slot, body)
    for m in u.mesh_infos:
        m.material_offset = 128
    if extra:
        raw = bytearray(u.transform_raw)
        struct.pack_into("<HH", raw, 16+128*4+12, 1, 1)
        u.transform_raw = bytes(raw)
    return u


def bundle(*units):
    return PatchBundle([TocEntry(n, UNIT_ID, *u.to_bytes()) for n, u in enumerate(units, 1)])


def read(b, i):
    e = b.get(i, UNIT_ID)
    return UnitFile.from_bytes(e.toc_data, e.gpu_data)


class MergeTests(unittest.TestCase):
    def test_preserve_lods_skin_material_and_repeat(self):
        torso = unit("Torso")
        torso.conn_raw = struct.pack("<4I", 1, 100, 0, 4)
        b = bundle(torso, unit("LeftArm", mat=9, extra=True))
        before = b.to_bytes()
        opts = BatchOptions(prevent_breakup=True, dry_run=True, fix_dismember=False)
        self.assertEqual(_process_bundle(b, opts)[3], 2)
        self.assertEqual(before, b.to_bytes())
        opts.dry_run = False
        self.assertEqual(_process_bundle(b, opts)[3], 2)
        t, a = read(b, 1), read(b, 2)
        self.assertEqual(t.conn_off, 0)
        self.assertEqual(t.material_ids, [8, 9])
        self.assertEqual(t.transform_name_hashes[-1], murmur32_hash("hand"))
        for m in t.mesh_infos:
            self.assertEqual(len(m.sections), 2)
            self.assertEqual(m.sections[-1].num_indices, 3)
            bi = t.bone_infos[m.lod_index]
            self.assertEqual(bi.real_indices[bi.remaps[m.sections[-1].group_index][0]], 3)
        self.assertFalse(any(s.num_indices for m in a.mesh_infos for s in m.sections))
        once = b.to_bytes()
        self.assertFalse(_process_bundle(b, opts)[-1])
        self.assertEqual(once, b.to_bytes())
        patch_bundle(b)
        self.assertEqual(once, b.to_bytes())

    def test_conflicting_helmet_missing_torso_wrong_body(self):
        for parts in [[unit("Helmet")], [unit("Torso"), unit("Helmet"), unit("Helmet", mat=9)],
                      [unit("Torso"), unit("Hip", "Stocky")], [unit("Torso"), unit("Torso"), unit("Hip")]]:
            b = bundle(*parts)
            before = b.to_bytes()
            with self.assertRaises(ValueError):
                patch_bundle(b, prevent_breakup=True)
            self.assertEqual(before, b.to_bytes())

    def test_failure_second_target_atomic(self):
        bad = unit("Hip", "Stocky")
        bad.mesh_infos[0].sections[0].num_indices = 12
        b = bundle(unit("Torso"), unit("Torso", "Stocky"), unit("Hip"), bad)
        before = b.to_bytes()
        with self.assertRaises(ValueError):
            patch_bundle(b, prevent_breakup=True)
        self.assertEqual(before, b.to_bytes())

    def test_shared_helmet_only_once(self):
        b = bundle(unit("Torso"), unit("Torso", "Stocky"), unit("Helmet", "Any"), unit("Helmet", "Any"))
        patch_bundle(b, prevent_breakup=True)
        for i in (1, 2):
            self.assertEqual(len(read(b, i).mesh_infos[0].sections), 2)
        for i in (3, 4):
            self.assertEqual(read(b, i).mesh_infos[0].sections[0].num_indices, 0)
