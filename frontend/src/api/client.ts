import type {
  HealthResponse,
  RestartResponse,
  ShutdownResponse,
} from "../types/models";

let apiBaseUrl = "";
let apiAuthToken = "";
let appVersion = "";

export interface ApiClientConfig {
  baseUrl?: string;
  token?: string;
  appVersion?: string;
}

export function configureApiClient(config: ApiClientConfig): void {
  if (config.baseUrl !== undefined) {
    apiBaseUrl = config.baseUrl.replace(/\/+$/, "");
  }
  if (config.token !== undefined) {
    apiAuthToken = config.token;
  }
  if (config.appVersion !== undefined) {
    appVersion = config.appVersion;
  }
}

export function getConfiguredAppVersion(): string {
  return appVersion;
}

export function resolveMediaUrl(url: string | null | undefined): string {
  if (!url) return "";
  if (/^(?:https?:|data:|blob:)/i.test(url)) {
    return url;
  }
  const normalizedPath = url.startsWith("/") ? url : `/${url}`;
  const fullUrl = apiBaseUrl ? `${apiBaseUrl}${normalizedPath}` : normalizedPath;
  if (!apiAuthToken) {
    return fullUrl;
  }
  const hashIndex = fullUrl.indexOf("#");
  const base = hashIndex >= 0 ? fullUrl.slice(0, hashIndex) : fullUrl;
  const hash = hashIndex >= 0 ? fullUrl.slice(hashIndex) : "";
  const separator = base.includes("?") ? "&" : "?";
  return `${base}${separator}token=${encodeURIComponent(apiAuthToken)}${hash}`;
}

async function extractErrorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (body.detail && typeof body.detail === "object") {
      const msg = (body.detail as { message?: unknown }).message;
      if (typeof msg === "string" && msg.trim()) {
        return msg;
      }
    }
  } catch {
    // Fall back to HTTP status text when response body is not JSON.
  }
  return `API ${response.status}: ${response.statusText}`;
}

export async function apiRequest<T>(
  path: string,
  init?: RequestInit
): Promise<T> {
  const headers = new Headers(init?.headers);
  if (!headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (apiAuthToken && !headers.has("X-MyTube-Token")) {
    headers.set("X-MyTube-Token", apiAuthToken);
  }
  const response = await fetch(`${apiBaseUrl}${path}`, {
    ...init,
    headers,
  });
  if (!response.ok) {
    throw new Error(await extractErrorMessage(response));
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export function getHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/api/health");
}

export function shutdownServer(): Promise<ShutdownResponse> {
  return apiRequest<ShutdownResponse>("/api/shutdown", {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function restartServer(): Promise<RestartResponse> {
  return apiRequest<RestartResponse>("/api/restart", {
    method: "POST",
    body: JSON.stringify({}),
  });
}
