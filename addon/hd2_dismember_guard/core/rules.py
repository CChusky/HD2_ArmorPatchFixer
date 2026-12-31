"""Empirical dismemberment bitmask & bone-fallback rules for Helldivers 2.

Rules verified across 22 vanilla armor archives (490 units, 211 dismemberable
units, 0 non-zero lanes in g2[1..3]) and confirmed against disassembled HLSL/DXBC:

    any((BLENDINDICES2 & asuint(skin_weight_overrides)) != 0) ? BLENDINDICES1 : BLENDINDICES0
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Mapping, Sequence


@dataclass(frozen=True)
class CutRule:
    bit: int
    name: str
    # Bones belonging to the foreign/detached side (replaced when slot owns body)
    foreign_bones: frozenset[str]
    # Anchor bone on the owning (surviving) side of the slot
    owner_anchor: str


_L_ARM_BONES = frozenset({
    "l_shoulder", "l_shoulder_twist", "l_elbow", "l_hand", "l_hand_twist",
    "l_index_finger1", "l_index_finger2", "l_index_finger3",
    "l_middle_finger1", "l_middle_finger2", "l_middle_finger3",
    "l_ring_finger1", "l_ring_finger2", "l_ring_finger3",
    "l_pinky_finger1", "l_pinky_finger2", "l_pinky_finger3",
    "l_thumb_finger1", "l_thumb_finger2", "l_thumb_finger3",
})
_R_ARM_BONES = frozenset({
    "r_shoulder", "r_shoulder_twist", "r_elbow", "r_hand", "r_hand_twist",
    "r_index_finger1", "r_index_finger2", "r_index_finger3",
    "r_middle_finger1", "r_middle_finger2", "r_middle_finger3",
    "r_ring_finger1", "r_ring_finger2", "r_ring_finger3",
    "r_pinky_finger1", "r_pinky_finger2", "r_pinky_finger3",
    "r_thumb_finger1", "r_thumb_finger2", "r_thumb_finger3",
})
_L_LOWER_LEG_BONES = frozenset({"l_knee", "l_foot", "l_ball", "l_toe"})
_R_LOWER_LEG_BONES = frozenset({"r_knee", "r_foot", "r_ball", "r_toe"})
_L_LEG_BONES = _L_LOWER_LEG_BONES | {"l_thigh"}
_R_LEG_BONES = _R_LOWER_LEG_BONES | {"r_thigh"}
_SPINE_BONES = frozenset({"spine1", "spine2", "chest", "neck", "head"})
_TORSO_CORE_BONES = frozenset({"spine1", "spine2", "chest", "neck", "hips"})


SLOT_RULES: dict[str, tuple[CutRule, ...]] = {
    "Helmet": (
        CutRule(1, "head", frozenset(), "head"),
    ),
    "Torso": (
        CutRule(
            bit=1,
            name="left_arm",
            foreign_bones=_L_ARM_BONES,
            owner_anchor="l_clavicle",
        ),
        CutRule(
            bit=2,
            name="right_arm",
            foreign_bones=_R_ARM_BONES,
            owner_anchor="r_clavicle",
        ),
        CutRule(
            bit=4,
            name="left_leg",
            foreign_bones=_L_LEG_BONES,
            owner_anchor="hips",
        ),
        CutRule(
            bit=8,
            name="right_leg",
            foreign_bones=_R_LEG_BONES,
            owner_anchor="hips",
        ),
        CutRule(
            bit=16,
            name="head",
            foreign_bones=frozenset({"head"}),
            owner_anchor="neck",
        ),
    ),
    "Hip": (
        CutRule(
            bit=1,
            name="torso",
            foreign_bones=_SPINE_BONES | {"l_clavicle", "r_clavicle"} | _L_ARM_BONES | _R_ARM_BONES,
            owner_anchor="hips",
        ),
        CutRule(
            bit=2,
            name="left_lower_leg",
            foreign_bones=_L_LOWER_LEG_BONES,
            owner_anchor="l_thigh",
        ),
        CutRule(
            bit=4,
            name="right_lower_leg",
            foreign_bones=_R_LOWER_LEG_BONES,
            owner_anchor="r_thigh",
        ),
    ),
    "LeftArm": (
        CutRule(
            bit=1,
            name="shoulder",
            foreign_bones=_SPINE_BONES | {"l_clavicle", "r_clavicle", "hips"} | _R_ARM_BONES,
            owner_anchor="l_shoulder",
        ),
    ),
    "RightArm": (
        CutRule(
            bit=1,
            name="shoulder",
            foreign_bones=_SPINE_BONES | {"l_clavicle", "r_clavicle", "hips"} | _L_ARM_BONES,
            owner_anchor="r_shoulder",
        ),
    ),
    "LeftLeg": (
        CutRule(
            bit=1,
            name="knee",
            # TG8_303/elbow.log: a positive elbow weight survives the original knee mask.
            foreign_bones=_L_ARM_BONES | _R_ARM_BONES | {"l_thigh", "hips", "spine1", "spine2", "chest"},
            owner_anchor="l_knee",
        ),
    ),
    "RightLeg": (
        CutRule(
            bit=1,
            name="knee",
            foreign_bones=_L_ARM_BONES | _R_ARM_BONES | {"r_thigh", "hips", "spine1", "spine2", "chest"},
            owner_anchor="r_knee",
        ),
    ),
}

SUPPORTED_SLOTS = tuple(SLOT_RULES.keys())

_KNOWN_NON_DISMEMBER_SLOTS = (
    "LeftShoulder",
    "RightShoulder",
    "Shoulder",
    "Cape",
    "Backpack",
)


def _name_has_slot_token(low_name: str, token: str) -> bool:
    """Match a slot token in a mesh name without accidental substrings (e.g. ship/whip)."""
    t = token.lower()
    if len(t) <= 3:
        return re.search(rf"(?<![a-z]){re.escape(t)}(?![a-z])", low_name) is not None
    return t in low_name


def infer_slot_from_name(name: str) -> str:
    """Infer a Helldivers 2 armor slot name from a Blender object name.

    Returns one of ``SUPPORTED_SLOTS``, a known non-dismemberable slot name
    (e.g. ``LeftShoulder``), or ``""`` if unrecognized.
    """
    if not name:
        return ""
    low = name.lower()
    # Check non-dismemberable slots first so shoulder pieces are never misread.
    for cand in _KNOWN_NON_DISMEMBER_SLOTS:
        if _name_has_slot_token(low, cand):
            return cand
    for cand in SUPPORTED_SLOTS:
        if _name_has_slot_token(low, cand):
            return cand
    return ""


def parse_customization_info(cust_raw: bytes) -> dict[str, str]:
    """Extract BodyType / Slot / Weight from a Stingray unit's cust_raw section."""
    if not cust_raw:
        return {"body_type": "", "slot": "", "weight": ""}
    txt = "".join(chr(c) if 32 <= c < 127 else " " for c in cust_raw)
    body = re.search(r"HelldiverCustomizationBodyType_(\w+)", txt)
    slot = re.search(r"HelldiverCustomizationSlot_(\w+)", txt)
    weight = re.search(r"HelldiverCustomizationWeight_(\w+)", txt)
    return {
        "body_type": body.group(1) if body else "",
        "slot": slot.group(1) if slot else "",
        "weight": weight.group(1) if weight else "",
    }


def evaluate_vertex_dismemberment(
    slot: str,
    bone_names: Sequence[str],
    weights: Sequence[float],
    *,
    mode: str | None = None,
    enabled_bits: int | None = None,
    available_bones: Mapping[str, object] | None = None,
    waist_bit: int = 0,
) -> tuple[int, list[str]]:
    """Compute ``(g2_bitmask, g1_bone_names)`` for a single vertex.

    Parameters
    ----------
    slot:
        ``HelldiverCustomizationSlot_*`` name (``Torso``, ``Hip``, ``LeftArm``,
        ``RightArm``, ``LeftLeg``, ``RightLeg``).
    bone_names:
        Up to 4 bone names from ``bone_index[0]``.
    weights:
        Matching float weights from ``bone_weight``.
    mode:
        Ignored for compatibility with older Python callers. The Unit owns the vertex.
    enabled_bits:
        Optional bitmask restricting which cut rules are active.
    available_bones:
        Optional mapping of bones present in the Unit's ``TransformInfo``; used
        to fall back gracefully when a preferred anchor bone is missing.
    """
    # slot_evidence/contract.log Helmet, binding_check/verified.log helmet_table_*.
    if slot == "Helmet":
        if (enabled_bits is not None and not enabled_bits & 1) or (
            available_bones is not None and "head" not in available_bones
        ):
            return 0, list(bone_names)
        result = ["head" if w > 0 else n for n, w in zip(bone_names, weights)]
        result.extend(bone_names[len(result):])
        return int(result != list(bone_names)), result
    rules = SLOT_RULES.get(slot)
    if not rules:
        return 0, list(bone_names)

    out_names = list(bone_names)
    g2_mask = 0
    active = [
        (i, nm, float(w))
        for i, (nm, w) in enumerate(zip(bone_names, weights))
        # Andrea_FS37_SC15/tiny.log: half 0x1400 (1/1024) still pulls on the broken side.
        if w > 0 and nm
    ]
    if not active:
        return 0, out_names

    def _pick_anchor(preferred: str, fallbacks: Sequence[str]) -> str | None:
        if available_bones is None or preferred in available_bones:
            return preferred
        for fb in fallbacks:
            if fb in available_bones:
                return fb
        return None

    for rule in rules:
        if enabled_bits is not None and not (enabled_bits & rule.bit):
            continue
        # Owner21/before.log, engine.log 002bf574/002bf5c8 and shader.log v8/v7.
        # The Unit selects its alternate palette. Weight magnitude cannot change ownership.
        if not any(nm in rule.foreign_bones for _, nm, _ in active):
            continue
        fallbacks: list[str] = []
        if slot == "Torso" and rule.name == "head":
            fallbacks = ["chest", "spine2", "spine1"]
        elif slot == "Torso" and rule.name in ("left_arm", "right_arm"):
            fallbacks = ["chest", "spine2", "spine1"]
        elif slot == "Torso" and rule.name in ("left_leg", "right_leg"):
            fallbacks = ["spine1", "spine2", "chest"]
        elif slot == "Hip" and rule.name == "torso":
            fallbacks = ["l_thigh", "r_thigh"]
        elif slot == "LeftArm":
            fallbacks = ["l_shoulder_twist", "l_elbow"]
        elif slot == "RightArm":
            fallbacks = ["r_shoulder_twist", "r_elbow"]

        anchor = _pick_anchor(rule.owner_anchor, fallbacks)
        if anchor is None:
            continue
        # Only flag if the vertex actually has a foreign bone != anchor
        changed = False
        for i, nm, _w in active:
            if nm in rule.foreign_bones and nm != anchor and out_names[i] != anchor:
                out_names[i] = anchor
                changed = True
        if changed:
            g2_mask |= rule.bit

    # CHAIN hips/spine1 in contract.log. DXBC shader.log uses ONE alternate
    # palette per vertex, so a thigh fallback must also survive a waist cut.
    if (slot == "Torso" and waist_bit
            and (enabled_bits is None or enabled_bits & waist_bit)):
        anchor = _pick_anchor("spine1", ["spine2", "chest"])
        if anchor:
            for i, nm, _ in active:
                if nm == "hips" or nm in _L_LEG_BONES or nm in _R_LEG_BONES:
                    out_names[i] = anchor
                    g2_mask |= waist_bit
    return g2_mask, out_names
