import { CHART_REVIEW_SECTIONS } from "../../studyConfig";
import {
  formatDisplayedStudyPromptText,
} from "../workflows/components/caseWorkflow/studyPrompt";
import type { CreateCaseFormValues } from "../workflows/components/NewCaseForm";
import {
  normalizeEfficiencyQuestionnaire,
  normalizeUtilityQuestionnaire,
  type EfficiencyQuestionnaire,
  type SectionEntry,
  type UtilityQuestionnaire,
} from "../workflows/components/workflowTypes";

type ChartReviewSectionKey = (typeof CHART_REVIEW_SECTIONS)[number]["key"];

type TutorialCaseIdentity = {
  caseId: string;
  caseUuid: string;
  taskId: string;
  displayName: string;
};

function buildTutorialSectionsFromContent(
  contentByKey: Record<ChartReviewSectionKey, string>,
): SectionEntry[] {
  return CHART_REVIEW_SECTIONS.map((section) => ({
    key: section.key,
    label: section.label,
    entry: {
      value: contentByKey[section.key],
      explicit_blank: false,
      cached_value: contentByKey[section.key],
    },
  }));
}

export const TUTORIAL_CREATE_CASE_VALUES: CreateCaseFormValues = {
  rater_service: "OR",
  case_classification: "outpatient_elective",
  patient_mrn: "MRN-100200",
  patient_first_name: "Maria",
  patient_last_name: "Torres",
  patient_dob: "1961-08-14",
  procedure_date: "2030-03-07",
  surgical_specialty: "General Surgery",
  procedure_name: "Robotic right hemicolectomy",
};

export const TUTORIAL_ANES_A_CASE: TutorialCaseIdentity = {
  caseId: "CASE-1001",
  caseUuid: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbb1001",
  taskId: "TASK-A-1001",
  displayName: "MT · 2030-03-07 · General Surgery",
};

export const TUTORIAL_REVIEWER_CASES = {
  anes_b: {
    caseId: TUTORIAL_ANES_A_CASE.caseId,
    caseUuid: TUTORIAL_ANES_A_CASE.caseUuid,
    taskId: "TASK-B-1001",
    displayName: TUTORIAL_ANES_A_CASE.displayName,
  },
  anes_c: {
    caseId: TUTORIAL_ANES_A_CASE.caseId,
    caseUuid: TUTORIAL_ANES_A_CASE.caseUuid,
    taskId: "TASK-C-1001",
    displayName: TUTORIAL_ANES_A_CASE.displayName,
  },
  anes_d: {
    caseId: TUTORIAL_ANES_A_CASE.caseId,
    caseUuid: TUTORIAL_ANES_A_CASE.caseUuid,
    taskId: "TASK-D-1001",
    displayName: TUTORIAL_ANES_A_CASE.displayName,
  },
} as const;

const TUTORIAL_MANUAL_SECTION_CONTENT: Record<ChartReviewSectionKey, string> = {
  patient_info:
    "68-year-old Spanish-speaking female.\nHeight 160 cm, weight 92 kg, BMI 35.9 kg/m^2.\nASA 3.\nScheduled for robotic right hemicolectomy on 2030-03-07 for cecal adenocarcinoma.",
  indication:
    "Biopsy-proven cecal adenocarcinoma found during workup of iron-deficiency anemia and intermittent melena.\nElective oncologic resection.",
  recent_events:
    "2030-01-29 to 2030-02-01: admitted with symptomatic anemia (Hgb 7.9); transfused 1 unit PRBC.\n2030-01-31 colonoscopy showed friable cecal mass; biopsy confirmed adenocarcinoma.\n2030-02-20 ED visit for atrial fibrillation with RVR; rate controlled with IV then oral metoprolol, discharged same day.\n2030-03-01 pre-op clinic: no chest pain or dyspnea; exercise tolerance about 1 flight of stairs.",
  red_flags:
    "Paroxysmal atrial fibrillation on apixaban.\nCoronary artery disease with LAD drug-eluting stent in 2028.\nModerate OSA on nightly CPAP.\nObesity and prior difficult intubation requiring bougie.\nIron-deficiency anemia.",
  allergies: "Penicillin -> rash.\nLisinopril -> cough.",
  airway:
    "Mallampati III, mouth opening >3 fingerbreadths, thyromental distance >3 fingerbreadths, full neck ROM.\nChipped upper incisors.\n2026 ventral hernia repair: grade 2b view, intubated with video laryngoscope + bougie on second attempt.\nNo active vascular access devices documented.",
  anesthesia_history:
    "PONV after abdominal hysterectomy in 2021.\nPatient requests pre-op anxiolysis.\nNo history of malignant hyperthermia or awareness.",
  past_medical_history:
    "CAD with NSTEMI in 2028; DES to mid LAD, no angina since.\nParoxysmal atrial fibrillation.\nHTN.\nType 2 diabetes on basal insulin and semaglutide.\nCKD stage 3a (baseline creatinine about 1.2-1.3).\nModerate OSA on CPAP.\nIron-deficiency anemia related to colon cancer.",
  past_surgical_history:
    "2021 total abdominal hysterectomy.\n2026 laparoscopic ventral hernia repair.\n2030 colonoscopy with biopsy.",
  social_history:
    "Former smoker, 15 pack-years, quit 2018.\nNo alcohol or recreational drug use.\nFunctional capacity about 4 METs; can climb one flight of stairs slowly.",
  cardiopulmonary_data:
    "TTE 2030-02-15: LVEF 52%, mild concentric LVH, mild left atrial enlargement, no significant valvular disease.\nECG 2030-03-01: sinus rhythm 68, QTc 438 ms.\nSleep study 2027: moderate OSA, AHI 22/hr.",
  labs:
    "Hgb 9.8 g/dL (2030-03-01), platelets 242 K/uL (2030-03-01).\nCreatinine 1.28 mg/dL (2030-03-01), eGFR 46 mL/min/1.73m^2.\nINR 1.1 (2030-03-01), A1c 6.9% (2030-02-14).",
  vitals:
    "2030-03-01 10:14: BP 138/76, MAP 97, HR 68 sinus, RR 16, Temp 36.7 C, SpO2 98% on room air.",
  medications:
    "Apixaban 5 mg BID; instructed to hold 72 hours pre-op.\nMetoprolol succinate 50 mg daily.\nAspirin 81 mg daily.\nAtorvastatin 80 mg nightly.\nInsulin glargine 14 units nightly.\nSemaglutide weekly.\nFerrous sulfate 325 mg every other day.",
  other_considerations:
    "Full code and has decision-making capacity.\nDaughter Elena Torres is surrogate if needed.\nPregnancy not applicable.",
};

const TUTORIAL_CHAT_SECTION_CONTENT: Record<ChartReviewSectionKey, string> = {
  patient_info:
    "- Maria Torres is a 68-year-old Spanish-speaking female scheduled for robotic right hemicolectomy on 2030-03-07. (Source: Pre-op Clinic Note, 2030-03-01)\n- Biometrics: height 160 cm, weight 92.0 kg, BMI 35.9 kg/m^2. (Source: Pre-op Vitals, 2030-03-01)\n- ASA 3: CAD with prior DES, paroxysmal AF on anticoagulation, CKD3a, OSA, and active anemia from colon cancer without current organ failure. (Source: Pre-op Clinic Note, 2030-03-01)",
  indication:
    "- Cecal adenocarcinoma after colonoscopy for symptomatic iron-deficiency anemia and intermittent melena. (Source: Colonoscopy Report, 2030-01-31)\n- Elective oncologic resection planned. (Source: Surgical Oncology Note, 2030-02-22)",
  recent_events:
    "- 2030-01-29: Presented with fatigue, dyspnea on exertion, and melena; Hgb 7.9 g/dL; admitted for symptomatic anemia. (Source: ED Note, 2030-01-29)\n- 2030-01-30: Transfused 1 unit PRBC with improvement in symptoms. (Source: Transfusion Record, 2030-01-30)\n- 2030-01-31: Colonoscopy identified friable cecal mass; biopsy later confirmed adenocarcinoma. (Source: Colonoscopy Report, 2030-01-31)\n- 2030-02-20: ED visit for atrial fibrillation with RVR, HR 146; rate controlled with IV metoprolol and discharged on increased oral metoprolol. (Source: ED Note, 2030-02-20)\n- 2030-02-26: Cardiology cleared patient for surgery; no active angina or heart failure symptoms. (Source: Cardiology Note, 2030-02-26)\n- 2030-03-01: Pre-op clinic documented stable symptoms, no recurrent bleeding, and good CPAP adherence. (Source: Pre-op Clinic Note, 2030-03-01)",
  red_flags:
    "- Prior difficult intubation: grade 2b laryngoscopic view, bougie-assisted intubation on second attempt. (Source: Anesthesia Record, 2026-05-18)\n- Paroxysmal atrial fibrillation on apixaban with recent RVR episode on 2030-02-20. (Source: ED Note, 2030-02-20)\n- CAD with prior LAD drug-eluting stent in 2028; continue beta-blocker and aspirin. (Source: Cardiology Note, 2030-02-26)\n- Moderate OSA on home CPAP. (Source: Sleep Medicine Note, 2027-09-14)\n- Iron-deficiency anemia with most recent Hgb 9.8 g/dL. (Source: CBC, 2030-03-01)",
  allergies:
    "- Penicillin: rash. (Source: Allergy List, 2030-03-01)\n- Lisinopril: cough. (Source: Allergy List, 2030-03-01)",
  airway:
    "- Airway exam: Mallampati III, mouth opening >3 fingerbreadths, thyromental distance >3 fingerbreadths, full neck ROM, chipped upper incisors. (Source: Pre-op Clinic Note, 2030-03-01)\n- 2026-05-18 OR: Mac 3 yielded grade 2b view; intubated with video laryngoscope + bougie, 2 attempts, no hypoxemia. (Source: Anesthesia Record, 2026-05-18)\n- No active vascular access devices documented. (Source: LDA Flowsheet, 2030-03-01)",
  anesthesia_history:
    "- PONV after abdominal hysterectomy, treated with ondansetron. (Source: PACU Note, 2021-08-12)\n- Requests pre-op anxiolysis. (Source: Pre-op Clinic Note, 2030-03-01)\n- No history of MH, awareness, or perioperative bronchospasm. (Source: Anesthesia History Review, 2030-03-01)",
  past_medical_history:
    "- 2028: NSTEMI with DES to mid LAD; no recurrent angina, EF preserved. (Source: Cardiology Note, 2030-02-26)\n- Paroxysmal atrial fibrillation, rate controlled on metoprolol; anticoagulated with apixaban. (Source: Cardiology Note, 2030-02-26)\n- CKD stage 3a, baseline creatinine 1.2-1.3 mg/dL. (Source: Nephrology Note, 2029-11-05)\n- Type 2 diabetes, A1c 6.9%. (Source: Endocrinology Note, 2030-02-14)\n- Moderate OSA on nightly CPAP. (Source: Sleep Medicine Note, 2027-09-14)\n- Iron-deficiency anemia secondary to colon cancer. (Source: Hospital Discharge Summary, 2030-02-01)",
  past_surgical_history:
    "- 2021-08-12: Total abdominal hysterectomy. (Source: Surgical History)\n- 2026-05-18: Laparoscopic ventral hernia repair. (Source: Operative Note)\n- 2030-01-31: Colonoscopy with biopsy. (Source: Procedure Report)",
  social_history:
    "- Former cigarette smoker, 15 pack-years, quit 2018. (Source: Pre-op Clinic Note, 2030-03-01)\n- No alcohol misuse or recreational drug use documented. (Source: Pre-op Clinic Note, 2030-03-01)\n- Functional capacity about 4 METs; climbs one flight of stairs slowly. (Source: Cardiology Note, 2030-02-26)",
  cardiopulmonary_data:
    "- TTE (2030-02-15): LVEF 52%, mild concentric LVH, mild LA enlargement, normal RV function, no significant valvular disease. (Source: Echocardiogram, 2030-02-15)\n- ECG (2030-03-01): sinus rhythm 68 bpm, PR 182 ms, QRS 92 ms, QTc 438 ms, no ischemic ST-T changes. (Source: ECG, 2030-03-01)\n- Pharmacologic stress PET (2029-06-18): no reversible ischemia. (Source: PET Stress Test, 2029-06-18)\n- Sleep study (2027-09-14): AHI 22/hr, moderate OSA. (Source: Sleep Study, 2027-09-14)",
  labs:
    "- Hemoglobin 9.8 g/dL, hematocrit 31%, platelets 242 K/uL. (Source: CBC, 2030-03-01)\n- INR 1.1, PT 13.8 sec. (Source: Coagulation Panel, 2030-03-01)\n- Creatinine 1.28 mg/dL, BUN 24 mg/dL, eGFR 46 mL/min/1.73m^2. (Source: BMP, 2030-03-01)\n- A1c 6.9%. (Source: Endocrinology Labs, 2030-02-14)\n- Type and screen: O positive, antibody screen negative. (Source: Blood Bank, 2030-03-01)",
  vitals:
    "- 2030-03-01 10:14: BP 138/76, MAP 97, HR 68 sinus, RR 16, Temp 36.7 C, SpO2 98%, respiratory support room air. (Source: Vitals Flowsheet, 2030-03-01)",
  medications:
    "- Apixaban 5 mg PO BID for AF; last documented dose 2030-03-03 20:00; hold 72 hours pre-op. (Source: Cardiology Pre-op Plan, 2030-03-04)\n- Metoprolol succinate 50 mg PO daily; continue day of surgery. (Source: Cardiology Note, 2030-02-26)\n- Aspirin 81 mg PO daily; continue. (Source: Cardiology Note, 2030-02-26)\n- Atorvastatin 80 mg PO nightly. (Source: Medication List, 2030-03-01)\n- Insulin glargine 14 units SC nightly; reduce night-before dose per pre-op instructions. (Source: Pre-op Clinic Note, 2030-03-01)\n- Semaglutide 1 mg weekly; last documented dose 2030-02-27 09:00; held 7 days pre-op. (Source: Medication Reconciliation, 2030-03-01)",
  other_considerations:
    "- Goals of care: has capacity, full code, daughter Elena Torres is surrogate if needed. (Source: Pre-op Clinic Note, 2030-03-01)\n- Pregnancy status: not applicable, prior hysterectomy. (Source: Surgical History, 2021-08-12)",
};

export const TUTORIAL_INITIAL_PLAN_TEXT =
  "General anesthesia with endotracheal tube for robotic right hemicolectomy. Standard ASA monitors, two peripheral IVs, continue beta-blocker, hold apixaban per pre-op instructions, multimodal analgesia, and PACU recovery.";

export const TUTORIAL_UPDATED_PLAN_TEXT =
  "General anesthesia with endotracheal tube for robotic right hemicolectomy. Prepare videolaryngoscope and bougie up front given the prior grade 2b intubation. Continue metoprolol, aspirin, and statin; confirm apixaban last taken the evening of 2030-03-03 and semaglutide held since 2030-02-27. Two large-bore IVs, active type and screen, multimodal analgesia, postoperative telemetry, and CPAP in PACU.";

export const TUTORIAL_REVIEWER_PLAN_TEXT =
  "Agree with general anesthesia for robotic right hemicolectomy. I would verify the anticoagulant and GLP-1 hold intervals, have videolaryngoscope and bougie immediately available, continue beta-blocker/statin therapy, keep the type and screen active, and plan postoperative telemetry with CPAP in PACU.";

export function buildTutorialManualSections() {
  return buildTutorialSectionsFromContent(TUTORIAL_MANUAL_SECTION_CONTENT);
}

export function buildTutorialChatSections() {
  return buildTutorialSectionsFromContent(TUTORIAL_CHAT_SECTION_CONTENT);
}

export function buildTutorialChatEhrRawText() {
  return CHART_REVIEW_SECTIONS.map(
    (section) => {
      const sectionKey = section.key as ChartReviewSectionKey;
      return `${section.markdownHeader}\n${TUTORIAL_CHAT_SECTION_CONTENT[sectionKey]}`;
    },
  ).join("\n\n");
}

export function buildTutorialStudyPromptText(promptTemplate: string) {
  return formatDisplayedStudyPromptText({
    promptTemplate,
    procedureName: TUTORIAL_CREATE_CASE_VALUES.procedure_name,
    procedureDate: TUTORIAL_CREATE_CASE_VALUES.procedure_date,
  });
}

export function buildTutorialUtilityQuestionnaire(): UtilityQuestionnaire {
  return normalizeUtilityQuestionnaire({
    sections: [
      {
        key: "patient_info",
        rating: "Not Helpful",
        rationale: { value: "", explicit_blank: false },
      },
      {
        key: "indication",
        rating: "Not Helpful",
        rationale: { value: "", explicit_blank: false },
      },
      {
        key: "recent_events",
        rating: "Helpful",
        harm_severity: 0,
        operational_consequence: 0,
        rationale: {
          value:
            "ChatEHR rebuilt the 90-day timeline and made the recent AF with RVR visit and prior transfusion easy to see in one place.",
          explicit_blank: false,
        },
      },
      {
        key: "red_flags",
        rating: "Helpful",
        harm_severity: 0,
        operational_consequence: 0,
        rationale: {
          value:
            "The red-flags section consolidated the anticoagulation, OSA, anemia, CAD, and difficult-airway issues that mattered for anesthetic planning.",
          explicit_blank: false,
        },
      },
      {
        key: "allergies",
        rating: "Not Helpful",
        rationale: { value: "", explicit_blank: false },
      },
      {
        key: "airway",
        rating: "Helpful",
        harm_severity: 0,
        operational_consequence: 0,
        rationale: {
          value:
            "ChatEHR pulled the prior videolaryngoscope-plus-bougie intubation note, which directly changed the airway setup I would request in the room.",
          explicit_blank: false,
        },
      },
      {
        key: "anesthesia_history",
        rating: "Not Helpful",
        rationale: { value: "", explicit_blank: false },
      },
      {
        key: "past_medical_history",
        rating: "Not Helpful",
        rationale: { value: "", explicit_blank: false },
      },
      {
        key: "past_surgical_history",
        rating: "Not Helpful",
        rationale: { value: "", explicit_blank: false },
      },
      {
        key: "social_history",
        rating: "Not Helpful",
        rationale: { value: "", explicit_blank: false },
      },
      {
        key: "cardiopulmonary_data",
        rating: "Helpful",
        harm_severity: 0,
        operational_consequence: 0,
        rationale: {
          value:
            "It surfaced the latest TTE, stress testing, and cardiology clearance together, which reduced time spent hopping between separate notes.",
          explicit_blank: false,
        },
      },
      {
        key: "labs",
        rating: "Helpful",
        harm_severity: 0,
        operational_consequence: 0,
        rationale: {
          value:
            "The lab summary highlighted the current hemoglobin, creatinine, and active type and screen without additional chart digging.",
          explicit_blank: false,
        },
      },
      {
        key: "vitals",
        rating: "Not Helpful",
        rationale: { value: "", explicit_blank: false },
      },
      {
        key: "medications",
        rating: "Helpful",
        harm_severity: 0,
        operational_consequence: 0,
        rationale: {
          value:
            "The exact last-dose timing for apixaban and semaglutide was particularly useful for finalizing the perioperative medication plan.",
          explicit_blank: false,
        },
      },
      {
        key: "other_considerations",
        rating: "Not Helpful",
        rationale: { value: "", explicit_blank: false },
      },
    ],
    near_miss: false,
    near_miss_rationale: { value: "", explicit_blank: false },
    clinical_impact: "Refined Plan",
    clinical_impact_harm_severity: 1,
    clinical_impact_operational_consequence: 1,
    clinical_impact_rationale: {
      value:
        "ChatEHR did not change the decision to proceed with general anesthesia, but it refined the plan by surfacing the prior bougie-assisted intubation and the exact anticoagulant/GLP-1 hold timing.",
      explicit_blank: false,
    },
  });
}

export function buildTutorialEfficiencyQuestionnaire(): EfficiencyQuestionnaire {
  return normalizeEfficiencyQuestionnaire({
    additional_manual_chart_review: true,
    reason: {
      value:
        "I still opened the original chart to confirm the prior airway note and the exact timing of the last apixaban dose before finalizing the plan.",
      explicit_blank: false,
    },
  });
}
