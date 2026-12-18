import { describe, expect, it } from "vitest";

const reliabilityCopySources = import.meta.glob<string>(
  [
    "../../../../../pageUtils.ts",
    "../../../../../components/workflows/**/*.{ts,tsx}",
    "../../../../../pages/workflows/components/**/*.{ts,tsx}",
    "../../../../../stores/workflowSyncQueue.ts",
  ],
  {
    query: "?raw",
    import: "default",
    eager: true,
  },
);

const bannedReliabilityPhrases = [
  "stable internet",
  "check your connection",
  "your connection is stable",
  "cannot connect to the internet",
  "connection is stable",
  "slow or unstable connection",
];

function displayPath(globPath: string) {
  const sourceRoot = "../../../../../";
  return globPath.startsWith(sourceRoot)
    ? globPath.slice(sourceRoot.length)
    : globPath.replace(/^(\.\.\/)+/, "");
}

function isProductionWorkflowReliabilitySource(globPath: string) {
  return (
    !globPath.includes("/__tests__/") &&
    !globPath.endsWith(".test.ts") &&
    !globPath.endsWith(".test.tsx") &&
    !globPath.includes("/testUtils/")
  );
}

function bannedPhraseMatches(path: string, source: string) {
  return source.split(/\r?\n/).flatMap((line, lineIndex) => {
    const normalizedLine = line.toLowerCase();
    return bannedReliabilityPhrases.flatMap((phrase) =>
      normalizedLine.includes(phrase)
        ? [`${path}:${lineIndex + 1} matched "${phrase}": ${line.trim()}`]
        : [],
    );
  });
}

describe("workflow reliability copy policy", () => {
  it("does not reintroduce user-connection blame in workflow reliability copy", () => {
    const matches = Object.entries(reliabilityCopySources)
      .filter(([globPath]) => isProductionWorkflowReliabilitySource(globPath))
      .flatMap(([globPath, source]) => bannedPhraseMatches(displayPath(globPath), source));

    expect(matches).toEqual([]);
  });
});
