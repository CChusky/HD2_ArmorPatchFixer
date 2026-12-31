"""Owner-side fallback routes. Evidence: Zhaohui_15706_check/binding_check
(disasm.log, verified.log) and slot_evidence/contract.log.
"""
from __future__ import annotations

import struct

from .rules import parse_customization_info
from .stingray import UNIT_ID, UnitFile, murmur32_hash

# SDK friendlynames and contract.log: these two Helmet entries lack cust_raw slot.
HELMETS_WITHOUT_SLOT = frozenset({0x59C8AA2ADC6C60FE, 0x6C5BACF02C5AA0F0})
_TORSO = tuple(map(murmur32_hash, ("l_shoulder", "r_shoulder", "l_thigh", "r_thigh", "head")))
_HIPS = murmur32_hash("hips")
_BOSS = murmur32_hash("boss")
_HEAD = murmur32_hash("head")

# Andrea_FS37_SC15/capture.log: both native archives 267fcb7e9e312e33
# and 63a534dd4757fe92 use these IDs and the same connection rows.
_DRONE_SLOTS = {
    0x0BF9EDC2F5AE9399: "LeftArm", 0xCBBE932B3ED5AB52: "LeftArm",
    0x4212FD82C0201A13: "RightArm", 0x567AE0C12A867B69: "RightArm",
    0x1438B7C93B07407D: "Torso", 0x488D2CB9F60413F2: "Torso",
    0x8CB9F630E5F4AB48: "Hip", 0xD8E994E9CDA395C6: "Hip",
}
_DRONE_ROWS = {
    "LeftArm": (("l_shoulder", 2),),
    "RightArm": (("r_shoulder", 2),),
    "Hip": (("hips", 4), ("l_knee", 2), ("r_knee", 2)),
    "Torso": (("l_shoulder", 0), ("r_shoulder", 0), ("l_thigh", 2),
              ("r_thigh", 2), ("head", 0)),
}


def resolve_slot(slot: str, unit_id: int) -> str:
    return slot or ("Helmet" if unit_id in HELMETS_WITHOUT_SLOT else _DRONE_SLOTS.get(unit_id, ""))


def prepare_native_rows(unit, unit_id, slot, warnings):
    """Only restore an absent verified table. Preserve any opaque data after existing rows."""
    if _DRONE_SLOTS.get(unit_id) != slot:
        return True
    rows = _DRONE_ROWS[slot]
    # capture.log native 0xd8e994e9cda395c6 +0xbe0 uses 02, its male peer 04.
    if unit_id == 0xD8E994E9CDA395C6:
        rows = (("hips", 2),) + rows[1:]
    names = tuple(murmur32_hash(n) for n, _ in rows)
    if any(unit.transform_name_hashes.count(h) != 1 for h in names):
        warnings.append("Missing or ambiguous event node for FS-37/SC-15. Unit unchanged.")
        return False
    if unit.conn_raw:
        # EXE 2bf552..2bf574 reads count and 12-byte records. Hip includes
        # extra data after its three rows in capture.log (offset 0x2ce0).
        count = int.from_bytes(unit.conn_raw[:4], "little")
        if 0 < count <= 32 and 4 + 12*count <= len(unit.conn_raw):
            current = _order(unit.conn_raw[:4 + 12*count])
            if current == names or (slot == "Torso" and current == names + (_HIPS,)):
                return True
        warnings.append("Conflicting FS-37/SC-15 event order. Unit unchanged.")
        return False
    if unit.version != 10800438 or unit.conn_off:
        warnings.append("Unverified FS-37/SC-15 table layout. Unit unchanged.")
        return False
    raw = struct.pack("<I", len(rows)) + b"".join(
        struct.pack("<III", murmur32_hash(n), 0, flags) for n, flags in rows)
    unit.conn_raw = raw + bytes(-len(raw) % 16)
    return True


def _order(raw: bytes):
    if not raw:
        return ()
    if len(raw) < 4:
        return None
    count, = struct.unpack_from("<I", raw)
    end = 4 + 12 * count
    if not 1 <= count <= 32 or end > len(raw) or any(raw[end:]):
        return None
    return tuple(struct.unpack_from("<I", raw, i)[0] for i in range(4, end, 12))


def _donor(unit: UnitFile, bundle):
    # Only accept the same local/world hips data under a matching boss.
    # binding_check node_and_row, EXE 1fb5f0, 1af5d0, 1af6bb, 1af6c4.
    body = parse_customization_info(unit.cust_raw)["body_type"]
    names = unit.transform_name_hashes
    if not bundle or not body or names.count(_BOSS) != 1 or len(names) >= 255:
        return None
    boss = names.index(_BOSS)
    found = set()
    for (tid, _), entry in bundle.entries.items():
        if tid != UNIT_ID or not entry.toc_data:
            continue
        donor = UnitFile.from_bytes(entry.toc_data, b"")
        info = parse_customization_info(donor.cust_raw)
        if info["slot"] != "Hip" or info["body_type"] != body or donor.version != unit.version:
            continue
        hashes = donor.transform_name_hashes
        if hashes.count(_BOSS) != 1 or hashes.count(_HIPS) != 1:
            continue
        if not donor.conn_raw or donor.conn_raw[4:16] != struct.pack("<III", _HIPS, 0, 4):
            continue
        parent, j, n = hashes.index(_BOSS), hashes.index(_HIPS), len(hashes)
        if donor.transform_matrices[parent] != unit.transform_matrices[boss]:
            continue
        raw = donor.transform_raw
        if struct.unpack_from("<HH", raw, 16 + 128*n + 4*j) != (1, parent):
            continue
        local, world = (16 + 64*k for k in (j, n+j))
        found.add((raw[local:local+64], raw[world:world+64], struct.pack("<HH", 1, boss)))
    return found.pop() if len(found) == 1 else None


def append_node(unit: UnitFile, donor, name_hash):
    # Same four arrays as the stock A-35 node_and_row round trip.
    local, world, parent = donor
    old = unit.transform_raw
    n = len(unit.transform_name_hashes)
    buf = bytearray(struct.pack("<I", n+1) + old[4:16])
    p = 16
    for width, tail in ((64, local), (64, world), (4, parent), (4, struct.pack("<I", name_hash))):
        end = p + width*n
        buf.extend(old[p:end])
        buf.extend(tail)
        p = end
    buf.extend(bytes(-len(buf) % 16))
    unit.transform_raw = bytes(buf)
    unit.transform_name_hashes.append(name_hash)
    unit.transform_matrices.append(list(struct.unpack("<16f", world)))


def plan_connection(unit, slot, bundle, warnings):
    """Return (eligible, extra waist bit, optional hips donor). Never mutate while scanning."""
    order = _order(unit.conn_raw)
    if slot == "Helmet":
        if order not in ((), (_HEAD,)) or unit.transform_name_hashes.count(_HEAD) != 1:
            warnings.append("Missing/ambiguous head or unsupported Helmet connection table. Skipped.")
            return False, 0, None
    if slot != "Torso" or not unit.conn_raw:
        return True, 0, None
    # EXE 2bf552, 2bf574, 2bf5c3, 2bf5c8. The other five rules also depend on order.
    if order not in (_TORSO, _TORSO + (_HIPS,)):
        warnings.append("Unrecognized Torso connection order. Kept original Unit.")
        return False, 0, None
    anchors = [unit.transform_name_hashes.count(murmur32_hash(x))
               for x in ("spine1", "spine2", "chest")]
    if max(anchors) != 1:
        warnings.append("No Torso anchor for waist fallback.")
        return True, 0, None
    if unit.transform_name_hashes.count(_HIPS) == 1:
        return True, 1 << len(_TORSO), None
    if _HIPS not in unit.transform_name_hashes:
        donor = _donor(unit, bundle)
        if donor:
            return True, 1 << len(_TORSO), donor
    warnings.append("No unique compatible hips transform. Waist extension skipped.")
    return True, 0, None


def commit_connection(unit, slot, donor):
    # Append only after a weighted vertex actually used this route. Preserve every old row.
    if slot == "Helmet" and not unit.conn_raw:
        unit.conn_raw = struct.pack("<IIII", 1, _HEAD, 0, 4)
    elif slot == "Torso":
        if donor:
            append_node(unit, donor, _HIPS)
        if _order(unit.conn_raw) == _TORSO:
            count = len(_TORSO)
            raw = struct.pack("<I", count+1) + unit.conn_raw[4:4+12*count] + struct.pack("<III", _HIPS, 0, 4)
            unit.conn_raw = raw + bytes(-len(raw) % 16)
