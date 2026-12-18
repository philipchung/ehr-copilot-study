export type SectionDefinition = {
  key: string;
  label: string;
  markdownHeader: string;
  tooltip: string;
};

export type SurgicalSpecialtyOption = {
  value: string;
  label: string;
  tooltip: string;
};

export const CHART_REVIEW_SECTIONS: SectionDefinition[] = [
  {
    key: "patient_info",
    label: "Patient Info",
    markdownHeader: "## Patient Info",
    tooltip:
      "High-level orientation to patient identity, current severity of illness, and surgery they are undergoing.",
  },
  {
    key: "indication",
    label: "Indication",
    markdownHeader: "## Indication",
    tooltip: "Reason the procedure is being performed and the urgency of the case.",
  },
  {
    key: "recent_events",
    label: "Recent Events",
    markdownHeader: "## Recent Events",
    tooltip: "Patient's clinical course over the last 90 days.",
  },
  {
    key: "red_flags",
    label: "Red Flags",
    markdownHeader: "## Red Flags",
    tooltip:
      "Anesthesia-relevant issues that significantly affect case planning and approach.",
  },
  {
    key: "allergies",
    label: "Allergies",
    markdownHeader: "## Allergies",
    tooltip: "Patient allergies and reaction type.",
  },
  {
    key: "airway",
    label: "Airway & Lines",
    markdownHeader: "## Airway & Lines",
    tooltip:
      "Current airway status, airway exam findings, prior airway management history, and active lines that affect anesthetic planning.",
  },
  {
    key: "anesthesia_history",
    label: "Anesthesia History",
    markdownHeader: "## Anesthesia History",
    tooltip:
      "Prior anesthesia-related issues including patient preferences, PONV, positioning, frailty issues, and prior perioperative complications.",
  },
  {
    key: "past_medical_history",
    label: "Past Medical History",
    markdownHeader: "## Past Medical History",
    tooltip:
      "Patient's medical conditions that materially affect perioperative risk or anesthetic management.",
  },
  {
    key: "past_surgical_history",
    label: "Past Surgical History",
    markdownHeader: "## Past Surgical History",
    tooltip:
      "Prior procedures that explain current anatomy, altered physiology, or prior complications related to peri-operative management.",
  },
  {
    key: "social_history",
    label: "Social History",
    markdownHeader: "## Social History",
    tooltip:
      "Substance use, dependence, or withdrawal issues relevant to perioperative risk.",
  },
  {
    key: "cardiopulmonary_data",
    label: "Cardiopulmonary Data",
    markdownHeader: "## Cardiopulmonary Data",
    tooltip:
      "Key recent cardiac and pulmonary testing such as echocardiograms, heart catheterizations, cardiac device interrogations, PFTs, sleep studies, etc.",
  },
  {
    key: "labs",
    label: "Labs",
    markdownHeader: "## Labs",
    tooltip: "Recent perioperatively relevant discrete labs and blood bank data.",
  },
  {
    key: "vitals",
    label: "Vitals",
    markdownHeader: "## Vitals",
    tooltip: "Recent patient baseline vitals.",
  },
  {
    key: "medications",
    label: "Medications",
    markdownHeader: "## Medications",
    tooltip: "Active medications that could affect perioperative and intraoperative care.",
  },
  {
    key: "other_considerations",
    label: "Other Considerations",
    markdownHeader: "## Other Considerations",
    tooltip:
      "Important issues affecting anesthetic planning not fully captured elsewhere, including but not limited to goals of care, code status, pregnancy-related status, etc.",
  },
];

export const UTILITY_RATINGS = ["Helpful", "Not Helpful", "Harmful"] as const;
export const CLINICAL_IMPACT_OPTIONS = [
  "Changed Plan",
  "Refined Plan",
  "Confirmed Plan",
  "No Impact",
] as const;

export const SURGICAL_SPECIALTY_OPTIONS = [
  {
    value: "General Surgery",
    label: "General Surgery",
    tooltip:
      "Includes abdominal, breast, colorectal, foregut, hepatobiliary, bariatric, hernia, surgical oncology, acute care, and abdominal transplant surgery cases such as liver and kidney transplant.",
  },
  {
    value: "Orthopedic Surgery & Podiatry",
    label: "Orthopedic Surgery & Podiatry",
    tooltip:
      "Includes fracture/trauma, arthroscopy, sports, hand and upper extremity, foot and ankle, total joint, deformity, podiatry, and orthopedic spine cases.",
  },
  {
    value: "Neurosurgery",
    label: "Neurosurgery",
    tooltip:
      "Includes open and OR-based cranial, spine, tumor, vascular, functional, pituitary, shunt, and peripheral nerve neurosurgery cases. Catheter-based neurointerventional procedures belong under Procedural Services (NORA).",
  },
  {
    value: "Cardiothoracic & Vascular Surgery",
    label: "Cardiothoracic & Vascular Surgery",
    tooltip:
      "Includes open cardiac, thoracic, vascular, and endovascular surgical cases, including CABG, valve, aortic surgery, VATS/thoracotomy, TEVAR, EVAR, peripheral vascular surgery, and ECMO cannulation/decannulation. Cath/EP procedures belong under Procedural Services (NORA).",
  },
  {
    value: "Urologic & Gynecologic Surgery",
    label: "Urologic & Gynecologic Surgery",
    tooltip:
      "Includes endourology, cystoscopy/ureteroscopy, prostatectomy, nephrectomy, pelvic reconstructive surgery, hysterectomy, prolapse/incontinence surgery, urogynecology, and gynecologic oncology cases.",
  },
  {
    value: "Head & Neck Surgery",
    label: "Head & Neck Surgery",
    tooltip:
      "Includes ENT/otolaryngology, sinus/FESS, airway/laryngeal procedures, ear surgery, mastoidectomy, cochlear implants, ophthalmology, dental, and oral/maxillofacial surgery cases.",
  },
  {
    value: "Cutaneous & Reconstructive Surgery",
    label: "Cutaneous & Reconstructive Surgery",
    tooltip:
      "Includes dermatologic surgery, plastic surgery, burn surgery, skin grafts, local/regional/free flap reconstruction, breast reconstruction, wound coverage, and other reconstructive cases.",
  },
  {
    value: "Procedural Services (NORA)",
    label: "Procedural Services (NORA)",
    tooltip:
      "Includes catheter-based and procedural-suite cases such as interventional radiology, neurointerventional procedures, cath/EP, GI/endoscopy, bronchoscopy/interventional pulmonology, imaging, and bedside procedural services, including TDC placement, angiography/embolization, thrombectomy, aneurysm coiling, GI endoscopy/ERCP, bronchoscopy/EBUS, cardiac ablation, pacemaker/ICD lead procedures, and Impella placement.",
  },
] as const satisfies readonly SurgicalSpecialtyOption[];

function markdownHeaderLevel(value: string) {
  const match = value.match(/^\s{0,3}(#{1,6})\s+\S/);
  return match ? match[1].length : null;
}

function normalizeHeaderText(value: string) {
  return value
    .trim()
    .replace(/^\s{0,3}#{1,6}\s*/, "")
    .replace(/^\s*(?:[-*]|\d+[.)])\s*/, "")
    .replace(/[*_`]/g, "")
    .replace(/\s*:\s*$/, "")
    .replace(/\s+/g, " ")
    .toLowerCase();
}

const LEGACY_HEADER_ALIASES = new Map<string, string>([
  [normalizeHeaderText("## Airway"), "airway"],
  [normalizeHeaderText("Airway"), "airway"],
]);

export function parseChatEhrMarkdown(rawText: string): {
  sections: Record<string, string>;
  parsedHeaders: string[];
  missingKeys: string[];
} {
  const lines = rawText.split(/\r?\n/);
  const headerMap = new Map(
    CHART_REVIEW_SECTIONS.map((section) => [normalizeHeaderText(section.markdownHeader), section.key]),
  );
  for (const section of CHART_REVIEW_SECTIONS) {
    headerMap.set(normalizeHeaderText(section.label), section.key);
  }
  for (const [header, key] of LEGACY_HEADER_ALIASES) {
    headerMap.set(header, key);
  }
  const collected = new Map(CHART_REVIEW_SECTIONS.map((section) => [section.key, [] as string[]]));
  const parsedHeaders: string[] = [];
  let currentKey: string | null = null;

  for (const line of lines) {
    const stripped = line.trim();
    const nextKey = headerMap.get(normalizeHeaderText(stripped));
    const headerLevel = markdownHeaderLevel(line);
    if (nextKey) {
      currentKey = nextKey;
      parsedHeaders.push(stripped);
      continue;
    }
    if (headerLevel === 1 || headerLevel === 2) {
      currentKey = null;
      continue;
    }
    if (currentKey) {
      collected.get(currentKey)?.push(line);
    }
  }

  const sections: Record<string, string> = {};
  for (const section of CHART_REVIEW_SECTIONS) {
    const value = collected.get(section.key)?.join("\n").trim() ?? "";
    if (value) {
      sections[section.key] = value;
    }
  }

  return {
    sections,
    parsedHeaders,
    missingKeys: CHART_REVIEW_SECTIONS.filter((section) => !sections[section.key]).map(
      (section) => section.key,
    ),
  };
}
