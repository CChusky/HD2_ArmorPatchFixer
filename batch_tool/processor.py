"""Batch discovery, execution, and backup engine for HD2 armor patch triplets."""
from __future__ import annotations

from dataclasses import dataclass, field
import datetime
from pathlib import Path
import re
import shutil
import sys
from typing import Callable, Iterable

# Ensure sibling addon package is importable when running from source
_ADDON_ROOT = Path(__file__).resolve().parent.parent / "addon"
if _ADDON_ROOT.is_dir() and str(_ADDON_ROOT) not in sys.path:
    sys.path.insert(0, str(_ADDON_ROOT))

from hd2_dismember_guard.core.patcher import UnitReport, patch_bundle
from hd2_dismember_guard.core.stingray import PatchBundle

from extra_fixes import ExtraFixResult, apply_extra_fixes_to_bundle

_PATCH_RE = re.compile(r"\.patch_\d+$", re.IGNORECASE)
_TRIPLET_EXTS = ("", ".gpu_resources", ".stream")


@dataclass
class BatchOptions:
    fix_dismember: bool = True
    mode: str = "slot_owner"  # "slot_owner" | "dominant"
    skip_gore_sections: bool = True
    clamp_unsupported_materials: bool = True
    fix_lod_shifts: bool = True
    dry_run: bool = False
    in_place: bool = False
    output_dir: str = ""
    backup_before_overwrite: bool = True
    recursive: bool = False


@dataclass
class PatchResult:
    path: Path
    output_path: Path | None = None
    backup_dir: Path | None = None
    status: str = "skipped"  # ok | fixed | skipped | error
    units_scanned: int = 0
    dismember_patched: int = 0
    verts_flagged: int = 0
    warnings_count: int = 0
    lod_fixed_units: int = 0
    error: str = ""
    unit_reports: list[UnitReport] = field(default_factory=list)
    extra_results: list[ExtraFixResult] = field(default_factory=list)


def is_patch_toc_file(p: Path) -> bool:
    return p.is_file() and _PATCH_RE.search(p.name) is not None


def discover_patches(paths: Iterable[str | Path], *, recursive: bool = False) -> list[Path]:
    """Expand mixed file/directory inputs into deduplicated ``.patch_*`` TOC paths."""
    seen: set[Path] = set()
    out: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            continue
        if p.is_file():
            name = p.name
            # Allow user dragging a .gpu_resources / .stream companion file
            for side in (".gpu_resources", ".stream"):
                if name.lower().endswith(side):
                    cand = p.with_name(name[: -len(side)])
                    if is_patch_toc_file(cand):
                        p = cand
                    break
            if is_patch_toc_file(p):
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    out.append(p)
        elif p.is_dir():
            it = p.rglob("*") if recursive else p.iterdir()
            for child in sorted(it):
                if is_patch_toc_file(child):
                    rp = child.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        out.append(child)
    return out


def _backup_triplet(patch_path: Path, backup_dir: Path) -> None:
    backup_dir.mkdir(parents=True, exist_ok=True)
    for ext in _TRIPLET_EXTS:
        src = Path(str(patch_path) + ext)
        if src.is_file():
            shutil.copy2(src, backup_dir / src.name)


def resolve_output_path(patch_path: Path, opts: BatchOptions, common_base: Path | None = None) -> Path:
    if opts.in_place:
        return patch_path
    if opts.output_dir.strip():
        out_root = Path(opts.output_dir.strip())
    else:
        out_root = patch_path.parent / f"{patch_path.parent.name}_fixed"
        if common_base is not None and common_base.is_dir():
            out_root = common_base.parent / f"{common_base.name}_fixed"
    if common_base is not None and common_base.is_dir():
        try:
            rel = patch_path.resolve().relative_to(common_base.resolve())
            return out_root / rel
        except ValueError:
            pass
    return out_root / patch_path.name


def process_patch_file(
    patch_path: Path,
    opts: BatchOptions,
    *,
    common_base: Path | None = None,
    backup_stamp: str = "",
) -> PatchResult:
    res = PatchResult(path=patch_path)
    try:
        bundle = PatchBundle.from_file(patch_path)
    except Exception as exc:
        res.status = "error"
        res.error = str(exc)
        return res

    # Run the optional LOD shift fix first so dismemberment sees normalized LODs
    extra_results = apply_extra_fixes_to_bundle(
        bundle,
        fix_lod=opts.fix_lod_shifts,
        dry_run=opts.dry_run,
    )
    res.extra_results = extra_results
    res.lod_fixed_units = sum(1 for r in extra_results if r.lod_fixed)

    reports: list[UnitReport] = []
    if opts.fix_dismember:
        reports = patch_bundle(
            bundle,
            mode=opts.mode,
            skip_gore_sections=opts.skip_gore_sections,
            clamp_unsupported_materials=opts.clamp_unsupported_materials,
            dry_run=opts.dry_run,
        )
    res.unit_reports = reports
    res.units_scanned = len(reports)
    res.dismember_patched = sum(1 for r in reports if r.status in ("patched", "ok") and r.vertices_flagged > 0)
    res.verts_flagged = sum(r.vertices_flagged for r in reports)
    res.warnings_count = sum(len(r.warnings) for r in reports)

    changed = (res.dismember_patched > 0) or (res.lod_fixed_units > 0)
    if not changed:
        res.status = "skipped"
        return res

    if opts.dry_run:
        res.status = "ok"
        return res

    out_path = resolve_output_path(patch_path, opts, common_base=common_base)
    try:
        if opts.in_place and opts.backup_before_overwrite:
            stamp = backup_stamp or datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            bdir = patch_path.parent / f"backup_{stamp}"
            _backup_triplet(patch_path, bdir)
            res.backup_dir = bdir
        bundle.write_files(out_path)
        res.output_path = out_path
        res.status = "fixed"
    except Exception as exc:
        res.status = "error"
        res.error = str(exc)
    return res


def process_batch(
    patch_paths: list[Path],
    opts: BatchOptions,
    *,
    common_base: Path | None = None,
    on_progress: Callable[[int, int, PatchResult], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[PatchResult]:
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    total = len(patch_paths)
    results: list[PatchResult] = []
    for idx, p in enumerate(patch_paths, start=1):
        if cancel_check is not None and cancel_check():
            break
        r = process_patch_file(p, opts, common_base=common_base, backup_stamp=stamp)
        results.append(r)
        if on_progress is not None:
            on_progress(idx, total, r)
    return results
