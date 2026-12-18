import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Dashboard from "../components/Dashboard";
import { PAGE, STATS, stubFetch } from "./fixtures";

afterEach(() => vi.unstubAllGlobals());

test("shows totals, latency and request history", async () => {
  stubFetch({ "/api/stats": STATS, "/api/requests": PAGE });
  render(<Dashboard />);

  expect(await screen.findByText("Personal data caught")).toBeInTheDocument();
  expect(screen.getByText("75%")).toBeInTheDocument(); // 3 of 4 requests
  const latency = within(screen.getByText("Latency").closest("section")!).getAllByRole("row");
  expect(latency[1]).toHaveTextContent("Redaction (SHOJI)0.21 ms132 ms");
  expect(latency[2]).toHaveTextContent("Upstream (provider)812 ms1.49 s");

  const rows = within(screen.getByText("Request history").closest("section")!).getAllByRole("row");
  expect(rows).toHaveLength(3); // header + 2
  expect(rows[1]).toHaveTextContent("playground");
  expect(rows[1]).toHaveTextContent("PAN 1");
  expect(rows[2]).toHaveTextContent("chat · stream");
  expect(rows[2]).toHaveTextContent("upstream_unavailable");
});

test("charts have table views, with empty days filled in", async () => {
  stubFetch({ "/api/stats": STATS, "/api/requests": PAGE });
  render(<Dashboard />);
  await screen.findByText("Personal data caught per day", { selector: "h2" });

  const perDay = screen.getByText("Personal data caught per day", { selector: "caption" });
  const dayRows = within(perDay.closest("table")!).getAllByRole("row");
  // 10, 11 (no requests) and 12 Dec, plus the header
  expect(dayRows.map((r) => r.textContent)).toEqual([
    "DayCaughtRequests",
    "10 Dec31",
    "11 Dec00",
    "12 Dec43",
  ]);
  const byType = screen.getByText("Personal data caught by type", { selector: "caption" });
  const typeRows = within(byType.closest("table")!).getAllByRole("row");
  expect(typeRows[1]).toHaveTextContent("PHONE3");
});

test("changing the range asks for stats since then", async () => {
  const calls = stubFetch({ "/api/stats": STATS, "/api/requests": PAGE });
  render(<Dashboard />);
  await screen.findByText("Request history");
  await userEvent.selectOptions(screen.getByLabelText("Time range"), "All time");
  await vi.waitFor(() => expect(calls.at(-2)!.url).toBe("/api/stats"));
  expect(calls[0].url).toMatch(/^\/api\/stats\?since=/);
});

test("explains how to turn the audit log on", async () => {
  stubFetch({
    "/api/stats": { ...STATS, enabled: false, requests: 0 },
    "/api/requests": { ...PAGE, enabled: false, total: 0, items: [] },
  });
  render(<Dashboard />);
  expect(await screen.findByText("The audit log is off")).toBeInTheDocument();
  expect(screen.getByText(/SHOJI_AUDIT_DB=/)).toBeInTheDocument();
});

test("says so when the proxy is unreachable", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
  render(<Dashboard />);
  expect(await screen.findByText(/Could not reach the SHOJI proxy/)).toBeInTheDocument();
});
