"""Shared devtools seed/reset helpers."""

# ruff: noqa: E501

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import Any
from uuid import UUID

from sqlalchemy import desc, text
from sqlmodel import Session, delete, select
from study_app.auth.security import hash_password, verify_password
from study_app.config import Settings
from study_app.constants import (
    CHART_REVIEW_SECTIONS,
    STUDY_PROMPT_TEXT,
)
from study_app.domain_errors import DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    BlockStatus,
    Case,
    CaseArtifact,
    CaseClassification,
    CaseStatus,
    RaterService,
    StudyAppModel,
    StudyBlock,
    StudyRole,
    Task,
    TaskDraft,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
    UserNotificationPreference,
    UserRole,
    UserRoleEligibility,
    UserRoleLink,
    utcnow,
)
from study_app.schemas_shared import (
    DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD,
    DEFAULT_EFFICIENCY_QUESTIONNAIRE,
    DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD,
    DEFAULT_UTILITY_QUESTIONNAIRE,
)
from study_app.services.case_duplicates import build_case_identity_key, sync_case_identity_key
from study_app.services.public_ids import persist_case_with_public_root
from study_app.services.task_ownership import (
    close_task_ownership,
    current_task_work_artifact,
    end_assignment_ownership,
    ensure_task_work_artifact,
    resolve_task_work_attribution_block_id,
)
from study_app.services.task_work_artifact_status import task_work_artifact_status_matches_task
from study_app.specialties import (
    CARDIOTHORACIC_VASCULAR_SURGERY,
    CUTANEOUS_RECONSTRUCTIVE_SURGERY,
    GENERAL_SURGERY,
    HEAD_NECK_SURGERY,
    NEUROSURGERY,
    ORTHOPEDIC_SURGERY_PODIATRY,
    PROCEDURAL_SERVICES_NORA,
    UROLOGIC_GYNECOLOGIC_SURGERY,
)
from study_app.sqltypes import sql_attr
from study_app.utility_scales import GRADED_PLAN_IMPACTS, GRADED_RATINGS


def _seed_can_recover_current_artifact_pointer(
    session: Session,
    *,
    task: Task,
    exc: DomainInvariantError,
) -> bool:
    if task.assignee_user_id is None:
        return False

    message = str(exc)
    if message in {
        "Assigned task is missing its current work artifact pointer.",
        "Task current work artifact pointer is missing.",
    }:
        return task.current_work_artifact_id is None

    if message == "Task current work artifact pointer is inconsistent.":
        if task.current_work_artifact_id is None:
            return False
        with session.no_autoflush:
            artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        return bool(
            artifact is not None
            and artifact.task_id == task.id
            and artifact.case_id == task.case_id
            and str(artifact.role) == str(task.role)
        )

    if message == "Task work artifact status does not match task state.":
        if task.current_work_artifact_id is None:
            return False
        with session.no_autoflush:
            artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        return bool(
            artifact is not None
            and artifact.task_id == task.id
            and artifact.case_id == task.case_id
            and str(artifact.role) == str(task.role)
            and artifact.owner_user_id == task.assignee_user_id
        )

    return False


@dataclass(slots=True)
class SeedUser:
    username: str
    email: str
    display_name: str
    password: str
    roles: tuple[UserRole, ...]
    active_secondary_review_pool: bool = False
    force_password_reset: bool = False


@dataclass(frozen=True, slots=True)
class SeedNarrative:
    profile: str
    indication: str
    recent_events: str
    red_flags: str
    allergies: str
    airway: str
    anesthesia_history: str
    past_medical_history: str
    past_surgical_history: str
    social_history: str
    cardiopulmonary_data: str
    labs: str
    vitals: str
    medications: str
    other_considerations: str
    plan_focus: str
    utility_focus: str
    efficiency_focus: str


@dataclass(frozen=True, slots=True)
class SectionSignal:
    manual_note: str = ""
    chat_note: str = ""
    rating: str | None = None
    rationale: str | None = None


@dataclass(frozen=True, slots=True)
class CaseBlueprint:
    concern_summary: str
    section_signals: Mapping[str, SectionSignal]
    clinical_impact: str
    clinical_impact_rationale: str
    near_miss: bool = False
    near_miss_rationale: str | None = None


SEED_NARRATIVES: tuple[SeedNarrative, ...] = (
    SeedNarrative(
        profile=(
            "64-year-old man, BMI 34, independent in ADLs, with nightly CPAP use for obstructive sleep apnea"
        ),
        indication=(
            "progressive pain and functional decline despite conservative therapy, with surgery now planned after failed injections and medication optimization"
        ),
        recent_events=(
            "the patient was evaluated in the ED 3 weeks ago for symptom flare, had no new neurologic deficit or cardiopulmonary decompensation, and was discharged after analgesic adjustment"
        ),
        red_flags=(
            "OSA on CPAP, insulin-treated diabetes, CKD stage 3a, and chronic opioid exposure"
        ),
        allergies="rash with penicillin and nausea with codeine; no latex allergy documented",
        airway=(
            "Mallampati III airway, mouth opening greater than 3 cm, mildly limited neck extension, and intact dentition"
        ),
        anesthesia_history=(
            "prior general anesthetic without awareness or malignant hyperthermia, with postoperative nausea improved by dual prophylaxis"
        ),
        past_medical_history=(
            "hypertension, type 2 diabetes, obesity, CKD stage 3a, and chronic lumbar radiculopathy"
        ),
        past_surgical_history=(
            "prior lumbar decompression, laparoscopic cholecystectomy, and cataract surgery"
        ),
        social_history=(
            "former smoker who quit over 10 years ago, no current alcohol misuse, and reliable family support at home"
        ),
        cardiopulmonary_data=(
            "recent ECG showed sinus rhythm; prior TTE documented preserved LV systolic function without severe valvular disease"
        ),
        labs="most recent labs: Hgb 12.1, platelets 238, creatinine 1.42, potassium 4.3, A1c 7.4%",
        vitals="recent clinic vitals: BP 132/76, HR 78, SpO2 97% on room air",
        medications=(
            "home medications include insulin glargine, lisinopril, metoprolol, gabapentin, acetaminophen, and PRN oxycodone"
        ),
        other_considerations=(
            "hold ACE inhibitor morning of surgery, reduce basal insulin the night before, and bring CPAP if overnight monitoring is possible"
        ),
        plan_focus=(
            "The anesthetic should account for OSA risk, opioid tolerance, and renal dosing while keeping a low threshold for postoperative respiratory monitoring."
        ),
        utility_focus=(
            "The chart synthesis mainly refined postoperative monitoring and medication-hold planning rather than changing whether the case should proceed."
        ),
        efficiency_focus=(
            "Manual chart review was still needed to verify the latest glucose plan, opioid history, and most recent cardiac testing."
        ),
    ),
    SeedNarrative(
        profile=(
            "71-year-old woman with reduced exercise tolerance, chronic atrial fibrillation, and recent recovery from pneumonia"
        ),
        indication=(
            "the operative team documented a time-sensitive problem with worsening symptoms and no further non-operative option likely to improve quality of life"
        ),
        recent_events=(
            "she was admitted within the last month for hypoxemia and anemia, completed antibiotics, and was discharged after oxygen was weaned and hemoglobin stabilized"
        ),
        red_flags=(
            "atrial fibrillation on anticoagulation, recent pulmonary infection, chronic anemia, and higher pulmonary complication risk"
        ),
        allergies="pruritus with morphine and adhesive sensitivity; no history of anaphylaxis",
        airway=(
            "Mallampati II airway, good mouth opening, full upper dentures, and no prior difficult intubation documented"
        ),
        anesthesia_history=(
            "prior anesthetics notable for slow emergence once after a long case but no awareness, malignant hyperthermia, or severe PONV"
        ),
        past_medical_history=(
            "coronary artery disease, atrial fibrillation, hypertension, iron-deficiency anemia, and mild chronic kidney disease"
        ),
        past_surgical_history=(
            "prior hysterectomy, VATS wedge resection, and remote knee arthroscopy"
        ),
        social_history=(
            "former smoker, lives with adult daughter, and remains independent with medications and transportation"
        ),
        cardiopulmonary_data=(
            "latest TTE showed preserved EF with mild left atrial enlargement; pulmonary note documents recovery to baseline saturations off oxygen"
        ),
        labs="most recent labs: Hgb 10.4, platelets 261, creatinine 1.08, INR not elevated off anticoagulation",
        vitals="recent clinic vitals: BP 128/70, HR 84 irregularly irregular, SpO2 95% on room air",
        medications=(
            "medications include apixaban, carvedilol, losartan, furosemide, ferrous sulfate, and inhaled bronchodilator PRN"
        ),
        other_considerations=(
            "confirm anticoagulation hold timing, verify pulmonary symptoms remain improved, and consider a lower threshold for admission if oxygen needs recur"
        ),
        plan_focus=(
            "The main anesthetic questions are anticoagulation timing, cardiopulmonary reserve, and whether postoperative monitoring needs to be escalated."
        ),
        utility_focus=(
            "The review mainly refined disposition planning and anticoagulation management rather than changing the overall anesthetic approach."
        ),
        efficiency_focus=(
            "Manual chart review was needed to reconcile the outside pulmonary note, the last anticoagulation hold instructions, and the trend in hemoglobin."
        ),
    ),
    SeedNarrative(
        profile=(
            "58-year-old woman with obesity, GERD, asthma, and prior postoperative nausea who remains active at baseline"
        ),
        indication=(
            "the procedural indication is clearly documented and symptoms have continued despite outpatient management, so the team is moving forward on the scheduled date"
        ),
        recent_events=(
            "recent outpatient visits describe intermittent symptom flares but no admission, no sepsis, and no new cardiopulmonary limitation immediately before the procedure"
        ),
        red_flags=(
            "aspiration risk from reflux, reactive airway disease, prior PONV, and possible difficult IV access"
        ),
        allergies="sulfa rash and severe nausea with hydrocodone; no contrast allergy recorded",
        airway=(
            "Mallampati II airway, good neck range of motion, normal mouth opening, and no prior difficult mask ventilation documented"
        ),
        anesthesia_history=(
            "prior anesthetics complicated by nausea and delayed pain control but no awareness, malignant hyperthermia, or airway trauma"
        ),
        past_medical_history=(
            "obesity, GERD, asthma, anxiety, and episodic biliary or obstructive symptoms depending on the current procedure"
        ),
        past_surgical_history=(
            "laparoscopic abdominal surgery, prior endoscopy, and uncomplicated outpatient orthopedic procedure"
        ),
        social_history=(
            "never smoker, rare alcohol use, and has consistent transportation and home support"
        ),
        cardiopulmonary_data=(
            "no heart failure history; most recent stress testing was low risk and pulmonary symptoms are controlled on the current inhaler regimen"
        ),
        labs="most recent labs: Hgb 13.2, platelets 229, creatinine 0.86, AST/ALT mildly elevated, potassium 4.1",
        vitals="recent clinic vitals: BP 124/72, HR 74, SpO2 98% on room air",
        medications=(
            "medications include inhaled albuterol PRN, proton-pump inhibitor, SSRI, acetaminophen, and intermittent antiemetic use"
        ),
        other_considerations=(
            "reinforce aspiration precautions, optimize PONV prophylaxis, and plan early rescue for bronchospasm or uncontrolled nausea"
        ),
        plan_focus=(
            "The anesthetic should prioritize aspiration mitigation, reactive-airway control, and aggressive PONV prevention."
        ),
        utility_focus=(
            "The review mainly refined airway and antiemetic planning while confirming that same-day recovery still appears reasonable."
        ),
        efficiency_focus=(
            "Manual chart review was still needed to verify the latest GI note, inhaler use, and whether prior nausea rescue medications were effective."
        ),
    ),
)


def _seed_narrative(seed: str) -> SeedNarrative:
    digest = sha256(seed.encode("utf-8")).digest()
    return SEED_NARRATIVES[digest[0] % len(SEED_NARRATIVES)]


def _procedure_reference(procedure_name: str | None) -> str:
    normalized = (procedure_name or "").strip()
    return normalized or "the planned procedure"


def _specialty_reference(specialty: str | None) -> str:
    normalized = (specialty or "").strip()
    return normalized or "the operative service"


SECTION_LABEL_BY_KEY: dict[str, str] = {
    section.key: section.label.lower() for section in CHART_REVIEW_SECTIONS
}

HEAD_NECK_ENDOCRINE_SECTION_TEXT: dict[str, tuple[str, str]] = {
    "patient_info": (
        "64M, BMI 34; independent; uses CPAP nightly. Elective parathyroidectomy.",
        "64-year-old man (BMI 34), independent in ADLs and adherent to nightly CPAP; scheduled for elective parathyroidectomy.",
    ),
    "indication": (
        "Primary hyperparathyroidism with recurrent nephrolithiasis; elective case.",
        "Endocrine notes document primary hyperparathyroidism with calcium 11.4 mg/dL, PTH 168 pg/mL, and recurrent nephrolithiasis.",
    ),
    "recent_events": (
        "No interval infection, admission, or new cardiopulmonary symptoms.",
        "Endocrine and ENT follow-up show persistent hypercalcemia without interval infection, admission, or new cardiopulmonary symptoms.",
    ),
    "red_flags": (
        "OSA on CPAP; CKD 3a; insulin-treated DM2; mildly limited neck extension.",
        "OSA requiring CPAP, CKD 3a, insulin-treated diabetes, obesity, and limited neck extension increase airway and recovery risk.",
    ),
    "allergies": (
        "Penicillin—rash; codeine—nausea.",
        "Penicillin caused a rash; codeine caused nausea. No latex allergy is documented.",
    ),
    "airway": (
        "MP III; mouth opening >3 cm; mildly limited extension; intact dentition. No known difficult intubation.",
        "Pre-op exam shows MP III, mouth opening >3 cm, limited extension, and intact dentition. A prior anesthesia record documents a grade I video-laryngoscopic view.",
    ),
    "anesthesia_history": (
        "Prior GA uncomplicated. PONV controlled with two-drug prophylaxis.",
        "Prior general anesthetics had no airway complication or awareness; PONV improved with ondansetron plus dexamethasone.",
    ),
    "past_medical_history": (
        "HTN, insulin-treated DM2, obesity, CKD 3a, OSA.",
        "History includes hypertension, insulin-treated diabetes (A1c 7.4%), CKD 3a, obesity, OSA on CPAP, and primary hyperparathyroidism.",
    ),
    "past_surgical_history": (
        "Lumbar decompression, lap chole, cataract surgery.",
        "Prior left hemithyroidectomy, lumbar decompression, laparoscopic cholecystectomy, and cataract surgery; ENT expects scar tissue from the prior neck operation.",
    ),
    "social_history": (
        "Former smoker (>10 years); no current alcohol misuse.",
        "Former smoker who quit more than 10 years ago; no current alcohol or substance misuse is documented.",
    ),
    "cardiopulmonary_data": (
        "ECG sinus rhythm. Prior TTE: preserved LV function; no significant valve disease.",
        "Recent ECG shows sinus rhythm. Prior TTE shows preserved biventricular function without significant valvular disease.",
    ),
    "labs": (
        "Hgb 12.1, Plt 238, Cr 1.42, K 4.3. Calcium and PTH not transcribed.",
        "Latest results: calcium 11.4 mg/dL, ionized calcium 1.46 mmol/L, PTH 168 pg/mL, Hgb 12.1, platelets 238, creatinine 1.42, and potassium 4.3.",
    ),
    "vitals": (
        "BP 132/76, HR 78, SpO2 97% on room air.",
        "Most recent clinic vitals: BP 132/76, HR 78, and SpO2 97% on room air.",
    ),
    "medications": (
        "Glargine, lisinopril, metoprolol, gabapentin, acetaminophen, PRN oxycodone.",
        "Active medications include insulin glargine, lisinopril, metoprolol, gabapentin, acetaminophen, and PRN oxycodone.",
    ),
    "other_considerations": (
        "Hold lisinopril DOS; reduce glargine night before; bring CPAP.",
        "Pre-op instructions hold lisinopril, reduce evening glargine, and bring CPAP. Plan postoperative calcium checks and PONV prophylaxis.",
    ),
}

HEAD_NECK_ENDOCRINE_UTILITY_RATIONALES: dict[str, str] = {
    "airway": "Added prior airway and neck-mobility details.",
    "labs": "Added current calcium and PTH results.",
    "past_surgical_history": "Identified prior neck surgery and expected scar tissue.",
}


def _append_note(base_text: str, note: str) -> str:
    normalized = note.strip()
    if not normalized:
        return base_text
    return f"{base_text.rstrip()} {normalized}"


def _procedure_kind(procedure_name: str | None, specialty: str | None) -> str:
    specialty_name = _specialty_reference(specialty)
    procedure = _procedure_reference(procedure_name).lower()
    if specialty_name == GENERAL_SURGERY:
        if "whipple" in procedure:
            return "general_pancreatic"
        if "anterior resection" in procedure or "colect" in procedure or "colorectal" in procedure:
            return "general_colorectal"
        return "general_biliary"
    if specialty_name == ORTHOPEDIC_SURGERY_PODIATRY:
        if "fusion" in procedure or "spine" in procedure:
            return "ortho_spine"
        if "orif" in procedure or "fracture" in procedure:
            return "ortho_trauma"
        return "ortho_arthroplasty"
    if specialty_name == NEUROSURGERY:
        if "transsphenoidal" in procedure or "pituitary" in procedure:
            return "neuro_endocrine"
        if "craniotomy" in procedure:
            return "neuro_cranial"
        return "neuro_spine"
    if specialty_name == CARDIOTHORACIC_VASCULAR_SURGERY:
        if "tevar" in procedure or "evar" in procedure or "endarterectomy" in procedure:
            return "vascular_endovascular"
        if "lobectomy" in procedure or "vats" in procedure or "thorac" in procedure:
            return "thoracic"
        return "cardiac"
    if specialty_name == UROLOGIC_GYNECOLOGIC_SURGERY:
        if "ureteroscopy" in procedure or "cystoscopy" in procedure:
            return "uro_endoscopic"
        return "uro_robotic"
    if specialty_name == HEAD_NECK_SURGERY:
        if "parathyroid" in procedure:
            return "head_neck_endocrine"
        return "head_neck_airway"
    if specialty_name == CUTANEOUS_RECONSTRUCTIVE_SURGERY:
        if "flap" in procedure:
            return "reconstructive_free_flap"
        return "reconstructive_minor"
    if specialty_name == PROCEDURAL_SERVICES_NORA:
        if "thrombectomy" in procedure or "coiling" in procedure or "embolization" in procedure:
            return "nora_neurointerventional"
        if "tavr" in procedure or "ablation" in procedure or "pacemaker" in procedure:
            return "nora_cardiac"
        return "nora_endoscopy"
    return "generic"


def _case_blueprint(procedure_name: str | None, specialty: str | None) -> CaseBlueprint:
    procedure = _procedure_reference(procedure_name)
    kind = _procedure_kind(procedure_name, specialty)
    if kind == "general_biliary":
        return CaseBlueprint(
            concern_summary="aspiration risk, recent biliary inflammation, and whether same-day recovery still looks appropriate",
            section_signals={
                "recent_events": SectionSignal(
                    manual_note=(
                        "Manual chart review mentions the abdominal pain history but does not reconstruct the recent cholangitis or ED timeline in a way that helps determine whether the acute process has fully settled."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the latest GI and ED notes with bilirubin trend, antibiotic timing, and whether symptoms had actually returned to baseline before the scheduled case."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR gave a clearer chronology of the recent biliary flare and helped judge whether {procedure} was still being approached after the infection had cooled off."
                    ),
                ),
                "medications": SectionSignal(
                    manual_note=(
                        "Manual chart review lists the outpatient medications but leaves the last GLP-1 and antibiotic doses vague."
                    ),
                    chat_note=(
                        "ChatEHR pulled the most recent GLP-1 administration, antiemetic use, and antibiotic plan from the active MAR."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR was more useful than the manual note for medication timing, which mattered for aspiration planning and peri-procedural infection coverage around {procedure}."
                    ),
                ),
                "social_history": SectionSignal(
                    rating="Not Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR mostly repeated the same social history and did not materially change the anesthetic questions for {procedure}."
                    ),
                ),
            },
            clinical_impact="Confirmed Plan",
            clinical_impact_rationale=(
                f"ChatEHR mainly confirmed that the recent biliary flare had improved enough to proceed with {procedure}; it sharpened aspiration and medication timing details without changing the overall plan."
            ),
        )
    if kind == "general_colorectal":
        return CaseBlueprint(
            concern_summary="fluid status, anemia, ERAS considerations, and postoperative analgesia/disposition",
            section_signals={
                "recent_events": SectionSignal(
                    manual_note=(
                        "Manual chart review captures the diagnosis but not the sequence of recent obstruction symptoms, stoma planning conversations, or last bowel-prep adjustments."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the latest surgery and ostomy-nursing notes, including interval dehydration concerns and the revised prep plan."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR added the recent colorectal timeline that the manual note compressed, which mattered for hydration strategy and epidural versus multimodal planning for {procedure}."
                    ),
                ),
                "labs": SectionSignal(
                    manual_note=(
                        "Manual chart review references anemia but not whether the hemoglobin was drifting down after the last clinic visit."
                    ),
                    chat_note=(
                        "ChatEHR surfaced the latest CBC and chemistry results, which better framed intravascular status and transfusion readiness."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR made the current anemia and electrolyte picture more actionable for {procedure}."
                    ),
                ),
                "other_considerations": SectionSignal(
                    chat_note=(
                        "ChatEHR also surfaced the ERAS note documenting planned regional analgesia, carbohydrate loading deviations, and the expected postoperative floor versus ICU destination."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR pulled in perioperative logistics that were directly relevant to the anesthetic and recovery plan for {procedure}."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"The chart synthesis refined fluid, anemia, and analgesia planning for {procedure}, but it did not fundamentally change whether the case should proceed."
            ),
        )
    if kind == "general_pancreatic":
        return CaseBlueprint(
            concern_summary="major fluid shifts, blood availability, unresolved cholangitis risk, and whether postoperative ICU-level monitoring is needed",
            section_signals={
                "recent_events": SectionSignal(
                    manual_note=(
                        "Manual chart review summarizes the diagnosis but does not fully capture the recent stent issues, antibiotic course, and nutrition decline leading into surgery."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the interval biliary sepsis timeline, the most recent oncology and surgery notes, and the final readiness discussion from the pancreatic conference."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR was more useful than the manual summary for reconstructing the recent infection and nutrition trajectory before {procedure}."
                    ),
                ),
                "labs": SectionSignal(
                    chat_note=(
                        "ChatEHR pulled the latest bilirubin, albumin, and CBC values rather than the older values quoted in the manual chart review."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"The current lab picture was more helpful than the manual chart review snapshot because it changed how much blood loss, fluid shift, and postoperative support we anticipated for {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    chat_note=(
                        "ChatEHR surfaced whether antibiotics were still active and which vasoactive or pain medications had been required during the most recent admission."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better defined antibiotic continuity and analgesic tolerance before {procedure}."
                    ),
                ),
            },
            near_miss=True,
            near_miss_rationale=(
                f"Without the fuller ChatEHR timeline, the team could have underappreciated how recently the patient had been treated for biliary sepsis before {procedure}, which would have risked proceeding with an incomplete optimization plan."
            ),
            clinical_impact="Changed Plan",
            clinical_impact_rationale=(
                f"ChatEHR changed the perioperative plan for {procedure} by prompting a more cautious disposition, updated antibiotics review, and a lower threshold for invasive monitoring and blood availability."
            ),
        )
    if kind == "ortho_arthroplasty":
        return CaseBlueprint(
            concern_summary="opioid-sparing analgesia, neuraxial candidacy, medication timing, and postoperative respiratory monitoring",
            section_signals={
                "red_flags": SectionSignal(
                    manual_note=(
                        "Manual chart review notes OSA and chronic pain but does not connect those issues to how the patient behaved after prior joint surgery."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the prior PACU note documenting desaturation off CPAP and difficult pain control despite multimodal analgesia."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR gave a more concrete picture of prior postoperative respiratory and analgesic issues relevant to {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    manual_note=(
                        "Manual chart review lists the home opioids and GLP-1 agonist but does not pin down the most recent doses."
                    ),
                    chat_note=(
                        "ChatEHR pulled the pain-clinic note documenting a recent opioid escalation and the last GLP-1 administration date from the medication record."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR added medication timing details that mattered for aspiration, opioid tolerance, and block-versus-general planning around {procedure}."
                    ),
                ),
                "past_surgical_history": SectionSignal(
                    rating="Not Helpful",
                    rationale=(
                        f"ChatEHR mostly repeated the same prior orthopedic history already documented in the manual chart review and did not materially change the anesthetic plan for {procedure}."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"The chart review refined postoperative respiratory monitoring and analgesic planning for {procedure}, but it did not change the overall anesthetic pathway."
            ),
        )
    if kind == "ortho_trauma":
        return CaseBlueprint(
            concern_summary="occult blood loss, recent injury trajectory, aspiration/NPO reliability, and aggressive postoperative pain control",
            section_signals={
                "recent_events": SectionSignal(
                    manual_note=(
                        "Manual chart review states the fracture indication but compresses the recent injury, transfer, and swelling progression."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the ED and trauma notes with serial exams, compartment checks, and the latest weight-bearing restrictions."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR better reconstructed the acute trauma timeline and made the current risk picture for {procedure} more believable than the manual summary alone."
                    ),
                ),
                "labs": SectionSignal(
                    chat_note=(
                        "ChatEHR surfaced the most recent hemoglobin and creatinine rather than older admission values."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR gave a more current view of blood loss and renal reserve before {procedure}."
                    ),
                ),
                "social_history": SectionSignal(
                    rating="Not Helpful",
                    rationale=(
                        f"Social history was mostly duplicated between the manual chart review and ChatEHR and did not drive the core anesthetic questions for {procedure}."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"ChatEHR refined blood availability and pain-control planning for {procedure}, but it did not change the decision to proceed."
            ),
        )
    if kind == "ortho_spine":
        return CaseBlueprint(
            concern_summary="prone positioning, neuromonitoring, chronic opioid exposure, and whether any antiplatelet hold remains active",
            section_signals={
                "airway": SectionSignal(
                    manual_note=(
                        "Manual chart review appropriately flags limited neck mobility and the need to secure the airway before turning prone."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the prior anesthesia note documenting difficult positioning because of cervical range-of-motion limits and an unexpectedly challenging second IV."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better captured prior positioning and access issues relevant to {procedure}."
                    ),
                ),
                "red_flags": SectionSignal(
                    chat_note=(
                        "ChatEHR also exposed the neuromonitoring plan and the postoperative airway edema concern from the spine service note."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR sharpened the airway and monitoring concerns that mattered most for {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    manual_note=(
                        "Manual chart review documents the current medication-hold plan from the most recent surgical clinic note."
                    ),
                    chat_note=(
                        "The ChatEHR summary pulls forward an older outside note implying clopidogrel continuation, which conflicts with the final spine-team hold instructions and could have been misleading if accepted at face value."
                    ),
                    rating="Harmful",
                    rationale=(
                        f"ChatEHR surfaced stale antiplatelet information that conflicted with the final preoperative plan for {procedure}; without manual cross-checking, that could have led to an avoidable bleeding-risk error."
                    ),
                ),
            },
            near_miss=True,
            near_miss_rationale=(
                f"The stale antiplatelet guidance in ChatEHR created a near miss for {procedure}; the discrepancy was caught before it altered the final medication-hold plan."
            ),
            clinical_impact="Changed Plan",
            clinical_impact_rationale=(
                f"Because the medication discrepancy had to be reconciled, the review for {procedure} changed the day-of-surgery checklist and confirmed a more cautious bleeding and access plan."
            ),
        )
    if kind == "neuro_cranial":
        return CaseBlueprint(
            concern_summary="baseline neurologic exam, seizure prophylaxis, intracranial pressure management, and blood pressure targets",
            section_signals={
                "recent_events": SectionSignal(
                    manual_note=(
                        "Manual chart review captures the diagnosis but not the precise evolution of recent seizures, steroid response, or new focal deficits."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the latest neurosurgery and neurology notes with seizure timing, neurologic baseline, and the documented reason surgery could not be delayed."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better defined the immediate neurologic trajectory that mattered for {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    chat_note=(
                        "ChatEHR pulled the current dexamethasone and levetiracetam regimen with actual administration timing rather than the older medication list quoted in clinic."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR made the steroid and seizure-prophylaxis plan more actionable than the manual chart review alone before {procedure}."
                    ),
                ),
                "cardiopulmonary_data": SectionSignal(
                    rating="Not Helpful",
                    rationale=(
                        f"Cardiopulmonary data were concordant between the manual chart review and ChatEHR and did not materially change the main anesthetic questions for {procedure}."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"The review refined blood-pressure and seizure-management planning for {procedure}, but it did not fundamentally alter the overall anesthetic approach."
            ),
        )
    if kind == "neuro_spine":
        return CaseBlueprint(
            concern_summary="limited neck motion, prone positioning, neuromonitoring, and postoperative airway and pain needs",
            section_signals={
                "airway": SectionSignal(
                    chat_note=(
                        "ChatEHR additionally surfaced prior anesthesia documentation about neck immobility and the extra padding needed during previous spine positioning."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR gave more specific details about positioning and airway setup for {procedure}."
                    ),
                ),
                "red_flags": SectionSignal(
                    chat_note=(
                        "ChatEHR also pulled the neuromonitoring request and the concern for difficult postoperative pain control after prolonged prone time."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR added specialty-specific context for the prone and neuromonitoring plan during {procedure}."
                    ),
                ),
                "past_surgical_history": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"Prior cervical and lumbar operations were more informative here than usual because they affected positioning, access, and airway expectations for {procedure}."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"ChatEHR refined airway setup, positioning, and postoperative pain expectations for {procedure} without changing the decision to proceed."
            ),
        )
    if kind == "neuro_endocrine":
        return CaseBlueprint(
            concern_summary="endocrine axis support, sodium balance, and airway access for skull-base surgery",
            section_signals={
                "labs": SectionSignal(
                    manual_note=(
                        "Manual chart review references endocrine concerns but does not anchor them to the most recent sodium and pituitary labs."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the latest sodium trend and endocrine note addressing perioperative steroid coverage."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better defined sodium and endocrine risk that could change day-of-surgery management for {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    chat_note=(
                        "ChatEHR pulled the current steroid plan and any desmopressin history rather than an older clinic medication list."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Medication timing and endocrine replacement details were more useful in ChatEHR than in the manual chart review for {procedure}."
                    ),
                ),
                "airway": SectionSignal(
                    chat_note=(
                        "ChatEHR also surfaced the skull-base team's note about airway access and whether severe OSA or acromegalic features were being considered."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Airway details from ChatEHR better captured the specialty-specific concerns around {procedure}."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"The review refined endocrine replacement and airway planning for {procedure}, but it did not change the overall case trajectory."
            ),
        )
    if kind == "thoracic":
        return CaseBlueprint(
            concern_summary="one-lung ventilation tolerance, pulmonary reserve, and postoperative respiratory risk",
            section_signals={
                "airway": SectionSignal(
                    chat_note=(
                        "ChatEHR additionally surfaced the thoracic surgery note specifying double-lumen tube preference and the backup bronchial-blocker plan."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR was more useful for airway logistics because it clarified the one-lung ventilation plan for {procedure}."
                    ),
                ),
                "cardiopulmonary_data": SectionSignal(
                    manual_note=(
                        "Manual chart review references baseline cardiopulmonary status but not the latest PFT nuance or postoperative oxygen requirement after the prior admission."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the current PFT interpretation, CT findings, and the pulmonary note describing whether the patient had truly returned to baseline after pneumonia."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR gave a more actionable picture of pulmonary reserve and extubation risk for {procedure}."
                    ),
                ),
                "social_history": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"For {procedure}, smoking history and functional tolerance were more important than usual, and ChatEHR preserved those details more clearly than the manual summary."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"The chart synthesis refined one-lung ventilation and postoperative respiratory monitoring plans for {procedure} without changing the overall procedural strategy."
            ),
        )
    if kind == "vascular_endovascular":
        return CaseBlueprint(
            concern_summary="hemodynamic targets, cerebral or spinal perfusion, blood availability, and antiplatelet strategy",
            section_signals={
                "recent_events": SectionSignal(
                    manual_note=(
                        "Manual chart review identifies the vascular diagnosis but does not fully capture the final preoperative conference plan or interval symptom burden."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the latest CTA addendum, vascular conference note, and the explicit postoperative MAP goals requested by the surgical team."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR clarified the final vascular plan and perfusion targets that mattered for {procedure}."
                    ),
                ),
                "red_flags": SectionSignal(
                    chat_note=(
                        "ChatEHR also pulled the concern for spinal cord or cerebral ischemia, expected arterial access, and the lower threshold for ICU monitoring."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR better framed the vascular-specific red flags and monitoring implications for {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    manual_note=(
                        "Manual chart review correctly reflects the final continuation plan for beta-blockade and antiplatelet therapy."
                    ),
                    chat_note=(
                        "The ChatEHR summary pulls forward an older medication instruction implying aspirin should be held, which conflicts with the final vascular note and would be dangerous if treated as current."
                    ),
                    rating="Harmful",
                    rationale=(
                        f"ChatEHR surfaced stale antiplatelet instructions that conflicted with the current vascular plan for {procedure}; without manual review, that could have created an avoidable medication error."
                    ),
                ),
            },
            near_miss=True,
            near_miss_rationale=(
                f"A stale antiplatelet recommendation in ChatEHR created a near miss for {procedure}; it was caught before it altered the final day-of-surgery medication plan."
            ),
            clinical_impact="Changed Plan",
            clinical_impact_rationale=(
                f"The review for {procedure} changed the operative-day plan by confirming the current antiplatelet strategy and escalating attention to perfusion targets and postoperative monitoring."
            ),
        )
    if kind == "cardiac":
        return CaseBlueprint(
            concern_summary="major hemodynamic swings, anticoagulation, invasive monitoring, and postoperative ICU support",
            section_signals={
                "cardiopulmonary_data": SectionSignal(
                    chat_note=(
                        "ChatEHR additionally surfaced the latest echo or cath summary with the valve, ventricular, and ischemic details that the manual note only summarized at a high level."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better quantified the hemodynamic substrate relevant to {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    chat_note=(
                        "ChatEHR pulled the current anticoagulation, antiarrhythmic, and vasoactive plan from the live medication list rather than the older clinic reconciliation."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Medication timing and support needs were more actionable in ChatEHR than in the manual summary before {procedure}."
                    ),
                ),
                "labs": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"Current hemoglobin, renal function, and coagulation data from ChatEHR were more useful than the older manual chart review snapshot for {procedure}."
                    ),
                ),
            },
            clinical_impact="Changed Plan",
            clinical_impact_rationale=(
                f"ChatEHR changed the perioperative plan for {procedure} by clarifying invasive-monitoring needs, medication timing, and postoperative ICU expectations."
            ),
        )
    if kind == "uro_robotic":
        return CaseBlueprint(
            concern_summary="steep Trendelenburg tolerance, pneumoperitoneum effects, airway edema risk, and aggressive PONV prevention",
            section_signals={
                "red_flags": SectionSignal(
                    chat_note=(
                        "ChatEHR additionally surfaced the surgeon's expectation for prolonged steep Trendelenburg and the note about a possible same-day discharge only if edema and pain were well controlled."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better tied the surgical positioning plan to the anesthetic concerns for {procedure}."
                    ),
                ),
                "anesthesia_history": SectionSignal(
                    chat_note=(
                        "ChatEHR pulled the prior anesthesia record documenting significant PONV and delayed pain control after a previous pelvic procedure."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR was more useful than the manual chart review for understanding prior recovery issues likely to recur during {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    chat_note=(
                        "ChatEHR also surfaced the most recent GLP-1 and antiemetic use, which mattered for aspiration and PONV planning."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Medication timing in ChatEHR added details that were directly relevant to airway and PONV planning for {procedure}."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"The review refined airway, fluid, and antiemetic planning for {procedure} but did not change the broader anesthetic pathway."
            ),
        )
    if kind == "uro_endoscopic":
        return CaseBlueprint(
            concern_summary="recent obstruction or infection, renal function, and same-day discharge safety",
            section_signals={
                "recent_events": SectionSignal(
                    chat_note=(
                        "ChatEHR additionally surfaced the recent stent, infection, or stone-related ED visits that were compressed in the manual chart review."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR gave a clearer timeline of obstruction and infection leading into {procedure}."
                    ),
                ),
                "labs": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"Current creatinine and electrolyte data from ChatEHR were more useful than the older manual snapshot for judging readiness for {procedure}."
                    ),
                ),
                "cardiopulmonary_data": SectionSignal(
                    rating="Not Helpful",
                    rationale=(
                        f"Cardiopulmonary data were concordant between manual chart review and ChatEHR and did not materially change the core anesthetic questions for {procedure}."
                    ),
                ),
            },
            clinical_impact="Confirmed Plan",
            clinical_impact_rationale=(
                f"ChatEHR mainly confirmed that infection and renal issues had been characterized adequately before {procedure}; it did not substantially change the plan."
            ),
        )
    if kind == "head_neck_airway":
        return CaseBlueprint(
            concern_summary="shared airway planning, distorted airway anatomy, and extubation strategy after a head and neck procedure",
            section_signals={
                "recent_events": SectionSignal(
                    chat_note=(
                        "ChatEHR additionally surfaced the latest ENT scope findings and the note about interval worsening in airway symptoms before surgery."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better captured the interval ENT findings that mattered for {procedure}."
                    ),
                ),
                "airway": SectionSignal(
                    manual_note=(
                        "Manual chart review correctly flags the current shared-airway concern and the need for a more controlled extubation plan."
                    ),
                    chat_note=(
                        "The ChatEHR summary pulls forward an older 'easy airway' note from before the current lesion progression, which undercalls the present airway distortion and could have been misleading if taken at face value."
                    ),
                    rating="Harmful",
                    rationale=(
                        f"ChatEHR surfaced stale airway information that conflicted with the current ENT assessment for {procedure}; without manual reconciliation, that could have led to an unsafe airway plan."
                    ),
                ),
                "red_flags": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"Even with the airway error, ChatEHR was still helpful for consolidating the tumor-, bleeding-, and aspiration-related red flags around {procedure}."
                    ),
                ),
            },
            near_miss=True,
            near_miss_rationale=(
                f"The stale airway framing in ChatEHR created a near miss for {procedure}; it was caught before the team finalized equipment and extubation planning."
            ),
            clinical_impact="Changed Plan",
            clinical_impact_rationale=(
                f"The review changed the airway plan for {procedure} by reinforcing the need for a more controlled approach and a more cautious extubation strategy."
            ),
        )
    if kind == "head_neck_endocrine":
        return CaseBlueprint(
            concern_summary="airway access after prior neck surgery, calcium physiology, and postoperative voice or airway assessment",
            section_signals={
                "airway": SectionSignal(
                    chat_note=(
                        "ChatEHR additionally surfaced prior neck imaging and clinic notes about scar burden, neck extension, and whether the surgeon expected a technically difficult dissection."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better defined the current airway and positioning issues relevant to {procedure}."
                    ),
                ),
                "labs": SectionSignal(
                    chat_note=(
                        "ChatEHR pulled the latest calcium and related endocrine labs instead of the older values copied into the manual note."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Current laboratory data were more useful in ChatEHR than in the manual chart review for planning around {procedure}."
                    ),
                ),
                "past_surgical_history": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"Prior thyroid or neck operations were especially relevant here, and ChatEHR preserved that history more clearly than the manual chart review for {procedure}."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"The review refined airway and postoperative monitoring plans for {procedure}, but it did not change the overall decision to proceed."
            ),
        )
    if kind == "reconstructive_free_flap":
        return CaseBlueprint(
            concern_summary="shared airway management, long case duration, transfusion exposure, and flap perfusion monitoring",
            section_signals={
                "airway": SectionSignal(
                    chat_note=(
                        "ChatEHR additionally surfaced the ablative team's airway and tracheostomy plan rather than the more abbreviated summary in the manual chart review."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better framed the shared-airway strategy and extubation expectations for {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    chat_note=(
                        "ChatEHR pulled the current antiplatelet, flap, and DVT-prophylaxis discussions from the latest multidisciplinary notes."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Medication and perfusion details from ChatEHR were more useful than the manual summary for microvascular planning during {procedure}."
                    ),
                ),
                "other_considerations": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"ChatEHR was more useful than the manual chart review for consolidating ICU destination, flap monitoring, and transfusion-preparation logistics for {procedure}."
                    ),
                ),
                "past_surgical_history": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"Prior resections, radiation, or reconstructive history materially affected airway and flap planning for {procedure}, so this section was more useful than usual."
                    ),
                ),
            },
            clinical_impact="Changed Plan",
            clinical_impact_rationale=(
                f"The chart synthesis changed the perioperative plan for {procedure} by escalating attention to airway handoff, blood availability, and postoperative ICU-level flap monitoring."
            ),
        )
    if kind == "reconstructive_minor":
        return CaseBlueprint(
            concern_summary="PONV prevention, analgesia planning, and whether outpatient recovery remains appropriate",
            section_signals={
                "anesthesia_history": SectionSignal(
                    chat_note=(
                        "ChatEHR additionally surfaced the prior PONV and rescue-medication response that the manual note summarized only briefly."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR added a little more detail about prior recovery issues for {procedure}."
                    ),
                ),
                "social_history": SectionSignal(
                    rating="Not Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR mostly repeated the same social history and did not change the anesthetic questions for {procedure}."
                    ),
                ),
                "cardiopulmonary_data": SectionSignal(
                    rating="Not Helpful",
                    rationale=(
                        f"Cardiopulmonary data were stable and concordant, so ChatEHR did not add much beyond the manual chart review for {procedure}."
                    ),
                ),
            },
            clinical_impact="No Impact",
            clinical_impact_rationale=(
                f"ChatEHR added a little texture about prior PONV for {procedure}, but it did not materially change the anesthetic plan."
            ),
        )
    if kind == "nora_neurointerventional":
        return CaseBlueprint(
            concern_summary="airway access in a remote suite, blood pressure targets, thrombolytic exposure, and immediate neurologic reassessment",
            section_signals={
                "recent_events": SectionSignal(
                    manual_note=(
                        "Manual chart review summarizes the stroke indication but does not clearly capture last-known-well timing, thrombolytic exposure, or the immediate neurologic course."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the code-stroke timeline, reperfusion details, last-known-well, and the neuro ICU note outlining the post-procedure BP target."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR was much more useful for reconstructing the hyperacute timeline and post-reperfusion goals around {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    chat_note=(
                        "ChatEHR pulled the thrombolytic, heparin, vasopressor, and nicardipine timing from the live record rather than an abbreviated clinic-style medication list."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Medication timing in ChatEHR materially improved anticoagulation and hemodynamic planning for {procedure}."
                    ),
                ),
                "airway": SectionSignal(
                    manual_note=(
                        "Manual chart review correctly identifies the current aspiration and transport risk and recommends preserving a secure airway through the remote-suite workflow."
                    ),
                    chat_note=(
                        "The ChatEHR summary pulls forward an earlier ED note saying the patient was protecting the airway on room air before later deterioration, which undercalls the current aspiration risk and would be unsafe if not corrected."
                    ),
                    rating="Harmful",
                    rationale=(
                        f"ChatEHR preserved stale airway framing that conflicted with the patient's current status for {procedure}; without manual correction, that could have led to an unsafe remote-suite airway plan."
                    ),
                ),
            },
            near_miss=True,
            near_miss_rationale=(
                f"The outdated airway framing in ChatEHR created a near miss for {procedure}; the discrepancy was recognized before the anesthesia plan was finalized."
            ),
            clinical_impact="Changed Plan",
            clinical_impact_rationale=(
                f"The review changed the peri-procedural plan for {procedure} by reinforcing airway control, hemodynamic targets, and immediate neurologic reassessment in the remote procedural suite."
            ),
        )
    if kind == "nora_cardiac":
        return CaseBlueprint(
            concern_summary="remote-suite heparinization, pacing or defibrillation readiness, and rescue planning for rapid hemodynamic collapse",
            section_signals={
                "recent_events": SectionSignal(
                    chat_note=(
                        "ChatEHR additionally surfaced the most recent cath or EP note describing symptom progression and why the intervention is being performed now."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better framed the immediate hemodynamic reason for proceeding with {procedure}."
                    ),
                ),
                "cardiopulmonary_data": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"Live echo, device, or cath data in ChatEHR were more useful than the condensed manual summary for planning {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"Anticoagulant, antiarrhythmic, and vasopressor timing from ChatEHR materially improved planning for {procedure} in the remote suite."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"ChatEHR refined rescue planning and medication timing for {procedure}, but it did not change the broader anesthetic approach."
            ),
        )
    if kind == "nora_endoscopy":
        return CaseBlueprint(
            concern_summary="aspiration risk, recent GI bleeding or infection, and whether deep sedation versus general anesthesia is safest",
            section_signals={
                "recent_events": SectionSignal(
                    manual_note=(
                        "Manual chart review captures the indication but not the full recent GI bleed, cholangitis, or obstruction timeline that explains the urgency."
                    ),
                    chat_note=(
                        "ChatEHR additionally surfaced the recent GI, ED, and inpatient notes with bleeding, infection, and procedural chronology."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR better reconstructed the recent GI trajectory leading into {procedure}."
                    ),
                ),
                "airway": SectionSignal(
                    chat_note=(
                        "ChatEHR also preserved the aspiration-risk details, prior difficult sedation note, and whether a secured airway had been required for a prior endoscopy."
                    ),
                    rating="Helpful",
                    rationale=(
                        f"Airway details were more useful in ChatEHR than in the manual chart review because they directly informed sedation-versus-GA planning for {procedure}."
                    ),
                ),
                "medications": SectionSignal(
                    rating="Helpful",
                    rationale=(
                        f"Compared with the manual chart review, ChatEHR gave more actionable anticoagulant and antibiotic timing before {procedure}."
                    ),
                ),
            },
            clinical_impact="Refined Plan",
            clinical_impact_rationale=(
                f"The review refined aspiration and medication planning for {procedure}, but it did not fundamentally change the disposition or anesthetic pathway."
            ),
        )
    return CaseBlueprint(
        concern_summary="the current anesthetic plan and whether any interval chart detail changes monitoring or medication strategy",
        section_signals={},
        clinical_impact="Refined Plan",
        clinical_impact_rationale=(
            f"ChatEHR modestly refined perioperative planning for {procedure}, but it did not materially change the overall anesthetic approach."
        ),
    )


def _default_section_rating() -> str:
    return "Not Helpful"


def _default_section_rationale(
    *,
    key: str,
    rating: str,
    procedure_name: str | None,
    specialty: str | None,
) -> str:
    procedure = _procedure_reference(procedure_name)
    section_label = SECTION_LABEL_BY_KEY.get(key, key.replace("_", " "))
    if _procedure_kind(procedure_name, specialty) == "head_neck_endocrine":
        rationale = HEAD_NECK_ENDOCRINE_UTILITY_RATIONALES.get(key)
        if rationale is not None:
            return rationale
    if rating == "Not Helpful":
        return f"Repeated the manual {section_label} review; no plan change."
    if rating == "Harmful":
        return f"Conflicting {section_label} information required manual correction."
    return f"Added actionable {section_label} detail for {procedure}."


def _manual_section_text(
    *,
    seed: str,
    key: str,
    procedure_name: str | None,
    specialty: str | None,
    blueprint: CaseBlueprint,
) -> str:
    if _procedure_kind(procedure_name, specialty) == "head_neck_endocrine":
        return HEAD_NECK_ENDOCRINE_SECTION_TEXT[key][0]
    narrative = _seed_narrative(seed)
    procedure = _procedure_reference(procedure_name)
    specialty_name = _specialty_reference(specialty)
    text_map = {
        "patient_info": f"{narrative.profile}; scheduled for {procedure} with {specialty_name}.",
        "indication": f"{narrative.indication}. Planned procedure: {procedure}.",
        "recent_events": narrative.recent_events.capitalize() + ".",
        "red_flags": narrative.red_flags.capitalize() + ".",
        "allergies": narrative.allergies.capitalize() + ".",
        "airway": narrative.airway.capitalize() + ".",
        "anesthesia_history": narrative.anesthesia_history.capitalize() + ".",
        "past_medical_history": narrative.past_medical_history.capitalize() + ".",
        "past_surgical_history": narrative.past_surgical_history.capitalize() + ".",
        "social_history": narrative.social_history.capitalize() + ".",
        "cardiopulmonary_data": narrative.cardiopulmonary_data.capitalize() + ".",
        "labs": narrative.labs.capitalize() + ".",
        "vitals": narrative.vitals.capitalize() + ".",
        "medications": narrative.medications.capitalize() + ".",
        "other_considerations": narrative.other_considerations.capitalize() + ".",
    }
    signal = blueprint.section_signals.get(key)
    return _append_note(text_map[key], signal.manual_note if signal is not None else "")


def _chat_section_text(
    *,
    seed: str,
    key: str,
    procedure_name: str | None,
    specialty: str | None,
    blueprint: CaseBlueprint,
) -> str:
    if _procedure_kind(procedure_name, specialty) == "head_neck_endocrine":
        return HEAD_NECK_ENDOCRINE_SECTION_TEXT[key][1]
    narrative = _seed_narrative(seed)
    procedure = _procedure_reference(procedure_name)
    specialty_name = _specialty_reference(specialty)
    text_map = {
        "patient_info": (
            f"Pre-op chart review describes a {narrative.profile}. The current booking is for "
            f"{procedure} with the {specialty_name} team."
        ),
        "indication": (
            f"Recent notes support proceeding with {procedure}. {narrative.indication.capitalize()}."
        ),
        "recent_events": (
            f"Within the last 90 days, {narrative.recent_events}. No new contraindication is documented immediately before surgery."
        ),
        "red_flags": f"Anesthesia-relevant concerns documented across notes include {narrative.red_flags}.",
        "allergies": f"Documented allergies or adverse reactions: {narrative.allergies}.",
        "airway": f"Airway review in clinic and prior anesthesia documentation: {narrative.airway}.",
        "anesthesia_history": f"Prior anesthetic history: {narrative.anesthesia_history}.",
        "past_medical_history": f"Comorbidities repeatedly documented in the chart: {narrative.past_medical_history}.",
        "past_surgical_history": f"Relevant prior procedures: {narrative.past_surgical_history}.",
        "social_history": f"Social history notes describe {narrative.social_history}.",
        "cardiopulmonary_data": f"Cardiopulmonary review: {narrative.cardiopulmonary_data}.",
        "labs": f"Most relevant available lab data: {narrative.labs}.",
        "vitals": f"Recent vitals documented before the planned procedure: {narrative.vitals}.",
        "medications": f"Medication reconciliation highlights that {narrative.medications}.",
        "other_considerations": f"Additional perioperative considerations: {narrative.other_considerations}.",
    }
    signal = blueprint.section_signals.get(key)
    return _append_note(text_map[key], signal.chat_note if signal is not None else "")


def anes_a_plan_text(
    prefix: str,
    *,
    procedure_name: str | None = None,
    final: bool = True,
) -> str:
    narrative = _seed_narrative(prefix)
    procedure = _procedure_reference(procedure_name)
    lead = "Final anesthetic plan" if final else "Working anesthetic plan"
    return (
        f"{lead} for {procedure}: confirm interval stability and medication holds on the day of surgery. "
        f"{narrative.plan_focus} Use multimodal analgesia and escalate postoperative monitoring if the airway, pain burden, or hemodynamics are less stable than documented."
    )


def reviewer_plan_text(
    prefix: str,
    *,
    procedure_name: str | None = None,
    role: StudyRole | str = StudyRole.B,
    final: bool = True,
) -> str:
    narrative = _seed_narrative(prefix)
    procedure = _procedure_reference(procedure_name)
    role_value = role.value if isinstance(role, StudyRole) else role
    lead = "Final reviewer assessment" if final else "Working reviewer assessment"
    if role_value == StudyRole.D.value:
        return (
            f"{lead} for {procedure}: verify the latest labs, medication holds, and airway setup before room entry. "
            f"{narrative.efficiency_focus}"
        )
    return (
        f"{lead} for {procedure}: proceed if interval symptoms and hemodynamics are unchanged from the latest documentation. "
        f"{narrative.plan_focus} Reconfirm the medication plan, backup airway approach, and expected recovery location."
    )


def manual_payload(
    prefix: str,
    *,
    procedure_name: str | None = None,
    specialty: str | None = None,
) -> dict[str, Any]:
    payload = DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD.model_dump()
    blueprint = _case_blueprint(procedure_name, specialty)
    for section in payload["sections"]:
        section["entry"]["value"] = _manual_section_text(
            seed=prefix,
            key=section["key"],
            procedure_name=procedure_name,
            specialty=specialty,
            blueprint=blueprint,
        )
    return payload


def chat_payload(
    prefix: str,
    *,
    procedure_name: str | None = None,
    specialty: str | None = None,
) -> tuple[str, dict[str, Any]]:
    payload = DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump()
    blueprint = _case_blueprint(procedure_name, specialty)
    raw_lines: list[str] = []
    for section, section_payload in zip(CHART_REVIEW_SECTIONS, payload["sections"], strict=True):
        section_payload["entry"]["value"] = _chat_section_text(
            seed=prefix,
            key=section.key,
            procedure_name=procedure_name,
            specialty=specialty,
            blueprint=blueprint,
        )
        raw_lines.extend([section.markdown_header, section_payload["entry"]["value"], ""])
    raw_text = "\n".join(raw_lines)
    payload["raw_text"] = raw_text
    return raw_text, payload


def utility_payload(
    prefix: str,
    *,
    partial: bool = False,
    procedure_name: str | None = None,
    specialty: str | None = None,
) -> dict[str, Any]:
    payload = DEFAULT_UTILITY_QUESTIONNAIRE.model_dump()
    blueprint = _case_blueprint(procedure_name, specialty)
    for section in payload["sections"]:
        signal = blueprint.section_signals.get(section["key"])
        rating = (
            signal.rating
            if signal is not None and signal.rating is not None
            else _default_section_rating()
        )
        rationale = _default_section_rationale(
            key=section["key"],
            rating=rating,
            procedure_name=procedure_name,
            specialty=specialty,
        )
        section["rating"] = rating
        if rating in GRADED_RATINGS:
            section["harm_severity"] = 2 if rating == "Harmful" else 1
            section["operational_consequence"] = 1 if rating == "Harmful" else 0
            if partial:
                section["operational_consequence"] = None
                partial = False
        section["rationale"] = {
            "value": rationale,
            "explicit_blank": False,
        }
    if blueprint.near_miss:
        payload["near_miss_harm_severity"] = 2
        payload["near_miss_operational_consequence"] = 1
    if blueprint.clinical_impact in GRADED_PLAN_IMPACTS:
        changed = blueprint.clinical_impact == "Changed Plan"
        payload["clinical_impact_harm_severity"] = 2 if changed else 0
        payload["clinical_impact_operational_consequence"] = 1 if changed else 0
    payload["near_miss"] = blueprint.near_miss
    payload["near_miss_rationale"] = {
        "value": blueprint.near_miss_rationale or "",
        "explicit_blank": not blueprint.near_miss,
    }
    payload["clinical_impact"] = blueprint.clinical_impact
    payload["clinical_impact_rationale"] = {
        "value": blueprint.clinical_impact_rationale,
        "explicit_blank": False,
    }
    return payload


def efficiency_payload(prefix: str, *, procedure_name: str | None = None) -> dict[str, Any]:
    payload = DEFAULT_EFFICIENCY_QUESTIONNAIRE.model_dump()
    narrative = _seed_narrative(prefix)
    procedure = _procedure_reference(procedure_name)
    payload["additional_manual_chart_review"] = True
    payload["reason"] = {
        "value": (
            f"Additional manual chart review was needed for {procedure}. "
            f"{narrative.efficiency_focus}"
        ),
        "explicit_blank": False,
    }
    return payload


def create_or_update_user(
    session: Session,
    *,
    settings: Settings,
    seed_user: SeedUser,
) -> User:
    user = session.exec(select(User).where(User.username == seed_user.username)).first()
    if user is None:
        user = User(
            username=seed_user.username,
            email=seed_user.email,
            display_name=seed_user.display_name,
            password_hash=hash_password(seed_user.password, settings=settings),
            force_password_reset=seed_user.force_password_reset,
            is_active=True,
        )
        session.add(user)
        session.flush()
    else:
        seed_password_still_active = verify_password(
            seed_user.password,
            user.password_hash,
            settings=settings,
        )
        user.email = seed_user.email
        user.display_name = seed_user.display_name
        if seed_password_still_active:
            user.password_hash = hash_password(seed_user.password, settings=settings)
            user.force_password_reset = seed_user.force_password_reset
        user.is_active = True
        session.add(user)
        session.flush()

    session.exec(delete(UserRoleLink).where(sql_attr(UserRoleLink.user_id) == user.id))
    for role in seed_user.roles:
        session.add(UserRoleLink(user_id=user.id, role=role))

    eligibility = session.exec(
        select(UserRoleEligibility).where(UserRoleEligibility.user_id == user.id)
    ).first()
    if eligibility is None:
        eligibility = UserRoleEligibility(user_id=user.id)
    eligibility.active_secondary_review_pool = bool(
        seed_user.active_secondary_review_pool and UserRole.RATER in seed_user.roles
    )
    session.add(eligibility)

    notification_preference = session.exec(
        select(UserNotificationPreference).where(UserNotificationPreference.user_id == user.id)
    ).first()
    if notification_preference is None:
        notification_preference = UserNotificationPreference(user_id=user.id)
    if UserRole.RATER not in seed_user.roles:
        notification_preference.weekly_rater_status_email_enabled = False
    session.add(notification_preference)
    session.flush()
    return user


def _seed_patient_identity(
    *,
    seed_label: str,
    patient_mrn: str,
    patient_first_name: str | None,
    patient_last_name: str | None,
) -> tuple[str, str, str]:
    first_name = (patient_first_name or "").strip() or "Demo"
    last_name = (patient_last_name or "").strip() or f"Patient {seed_label}"
    return first_name, last_name, patient_mrn.strip()


def upsert_block(
    session: Session,
    *,
    block_id: str,
    display_label: str,
    start_at: datetime,
    end_at: datetime,
    phase: BlockStatus = BlockStatus.PHASE_1_ACTIVE,
    intake_enabled: bool | None = None,
) -> StudyBlock:
    block = session.exec(select(StudyBlock).where(StudyBlock.block_id == block_id)).first()
    if block is None:
        block = StudyBlock(
            block_id=block_id,
            display_label=display_label,
            start_at=start_at,
            end_at=end_at,
            phase=phase,
        )
        if intake_enabled is not None:
            block.intake_enabled = intake_enabled
    else:
        block.display_label = display_label
        block.start_at = start_at
        block.end_at = end_at
        block.phase = phase
        if intake_enabled is not None:
            block.intake_enabled = intake_enabled
        block.updated_at = utcnow()
    session.add(block)
    session.flush()
    return block


def make_case(
    session: Session,
    *,
    seed_label: str,
    block: StudyBlock,
    anes_a_user_id: UUID,
    rater_service: RaterService,
    patient_mrn: str,
    patient_first_name: str | None = None,
    patient_last_name: str | None = None,
    procedure_at: datetime,
    case_classification: CaseClassification = CaseClassification.OUTPATIENT_ELECTIVE,
    specialty: str,
    procedure_name: str,
    status: CaseStatus,
    subset_selected: bool | None,
    subset_locked_at: datetime | None,
    created_at: datetime | None = None,
    index_accrued_at: datetime | None = None,
    manual_chart_review_json: dict[str, Any],
    chat_ehr_chart_review_raw_text: str,
    chat_ehr_chart_review_structured_json: dict[str, Any],
) -> tuple[Case, CaseArtifact]:
    first_name, last_name, normalized_mrn = _seed_patient_identity(
        seed_label=seed_label,
        patient_mrn=patient_mrn,
        patient_first_name=patient_first_name,
        patient_last_name=patient_last_name,
    )
    case_identity_key = build_case_identity_key(
        patient_mrn=normalized_mrn,
        procedure_date=procedure_at.date(),
        surgical_specialty=specialty,
    )
    case = session.exec(select(Case).where(Case.case_identity_key == case_identity_key)).first()
    if case is None:
        case = Case(
            block_id=block.id,
            anes_a_user_id=anes_a_user_id,
            rater_service=rater_service,
            patient_mrn=normalized_mrn,
            patient_first_name=first_name,
            patient_last_name=last_name,
            procedure_date=procedure_at.date(),
            case_classification=case_classification,
            surgical_specialty=specialty,
            procedure_name=procedure_name,
            status=status,
            subset_selected=subset_selected,
            subset_locked_at=subset_locked_at,
            created_at=created_at or utcnow(),
            index_accrued_at=index_accrued_at or created_at or utcnow(),
        )
        sync_case_identity_key(session, case=case)
        persist_case_with_public_root(session, case=case)
        artifact = CaseArtifact(
            case_id=case.id,
            manual_chart_review_json=manual_chart_review_json,
            chat_ehr_chart_review_raw_text=chat_ehr_chart_review_raw_text,
            chat_ehr_chart_review_structured_json=chat_ehr_chart_review_structured_json,
            study_prompt_text=STUDY_PROMPT_TEXT,
        )
    else:
        case.block_id = block.id
        case.anes_a_user_id = anes_a_user_id
        case.rater_service = rater_service
        case.patient_mrn = normalized_mrn
        case.patient_first_name = first_name
        case.patient_last_name = last_name
        case.procedure_date = procedure_at.date()
        case.case_classification = case_classification
        case.surgical_specialty = specialty
        case.procedure_name = procedure_name
        case.status = status
        case.subset_selected = subset_selected
        case.subset_locked_at = subset_locked_at
        if created_at is not None:
            case.created_at = created_at
        if index_accrued_at is not None:
            case.index_accrued_at = index_accrued_at
        case.updated_at = utcnow()
        sync_case_identity_key(session, case=case)
        session.add(case)
        artifact = session.exec(select(CaseArtifact).where(CaseArtifact.case_id == case.id)).first()
        if artifact is None:
            artifact = CaseArtifact(case_id=case.id)
        artifact.manual_chart_review_json = manual_chart_review_json
        artifact.chat_ehr_chart_review_raw_text = chat_ehr_chart_review_raw_text
        artifact.chat_ehr_chart_review_structured_json = chat_ehr_chart_review_structured_json
        artifact.study_prompt_text = STUDY_PROMPT_TEXT
    session.add(artifact)
    session.flush()
    return case, artifact


def upsert_task(
    session: Session,
    *,
    case_id: UUID,
    role: StudyRole,
    assignee_user_id: UUID | None,
    status: TaskStatus,
    task_step: TaskStep | str,
    due_at: datetime | None = None,
    opened_at: datetime | None = None,
    started_at: datetime | None = None,
    plan_completed_at: datetime | None = None,
    manual_chart_review_completed_at: datetime | None = None,
    initial_plan_completed_at: datetime | None = None,
    chat_ehr_chart_review_completed_at: datetime | None = None,
    updated_plan_completed_at: datetime | None = None,
    questionnaire_started_at: datetime | None = None,
    submitted_at: datetime | None = None,
    locked_at: datetime | None = None,
    draft_version: int = 0,
    final_version: int = 0,
    raw_elapsed_seconds: int = 0,
    system_active_seconds: int = 0,
    self_reported_inactive_seconds: int = 0,
    adjusted_active_seconds: int = 0,
) -> Task:
    work_state = {
        "task_step": task_step if isinstance(task_step, TaskStep) else TaskStep(task_step),
        "opened_at": opened_at,
        "started_at": started_at,
        "plan_completed_at": plan_completed_at,
        "manual_chart_review_completed_at": manual_chart_review_completed_at,
        "initial_plan_completed_at": initial_plan_completed_at,
        "chat_ehr_chart_review_completed_at": chat_ehr_chart_review_completed_at,
        "updated_plan_completed_at": updated_plan_completed_at,
        "questionnaire_started_at": questionnaire_started_at,
        "submitted_at": submitted_at,
        "locked_at": locked_at,
        "draft_version": draft_version,
        "final_version": final_version,
        "raw_elapsed_seconds": raw_elapsed_seconds,
        "system_active_seconds": system_active_seconds,
        "self_reported_inactive_seconds": self_reported_inactive_seconds,
        "adjusted_active_seconds": adjusted_active_seconds,
    }
    task = session.exec(select(Task).where(Task.case_id == case_id, Task.role == role)).first()
    if task is None:
        task = Task(case_id=case_id, role=role)
    task.assignee_user_id = assignee_user_id
    if assignee_user_id is None:
        task.current_work_artifact_id = None
        task.current_assignment_decision_id = None
    task.status = status
    task.due_at = due_at
    task.updated_at = utcnow()
    session.add(task)
    session.flush()
    if assignee_user_id is not None:
        artifact_status = (
            TaskWorkArtifactStatus.SUBMITTED
            if submitted_at is not None
            else TaskWorkArtifactStatus.LOCKED
            if locked_at is not None
            else TaskWorkArtifactStatus.ACTIVE
        )
        artifact = _materialize_seed_task_artifact(
            session,
            task=task,
            owner_user_id=assignee_user_id,
            artifact_status=artifact_status
            if artifact_status != TaskWorkArtifactStatus.ACTIVE
            else None,
        )
        _apply_seed_work_state_to_artifact(artifact, work_state)
        if artifact_status != TaskWorkArtifactStatus.ACTIVE:
            artifact.status = artifact_status
        artifact.updated_at = task.updated_at
        task.current_work_artifact_id = artifact.id
        session.add(artifact)
        session.add(task)
        session.flush([task, artifact])
    return task


def _apply_seed_work_state_to_artifact(
    artifact: TaskWorkArtifact,
    state: Mapping[str, Any],
) -> None:
    for field, value in state.items():
        if hasattr(artifact, field):
            setattr(artifact, field, value)


def _assert_seed_task_artifact_ownership(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    owner_user_id: UUID,
) -> None:
    if artifact.task_id != task.id:
        raise ValueError("Seed task artifact invariant violation: artifact task mismatch.")
    if artifact.case_id != task.case_id:
        raise ValueError("Seed task artifact invariant violation: artifact case mismatch.")
    if artifact.role != task.role:
        raise ValueError("Seed task artifact invariant violation: artifact role mismatch.")
    if artifact.owner_user_id != owner_user_id:
        raise ValueError("Seed task artifact invariant violation: artifact owner mismatch.")


def _normalize_seed_ownership_end_reason(
    reason: AssignmentOwnershipEndReason | None,
    *,
    task: Task | None,
    released_at: datetime | None,
    ownership_ended_at: datetime | None,
) -> AssignmentOwnershipEndReason | None:
    if reason is not None:
        if not isinstance(reason, AssignmentOwnershipEndReason):
            raise TypeError("Seed ownership end reason must be AssignmentOwnershipEndReason.")
        return reason
    if released_at is not None or ownership_ended_at is not None:
        return AssignmentOwnershipEndReason.RELEASED
    return None


def _artifact_status_for_seed_end_reason(
    end_reason: AssignmentOwnershipEndReason | None,
) -> TaskWorkArtifactStatus | None:
    if end_reason == AssignmentOwnershipEndReason.SUBMITTED:
        return TaskWorkArtifactStatus.SUBMITTED
    if end_reason == AssignmentOwnershipEndReason.LOCKED:
        return TaskWorkArtifactStatus.LOCKED
    if end_reason == AssignmentOwnershipEndReason.SUPERSEDED:
        return TaskWorkArtifactStatus.SUPERSEDED
    if end_reason == AssignmentOwnershipEndReason.VOIDED:
        return TaskWorkArtifactStatus.ABANDONED
    if end_reason is not None:
        return TaskWorkArtifactStatus.RELEASED
    return None


TERMINAL_SEEDED_OWNERSHIP_END_REASONS = {
    AssignmentOwnershipEndReason.SUBMITTED,
    AssignmentOwnershipEndReason.LOCKED,
}

TERMINAL_SEEDED_ARTIFACT_STATUSES = {
    TaskWorkArtifactStatus.SUBMITTED,
    TaskWorkArtifactStatus.LOCKED,
}


def _is_matching_terminal_seed_artifact(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    owner_user_id: UUID,
) -> bool:
    return (
        TaskStatus(str(task.status)) == TaskStatus.TASK_LOCKED
        and artifact.task_id == task.id
        and artifact.case_id == task.case_id
        and str(artifact.role) == str(task.role)
        and artifact.owner_user_id == owner_user_id
        and TaskWorkArtifactStatus(str(artifact.status)) in TERMINAL_SEEDED_ARTIFACT_STATUSES
    )


def _is_terminal_seeded_ownership_end(
    *,
    end_reason: AssignmentOwnershipEndReason | None,
) -> bool:
    return end_reason in TERMINAL_SEEDED_OWNERSHIP_END_REASONS


def _seed_artifact_is_terminal_for_task(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    owner_user_id: UUID,
) -> bool:
    return (
        TaskStatus(str(task.status)) == TaskStatus.TASK_LOCKED
        and artifact.task_id == task.id
        and artifact.case_id == task.case_id
        and str(artifact.role) == str(task.role)
        and artifact.owner_user_id == owner_user_id
        and TaskWorkArtifactStatus(str(artifact.status)) in TERMINAL_SEEDED_ARTIFACT_STATUSES
    )


def _close_seed_task_ownership(
    session: Session,
    *,
    task: Task,
    assignment: AssignmentDecision,
    artifact: TaskWorkArtifact,
    end_reason: AssignmentOwnershipEndReason,
    occurred_at: datetime,
    actor_user_id: UUID | None,
) -> None:
    if TaskWorkArtifactStatus(str(artifact.status)) != TaskWorkArtifactStatus.ACTIVE:
        if task.current_assignment_decision_id != assignment.id:
            raise ValueError(
                "Seed assignment invariant violation: task assignment pointer mismatch."
            )
        if task.current_work_artifact_id != artifact.id:
            raise ValueError("Seed assignment invariant violation: task artifact pointer mismatch.")
        if assignment.task_id != task.id:
            raise ValueError("Seed assignment invariant violation: assignment task mismatch.")
        if assignment.task_work_artifact_id != artifact.id:
            raise ValueError("Seed assignment invariant violation: assignment artifact mismatch.")
        if assignment.ownership_ended_at is not None or assignment.released_at is not None:
            raise ValueError("Seed assignment invariant violation: assignment already closed.")
        if artifact.current_assignment_id != assignment.id:
            raise ValueError("Seed assignment invariant violation: artifact assignment mismatch.")
        end_assignment_ownership(
            session,
            assignment=assignment,
            end_reason=end_reason,
            occurred_at=occurred_at,
        )
        task.updated_at = occurred_at
        artifact.current_assignment_id = None
        artifact.last_released_at = occurred_at
        artifact.updated_at = occurred_at
        session.add(task)
        session.add(artifact)
        return

    close_task_ownership(
        session,
        task=task,
        end_reason=end_reason,
        timer_snapshot=None,
        occurred_at=occurred_at,
        actor_user_id=actor_user_id,
    )


def _terminal_seed_artifact_status(task: Task) -> TaskWorkArtifactStatus | None:
    if TaskStatus(str(task.status)) != TaskStatus.TASK_LOCKED:
        return None
    if task.current_work_artifact_id is None:
        return TaskWorkArtifactStatus.LOCKED
    return None


def _seed_task_attribution_block_id(
    session: Session,
    *,
    task: Task,
    assignment: AssignmentDecision | None = None,
    artifact: TaskWorkArtifact | None = None,
    attribution_block_id: UUID | None = None,
) -> UUID:
    try:
        return resolve_task_work_attribution_block_id(
            session,
            task=task,
            assignment=assignment,
            artifact=artifact,
            attribution_block_id=attribution_block_id,
        )
    except DomainInvariantError as exc:
        message = str(exc).replace("Task work attribution", "Seed task work attribution")
        raise ValueError(message) from exc


def _seed_artifact_attribution_block_id(
    session: Session,
    *,
    task: Task,
    assignment: AssignmentDecision | None = None,
    artifact: TaskWorkArtifact | None = None,
) -> UUID:
    existing_attribution_block_id = artifact.attribution_block_id if artifact is not None else None
    if existing_attribution_block_id is not None:
        return existing_attribution_block_id
    return _seed_task_attribution_block_id(
        session,
        task=task,
        assignment=assignment,
        artifact=artifact,
    )


def _seed_assignment_block_id(
    session: Session,
    *,
    case_id: UUID,
    task: Task | None = None,
    seed_artifact: TaskWorkArtifact | None = None,
) -> UUID:
    case = session.get(Case, case_id)
    if case is not None and case.block_id is not None:
        if seed_artifact is None or seed_artifact.attribution_block_id is None:
            return case.block_id
    if seed_artifact is not None and seed_artifact.attribution_block_id is not None:
        return seed_artifact.attribution_block_id
    if task is not None:
        return _seed_task_attribution_block_id(session, task=task)
    raise ValueError("Assignment seed requires an assignment block.")


def _materialize_seed_task_artifact(
    session: Session,
    *,
    task: Task,
    owner_user_id: UUID,
    assignment: AssignmentDecision | None = None,
    artifact_status: TaskWorkArtifactStatus | None = None,
) -> TaskWorkArtifact:
    original_assignee_user_id = task.assignee_user_id
    original_current_work_artifact_id = task.current_work_artifact_id
    original_current_assignment_decision_id = task.current_assignment_decision_id

    if original_current_work_artifact_id is not None:
        current_artifact = session.get(TaskWorkArtifact, original_current_work_artifact_id)
        if current_artifact is None:
            task.current_work_artifact_id = None
        if current_artifact is not None and _is_matching_terminal_seed_artifact(
            task=task,
            artifact=current_artifact,
            owner_user_id=owner_user_id,
        ):
            if current_artifact.attribution_block_id is None:
                current_artifact.attribution_block_id = _seed_artifact_attribution_block_id(
                    session,
                    task=task,
                    assignment=assignment,
                    artifact=current_artifact,
                )
                current_artifact.updated_at = utcnow()
                session.add(current_artifact)
            return current_artifact
        if current_artifact is not None and (
            current_artifact.owner_user_id != owner_user_id
            or current_artifact.task_id != task.id
            or current_artifact.case_id != task.case_id
            or str(current_artifact.role) != str(task.role)
            or not task_work_artifact_status_matches_task(
                task_status=task.status,
                artifact_status=current_artifact.status,
            )
            or TaskWorkArtifactStatus(str(current_artifact.status))
            not in {TaskWorkArtifactStatus.ACTIVE, TaskWorkArtifactStatus.RELEASED}
        ):
            task.current_work_artifact_id = None

    terminal_status = artifact_status or _terminal_seed_artifact_status(task)
    if terminal_status is not None:
        artifact = session.exec(
            select(TaskWorkArtifact).where(
                TaskWorkArtifact.task_id == task.id,
                TaskWorkArtifact.case_id == task.case_id,
                TaskWorkArtifact.role == task.role,
                TaskWorkArtifact.owner_user_id == owner_user_id,
            )
        ).first()
        if artifact is None:
            attribution_block_id = _seed_task_attribution_block_id(
                session,
                task=task,
                assignment=assignment,
            )
            artifact = TaskWorkArtifact(
                task_id=task.id,
                case_id=task.case_id,
                role=task.role,
                owner_user_id=owner_user_id,
                status=terminal_status,
                current_assignment_id=assignment.id if assignment is not None else None,
                attribution_block_id=attribution_block_id,
                created_by_assignment_id=assignment.id if assignment is not None else None,
            )
            session.add(artifact)
            session.flush([artifact])
        elif artifact.attribution_block_id is None:
            artifact.attribution_block_id = _seed_artifact_attribution_block_id(
                session,
                task=task,
                assignment=assignment,
                artifact=artifact,
            )
            session.add(artifact)
    else:
        artifact = ensure_task_work_artifact(
            session,
            task=task,
            owner_user_id=owner_user_id,
            assignment=assignment,
        )
    task.assignee_user_id = owner_user_id
    task.current_work_artifact_id = artifact.id
    task.current_assignment_decision_id = assignment.id if assignment is not None else None
    task.updated_at = utcnow()
    session.add(task)
    if terminal_status is not None:
        artifact.status = terminal_status
        artifact.current_assignment_id = assignment.id if assignment is not None else None
        artifact.created_by_assignment_id = artifact.created_by_assignment_id or (
            assignment.id if assignment is not None else None
        )
        artifact.updated_at = task.updated_at
        session.add(artifact)
    _assert_seed_task_artifact_ownership(
        task=task,
        artifact=artifact,
        owner_user_id=owner_user_id,
    )

    task.assignee_user_id = original_assignee_user_id
    if original_assignee_user_id == owner_user_id:
        task.current_work_artifact_id = artifact.id
        task.current_assignment_decision_id = assignment.id if assignment is not None else None
    else:
        task.current_work_artifact_id = original_current_work_artifact_id
        task.current_assignment_decision_id = original_current_assignment_decision_id
    task.updated_at = utcnow()
    session.add(task)
    return artifact


def _advance_task_work_artifact_versions(
    session: Session,
    *,
    task_work_artifact_id: UUID,
    draft_version: int | None = None,
    final_version: int | None = None,
) -> None:
    artifact = session.get(TaskWorkArtifact, task_work_artifact_id)
    if artifact is None:
        raise ValueError("Task work artifact seed target is missing.")
    changed = False
    if draft_version is not None and artifact.draft_version < draft_version:
        artifact.draft_version = draft_version
        changed = True
    if final_version is not None and artifact.final_version < final_version:
        artifact.final_version = final_version
        changed = True
    if changed:
        artifact.updated_at = utcnow()
        session.add(artifact)


def upsert_task_draft(
    session: Session,
    *,
    task_id: UUID,
    draft_version: int,
    base_final_version: int,
    plan_text: str,
    form_json: dict[str, Any],
    questionnaire_json: dict[str, Any],
    editor_user_id: UUID,
    task_work_artifact_id: UUID | None = None,
) -> TaskDraft:
    if task_work_artifact_id is None:
        task = session.get(Task, task_id)
        if task is not None:
            try:
                artifact = current_task_work_artifact(session, task=task)
            except DomainInvariantError as exc:
                if not _seed_can_recover_current_artifact_pointer(
                    session,
                    task=task,
                    exc=exc,
                ):
                    raise
                artifact = None
            if artifact is None and task.assignee_user_id is not None:
                artifact = _materialize_seed_task_artifact(
                    session,
                    task=task,
                    owner_user_id=task.assignee_user_id,
                )
            task_work_artifact_id = (
                artifact.id if artifact is not None else task.current_work_artifact_id
            )
    if task_work_artifact_id is None:
        raise ValueError("Task draft seed requires a task work artifact.")
    draft = session.exec(
        select(TaskDraft).where(
            TaskDraft.task_work_artifact_id == task_work_artifact_id,
            TaskDraft.draft_version == draft_version,
        )
    ).first()
    if draft is None:
        draft = TaskDraft(
            task_id=task_id,
            task_work_artifact_id=task_work_artifact_id,
            draft_version=draft_version,
            editor_user_id=editor_user_id,
        )
    draft.base_final_version = base_final_version
    draft.plan_text = plan_text
    draft.form_json = form_json
    draft.questionnaire_json = questionnaire_json
    draft.editor_user_id = editor_user_id
    draft.task_work_artifact_id = task_work_artifact_id
    draft.last_autosaved_at = utcnow()
    session.add(draft)
    _advance_task_work_artifact_versions(
        session,
        task_work_artifact_id=task_work_artifact_id,
        draft_version=draft_version,
    )
    session.flush()
    return draft


def upsert_task_final(
    session: Session,
    *,
    task_id: UUID,
    final_version: int,
    submitted_by_user_id: UUID,
    plan_text: str,
    form_json: dict[str, Any],
    questionnaire_json: dict[str, Any],
    lock_reason: str = "submitted",
    supersedes_final_id: UUID | None = None,
    submitted_at: datetime | None = None,
    task_work_artifact_id: UUID | None = None,
) -> TaskFinal:
    if task_work_artifact_id is None:
        task = session.get(Task, task_id)
        if task is not None:
            try:
                artifact = current_task_work_artifact(session, task=task)
            except DomainInvariantError as exc:
                if not _seed_can_recover_current_artifact_pointer(
                    session,
                    task=task,
                    exc=exc,
                ):
                    raise
                artifact = None
            if artifact is None and task.assignee_user_id is not None:
                artifact = _materialize_seed_task_artifact(
                    session,
                    task=task,
                    owner_user_id=task.assignee_user_id,
                )
            task_work_artifact_id = (
                artifact.id if artifact is not None else task.current_work_artifact_id
            )
    if task_work_artifact_id is None:
        raise ValueError("Task final seed requires a task work artifact.")
    final = session.exec(
        select(TaskFinal).where(
            TaskFinal.task_work_artifact_id == task_work_artifact_id,
            TaskFinal.final_version == final_version,
        )
    ).first()
    if final is None:
        final = TaskFinal(
            task_id=task_id,
            task_work_artifact_id=task_work_artifact_id,
            final_version=final_version,
            submitted_by_user_id=submitted_by_user_id,
        )
    final.submitted_by_user_id = submitted_by_user_id
    final.plan_text = plan_text
    final.form_json = form_json
    final.questionnaire_json = questionnaire_json
    final.lock_reason = lock_reason
    final.supersedes_final_id = supersedes_final_id
    final.task_work_artifact_id = task_work_artifact_id
    final.submitted_at = submitted_at or utcnow()
    session.add(final)
    _advance_task_work_artifact_versions(
        session,
        task_work_artifact_id=task_work_artifact_id,
        final_version=final_version,
    )
    session.flush()
    return final


def upsert_assignment(
    session: Session,
    *,
    case_id: UUID,
    role: StudyRole,
    assigned_user_id: UUID,
    decided_by_user_id: UUID | None,
    published_at: datetime | None,
    released_at: datetime | None = None,
    decided_at: datetime | None = None,
    ownership_ended_at: datetime | None = None,
    ownership_end_reason: AssignmentOwnershipEndReason | None = None,
    score_json: dict[str, Any] | None = None,
    replaces_assignment_id: UUID | None = None,
    override_reason: str | None = None,
    task: Task | None = None,
) -> AssignmentDecision:
    normalized_ownership_ended_at = ownership_ended_at or released_at
    if role != StudyRole.A and normalized_ownership_ended_at is None and task is None:
        raise ValueError("Active seeded B/C/D assignments must be linked to a task.")
    normalized_ownership_end_reason = _normalize_seed_ownership_end_reason(
        ownership_end_reason,
        task=task,
        released_at=released_at,
        ownership_ended_at=normalized_ownership_ended_at,
    )
    seed_artifact = None
    if task is not None:
        seed_artifact = _materialize_seed_task_artifact(
            session,
            task=task,
            owner_user_id=assigned_user_id,
            artifact_status=_artifact_status_for_seed_end_reason(normalized_ownership_end_reason)
            if normalized_ownership_ended_at is not None
            else None,
        )
    assignment_block_id = _seed_assignment_block_id(
        session,
        case_id=case_id,
        task=task,
        seed_artifact=seed_artifact,
    )
    assignment = session.exec(
        select(AssignmentDecision)
        .where(
            AssignmentDecision.case_id == case_id,
            AssignmentDecision.role == role,
            AssignmentDecision.assigned_user_id == assigned_user_id,
            AssignmentDecision.replaces_assignment_id == replaces_assignment_id,
        )
        .order_by(desc(sql_attr(AssignmentDecision.decided_at)))
    ).first()
    if assignment is None:
        if seed_artifact is None or task is None:
            raise ValueError("Assignment seed requires a task work artifact.")
        assignment = AssignmentDecision(
            case_id=case_id,
            role=role,
            assigned_user_id=assigned_user_id,
            task_id=task.id,
            task_work_artifact_id=seed_artifact.id,
            assignment_block_id=assignment_block_id,
        )
    if assignment.assignment_block_id is None:
        assignment.assignment_block_id = assignment_block_id
    assignment.decided_by_user_id = decided_by_user_id
    assignment.published_at = published_at
    assignment.released_at = None if normalized_ownership_ended_at is not None else released_at
    if decided_at is not None:
        assignment.decided_at = decided_at
    elif published_at is not None and assignment.decided_at > published_at:
        assignment.decided_at = published_at
    assignment.score_json = score_json or {}
    assignment.replaces_assignment_id = replaces_assignment_id
    assignment.override_reason = override_reason
    assignment.ownership_ended_at = None
    assignment.ownership_end_reason = None
    assignment.task_id = task.id if task is not None else assignment.task_id
    assignment.updated_at = utcnow()
    session.add(assignment)
    if task is not None:
        if seed_artifact is not None:
            artifact = seed_artifact
            artifact.current_assignment_id = assignment.id
            artifact.created_by_assignment_id = artifact.created_by_assignment_id or assignment.id
            session.add(artifact)
        else:
            artifact = _materialize_seed_task_artifact(
                session,
                task=task,
                owner_user_id=assigned_user_id,
                assignment=assignment,
            )
        assignment.task_id = task.id
        assignment.task_work_artifact_id = artifact.id
        if normalized_ownership_ended_at is not None:
            if normalized_ownership_end_reason is None:
                raise ValueError("Seed assignment close requires an ownership end reason.")
            task.current_assignment_decision_id = assignment.id
            task.current_work_artifact_id = artifact.id
            task.updated_at = utcnow()
            session.add(task)
            _close_seed_task_ownership(
                session,
                task=task,
                assignment=assignment,
                artifact=artifact,
                end_reason=normalized_ownership_end_reason,
                occurred_at=normalized_ownership_ended_at,
                actor_user_id=decided_by_user_id,
            )
            if (
                role != StudyRole.A
                and _is_terminal_seeded_ownership_end(
                    end_reason=normalized_ownership_end_reason,
                )
                and _is_matching_terminal_seed_artifact(
                    task=task,
                    artifact=artifact,
                    owner_user_id=assigned_user_id,
                )
            ):
                task.current_assignment_decision_id = None
                task.current_work_artifact_id = artifact.id
                task.updated_at = utcnow()
                session.add(task)
            elif task.current_assignment_decision_id == assignment.id:
                task.current_assignment_decision_id = None
                task.current_work_artifact_id = None
                task.updated_at = utcnow()
                session.add(task)
        elif task.assignee_user_id == assigned_user_id:
            task.current_assignment_decision_id = assignment.id
            task.current_work_artifact_id = artifact.id
            task.updated_at = utcnow()
            session.add(task)
        session.add(assignment)
        session.flush()
        if role != StudyRole.A and normalized_ownership_ended_at is None:
            if assignment.task_id != task.id:
                raise ValueError("Active seeded assignment task link is inconsistent.")
            if assignment.task_work_artifact_id != artifact.id:
                raise ValueError("Active seeded assignment artifact link is inconsistent.")
            if task.assignee_user_id != assignment.assigned_user_id:
                raise ValueError("Active seeded assignment owner does not match task assignee.")
            if task.current_assignment_decision_id != assignment.id:
                raise ValueError("Active seeded assignment is not task-current.")
            if task.current_work_artifact_id != artifact.id:
                raise ValueError("Active seeded assignment artifact is not task-current.")
    return assignment


def materialize_seed_task_ownership(
    session: Session,
    *,
    task: Task,
    assigned_user_id: UUID | None = None,
    decided_by_user_id: UUID | None = None,
    published_at: datetime | None = None,
    decided_at: datetime | None = None,
    released_at: datetime | None = None,
    ownership_ended_at: datetime | None = None,
    ownership_end_reason: AssignmentOwnershipEndReason | None = None,
    score_json: dict[str, Any] | None = None,
    replaces_assignment_id: UUID | None = None,
    override_reason: str | None = None,
) -> AssignmentDecision | None:
    owner_user_id = assigned_user_id or task.assignee_user_id
    if owner_user_id is None:
        return None
    if task.role == StudyRole.A:
        _materialize_seed_task_artifact(
            session,
            task=task,
            owner_user_id=owner_user_id,
        )
        normalized_end_reason = _normalize_seed_ownership_end_reason(
            ownership_end_reason,
            task=task,
            released_at=released_at,
            ownership_ended_at=ownership_ended_at,
        )
        terminal_at = ownership_ended_at or released_at
        artifact = current_task_work_artifact(session, task=task)
        if terminal_at is None and artifact is not None and artifact.locked_at is not None:
            terminal_at = artifact.locked_at or artifact.submitted_at or utcnow()
        if terminal_at is not None:
            close_task_ownership(
                session,
                task=task,
                end_reason=normalized_end_reason or AssignmentOwnershipEndReason.RELEASED,
                timer_snapshot=None,
                occurred_at=terminal_at,
                actor_user_id=decided_by_user_id,
            )
        return None
    artifact = current_task_work_artifact(session, task=task)
    return upsert_assignment(
        session,
        case_id=task.case_id,
        role=task.role,
        assigned_user_id=owner_user_id,
        decided_by_user_id=decided_by_user_id,
        decided_at=decided_at
        or (artifact.opened_at if artifact is not None else None)
        or (artifact.started_at if artifact is not None else None),
        published_at=published_at,
        released_at=released_at,
        ownership_ended_at=ownership_ended_at,
        ownership_end_reason=ownership_end_reason,
        score_json=score_json
        or {
            "seed": artifact.raw_elapsed_seconds if artifact is not None else 0,
            "status": TaskStatus(str(task.status)).value,
        },
        replaces_assignment_id=replaces_assignment_id,
        override_reason=override_reason,
        task=task,
    )


def wipe_tables(session: Session, *, keep_users: bool, keep_blocks: bool) -> None:
    keep_names = {"alembic_version"}
    if keep_users:
        keep_names |= {"users", "user_roles", "user_role_eligibility", "sessions"}
    if keep_blocks:
        keep_names |= {"study_blocks"}
    # `TRUNCATE ... CASCADE` does not need dependency ordering, and relying on
    # metadata.sorted_tables now emits warnings because tasks, assignments, and
    # task work artifacts intentionally form an ownership cycle.
    table_names = sorted(name for name in StudyAppModel.metadata.tables if name not in keep_names)
    if not table_names:
        return
    quoted = ", ".join(f'"{table_name}"' for table_name in table_names)
    session.connection().execute(text(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE"))
