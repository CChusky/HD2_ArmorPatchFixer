"""Torso event preflight. Chest302/{cases,template,engine,binding,replay}.log."""
import struct
from .connections import _TORSO, _order, _HIPS, append_node
from .rules import parse_customization_info
from .stingray import UNIT_ID, UnitFile, murmur32_hash

# Chest302/replay.csv, memory.log and TG8_303/bones.log: independently checked archive pairs.
BODIES = {
    0x09014F38EE60FF57: 'Slim',
    0x09885888D1C5D458: 'Stocky',
    0x09AD5784B873E58F: 'Slim',
    0x0C9FCDD668DFAC56: 'Slim',
    0x0D7A124684049DD0: 'Slim',
    0x1C3A11C22E95B653: 'Stocky',
    0x1E9B81A81256512B: 'Slim',
    0x2159D45015BCEF28: 'Stocky',
    0x248D5A48307A6EFB: 'Stocky',
    0x319CC4EC7F174719: 'Stocky',
    0x5A8683776201CA80: 'Slim',
    0x6AEA36B68356E2F9: 'Slim',
    0x811F8452AA73AF2E: 'Slim',
    0x89665FE99FFA1BE8: 'Slim',
    0x8CBCDFDB0508F727: 'Stocky',
    0x95EC84B1EFA977B3: 'Slim',
    0x9E291E101E16DC4F: 'Stocky',
    0xB98A1E5D1F96EAE5: 'Stocky',
    0xBBC58977EE49A281: 'Stocky',
    0xC1141B792C1B621A: 'Stocky',
    0xC1FA88B9E61A91FD: 'Slim',
    0xC3D097B884580656: 'Slim',
    0xC4859372C8F1E415: 'Slim',
    0xDC77649F3E86E4B8: 'Stocky',
    0xEBF705E439E23055: 'Stocky',
    0xF185C0F7A8F2FD5F: 'Stocky',
    0xCFCF0DBE9313C1F1: "Stocky",
    0x2B7598966411556F: "Stocky",
    0xC86087DDDF60D9DE: "Slim",
    0x03F604F060D6F93B: "Slim",
    0xD65CF7C1FCBE0991: "Stocky",
}
LINERS = {0x03F604F060D6F93B, 0xD65CF7C1FCBE0991}
EVENTS = ("l_shoulder", "r_shoulder", "l_thigh", "r_thigh", "head")
SOURCE = (("LeftArm", "l_clavicle"), ("RightArm", "r_clavicle"),
          ("Hip", "hips"), ("Hip", "hips"), ("Helmet", "neck"))
# template.log records two different leg flags for the same five keys.
def _rows(flag):
    return struct.pack("<I", 5) + b"".join(struct.pack("<III", key, 0, f)
        for key, f in zip(_TORSO, (0, 0, flag, flag, 0)))

def _siblings(u, bundle, body, slots):
    if not bundle or not body:
        return
    for (tid, _), entry in bundle.entries.items():
        if tid != UNIT_ID or not entry.toc_data:
            continue
        v = UnitFile.from_bytes(entry.toc_data, b"")
        info = parse_customization_info(v.cust_raw)
        if (v.version == u.version and info["slot"] in slots and
                info["body_type"] in (body, "Any") and not v.composite_ref):
            yield v

def prepare(u, fid, bundle, body):
    """Stage only. Caller commits on actual weighted hits, never on visibility alone."""
    if u.conn_raw or u.conn_off or u.version != 10800438 or not body:
        return ""
    if fid in BODIES and BODIES[fid] != body:
        return "conflict"
    found = set()
    for v in _siblings(u, bundle, body, ("Torso",)):
        if not v.conn_raw:
            continue
        if _order(v.conn_raw) not in (_TORSO, _TORSO + (_HIPS,)):
            return "conflict"
        base = struct.pack("<I", 5) + v.conn_raw[4:64]
        if base not in (_rows(2), _rows(0)):
            return "conflict"
        found.add(base)
    if fid in BODIES:
        found.add(_rows(2))
    if len(found) != 1:
        return "conflict" if found else "missing"
    u.conn_raw = found.pop()
    return "restored"

def complete(u, bundle, body, active, added):
    # Chest302/donor.log 0x1cfa0169348, routes.log stock_node*. A named node and its row are both required.
    if not u.conn_raw:
        return "Torso: missing or conflicting event table / 胸甲缺少可信事件表或存在冲突"
    for i, key in enumerate(_TORSO):
        if not active & (1 << i):
            continue
        names = u.transform_name_hashes
        if names.count(key) == 1:
            continue
        slot, parent = SOURCE[i]
        boss = murmur32_hash(parent)
        choices = set()
        if not names.count(key) and names.count(boss) == 1 and len(names) < 255:
            j = names.index(boss)
            for v in _siblings(u, bundle, body, (slot, "Torso")):
                hashes = v.transform_name_hashes
                if hashes.count(key) != 1 or hashes.count(boss) != 1:
                    continue
                k, p, n = hashes.index(key), hashes.index(boss), len(hashes)
                if v.transform_matrices[p] != u.transform_matrices[j]:
                    continue
                raw = v.transform_raw
                if struct.unpack_from("<HH", raw, 16 + 128*n + 4*k) != (1, p):
                    continue
                a, b = 16 + 64*k, 16 + 64*(n+k)
                choices.add((raw[a:a+64], raw[b:b+64], struct.pack("<HH", 1, j)))
        if len(choices) != 1:
            return f"Torso: missing or ambiguous node / 缺少唯一兼容事件骨骼 {EVENTS[i]}"
        append_node(u, choices.pop(), key)
        added.append(EVENTS[i] + " (event node)")
    return ""
