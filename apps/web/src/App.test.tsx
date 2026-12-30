import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import type {
  RunDetailResponse,
  RunMetricsResponse,
  RunRecord,
} from "./types";

const MOCK_RUNS: RunRecord[] = [
  {
    run_id: "run-success-123456",
    delivery_id: "deliv-1",
    installation_id: 101,
    repo_owner: "acme",
    repo_name: "payments",
    repo_full_name: "acme/payments",
    issue_number: 42,
    issue_title: "Fix rounding bug on invoice subtotal",
    issue_url: "https://github.com/acme/payments/issues/42",
    status: "succeeded",
    pr_url: "https://github.com/acme/payments/pull/88",
    pr_number: 88,
    error_message: null,
    total_prompt_tokens: 1800,
    total_completion_tokens: 450,
    total_cost_usd: 0.0042,
    created_at: "2026-12-30T11:30:00Z",
    updated_at: "2026-12-30T11:31:15Z",
    completed_at: "2026-12-30T11:31:15Z",
  },
  {
    run_id: "run-failed-987654",
    delivery_id: "deliv-2",
    installation_id: 101,
    repo_owner: "acme",
    repo_name: "checkout",
    repo_full_name: "acme/checkout",
    issue_number: 17,
    issue_title: "Retry idempotency key mismatch",
    issue_url: "https://github.com/acme/checkout/issues/17",
    status: "failed",
    pr_url: null,
    pr_number: null,
    error_message: "pytest exited with status 1 after 2 repair attempts",
    total_prompt_tokens: 2400,
    total_completion_tokens: 600,
    total_cost_usd: 0.0061,
    created_at: "2026-12-30T10:15:00Z",
    updated_at: "2026-12-30T10:17:00Z",
    completed_at: "2026-12-30T10:17:00Z",
  },
];

const MOCK_METRICS: RunMetricsResponse = {
  total_runs: 2,
  counts_by_status: {
    queued: 0,
    running: 0,
    succeeded: 1,
    failed: 1,
    needs_human: 0,
  },
  prs_opened: 1,
  success_rate: 0.5,
  total_prompt_tokens: 4200,
  total_completion_tokens: 1050,
  total_tokens: 5250,
  total_cost_usd: 0.0103,
};

const MOCK_DETAIL: RunDetailResponse = {
  run: MOCK_RUNS[0],
  steps: [
    {
      step_id: "step-1",
      run_id: "run-success-123456",
      step_name: "triage",
      status: "succeeded",
      model: "gpt-4o-mini",
      prompt_tokens: 600,
      completion_tokens: 120,
      latency_ms: 850,
      summary: "Confirmed reproducible rounding bug in invoice calculation.",
      details: { confidence: 0.94, actionable: true },
      created_at: "2026-12-30T11:30:10Z",
    },
    {
      step_id: "step-2",
      run_id: "run-success-123456",
      step_name: "patch_attempt_1",
      status: "succeeded",
      model: "gpt-4o-mini",
      prompt_tokens: 1200,
      completion_tokens: 330,
      latency_ms: 1420,
      summary: "Updated Decimal quantization in billing/invoice.py.",
      details: { files_changed: ["billing/invoice.py"] },
      created_at: "2026-12-30T11:30:40Z",
    },
    {
      step_id: "step-3",
      run_id: "run-success-123456",
      step_name: "open_draft_pr",
      status: "succeeded",
      model: null,
      prompt_tokens: 0,
      completion_tokens: 0,
      latency_ms: 340,
      summary: "Opened Draft PR #88 against main.",
      details: { pr_number: 88 },
      created_at: "2026-12-30T11:31:14Z",
    },
  ],
};

function createJsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Operations Dashboard", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/health/ready")) {
        return createJsonResponse({ status: "ready", mongodb: "ok" });
      }
      if (url.includes("/api/metrics")) {
        return createJsonResponse(MOCK_METRICS);
      }
      if (url.includes("/api/runs/run-success-123456")) {
        return createJsonResponse(MOCK_DETAIL);
      }
      if (url.includes("/api/runs?")) {
        const parsed = new URL(url, "http://localhost:5173");
        const statusParam = parsed.searchParams.get("status");
        const filtered = statusParam
          ? MOCK_RUNS.filter((run) => run.status === statusParam)
          : MOCK_RUNS;
        return createJsonResponse(filtered);
      }
      return createJsonResponse({ detail: "Not found" }, 404);
    });
  });

  it("renders KPI summary cards, readiness badge, and runs table", async () => {
    render(<App />);

    expect(await screen.findByText("API Ready")).toBeInTheDocument();

    const kpiSection = screen.getByRole("region", { name: "Key metrics" });
    expect(within(kpiSection).getByText("Total Runs")).toBeInTheDocument();
    expect(within(kpiSection).getByText("2")).toBeInTheDocument();
    expect(within(kpiSection).getByText("50.0%")).toBeInTheDocument();
    expect(within(kpiSection).getByText("5.3k")).toBeInTheDocument();
    expect(within(kpiSection).getByText("$0.01 estimated spend")).toBeInTheDocument();

    expect(
      await screen.findByText("Fix rounding bug on invoice subtotal"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Retry idempotency key mismatch"),
    ).toBeInTheDocument();
  });

  it("filters runs by status and loads step timeline + PR link on click", async () => {
    const user = userEvent.setup();
    render(<App />);

    await screen.findByText("Fix rounding bug on invoice subtotal");

    // Filter by failed status
    const filterGroup = screen.getByRole("group", {
      name: "Filter runs by status",
    });
    await user.click(within(filterGroup).getByRole("button", { name: /Failed/i }));

    await waitFor(() => {
      expect(
        screen.queryByText("Fix rounding bug on invoice subtotal"),
      ).not.toBeInTheDocument();
    });
    expect(
      screen.getByText("Retry idempotency key mismatch"),
    ).toBeInTheDocument();

    // Switch back to All and select succeeded run
    await user.click(within(filterGroup).getByRole("button", { name: /All/i }));
    const runTitle = await screen.findByText(
      "Fix rounding bug on invoice subtotal",
    );
    await user.click(runTitle);

    const inspector = screen.getByRole("complementary", {
      name: "Run trace inspector",
    });
    await within(inspector).findByText("patch_attempt_1");
    expect(within(inspector).getByText("triage")).toBeInTheDocument();
    expect(within(inspector).getByText("open_draft_pr")).toBeInTheDocument();

    const prLink = within(inspector).getByRole("link", {
      name: /Open Draft PR #88/i,
    });
    expect(prLink).toHaveAttribute(
      "href",
      "https://github.com/acme/payments/pull/88",
    );

    // Expand Details JSON viewer
    const detailsButtons = within(inspector).getAllByRole("button", {
      name: "Details JSON",
    });
    await user.click(detailsButtons[0]);
    expect(within(inspector).getByText(/"confidence": 0.94/)).toBeInTheDocument();
  });
});
