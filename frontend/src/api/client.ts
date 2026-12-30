import type {
  HealthResponse,
  RestartResponse,
  ShutdownResponse,
} from "../types/models";

const API_BASE = "";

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
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
    ...init,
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
