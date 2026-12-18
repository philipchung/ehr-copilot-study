"""Shared constants for the study app."""

# ruff: noqa: E501

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_BLOCK_CLOSE_GRACE_MINUTES = 60
DEFAULT_REVIEWER_TASK_DUE_DAYS = 7
DEFAULT_COMPONENT_1_GOAL_CASES = 250
DEFAULT_COMPONENT_2_GOAL_CASES = 60
DEFAULT_COMPONENT_3_GOAL_CASES = 60
DEFAULT_COMPONENT_4_GOAL_CASES = 60
DEFAULT_PERSONAL_GOAL_ANES_A_CASES = 8
DEFAULT_PERSONAL_GOAL_ANES_B_CASES = 8
DEFAULT_PERSONAL_GOAL_ANES_C_CASES = 2
DEFAULT_PERSONAL_GOAL_ANES_D_CASES = 2
STUDY_BLOCK_START_WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


@dataclass(slots=True, frozen=True)
class SectionDefinition:
    key: str
    label: str
    markdown_header: str


CHART_REVIEW_SECTIONS: tuple[SectionDefinition, ...] = (
    SectionDefinition("patient_info", "Patient Info", "## Patient Info"),
    SectionDefinition("indication", "Indication", "## Indication"),
    SectionDefinition("recent_events", "Recent Events", "## Recent Events"),
    SectionDefinition("red_flags", "Red Flags", "## Red Flags"),
    SectionDefinition("allergies", "Allergies", "## Allergies"),
    SectionDefinition("airway", "Airway & Lines", "## Airway & Lines"),
    SectionDefinition("anesthesia_history", "Anesthesia History", "## Anesthesia History"),
    SectionDefinition("past_medical_history", "Past Medical History", "## Past Medical History"),
    SectionDefinition("past_surgical_history", "Past Surgical History", "## Past Surgical History"),
    SectionDefinition("social_history", "Social History", "## Social History"),
    SectionDefinition("cardiopulmonary_data", "Cardiopulmonary Data", "## Cardiopulmonary Data"),
    SectionDefinition("labs", "Labs", "## Labs"),
    SectionDefinition("vitals", "Vitals", "## Vitals"),
    SectionDefinition("medications", "Medications", "## Medications"),
    SectionDefinition("other_considerations", "Other Considerations", "## Other Considerations"),
)

SECTION_KEYS: tuple[str, ...] = tuple(section.key for section in CHART_REVIEW_SECTIONS)
SECTION_LABELS: tuple[str, ...] = tuple(section.label for section in CHART_REVIEW_SECTIONS)
SECTION_HEADER_MAP: dict[str, str] = {
    section.markdown_header: section.key for section in CHART_REVIEW_SECTIONS
}

UTILITY_RATINGS: tuple[str, ...] = ("Helpful", "Not Helpful", "Harmful")
CLINICAL_IMPACT_OPTIONS: tuple[str, ...] = (
    "Changed Plan",
    "Refined Plan",
    "Confirmed Plan",
    "No Impact",
)

STUDY_PROMPT_TEXT = """You are an anesthesiologist performing a pre-op chart review for your patient's upcoming procedure.
- Procedure: [PROCEDURE]
- Procedure Date: [DATE]

Task: Systematically search all documentation sources. Create a clinical note using the markdown template. Avoid editorializing and respond in a pragmatic and terse style.

Template: Follow the markdown template and do not edit heading names or layout. Do not add text outside of the template. Format content in each markdown section as bulleted lists. Existing bullets describe required items with specific instructions after the “:”. Square brackets “[field]” denote fields in the template which should be filled with patient data. When asked to clinically interpret patient data, synthesize and think about the data before responding.

Time References: Relative time references (e.g. "past 90 days," "most recent") are anchored to the Procedure Date. Display dates as YYYY-MM-DD and times as HH:MM AM/PM; do not output ISO 8601 timestamps. Only provide times if explicitly asked.

Data Formatting: Unless otherwise specified, all labs, vitals, body measurements, hemodynamics, and diagnostics (e.g. EF, RVSP, RA/PA/PCWP, CI, PVR) must be reported as one numeric value from the most recent source. Avoid reporting ranges, trends, or averages. Do not cite sources at the end of each line.

# OVERVIEW
## Patient Info:
[Name] is a [Age-year-old] [Language]-speaking [Sex] scheduled for [Summarize procedure name + retain laterality if stated] on [Date].
- Biometrics: 
   - Height: [Height ft/in] [Height cm]
   - Weight: [Weight kg]
   - BMI: [BMI (kg/m²)]
- ASA Class: 
   - ASA [Clinically interpret patient data and assign ASA Physical Status Classification 1-6. Append ‘E’ if emergency case].
   - Justification: [Assess the patient’s state at the time of surgery and provide a 1 sentence justification. Clinically interpret patient data to make your decision. Do not simply reference pre-recorded ASA classifications found in the chart].

## Indication:
Describe the indication for this procedure in 1-2 sentences and its urgency (elective, urgent, or emergent).

## Recent Events:
- Summary: Clinically interpret patient data. State the patient class (Inpatient, Observation, Emergency Department, Outpatient). Provide a 1-2 sentence clinical synthesis of the patient’s overall disease trajectory. Include major clinical transitions and response to interventions. Integrate events into a unified narrative describing evolution of conditions (e.g., decompensation, interventions, recovery, or stability), key turning points, and overall treatment response. 
- Clinical Timeline: Construct strictly chronological, date-anchored timeline of key clinical events relevant to perioperative and anesthetic management. Each date may appear only once in the final output; all events for that date must be combined into a single semicolon-separated summary. Only include major clinical changes that impact acuity, physiologic stability, or anesthetic risk, including (but not limited to) procedures (with indication and outcome), airway/ventilation changes, hemodynamic instability (shock, vasopressors with doses if notable), cardiac arrest/ROSC, major infections with organism and treatment changes, transfusions, dialysis initiation or major changes, mechanical circulatory support, and ICU-level transfers or escalation/de-escalation of care. For each event, integrate brief objective data only when it changes management (e.g., peak lactate, pressor requirement). Omit routine labs, minor medication adjustments, redundant daily details, and stable interval events.

## Red Flags:
Clinically interpret patient data. Scan the chart for high-risk ‘red flag’ findings that meaningfully impact anesthesia planning, management, or post-operative disposition, including the following (but not limited to): airway difficulty or prior airway failure; aspiration risk requiring RSI or altered induction; cardiopulmonary instability requiring modified induction or monitoring (e.g., shock, high ventilatory support, pulmonary hypertension, decompensated HF); active vasopressor/inotrope use; significant anticoagulation/coagulopathy affecting neuraxial or bleeding strategy; severe OSA/OHS requiring postoperative airway planning; ESRD or severe hepatic failure with physiologic instability affecting drug/volume management; neurologic conditions affecting airway protection or positioning; implanted devices requiring intraoperative management changes (e.g., LVAD, ICD); active sepsis affecting hemodynamics; transfusion limitation or anticipated massive bleeding risk; difficult vascular access affecting induction/resuscitation; recent major cardiac or neurologic events only if they change anesthetic timing or risk. Generate a list of these red flags, and include pertinent clinical information for each one.

## Allergies:
List all allergens (Drug, Food, Latex). Format as a bulleted list “- [allergy]:[reaction type & severity]”. If no allergies, respond “None”.

# DETAILS
## Airway & Lines:
- Current Airway: Current airway (e.g. Intubated, Tracheostomy cuffed vs. uncuffed, etc.) and when it was placed. Format as “[Date] [Context/Location] [Device type + size].” If there is no current airway, respond “None”.
- Airway Exam:
  - Mallampati: [score]
  - Neck: [thyromental distance, neck circumference; neck range of motion]
  - Oropharynx/Jaw: [mouth opening, jaw protrusion]
  - Dentition: [dental findings]
  - Face: [facial hair, facial features/deformity]
- Airway History: List all documented prior intubation attempts across all encounters in chronological order; do not omit or combine events. Format as sub-bullets "[Date] [Context/Location]: [Device(s)] [ETT size/type] - [# attempts] - [Adjuncts] - [Cormack-Lehane grade] - [Outcome & Adverse events]". Identify any difficult airway/mask ventilation.
- Lines: Extract all currently present lines, drains, and devices from the most recent documentation across flowsheets, progress notes, operative reports, and nursing notes. Do not restrict to “Active” status. Include all devices documented as present on the most recent date (e.g., PIVs, central lines, arterial lines, urinary catheters, ostomies, chest tubes, feeding tubes, drains, wound vacs). List each device separately; do not group or summarize. Format as “[Site] [Laterality] [Device Type] [Gauge if available] – Inserted: [Date]”. Omit insertion date if not documented. Exclude clearly removed devices. Include access difficulties or limb restrictions when documented, with site and rationale.

## Anesthesia History:
- Patient Concerns/Preferences: [Summary of patient requests (e.g., anxiolysis).]
- PONV: [Prior PONV or risk factors. Describe severity, treatments, and response.]
- Positioning: [Conditions/concerns affecting positioning for intubation or surgery.]
- Frailty: [Frailty, nutritional, and delirium concerns.]
- Anesthesia Complications: [History of any other intra-op, PACU, or regional anesthesia complications (e.g., hypotension, bronchospasm, awareness, delayed emergence, bleeding, airway obstruction, delirium) with contributing factors, interventions, and outcomes. If no history of anesthesia complications, respond “None”.]

## Past Medical History:
Clinically interpret patient data. Scan the chart and generate a list of past medical conditions that are relevant to perioperative or anesthetic management. For each condition, provide a single-line bullet in the following structured format: “[Condition name]: [clinical course (important hospitalizations, procedures, or complications with dates); objective data (select labs, imaging, diagnostics, or medication requirements with values and dates only if clinically impactful); other details pertinent to periop care]”. Order conditions so that most important and relevant conditions to anesthetic management appear earlier. Do not pull information from the external C-CDA problems lists, results, or meds.

## Past Surgical History:
Chronologic list of all prior surgical procedures. Format as a bulleted list "- [Date] –  [Procedure]". Group similar procedures when appropriate. If no prior surgeries, respond “None”.

## Social History:
- Tobacco: [Status, type, pack-years, duration.]
- Alcohol: [Status, amount/frequency, withdrawal hx.]
- Recreational substances: Format as sub-bullets “- [Substance]: [status, route, amount/frequency, duration, withdrawal hx]”. If the patient does not use substances, respond “None” or “Never”.
- Functional capacity: [METs or exercise tolerance as documented; stair-climbing; wheelchair dependence; ADL assistance.]

## Cardiopulmonary Data:
Format as “[Study Type] ([Date]): [Findings]”. If the patient does not have the study done, respond “None”.
- Structural Imaging: Most recent TTE, TEE, stress echo, and cardiac MRI (if available) with date(s), EF, LV size, LV hypertrophy, RWMA territories, LVOT gradient (resting/provoked), diastolic function grade, RV size/function (include TAPSE if numeric), RA/LA size, AVA (if AS), peak/mean gradients, regurg severity, RVSP, mPAP (if estimated), shunts (direction), thrombus (location), aortic root diameter, ascending aorta diameter, pericardial effusion size, prosthetic valve function, vegetations.
- 12-Lead Electrocardiogram (ECG): Most recent 12-lead ECG with date, rate, rhythm, axis, PR/QRS/QTc, and wave or ST-T abnormalities.
- Ischemic Evaluation: Most recent stress test, coronary CTA, and cardiac catheterization with study date, findings (e.g. LM, LAD, LCx, RCA stenosis percentages; graft patency; LVEDP; RA/RV/PA pressures; PCWP; cardiac output (method); cardiac index; PVR; SVR)
- Rhythm Assessment: Implanted devices (pacemaker, ICD, CRT, holter, zio patch, loop) with mode, type, manufacturer, indication, and implant date. Summarize most recent device interrogation with date, pacemaker dependence (yes/no), mode/settings (e.g., DOO), magnet response, underlying rhythm, pacing burden %, battery longevity & periop reprogramming plan. 
- Pulmonary Studies: Most recent PFTs (type/date; FEV1, FVC, FEV1/FVC, DLCO; obstruction/restriction), sleep studies (AHI), and chest imaging (CXR, CT) with clinically significant findings.

## Labs:
Format as "[Lab]: [value] ([Date])”. Extract only from discrete lab, microbiology, and blood bank results (not notes) and report the single most recent value prior to the system reference date. If the patient does not have the study done, respond “None”.
- Hgb/Hct/Platelets: single values + dates.
- Coagulation: Single values + dates.
- Creatinine: Most recent single value + date; baseline; AKI/CKD status; dialysis dependence with last iHD date & UF quantity.
- Other abnormal labs: List most recent abnormal / peri-op relevant values + dates (e.g. Na, K, Mg, iCa, LFTs, BNP, troponin, ABG/VBG (pH, PaO2, PaCO2, HCO3), lactate, glucose, A1C, INR/PTT, culture data). Do not list normals, trends, ranges, panels, or repeats.
- Transfusion: Separately extract and report blood bank results with collection timestamps: ABO/Rh typing, antibody screens, type and screen, and crossmatched products. Include the expiration date of the type and screen.

## Vitals:
- Please retrieve the single most recent vitals set from the provided records by searching the External C-CDA section titled ‘Last Filed Vital Signs’ (and/or ‘Vital Signs’ if needed). Recency rule: select the entry with the latest ‘Time Taken’ (or ‘Date Recorded’ if that’s the timestamp used). Return the complete set of vitals listed in that latest row/record using the following format: "Latest: Blood Pressure: [Value], Heart Rate: [Value], Temperature: [Value]°C, Respiratory Rate: [Value], Oxygen Saturation: [Value]%." Please ensure these values are extracted from the same time point and column. 
- Trends (last 24 hrs): Clinically interpret data. Scan all vital signs recorded in the past 24 hours and briefly describe the range for each vital.

## Medications:
Extract and reconcile all active medications from MAR (scheduled, infusions, PRNs given within 48h), outpatient med list, admission reconciliation, and recent notes. Define active as currently ordered inpatient meds, recently administered PRNs (≤48h), and outpatient meds not documented as discontinued/held. Do not omit meds present in only one source; deduplicate using most recent data (prioritize MAR > inpatient orders > med rec). Output as bulleted lists grouped as “Inpatient meds:” and “Outpatient meds:”. List each medication as its own bullet in the format “[Medication] ([dose] [route] [frequency or infusion rate]; Last Admin/Taken: [date/time])”. Do not combine multiple medications into one bullet. Include all meds, ensuring capture of high-impact classes (anticoagulants, antiplatelets, antibiotics, antiarrhythmics, beta-blockers, ACEi/ARB/ARNI, diuretics, insulin, steroids, immunosuppressants, SGLT2i, GLP-1), with exact last dose time and a brief peri-op hold plan. Include dose, route, frequency, rate (if infusion), and indication if available. Exclude discontinued meds and PRNs without recent use. Ensure no duplicates and no missed MAR or outpatient meds.

## Other Considerations:
Complete the two items below. If relevant, add additional bullet point items for patient-specific considerations that have not previously been mentioned.
- Goals of Care: Capacity (yes/no, reason); surrogate/DPOA (name, relationship, contact info); code status; goals/advanced directives.
- Pregnancy Status: Pregnant/postpartum/breastfeeding (yes/no/NA); gestational age; pregnancy test result/date."""
