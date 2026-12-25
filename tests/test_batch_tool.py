"""Unit tests for the standalone HD2 armor patch batch fixer."""
from __future__ import annotations

import pathlib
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

from hd2_dismember_guard.core.stingray import UNIT_ID, PatchBundle, TocEntry, UnitFile
from test_dismember_guard import _make_synthetic_unit
from extra_fixes import fix_lod_shifts
from processor import BatchOptions, discover_patches, process_patch_file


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


if __name__ == "__main__":
    unittest.main()
