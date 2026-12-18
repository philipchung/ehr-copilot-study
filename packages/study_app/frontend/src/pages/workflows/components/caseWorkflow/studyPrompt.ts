type FormatStudyPromptTextArgs = {
  promptTemplate: string;
  procedureName: string | null | undefined;
  procedureDate: string | null | undefined;
};

export function formatDisplayedStudyPromptText(args: FormatStudyPromptTextArgs) {
  const procedureName = args.procedureName?.trim();
  const procedureDate = args.procedureDate?.trim();

  if (!procedureName || !procedureDate) {
    return args.promptTemplate;
  }

  let formattedPrompt = args.promptTemplate;
  for (const [placeholder, replacement] of [
    ["[PROCEDURE]", procedureName],
    ["[Procedure]", procedureName],
    ["[DATE]", procedureDate],
    ["[Date]", procedureDate],
  ] as const) {
    formattedPrompt = formattedPrompt.replaceAll(placeholder, replacement);
  }

  return formattedPrompt;
}
