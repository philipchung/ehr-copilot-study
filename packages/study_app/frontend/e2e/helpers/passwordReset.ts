import { type Page } from "@playwright/test";

export async function clearEmailOutbox(page: Page) {
  await page.evaluate(async () => {
    const response = await fetch("/api/dev/email-outbox/clear", {
      method: "POST",
      credentials: "include",
      headers: { "X-Study-App-CSRF": "1" },
    });
    if (!response.ok) {
      throw new Error(await response.text());
    }
  });
}

export async function getPasswordResetLink(page: Page, email: string) {
  const url = new URL("/api/dev/email-outbox/password-reset-link", page.url());
  url.searchParams.set("email", email);
  const response = await page.request.get(url.toString());
  if (!response.ok()) {
    throw new Error(await response.text());
  }
  const payload = (await response.json()) as { link: string };
  return payload.link;
}

export function extractPasswordResetToken(link: string) {
  const url = new URL(link);
  const hash = url.hash.startsWith("#") ? url.hash.slice(1) : url.hash;
  if (!hash) {
    throw new Error("Expected a reset token in the URL hash.");
  }
  const params = new URLSearchParams(hash);
  const token = params.get("token") ?? hash;
  if (!token) {
    throw new Error("Expected a reset token in the URL hash.");
  }
  return token;
}

export async function expirePasswordResetToken(page: Page, token: string) {
  await page.evaluate(async (rawToken) => {
    const url = new URL("/api/dev/password-reset/expire", window.location.origin);
    url.searchParams.set("token", rawToken);
    const response = await fetch(url.toString(), {
      method: "POST",
      credentials: "include",
      headers: { "X-Study-App-CSRF": "1" },
    });
    if (!response.ok) {
      throw new Error(await response.text());
    }
  }, token);
}
