import type {
  HealthReadyResponse,
  RunDetailResponse,
  RunMetricsResponse,
  RunRecord,
  RunStatus,
} from "../types";

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (!configured) {
    return "";
  }
  return configured.trim().replace(/\/+$/, "");
}

function buildUrl(path: string): string {
  const base = getApiBaseUrl();
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${base}${normalizedPath}`;
}

async function fetchJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(buildUrl(path), {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    const reason =
      error instanceof Error ? error.message : "Network request failed";
    throw new ApiError(`Unable to reach RepoPilot API (${reason})`, 0);
  }

  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body: unknown = await response.json();
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        typeof body.detail === "string"
      ) {
        detail = body.detail;
      }
    } catch {
      // Fall back to HTTP status text.
    }
    throw new ApiError(detail, response.status);
  }

  return (await response.json()) as T;
}

export async function fetchMetrics(
  signal?: AbortSignal,
): Promise<RunMetricsResponse> {
  return fetchJson<RunMetricsResponse>("/api/metrics", signal);
}

export async function fetchRuns(
  options: { limit?: number; status?: RunStatus; signal?: AbortSignal } = {},
): Promise<RunRecord[]> {
  const params = new URLSearchParams();
  params.set("limit", String(options.limit ?? 50));
  if (options.status) {
    params.set("status", options.status);
  }
  return fetchJson<RunRecord[]>(`/api/runs?${params.toString()}`, options.signal);
}

export async function fetchRunDetail(
  runId: string,
  signal?: AbortSignal,
): Promise<RunDetailResponse> {
  return fetchJson<RunDetailResponse>(
    `/api/runs/${encodeURIComponent(runId)}`,
    signal,
  );
}

export async function fetchHealthReady(
  signal?: AbortSignal,
): Promise<{ ok: boolean; status: "ready" | "not_ready"; mongodb: string }> {
  let response: Response;
  try {
    response = await fetch(buildUrl("/health/ready"), {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    return { ok: false, status: "not_ready", mongodb: "unreachable" };
  }

  try {
    const body = (await response.json()) as Partial<HealthReadyResponse>;
    const ready = response.ok && body.status === "ready";
    return {
      ok: ready,
      status: ready ? "ready" : "not_ready",
      mongodb: typeof body.mongodb === "string" ? body.mongodb : "unknown",
    };
  } catch {
    return {
      ok: false,
      status: "not_ready",
      mongodb: response.ok ? "ok" : `http_${response.status}`,
    };
  }
}
