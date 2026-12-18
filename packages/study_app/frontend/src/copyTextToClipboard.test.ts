import { afterEach, describe, expect, it, vi } from "vitest";

import { copyTextToClipboard } from "./copyTextToClipboard";

function installClipboard(writeText: ReturnType<typeof vi.fn>) {
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
}

function installExecCommand(execCommand: ReturnType<typeof vi.fn>) {
  Object.defineProperty(document, "execCommand", {
    configurable: true,
    value: execCommand,
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: undefined,
  });
  Reflect.deleteProperty(document, "execCommand");
});

describe("copyTextToClipboard", () => {
  it("attempts the legacy copy path even when clipboard write succeeds", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    const execCommand = vi.fn().mockReturnValue(true);

    installClipboard(writeText);
    installExecCommand(execCommand);

    await expect(copyTextToClipboard("study prompt")).resolves.toBe(true);

    expect(writeText).toHaveBeenCalledWith("study prompt");
    expect(execCommand).toHaveBeenCalledWith("copy");
  });

  it("reports success when clipboard write succeeds and legacy copy is unavailable", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    installExecCommand(vi.fn().mockReturnValue(false));

    installClipboard(writeText);

    await expect(copyTextToClipboard("study prompt")).resolves.toBe(true);
  });

  it("falls back to legacy copy when clipboard write fails", async () => {
    const writeText = vi.fn().mockRejectedValue(new Error("permission denied"));
    const execCommand = vi.fn().mockReturnValue(true);

    installClipboard(writeText);
    installExecCommand(execCommand);

    await expect(copyTextToClipboard("study prompt")).resolves.toBe(true);

    expect(execCommand).toHaveBeenCalledWith("copy");
  });

  it("reports failure when both copy paths fail", async () => {
    const writeText = vi.fn().mockRejectedValue(new Error("permission denied"));
    installExecCommand(vi.fn().mockReturnValue(false));

    installClipboard(writeText);

    await expect(copyTextToClipboard("study prompt")).resolves.toBe(false);
  });
});
