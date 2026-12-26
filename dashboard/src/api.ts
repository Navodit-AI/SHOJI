// Shapes returned by the proxy's /api endpoints (src/shoji/app.py, src/shoji/audit.py).

export interface Percentiles {
  p50: number | null;
  p95: number | null;
}

export interface DayStats {
  day: string; // YYYY-MM-DD, UTC
  requests: number;
  errors: number;
  entities: number;
  by_type: Record<string, number>;
}

export interface Stats {
  enabled: boolean;
  requests: number;
  errors: number;
  entities: number;
  requests_with_entities: number;
  by_type: Record<string, number>;
  by_day: DayStats[];
  latency_ms: { upstream: Percentiles; redaction: Percentiles; total: Percentiles };
}

export interface RequestItem {
  request_id: string;
  route: "chat" | "playground";
  started_at: string;
  provider: string;
  model: string | null;
  stream: boolean;
  status: number | null;
  error_type: string | null;
  upstream_latency_ms: number | null;
  total_latency_ms: number | null;
  redaction_ms: number | null;
  entity_total: number;
  entity_counts: Record<string, number>;
}

export interface RequestPage {
  enabled: boolean;
  total: number;
  limit: number;
  offset: number;
  items: RequestItem[];
}

export interface Segment {
  text: string;
  type?: string;
  placeholder?: string;
  score?: number;
  recognizer?: string;
}

export interface PlaygroundResult {
  original: string;
  redacted: string;
  segments: Segment[];
  entity_counts: Record<string, number>;
  redaction_ms: number;
  llm: { model: string; raw: string; restored: string } | { error: string } | null;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, init);
  const body = await resp.json().catch(() => null);
  // The playground returns its redaction even when the LLM call fails (502), so a body
  // with "redacted" is a result, not an error.
  if (!resp.ok && !(body && typeof body === "object" && "redacted" in body)) {
    const message =
      body?.error?.message ?? (Array.isArray(body?.detail) ? body.detail[0]?.msg : null);
    throw new ApiError(resp.status, message ?? `HTTP ${resp.status}`);
  }
  return body as T;
}

export interface AppConfig {
  demo: boolean;
  default_model: string | null;
  ml: boolean;
}

export function getConfig(): Promise<AppConfig> {
  return call<AppConfig>("/api/config");
}

export function getStats(since?: Date): Promise<Stats> {
  const q = since ? `?since=${encodeURIComponent(since.toISOString())}` : "";
  return call<Stats>(`/api/stats${q}`);
}

export function getRequests(limit: number, offset: number): Promise<RequestPage> {
  return call<RequestPage>(`/api/requests?limit=${limit}&offset=${offset}`);
}

export function runPlayground(
  text: string,
  callLlm: boolean,
  model?: string,
): Promise<PlaygroundResult> {
  return call<PlaygroundResult>("/api/playground", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, call_llm: callLlm, model: model || null }),
  });
}
