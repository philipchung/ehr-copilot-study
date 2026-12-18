export const STUDY_TERMINOLOGY = {
  studyRater: "study rater",
  studyRaters: "study raters",
  anesthetist: "anesthetist",
  anesthetists: "anesthetists",
  evaluator: "evaluator",
  evaluators: "evaluators",
  anesAAssignee: "Anes-A assignee",
} as const;

export function countedTerm(
  count: number,
  singular: string,
  plural = `${singular}s`,
) {
  return `${count} ${count === 1 ? singular : plural}`;
}
