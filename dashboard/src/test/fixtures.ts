import type { PlaygroundResult, RequestPage, Stats } from "../api";

export const STATS: Stats = {
  enabled: true,
  requests: 4,
  errors: 1,
  entities: 7,
  requests_with_entities: 3,
  by_type: { PHONE: 3, PAN: 2, PERSON: 2 },
  by_day: [
    { day: "2026-12-10", requests: 1, errors: 0, entities: 3, by_type: { PHONE: 2, PAN: 1 } },
    { day: "2026-12-12", requests: 3, errors: 1, entities: 4, by_type: { PHONE: 1, PAN: 1, PERSON: 2 } },
  ],
  latency_ms: {
    upstream: { p50: 812.4, p95: 1490 },
    redaction: { p50: 0.21, p95: 131.5 },
    total: { p50: 820, p95: 1600 },
  },
};

export const PAGE: RequestPage = {
  enabled: true,
  total: 2,
  limit: 20,
  offset: 0,
  items: [
    {
      request_id: "b",
      route: "playground",
      started_at: "2026-12-12T05:00:00+00:00",
      provider: "groq",
      model: null,
      stream: false,
      status: 200,
      error_type: null,
      upstream_latency_ms: null,
      total_latency_ms: 0.3,
      redaction_ms: 0.2,
      entity_total: 2,
      entity_counts: { PAN: 1, PHONE: 1 },
    },
    {
      request_id: "a",
      route: "chat",
      started_at: "2026-12-12T04:00:00+00:00",
      provider: "groq",
      model: "openai/gpt-oss-20b",
      stream: true,
      status: 502,
      error_type: "upstream_unavailable",
      upstream_latency_ms: 30,
      total_latency_ms: 31,
      redaction_ms: 0.1,
      entity_total: 0,
      entity_counts: {},
    },
  ],
};

export const RESULT: PlaygroundResult = {
  original: "Call Aarav Dutta on +91 98765 43210.",
  redacted: "Call <PERSON_1> on <PHONE_1>.",
  segments: [
    { text: "Call " },
    { text: "Aarav Dutta", type: "PERSON", placeholder: "<PERSON_1>", score: 0.99, recognizer: "ner" },
    { text: " on " },
    { text: "+91 98765 43210", type: "PHONE", placeholder: "<PHONE_1>", score: 0.9, recognizer: "phone_in" },
    { text: "." },
  ],
  entity_counts: { PERSON: 1, PHONE: 1 },
  redaction_ms: 120.5,
  llm: null,
};

/** A fetch stub answering by URL prefix; records every call. */
export function stubFetch(routes: Record<string, unknown | ((init?: RequestInit) => unknown)>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const key = Object.keys(routes).find((k) => url.startsWith(k));
    if (!key) return new Response("not found", { status: 404 });
    const value = routes[key];
    const body = typeof value === "function" ? value(init) : value;
    if (body instanceof Response) return body;
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fn);
  return calls;
}
