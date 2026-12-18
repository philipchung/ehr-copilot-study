"""Case identity-key helpers."""

from __future__ import annotations

import hashlib
from datetime import date

from sqlmodel import Session, select
from study_app.models import Case, CaseStatus


def normalize_duplicate_mrn(value: str) -> str:
    return value.strip().casefold()


def build_case_identity_key(
    *,
    patient_mrn: str,
    procedure_date: date,
    surgical_specialty: str,
) -> str:
    return "|".join(
        [
            normalize_duplicate_mrn(patient_mrn),
            surgical_specialty.strip(),
            procedure_date.isoformat(),
        ]
    )


def duplicate_key_for_case(
    *,
    case: Case,
) -> str | None:
    if CaseStatus(str(case.status)) == CaseStatus.CASE_VOID:
        return None
    return build_case_identity_key(
        patient_mrn=case.patient_mrn,
        procedure_date=case.procedure_date,
        surgical_specialty=case.surgical_specialty,
    )


def sync_case_identity_key(
    session: Session,
    *,
    case: Case,
) -> Case:
    case.case_identity_key = duplicate_key_for_case(case=case)
    return case


def find_case_by_identity_key(
    session: Session,
    *,
    case_identity_key: str,
) -> Case | None:
    return session.exec(select(Case).where(Case.case_identity_key == case_identity_key)).first()


def case_identity_lock_key(case_identity_key: str) -> int:
    digest = hashlib.sha256(case_identity_key.encode("utf-8")).digest()
    return 28_000_000 + (int.from_bytes(digest[:8], "big", signed=False) % 2_000_000_000)
