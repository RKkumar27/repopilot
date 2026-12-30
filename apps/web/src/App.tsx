import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Bot, RefreshCw } from "lucide-react";
import { KpiCards } from "./components/KpiCards";
import { RunTraceInspector } from "./components/RunTraceInspector";
import { RunsExplorer } from "./components/RunsExplorer";
import {
  fetchHealthReady,
  fetchMetrics,
  fetchRunDetail,
  fetchRuns,
} from "./lib/api";
import { formatTimestamp } from "./lib/format";
import type {
  RunDetailResponse,
  RunMetricsResponse,
  RunRecord,
  StatusFilter,
} from "./types";

const AUTO_REFRESH_INTERVAL_MS = 10_000;
const DESKTOP_BREAKPOINT_QUERY = "(min-width: 1280px)";

function useIsDesktop(): boolean {
  const [isDesktop, setIsDesktop] = useState<boolean>(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return true;
    }
    return window.matchMedia(DESKTOP_BREAKPOINT_QUERY).matches;
  });

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return;
    }
    const mediaQuery = window.matchMedia(DESKTOP_BREAKPOINT_QUERY);
    const onChange = (event: MediaQueryListEvent) => {
      setIsDesktop(event.matches);
    };
    mediaQuery.addEventListener("change", onChange);
    return () => mediaQuery.removeEventListener("change", onChange);
  }, []);

  return isDesktop;
}

interface HealthState {
  status: "checking" | "ready" | "not_ready";
  mongodb: string;
}

export function App() {
  const [health, setHealth] = useState<HealthState>({
    status: "checking",
    mongodb: "checking",
  });
  const [metrics, setMetrics] = useState<RunMetricsResponse | null>(null);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] =
    useState<RunDetailResponse | null>(null);

  const [autoRefresh, setAutoRefresh] = useState(true);
  const [dashboardLoading, setDashboardLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [dashboardError, setDashboardError] = useState<string | null>(null);

  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const isDesktop = useIsDesktop();

  const selectedRunIdRef = useRef<string | null>(null);
  useEffect(() => {
    selectedRunIdRef.current = selectedRunId;
  }, [selectedRunId]);

  const fetchDashboardData = useCallback(
    async (filter: StatusFilter, signal?: AbortSignal) => {
      const [healthRes, metricsRes, runsRes] = await Promise.allSettled([
        fetchHealthReady(signal),
        fetchMetrics(signal),
        fetchRuns({
          limit: 50,
          status: filter === "all" ? undefined : filter,
          signal,
        }),
      ]);

      if (signal?.aborted) {
        return;
      }

      if (healthRes.status === "fulfilled") {
        setHealth({
          status: healthRes.value.status,
          mongodb: healthRes.value.mongodb,
        });
      } else {
        setHealth({ status: "not_ready", mongodb: "unreachable" });
      }

      const errors: string[] = [];
      if (metricsRes.status === "fulfilled") {
        setMetrics(metricsRes.value);
      } else {
        const message =
          metricsRes.reason instanceof Error
            ? metricsRes.reason.message
            : "Failed to load metrics";
        errors.push(message);
      }

      if (runsRes.status === "fulfilled") {
        setRuns(runsRes.value);
      } else {
        const message =
          runsRes.reason instanceof Error
            ? runsRes.reason.message
            : "Failed to load runs";
        errors.push(message);
      }

      setDashboardError(errors.length > 0 ? errors[0] : null);
      if (errors.length === 0) {
        setLastUpdated(new Date().toISOString());
      }
      setDashboardLoading(false);
      setIsRefreshing(false);
    },
    [],
  );

  const fetchRunDetailData = useCallback(
    async (runId: string, signal?: AbortSignal) => {
      try {
        const data = await fetchRunDetail(runId, signal);
        if (signal?.aborted || selectedRunIdRef.current !== runId) {
          return;
        }
        setSelectedDetail(data);
        setDetailError(null);
      } catch (error) {
        if (
          signal?.aborted ||
          (error instanceof DOMException && error.name === "AbortError")
        ) {
          return;
        }
        const message =
          error instanceof Error ? error.message : "Failed to load run details";
        setDetailError(message);
      } finally {
        if (!signal?.aborted && selectedRunIdRef.current === runId) {
          setDetailLoading(false);
        }
      }
    },
    [],
  );

  // Initial fetch and re-fetch whenever status filter changes
  useEffect(() => {
    const controller = new AbortController();
    void fetchDashboardData(statusFilter, controller.signal);
    return () => controller.abort();
  }, [statusFilter, fetchDashboardData]);

  // Fetch trace details when selected run changes
  useEffect(() => {
    if (!selectedRunId) {
      return;
    }
    const controller = new AbortController();
    void fetchRunDetailData(selectedRunId, controller.signal);
    return () => controller.abort();
  }, [selectedRunId, fetchRunDetailData]);

  // Auto-refresh polling (10s)
  useEffect(() => {
    if (!autoRefresh) {
      return;
    }
    const timer = window.setInterval(() => {
      setIsRefreshing(true);
      void fetchDashboardData(statusFilter);
      if (selectedRunIdRef.current) {
        void fetchRunDetailData(selectedRunIdRef.current);
      }
    }, AUTO_REFRESH_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [autoRefresh, statusFilter, fetchDashboardData, fetchRunDetailData]);

  function handleSelectRun(runId: string) {
    setSelectedRunId(runId);
    setDetailLoading(true);
    setDetailError(null);
    setDrawerOpen(true);
  }

  function handleStatusFilterChange(next: StatusFilter) {
    setStatusFilter(next);
    setDashboardLoading(true);
  }

  function handleManualRefresh() {
    setIsRefreshing(true);
    void fetchDashboardData(statusFilter);
    if (selectedRunId) {
      void fetchRunDetailData(selectedRunId);
    }
  }

  const healthBadgeClass =
    health.status === "ready"
      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
      : health.status === "checking"
        ? "border-slate-700 bg-slate-800/60 text-slate-300"
        : "border-rose-500/30 bg-rose-500/10 text-rose-300";

  const healthDotClass =
    health.status === "ready"
      ? "bg-emerald-400"
      : health.status === "checking"
        ? "bg-slate-400"
        : "bg-rose-400";

  const healthLabel =
    health.status === "ready"
      ? "API Ready"
      : health.status === "checking"
        ? "Checking…"
        : "API Unavailable";

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {/* Top Header */}
      <header className="sticky top-0 z-20 border-b border-slate-800/90 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-sky-500/30 bg-sky-500/10 text-sky-400">
              <Bot className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-semibold tracking-tight text-slate-50">
                  RepoPilot
                </h1>
                <span className="rounded border border-slate-800 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] font-medium tracking-wide text-slate-400 uppercase">
                  Ops Console
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Autonomous GitHub Issue-to-Draft-PR telemetry
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {/* Live Readiness Indicator */}
            <div
              role="status"
              aria-live="polite"
              title={`MongoDB: ${health.mongodb}`}
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${healthBadgeClass}`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${healthDotClass}`} />
              <span>{healthLabel}</span>
            </div>

            {/* Auto-refresh Toggle */}
            <button
              type="button"
              onClick={() => setAutoRefresh((prev) => !prev)}
              aria-pressed={autoRefresh}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                autoRefresh
                  ? "border-sky-500/40 bg-sky-500/10 text-sky-200 hover:bg-sky-500/20"
                  : "border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700 hover:text-slate-200"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  autoRefresh ? "bg-sky-400" : "bg-slate-600"
                }`}
              />
              Auto-refresh {autoRefresh ? "10s" : "Off"}
            </button>

            {/* Manual Refresh Button */}
            <button
              type="button"
              onClick={handleManualRefresh}
              disabled={isRefreshing}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700/90 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:border-slate-600 hover:bg-slate-800 disabled:opacity-60"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              Refresh
            </button>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-[1600px] space-y-5 px-4 py-5 sm:px-6">
        {dashboardError ? (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/35 bg-rose-500/10 px-4 py-3 text-xs text-rose-200"
          >
            <div className="flex items-center gap-2.5">
              <AlertTriangle
                className="h-4 w-4 shrink-0 text-rose-400"
                aria-hidden="true"
              />
              <span>{dashboardError}</span>
            </div>
            <button
              type="button"
              onClick={handleManualRefresh}
              className="rounded border border-rose-400/40 bg-rose-500/15 px-2.5 py-1 font-medium text-rose-100 transition hover:bg-rose-500/25"
            >
              Retry
            </button>
          </div>
        ) : null}

        <KpiCards metrics={metrics} loading={dashboardLoading} />

        {/* Split Workspace: Runs Explorer + Trace Inspector */}
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
          <div className="min-w-0 xl:col-span-7">
            <RunsExplorer
              runs={runs}
              metrics={metrics}
              statusFilter={statusFilter}
              onStatusFilterChange={handleStatusFilterChange}
              searchQuery={searchQuery}
              onSearchQueryChange={setSearchQuery}
              selectedRunId={selectedRunId}
              onSelectRun={handleSelectRun}
              loading={dashboardLoading}
            />
          </div>

          {/* Desktop sticky inspector */}
          {isDesktop ? (
            <div className="xl:col-span-5">
              <div className="sticky top-[76px] max-h-[calc(100vh-96px)]">
                <RunTraceInspector
                  detail={selectedRunId ? selectedDetail : null}
                  selectedRunId={selectedRunId}
                  loading={detailLoading}
                  error={selectedRunId ? detailError : null}
                />
              </div>
            </div>
          ) : null}
        </div>

        {/* Footer metadata */}
        <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-900 pt-4 text-[11px] text-slate-500">
          <span>RepoPilot Operations Dashboard</span>
          <span>
            {lastUpdated
              ? `Last synced ${formatTimestamp(lastUpdated)}`
              : "Not yet synced"}
          </span>
        </footer>
      </main>

      {/* Mobile / Tablet Slide-over Drawer for Trace Inspector */}
      {!isDesktop && drawerOpen && selectedRunId ? (
        <div
          className="fixed inset-0 z-30 flex justify-end xl:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Run trace inspector drawer"
        >
          <div
            className="absolute inset-0 bg-slate-950/75 backdrop-blur-xs"
            onClick={() => setDrawerOpen(false)}
          />
          <div className="relative z-10 h-full w-full max-w-xl p-3 sm:p-4">
            <RunTraceInspector
              detail={selectedDetail}
              selectedRunId={selectedRunId}
              loading={detailLoading}
              error={detailError}
              onClose={() => setDrawerOpen(false)}
            />
          </div>
        </div>
      ) : null}
    </div>
  );
}

export default App;
