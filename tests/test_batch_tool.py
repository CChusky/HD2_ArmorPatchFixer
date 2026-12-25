"""Unit tests for the standalone HD2 armor patch batch fixer."""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest
import zipfile

_ROOT = pathlib.Path(__file__).resolve().parent
_REPO = _ROOT.parent
_ADDON = _REPO / "addon"
_BATCH = _REPO / "batch_tool"
for _p in (_ROOT, _ADDON, _BATCH):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from hd2_dismember_guard.core.stingray import UNIT_ID, PatchBundle, TocEntry, UnitFile
from test_dismember_guard import _make_synthetic_unit
from extra_fixes import fix_lod_shifts
from processor import BatchOptions, discover_patches, list_zip_patch_members, process_patch_file


class BatchToolTests(unittest.TestCase):
    def test_fix_lod_shifts_only_when_shifted(self) -> None:
        # Synthetic unit where LOD1 vertices are shifted by -1.75 m on Z
        toc, gpu = _make_synthetic_unit(
            slot="Torso",
            vert_rows=[
                ((0.0, 0.0, 1.4), (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),
                ((0.1, 0.0, 1.6), (3, 4, 0, 0), (0.2, 0.8, 0.0, 0.0)),
                ((0.1, 0.1, 1.9), (5, 6, 0, 0), (0.5, 0.5, 0.0, 0.0)),
            ],
            lod1_vert_rows=[
                ((0.0, 0.0, -0.35), (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),
                ((0.1, 0.0, -0.15), (3, 4, 0, 0), (0.2, 0.8, 0.0, 0.0)),
                ((0.1, 0.1, 0.15), (5, 6, 0, 0), (0.5, 0.5, 0.0, 0.0)),
            ],
        )
        u = UnitFile.from_bytes(toc, gpu)
        fixed, shift = fix_lod_shifts(u)
        self.assertEqual(fixed, [1])
        self.assertAlmostEqual(shift, 1.75, places=2)
        # Re-running is a no-op
        fixed2, _ = fix_lod_shifts(u)
        self.assertEqual(fixed2, [])

    def test_fix_lod_shifts_ignores_unshifted_reordered_lod(self) -> None:
        rows = [
            ((0.0, 0.0, 1.4), (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),
            ((0.1, 0.0, 1.6), (3, 4, 0, 0), (0.2, 0.8, 0.0, 0.0)),
            ((0.1, 0.1, 1.9), (5, 6, 0, 0), (0.5, 0.5, 0.0, 0.0)),
        ]
        toc, gpu = _make_synthetic_unit(slot="Torso", vert_rows=rows, lod1_vert_rows=list(reversed(rows)))
        u = UnitFile.from_bytes(toc, gpu)
        fixed, _ = fix_lod_shifts(u)
        self.assertEqual(fixed, [])

    def test_discover_and_process_separate_and_inplace(self) -> None:
        toc, gpu = _make_synthetic_unit(
            slot="Torso",
            vert_rows=[
                ((0.0, 0.0, 1.0), (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),
                ((0.0, 0.0, 1.6), (3, 4, 0, 0), (0.2, 0.8, 0.0, 0.0)),
                ((0.1, 0.0, 0.9), (5, 6, 0, 0), (0.5, 0.5, 0.0, 0.0)),
            ],
        )
        with tempfile.TemporaryDirectory() as td:
            d = pathlib.Path(td) / "mods"
            out_d = pathlib.Path(td) / "out"
            p = d / "9ba626afa44a3aa3.patch_0"
            PatchBundle([TocEntry(0x1111, UNIT_ID, toc, gpu)]).write_files(p)

            # Dragging .gpu_resources resolves back to TOC
            found = discover_patches([str(p) + ".gpu_resources", str(d)])
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0].resolve(), p.resolve())

            # Dry run does not create output
            r_dry = process_patch_file(p, BatchOptions(dry_run=True, output_dir=str(out_d)), common_base=d)
            self.assertEqual(r_dry.status, "ok")
            self.assertEqual(r_dry.dismember_patched, 1)
            self.assertFalse(out_d.exists())

            # Separate output dir keeps original untouched
            orig_gpu = pathlib.Path(str(p) + ".gpu_resources").read_bytes()
            r_sep = process_patch_file(p, BatchOptions(output_dir=str(out_d)), common_base=d)
            self.assertEqual(r_sep.status, "fixed")
            self.assertTrue((out_d / p.name).is_file())
            self.assertEqual(pathlib.Path(str(p) + ".gpu_resources").read_bytes(), orig_gpu)

            # In-place creates backup and writes fixed triplet
            r_in = process_patch_file(p, BatchOptions(in_place=True, backup_before_overwrite=True), common_base=d)
            self.assertEqual(r_in.status, "fixed")
            self.assertIsNotNone(r_in.backup_dir)
            self.assertTrue((r_in.backup_dir / p.name).is_file())
            self.assertNotEqual(pathlib.Path(str(p) + ".gpu_resources").read_bytes(), orig_gpu)

    def test_zip_arsenal_nested_and_safety(self) -> None:
        toc, gpu = _make_synthetic_unit(
            slot="Torso",
            vert_rows=[
                ((0.0, 0.0, 1.0), (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)),
                ((0.0, 0.0, 1.6), (3, 4, 0, 0), (0.2, 0.8, 0.0, 0.0)),
                ((0.1, 0.0, 0.9), (5, 6, 0, 0), (0.5, 0.5, 0.0, 0.0)),
            ],
        )
        with tempfile.TemporaryDirectory() as td:
            d = pathlib.Path(td) / "zips"
            out_d = pathlib.Path(td) / "out_zips"
            stage = pathlib.Path(td) / "stage"
            p = stage / "Option A" / "9ba626afa44a3aa3.patch_0"
            PatchBundle([TocEntry(0x1111, UNIT_ID, toc, gpu)]).write_files(p)

            d.mkdir(parents=True, exist_ok=True)
            arsenal_zip = d / "MyMod_Arsenal.zip"
            manifest_bytes = b'{"Guid":"test-guid","Name":"My Mod"}'
            icon_bytes = b"\x89PNG\r\n\x1a\nFAKE"
            with zipfile.ZipFile(arsenal_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("manifest.json", manifest_bytes)
                zf.writestr("Option A/icon.png", icon_bytes)
                for ext in ("", ".gpu_resources", ".stream"):
                    src = pathlib.Path(str(p) + ext)
                    if src.is_file():
                        zf.write(src, arcname=f"Option A/{p.name}{ext}")

            # Unrelated zip with no .patch_* should be ignored by discover_patches
            empty_zip = d / "textures_only.zip"
            with zipfile.ZipFile(empty_zip, "w") as zf:
                zf.writestr("diffuse.dds", b"DDS ")

            found = discover_patches([d])
            self.assertEqual([x.resolve() for x in found], [arsenal_zip.resolve()])
            self.assertEqual(list_zip_patch_members(arsenal_zip), ["Option A/9ba626afa44a3aa3.patch_0"])

            # Dry run reports fix needed without creating output
            orig_zip_bytes = arsenal_zip.read_bytes()
            r_dry = process_patch_file(arsenal_zip, BatchOptions(dry_run=True, output_dir=str(out_d)), common_base=d)
            self.assertEqual(r_dry.status, "ok")
            self.assertEqual(r_dry.zip_patches_total, 1)
            self.assertEqual(r_dry.zip_patches_changed, 1)
            self.assertEqual(r_dry.dismember_patched, 1)
            self.assertFalse(out_d.exists())

            # Separate output writes fixed ZIP preserving manifest.json & icon.png untouched
            r_sep = process_patch_file(arsenal_zip, BatchOptions(output_dir=str(out_d)), common_base=d)
            self.assertEqual(r_sep.status, "fixed")
            fixed_zip = out_d / arsenal_zip.name
            self.assertTrue(fixed_zip.is_file())
            self.assertEqual(arsenal_zip.read_bytes(), orig_zip_bytes)
            with zipfile.ZipFile(fixed_zip, "r") as zf:
                self.assertEqual(zf.read("manifest.json"), manifest_bytes)
                self.assertEqual(zf.read("Option A/icon.png"), icon_bytes)
                self.assertIn("Option A/9ba626afa44a3aa3.patch_0", zf.namelist())
                self.assertIn("Option A/9ba626afa44a3aa3.patch_0.gpu_resources", zf.namelist())

            # Re-scanning the fixed ZIP sees the upgraded 3-group / expanded-stride stream (no further upgrade needed)
            r_rescan = process_patch_file(fixed_zip, BatchOptions(dry_run=True))
            self.assertEqual(len(r_rescan.unit_reports), 1)
            ur = r_rescan.unit_reports[0]
            self.assertEqual(ur.old_bone_index_groups, 3)
            self.assertEqual(ur.new_bone_index_groups, 3)
            self.assertEqual(ur.old_stride, ur.new_stride)
            self.assertEqual(ur.new_stride, 48)

            # In-place creates backup and overwrites ZIP
            r_in = process_patch_file(arsenal_zip, BatchOptions(in_place=True, backup_before_overwrite=True), common_base=d)
            self.assertEqual(r_in.status, "fixed")
            self.assertIsNotNone(r_in.backup_dir)
            self.assertTrue((r_in.backup_dir / arsenal_zip.name).is_file())
            self.assertEqual((r_in.backup_dir / arsenal_zip.name).read_bytes(), orig_zip_bytes)
            self.assertNotEqual(arsenal_zip.read_bytes(), orig_zip_bytes)

            # Zip-slip archive is rejected cleanly
            bad_zip = d / "evil.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../9ba626afa44a3aa3.patch_0", b"bad")
            r_bad = process_patch_file(bad_zip, BatchOptions(output_dir=str(out_d)))
            self.assertEqual(r_bad.status, "error")
            self.assertIn("Unsafe ZIP", r_bad.error)


if __name__ == "__main__":
    unittest.main()
