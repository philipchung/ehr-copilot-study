import { localBrowserStorage, sessionBrowserStorage } from "../browserStorage";

const CLIENT_DEVICE_ID_STORAGE_KEY = "study-app:client-device-id:v1";
const CLIENT_SESSION_ID_STORAGE_KEY = "study-app:client-session-id:v1";
const AUTHENTICATED_USER_ID_STORAGE_KEY = "study-app:authenticated-user-id:v1";

export type ClientIdentity = {
  clientDeviceId: string;
  clientSessionId: string;
  authenticatedUserId?: string | null;
};

function createClientId(prefix: "device" | "session") {
  const randomId =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${randomId}`;
}

function isClientId(value: string | null, prefix: "device" | "session"): value is string {
  return typeof value === "string" && value.startsWith(`${prefix}-`) && value.length > prefix.length + 1;
}

export function getOrCreateClientDeviceId() {
  const storedDeviceId = localBrowserStorage.getString(CLIENT_DEVICE_ID_STORAGE_KEY);
  if (isClientId(storedDeviceId, "device")) {
    return storedDeviceId;
  }
  const nextDeviceId = createClientId("device");
  localBrowserStorage.setString(CLIENT_DEVICE_ID_STORAGE_KEY, nextDeviceId);
  return nextDeviceId;
}

export function getClientSessionId() {
  const storedSessionId = sessionBrowserStorage.getString(CLIENT_SESSION_ID_STORAGE_KEY);
  return isClientId(storedSessionId, "session") ? storedSessionId : null;
}

export function startNewClientSessionId() {
  const nextSessionId = createClientId("session");
  sessionBrowserStorage.setString(CLIENT_SESSION_ID_STORAGE_KEY, nextSessionId);
  return nextSessionId;
}

export function getOrCreateClientSessionId() {
  return getClientSessionId() ?? startNewClientSessionId();
}

export function clearClientSessionId(options: { preserveAuthenticatedUserId?: boolean } = {}) {
  sessionBrowserStorage.remove(CLIENT_SESSION_ID_STORAGE_KEY);
  if (!options.preserveAuthenticatedUserId) {
    clearAuthenticatedClientUserId();
  }
}

export function getAuthenticatedClientUserId() {
  return sessionBrowserStorage.getString(AUTHENTICATED_USER_ID_STORAGE_KEY);
}

export function setAuthenticatedClientUserId(userId: string) {
  sessionBrowserStorage.setString(AUTHENTICATED_USER_ID_STORAGE_KEY, userId);
}

export function clearAuthenticatedClientUserId() {
  sessionBrowserStorage.remove(AUTHENTICATED_USER_ID_STORAGE_KEY);
}

export function ensureClientIdentity(): ClientIdentity {
  return {
    clientDeviceId: getOrCreateClientDeviceId(),
    clientSessionId: getOrCreateClientSessionId(),
    authenticatedUserId: getAuthenticatedClientUserId(),
  };
}

export function startNewClientIdentitySession(authenticatedUserId?: string | null): ClientIdentity {
  if (authenticatedUserId) {
    setAuthenticatedClientUserId(authenticatedUserId);
  }
  return {
    clientDeviceId: getOrCreateClientDeviceId(),
    clientSessionId: startNewClientSessionId(),
    authenticatedUserId: authenticatedUserId ?? getAuthenticatedClientUserId(),
  };
}
