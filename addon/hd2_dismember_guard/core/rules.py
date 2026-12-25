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
    # Anchor bone on the foreign side (used only in "dominant" mode when vertex belongs to foreign side)
    foreign_anchor: str
    # Optional direct per-bone override for owner anchor
    owner_anchor_map: tuple[tuple[str, str], ...] = ()
    # Bones considered strictly on the owner side for dominant-side checks
    owner_bones: frozenset[str] = frozenset()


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
    "Torso": (
        CutRule(
            bit=1,
            name="left_arm",
            foreign_bones=_L_ARM_BONES,
            owner_anchor="l_clavicle",
            foreign_anchor="l_shoulder",
            owner_bones=frozenset({"l_clavicle", "chest", "spine2", "spine1"}),
        ),
        CutRule(
            bit=2,
            name="right_arm",
            foreign_bones=_R_ARM_BONES,
            owner_anchor="r_clavicle",
            foreign_anchor="r_shoulder",
            owner_bones=frozenset({"r_clavicle", "chest", "spine2", "spine1"}),
        ),
        CutRule(
            bit=4,
            name="left_leg",
            foreign_bones=_L_LEG_BONES,
            owner_anchor="hips",
            foreign_anchor="l_thigh",
            owner_bones=frozenset({"hips", "spine1", "spine2"}),
        ),
        CutRule(
            bit=8,
            name="right_leg",
            foreign_bones=_R_LEG_BONES,
            owner_anchor="hips",
            foreign_anchor="r_thigh",
            owner_bones=frozenset({"hips", "spine1", "spine2"}),
        ),
        CutRule(
            bit=16,
            name="head",
            foreign_bones=frozenset({"head"}),
            owner_anchor="neck",
            foreign_anchor="head",
            owner_bones=frozenset({"neck", "chest", "spine2", "spine1"}),
        ),
    ),
    "Hip": (
        CutRule(
            bit=1,
            name="torso",
            foreign_bones=_SPINE_BONES | {"l_clavicle", "r_clavicle"} | _L_ARM_BONES | _R_ARM_BONES,
            owner_anchor="hips",
            foreign_anchor="spine1",
            owner_bones=frozenset({"hips", "l_thigh", "r_thigh"}),
        ),
        CutRule(
            bit=2,
            name="left_lower_leg",
            foreign_bones=_L_LOWER_LEG_BONES,
            owner_anchor="l_thigh",
            foreign_anchor="l_knee",
            owner_bones=frozenset({"l_thigh", "hips", "spine1"}),
        ),
        CutRule(
            bit=4,
            name="right_lower_leg",
            foreign_bones=_R_LOWER_LEG_BONES,
            owner_anchor="r_thigh",
            foreign_anchor="r_knee",
            owner_bones=frozenset({"r_thigh", "hips", "spine1"}),
        ),
    ),
    "LeftArm": (
        CutRule(
            bit=1,
            name="shoulder",
            foreign_bones=_SPINE_BONES | {"l_clavicle", "r_clavicle", "hips"} | _R_ARM_BONES,
            owner_anchor="l_shoulder",
            foreign_anchor="l_clavicle",
            owner_bones=_L_ARM_BONES,
        ),
    ),
    "RightArm": (
        CutRule(
            bit=1,
            name="shoulder",
            foreign_bones=_SPINE_BONES | {"l_clavicle", "r_clavicle", "hips"} | _L_ARM_BONES,
            owner_anchor="r_shoulder",
            foreign_anchor="r_clavicle",
            owner_bones=_R_ARM_BONES,
        ),
    ),
    "LeftLeg": (
        CutRule(
            bit=1,
            name="knee",
            foreign_bones=frozenset({"l_thigh", "hips", "spine1", "spine2", "chest"}),
            owner_anchor="l_knee",
            foreign_anchor="l_thigh",
            owner_bones=_L_LOWER_LEG_BONES,
        ),
    ),
    "RightLeg": (
        CutRule(
            bit=1,
            name="knee",
            foreign_bones=frozenset({"r_thigh", "hips", "spine1", "spine2", "chest"}),
            owner_anchor="r_knee",
            foreign_anchor="r_thigh",
            owner_bones=_R_LOWER_LEG_BONES,
        ),
    ),
}

SUPPORTED_SLOTS = tuple(SLOT_RULES.keys())

_KNOWN_NON_DISMEMBER_SLOTS = (
    "LeftShoulder",
    "RightShoulder",
    "Shoulder",
    "Helmet",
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
    (e.g. ``Helmet``, ``LeftShoulder``), or ``""`` if unrecognized.
    """
    if not name:
        return ""
    low = name.lower()
    # Check non-dismemberable slots first so e.g. Helmet/Shoulder are never misread.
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
    mode: str = "slot_owner",
    enabled_bits: int | None = None,
    available_bones: Mapping[str, object] | None = None,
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
        ``"slot_owner"`` (vanilla default: always redirect the foreign side to
        the slot's surviving anchor bone) or ``"dominant"`` (keep whichever side
        of a cut has higher weight sum on this vertex).
    enabled_bits:
        Optional bitmask restricting which cut rules are active.
    available_bones:
        Optional mapping of bones present in the Unit's ``TransformInfo``; used
        to fall back gracefully when a preferred anchor bone is missing.
    """
    rules = SLOT_RULES.get(slot)
    if not rules:
        return 0, list(bone_names)

    out_names = list(bone_names)
    g2_mask = 0
    active = [
        (i, nm, float(w))
        for i, (nm, w) in enumerate(zip(bone_names, weights))
        if w > 0.001 and nm
    ]
    if not active:
        return 0, out_names

    active_set = {nm for _i, nm, _w in active}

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
        foreign_hits = [a for a in active if a[1] in rule.foreign_bones]
        if not foreign_hits:
            continue

        if mode == "dominant":
            w_foreign = sum(w for _i, _nm, w in foreign_hits)
            w_owner = sum(w for _i, nm, w in active if nm in rule.owner_bones)
            if w_foreign > w_owner and w_owner > 0.0:
                # Vertex belongs to the foreign side: keep foreign, redirect owner side
                anchor = _pick_anchor(rule.foreign_anchor, [nm for _i, nm, _w in foreign_hits])
                if anchor is None:
                    continue
                changed = False
                for i, nm, _w in active:
                    if nm in rule.owner_bones and out_names[i] != anchor:
                        out_names[i] = anchor
                        changed = True
                if changed:
                    g2_mask |= rule.bit
                continue

        # Default "slot_owner" mode: redirect foreign-side weights to slot's owner anchor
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

    return g2_mask, out_names
