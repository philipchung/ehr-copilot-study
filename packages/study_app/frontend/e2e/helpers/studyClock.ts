import { type Page } from "@playwright/test";

export async function setStudyClock(page: Page, overrideUtc: string, reason = "playwright set") {
  return page.evaluate(
    async ({ overrideUtc, reason }) => {
      const response = await fetch("/api/admin/operations/study-clock", {
        method: "PUT",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-Study-App-CSRF": "1",
        },
        body: JSON.stringify({ override_utc: overrideUtc, reason }),
      });
      if (!response.ok) {
        throw new Error(await response.text());
      }
      return response.json();
    },
    { overrideUtc, reason },
  );
}

export async function advanceStudyClock(page: Page, minutes: number, reason = "playwright advance") {
  return page.evaluate(
    async ({ minutes, reason }) => {
      const response = await fetch("/api/admin/operations/study-clock/advance", {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-Study-App-CSRF": "1",
        },
        body: JSON.stringify({ minutes, reason }),
      });
      if (!response.ok) {
        throw new Error(await response.text());
      }
      return response.json();
    },
    { minutes, reason },
  );
}

export async function resetStudyClock(page: Page, reason = "playwright reset") {
  return page.evaluate(
    async ({ reason }) => {
      const response = await fetch("/api/admin/operations/study-clock/reset", {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-Study-App-CSRF": "1",
        },
        body: JSON.stringify({ reason }),
      });
      if (!response.ok) {
        throw new Error(await response.text());
      }
      return response.json();
    },
    { reason },
  );
}
