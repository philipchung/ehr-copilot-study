"""Canonical surgical specialty catalog for the study app."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SurgicalSpecialtyDefinition:
    value: str
    label: str
    tooltip: str


GENERAL_SURGERY = "General Surgery"
ORTHOPEDIC_SURGERY_PODIATRY = "Orthopedic Surgery & Podiatry"
NEUROSURGERY = "Neurosurgery"
CARDIOTHORACIC_VASCULAR_SURGERY = "Cardiothoracic & Vascular Surgery"
UROLOGIC_GYNECOLOGIC_SURGERY = "Urologic & Gynecologic Surgery"
HEAD_NECK_SURGERY = "Head & Neck Surgery"
CUTANEOUS_RECONSTRUCTIVE_SURGERY = "Cutaneous & Reconstructive Surgery"
PROCEDURAL_SERVICES_NORA = "Procedural Services (NORA)"

SURGICAL_SPECIALTIES: tuple[SurgicalSpecialtyDefinition, ...] = (
    SurgicalSpecialtyDefinition(
        value=GENERAL_SURGERY,
        label=GENERAL_SURGERY,
        tooltip=(
            "Includes abdominal, breast, colorectal, foregut, hepatobiliary, bariatric, "
            "hernia, surgical oncology, acute care, and transplant surgery cases, "
            "including liver and kidney transplant."
        ),
    ),
    SurgicalSpecialtyDefinition(
        value=ORTHOPEDIC_SURGERY_PODIATRY,
        label=ORTHOPEDIC_SURGERY_PODIATRY,
        tooltip=(
            "Includes fracture/trauma, arthroscopy, sports, hand and upper extremity, "
            "foot and ankle, total joint, deformity, podiatry, and orthopedic spine cases."
        ),
    ),
    SurgicalSpecialtyDefinition(
        value=NEUROSURGERY,
        label=NEUROSURGERY,
        tooltip=(
            "Includes open and OR-based cranial, spine, tumor, vascular, functional, "
            "pituitary, shunt, and peripheral nerve neurosurgery cases. Catheter-based "
            "neurointerventional procedures belong under Procedural Services (NORA)."
        ),
    ),
    SurgicalSpecialtyDefinition(
        value=CARDIOTHORACIC_VASCULAR_SURGERY,
        label=CARDIOTHORACIC_VASCULAR_SURGERY,
        tooltip=(
            "Includes open cardiac, thoracic, vascular, and endovascular surgical cases, "
            "including CABG, valve, aortic surgery, VATS/thoracotomy, TEVAR, EVAR, "
            "peripheral vascular surgery, and ECMO cannulation/decannulation. Cath/EP "
            "procedures belong under Procedural Services (NORA)."
        ),
    ),
    SurgicalSpecialtyDefinition(
        value=UROLOGIC_GYNECOLOGIC_SURGERY,
        label=UROLOGIC_GYNECOLOGIC_SURGERY,
        tooltip=(
            "Includes endourology, cystoscopy/ureteroscopy, prostatectomy, nephrectomy, "
            "pelvic reconstructive surgery, hysterectomy, prolapse/incontinence surgery, "
            "urogynecology, and gynecologic oncology cases."
        ),
    ),
    SurgicalSpecialtyDefinition(
        value=HEAD_NECK_SURGERY,
        label=HEAD_NECK_SURGERY,
        tooltip=(
            "Includes ENT/otolaryngology, sinus/FESS, airway/laryngeal procedures, ear "
            "surgery, mastoidectomy, cochlear implants, ophthalmology, dental, and "
            "oral/maxillofacial surgery cases."
        ),
    ),
    SurgicalSpecialtyDefinition(
        value=CUTANEOUS_RECONSTRUCTIVE_SURGERY,
        label=CUTANEOUS_RECONSTRUCTIVE_SURGERY,
        tooltip=(
            "Includes dermatologic surgery, plastic surgery, burn surgery, skin grafts, "
            "local/regional/free flap reconstruction, breast reconstruction, wound "
            "coverage, and other reconstructive cases."
        ),
    ),
    SurgicalSpecialtyDefinition(
        value=PROCEDURAL_SERVICES_NORA,
        label=PROCEDURAL_SERVICES_NORA,
        tooltip=(
            "Includes catheter-based and procedural-suite cases such as interventional "
            "radiology, neurointerventional procedures, cath/EP, GI/endoscopy, "
            "bronchoscopy/interventional pulmonology, imaging, and bedside procedural "
            "services, including TDC placement, angiography/embolization, thrombectomy, "
            "aneurysm coiling, GI endoscopy/ERCP, bronchoscopy/EBUS, cardiac ablation, "
            "pacemaker/ICD lead procedures, and Impella placement."
        ),
    ),
)

SURGICAL_SPECIALTY_VALUES: tuple[str, ...] = tuple(
    specialty.value for specialty in SURGICAL_SPECIALTIES
)
SURGICAL_SPECIALTY_SET = set(SURGICAL_SPECIALTY_VALUES)

SURGICAL_SPECIALTY_ALIAS_MAP: dict[str, str] = {
    GENERAL_SURGERY: GENERAL_SURGERY,
    "General": GENERAL_SURGERY,
    "General Surgery (General, Breast, Colorectal, Surgical Oncology, Transplant)": GENERAL_SURGERY,
    ORTHOPEDIC_SURGERY_PODIATRY: ORTHOPEDIC_SURGERY_PODIATRY,
    "Ortho": ORTHOPEDIC_SURGERY_PODIATRY,
    "Orthopedic Surgery & Podiatry (Hand, Foot, Joint, Some Spine)": ORTHOPEDIC_SURGERY_PODIATRY,
    "Orthopedic Surgery & Podiatry (Hand, Foot, Joint, Ortho Spine)": ORTHOPEDIC_SURGERY_PODIATRY,
    NEUROSURGERY: NEUROSURGERY,
    "Neuro": NEUROSURGERY,
    "Neurosurgery & Interventional Neurology": NEUROSURGERY,
    CARDIOTHORACIC_VASCULAR_SURGERY: CARDIOTHORACIC_VASCULAR_SURGERY,
    "Cardiac": CARDIOTHORACIC_VASCULAR_SURGERY,
    "Cardiothoracic Surgery": CARDIOTHORACIC_VASCULAR_SURGERY,
    "Cardiovascular Surgery": CARDIOTHORACIC_VASCULAR_SURGERY,
    "Cardiovascular Surgery (Cardiac, Thoracic, Vascular)": CARDIOTHORACIC_VASCULAR_SURGERY,
    UROLOGIC_GYNECOLOGIC_SURGERY: UROLOGIC_GYNECOLOGIC_SURGERY,
    HEAD_NECK_SURGERY: HEAD_NECK_SURGERY,
    "Head & Neck Surgery (ENT, Dental, Oral & Maxillofacial)": HEAD_NECK_SURGERY,
    CUTANEOUS_RECONSTRUCTIVE_SURGERY: CUTANEOUS_RECONSTRUCTIVE_SURGERY,
    "Cutaneous & Reconstructive Surgery (Dermatology, Plastic Surgery)": (
        CUTANEOUS_RECONSTRUCTIVE_SURGERY
    ),
    PROCEDURAL_SERVICES_NORA: PROCEDURAL_SERVICES_NORA,
    "Non-Operating Room Anesthesia": PROCEDURAL_SERVICES_NORA,
    (
        "Non-Operating Room Anesthesia "
        "(NORA: Interventional radiology/neurology/cardiology + endoscopy)"
    ): (PROCEDURAL_SERVICES_NORA),
    (
        "Non-Operating Room Anesthesia "
        "(Interventional Radiology, Interventional Cardiology, Endoscopy, Bedside Sedation Cases)"
    ): (PROCEDURAL_SERVICES_NORA),
}


def validate_canonical_surgical_specialty(value: str) -> str:
    normalized = value.strip()
    if normalized not in SURGICAL_SPECIALTY_SET:
        raise ValueError("Surgical specialty must be one of the 8 study specialty categories.")
    return normalized
