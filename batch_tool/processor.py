"""Batch discovery, execution, and backup engine for HD2 armor patch triplets and ZIP archives."""
from __future__ import annotations

from dataclasses import dataclass, field
import datetime
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
from typing import Callable, Iterable
import zipfile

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
    skip_gore_sections: bool = True
    clamp_unsupported_materials: bool = False
    fix_lod_shifts: bool = True
    dry_run: bool = False
    in_place: bool = False
    output_dir: str = ""
    backup_before_overwrite: bool = True
    recursive: bool = False
    prevent_breakup: bool = False
    protect_parts: bool = False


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
    zip_patches_total: int = 0
    zip_patches_changed: int = 0
    error: str = ""
    unit_reports: list[UnitReport] = field(default_factory=list)
    extra_results: list[ExtraFixResult] = field(default_factory=list)
    inner_notes: list[str] = field(default_factory=list)


def is_patch_toc_file(p: Path) -> bool:
    return p.is_file() and _PATCH_RE.search(p.name) is not None


def is_zip_file(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() == ".zip"


def _is_safe_zip_member(name: str) -> bool:
    """Reject absolute paths, drive-letter paths, and parent-directory traversals."""
    if not name or name.startswith(("/", "\\")):
        return False
    norm = name.replace("\\", "/")
    if ":" in norm.split("/", 1)[0]:
        return False
    parts = PurePosixPath(norm).parts
    return ".." not in parts


def list_zip_patch_members(zip_path: Path) -> list[str]:
    """Return archive member names inside ``zip_path`` that are ``.patch_*`` TOC files."""
    if not is_zip_file(zip_path) or not zipfile.is_zipfile(zip_path):
        return []
    out: list[str] = []
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                norm = info.filename.replace("\\", "/")
                if not _is_safe_zip_member(norm):
                    continue
                name = PurePosixPath(norm).name
                if _PATCH_RE.search(name):
                    out.append(info.filename)
    except (zipfile.BadZipFile, OSError):
        return []
    return out


def discover_patches(paths: Iterable[str | Path], *, recursive: bool = False) -> list[Path]:
    """Expand mixed file/directory inputs into deduplicated ``.patch_*`` and patch-bearing ``.zip`` paths."""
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
            if is_patch_toc_file(p) or (is_zip_file(p) and list_zip_patch_members(p)):
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    out.append(p)
        elif p.is_dir():
            it = p.rglob("*") if recursive else p.iterdir()
            for child in sorted(it):
                if is_patch_toc_file(child) or (is_zip_file(child) and list_zip_patch_members(child)):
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


def _backup_single_file(file_path: Path, backup_dir: Path) -> None:
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(file_path, backup_dir / file_path.name)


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


def _process_bundle(bundle: PatchBundle, opts: BatchOptions) -> tuple[list[UnitReport], list[ExtraFixResult], int, int, int, int, bool]:
    extra_results = apply_extra_fixes_to_bundle(
        bundle,
        fix_lod=opts.fix_lod_shifts and not opts.prevent_breakup,
        dry_run=opts.dry_run,
    )
    lod_fixed_units = sum(1 for r in extra_results if r.lod_fixed)

    reports: list[UnitReport] = []
    if opts.fix_dismember or opts.prevent_breakup:
        reports = patch_bundle(
            bundle,
            prevent_breakup=opts.prevent_breakup,
            protect_parts=opts.protect_parts,
            skip_gore_sections=opts.skip_gore_sections,
            clamp_unsupported_materials=opts.clamp_unsupported_materials,
            dry_run=opts.dry_run,
        )
    units_scanned = len(reports)
    dismember_patched = sum(1 for r in reports if r.status in ("patched", "ok")
                            and (r.vertices_flagged > 0 or r.lod_bits or r.merge_action or r.visibility_changed))
    verts_flagged = sum(r.vertices_flagged for r in reports)
    warnings_count = sum(len(r.warnings) for r in reports)
    changed = (dismember_patched > 0) or (lod_fixed_units > 0)
    return reports, extra_results, units_scanned, dismember_patched, verts_flagged, warnings_count, changed


def process_zip_file(
    zip_path: Path,
    opts: BatchOptions,
    *,
    common_base: Path | None = None,
    backup_stamp: str = "",
) -> PatchResult:
    """Process every ``.patch_*`` triplet inside an Arsenal/mod ZIP while preserving all other entries."""
    res = PatchResult(path=zip_path)
    try:
        with zipfile.ZipFile(zip_path, "r") as zin:
            infos = zin.infolist()
            # Validate every archive entry path (defend against zip-slip)
            for info in infos:
                if not info.is_dir() and not _is_safe_zip_member(info.filename):
                    raise ValueError(f"Unsafe ZIP entry path rejected: {info.filename!r}")

            patch_members = [
                info.filename
                for info in infos
                if not info.is_dir() and _PATCH_RE.search(PurePosixPath(info.filename.replace("\\", "/")).name)
            ]
            if not patch_members:
                res.status = "skipped"
                return res
            res.zip_patches_total = len(patch_members)

            with tempfile.TemporaryDirectory(prefix="hd2_dg_zip_") as td:
                td_path = Path(td)
                zin.extractall(td_path)

                # Track modified member payloads keyed by normalized POSIX archive path
                replacements: dict[str, Path] = {}
                for member in patch_members:
                    norm_member = member.replace("\\", "/")
                    extracted_patch = td_path.joinpath(*PurePosixPath(norm_member).parts)
                    try:
                        bundle = PatchBundle.from_file(extracted_patch)
                    except Exception as exc:
                        res.status = "error"
                        res.error = f"{member}: {exc}"
                        return res

                    reports, extra_results, u_scan, d_pat, v_flag, w_cnt, changed = _process_bundle(bundle, opts)
                    res.units_scanned += u_scan
                    res.dismember_patched += d_pat
                    res.verts_flagged += v_flag
                    res.warnings_count += w_cnt
                    res.lod_fixed_units += sum(1 for r in extra_results if r.lod_fixed)
                    res.unit_reports.extend(reports)
                    res.extra_results.extend(extra_results)

                    if changed:
                        res.zip_patches_changed += 1
                        res.inner_notes.append(f"{norm_member}: prevent-breakup={d_pat}" if opts.prevent_breakup
                                               else f"{norm_member}: dism={d_pat}({v_flag}v) lod={sum(1 for r in extra_results if r.lod_fixed)}")
                        if not opts.dry_run:
                            bundle.write_files(extracted_patch)
                            for ext in _TRIPLET_EXTS:
                                ext_src = Path(str(extracted_patch) + ext)
                                if ext_src.is_file():
                                    replacements[norm_member + ext] = ext_src

                if res.zip_patches_changed == 0:
                    res.status = "skipped"
                    return res

                if opts.dry_run:
                    res.status = "ok"
                    return res

                out_path = resolve_output_path(zip_path, opts, common_base=common_base)
                out_path.parent.mkdir(parents=True, exist_ok=True)

                # Build updated ZIP into a temp file first, preserving all untouched entries verbatim
                fd_path = out_path.parent / f".{out_path.name}.tmp_{os.getpid()}"
                written_norms: set[str] = set()
                try:
                    with zipfile.ZipFile(fd_path, "w") as zout:
                        for info in infos:
                            norm = info.filename.replace("\\", "/")
                            written_norms.add(norm)
                            if info.is_dir():
                                zout.writestr(info, b"")
                            elif norm in replacements:
                                zout.write(
                                    replacements[norm],
                                    arcname=info.filename,
                                    compress_type=info.compress_type,
                                )
                            else:
                                with zin.open(info, "r") as src_f:
                                    zout.writestr(info, src_f.read())
                        # Add any newly created companion file (e.g. .gpu_resources/.stream absent from original zip)
                        for norm, src_path in replacements.items():
                            if norm not in written_norms:
                                zout.write(src_path, arcname=norm, compress_type=zipfile.ZIP_DEFLATED)
                except Exception:
                    if fd_path.exists():
                        try:
                            fd_path.unlink()
                        except OSError:
                            pass
                    raise

        # zin is now closed (required on Windows before replacing zip_path in-place!)
        try:
            if opts.in_place and opts.backup_before_overwrite:
                stamp = backup_stamp or datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                bdir = zip_path.parent / f"backup_{stamp}"
                _backup_single_file(zip_path, bdir)
                res.backup_dir = bdir

            os.replace(fd_path, out_path)
            res.output_path = out_path
            res.status = "fixed"
        except Exception:
            if fd_path.exists():
                try:
                    fd_path.unlink()
                except OSError:
                    pass
            raise
    except Exception as exc:
        res.status = "error"
        res.error = str(exc)
    return res


def process_patch_file(
    patch_path: Path,
    opts: BatchOptions,
    *,
    common_base: Path | None = None,
    backup_stamp: str = "",
) -> PatchResult:
    if is_zip_file(patch_path):
        return process_zip_file(patch_path, opts, common_base=common_base, backup_stamp=backup_stamp)

    res = PatchResult(path=patch_path)
    try:
        bundle = PatchBundle.from_file(patch_path)
        reports, extra_results, u_scan, d_pat, v_flag, w_cnt, changed = _process_bundle(bundle, opts)
    except Exception as exc:
        res.status = "error"
        res.error = str(exc)
        return res

    res.extra_results = extra_results
    res.lod_fixed_units = sum(1 for r in extra_results if r.lod_fixed)
    res.unit_reports = reports
    res.units_scanned = u_scan
    res.dismember_patched = d_pat
    res.verts_flagged = v_flag
    res.warnings_count = w_cnt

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
