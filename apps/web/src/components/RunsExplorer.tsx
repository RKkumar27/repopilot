import {
  GitPullRequestDraft,
  Inbox,
  Search,
  X,
} from "lucide-react";
import {
  ALL_RUN_STATUSES,
  STATUS_LABELS,
  formatCompactTokens,
  formatRelativeTime,
  formatTimestamp,
  formatUsd,
  shortRunId,
} from "../lib/format";
import type { RunMetricsResponse, RunRecord, StatusFilter } from "../types";
import { RunStatusBadge } from "./StatusBadge";

interface RunsExplorerProps {
  runs: RunRecord[];
  metrics: RunMetricsResponse | null;
  statusFilter: StatusFilter;
  onStatusFilterChange: (next: StatusFilter) => void;
  searchQuery: string;
  onSearchQueryChange: (next: string) => void;
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
  loading: boolean;
}

const FILTER_OPTIONS: readonly StatusFilter[] = ["all", ...ALL_RUN_STATUSES];

export function RunsExplorer({
  runs,
  metrics,
  statusFilter,
  onStatusFilterChange,
  searchQuery,
  onSearchQueryChange,
  selectedRunId,
  onSelectRun,
  loading,
}: RunsExplorerProps) {
  const normalizedQuery = searchQuery.trim().toLowerCase();
  const filteredRuns = normalizedQuery
    ? runs.filter((run) => {
        const issueRef = `#${run.issue_number}`;
        return (
          run.repo_full_name.toLowerCase().includes(normalizedQuery) ||
          issueRef.includes(normalizedQuery) ||
          String(run.issue_number).includes(normalizedQuery) ||
          run.issue_title.toLowerCase().includes(normalizedQuery) ||
          run.run_id.toLowerCase().includes(normalizedQuery)
        );
      })
    : runs;

  function getFilterCount(option: StatusFilter): number | null {
    if (!metrics) {
      return null;
    }
    if (option === "all") {
      return metrics.total_runs;
    }
    return metrics.counts_by_status[option] ?? 0;
  }

  return (
    <section
      aria-label="Runs explorer"
      className="flex min-w-0 flex-col rounded-xl border border-slate-800/90 bg-slate-900/70 shadow-sm"
    >
      {/* Toolbar */}
      <div className="flex flex-col gap-3 border-b border-slate-800/80 p-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">Runs Explorer</h2>
            <p className="text-xs text-slate-400">
              Select a run to inspect its execution timeline and step artifacts.
            </p>
          </div>
          <div className="relative w-full sm:w-72">
            <Search
              className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-500"
              aria-hidden="true"
            />
            <input
              type="search"
              value={searchQuery}
              onChange={(event) => onSearchQueryChange(event.target.value)}
              placeholder="Filter repo, #issue, title, run ID…"
              aria-label="Search runs"
              className="w-full rounded-lg border border-slate-700/80 bg-slate-950/80 py-1.5 pr-8 pl-9 text-xs text-slate-100 placeholder-slate-500 transition outline-none focus:border-sky-500/70 focus:ring-1 focus:ring-sky-500/40"
            />
            {searchQuery ? (
              <button
                type="button"
                onClick={() => onSearchQueryChange("")}
                aria-label="Clear search"
                className="absolute top-1/2 right-2 -translate-y-1/2 rounded p-0.5 text-slate-500 hover:text-slate-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>
        </div>

        {/* Status Filter Pills */}
        <div
          className="flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label="Filter runs by status"
        >
          {FILTER_OPTIONS.map((option) => {
            const active = statusFilter === option;
            const label = option === "all" ? "All" : STATUS_LABELS[option];
            const count = getFilterCount(option);
            return (
              <button
                key={option}
                type="button"
                onClick={() => onStatusFilterChange(option)}
                aria-pressed={active}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition ${
                  active
                    ? "border-sky-500/60 bg-sky-500/15 text-sky-200"
                    : "border-slate-800 bg-slate-950/50 text-slate-400 hover:border-slate-700 hover:text-slate-200"
                }`}
              >
                <span>{label}</span>
                {count !== null ? (
                  <span
                    className={`rounded-full px-1.5 font-mono text-[10px] ${
                      active
                        ? "bg-sky-500/20 text-sky-200"
                        : "bg-slate-800 text-slate-400"
                    }`}
                  >
                    {count}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      </div>

      {/* Table / Empty / Loading */}
      {loading && runs.length === 0 ? (
        <div className="space-y-2 p-4" aria-label="Loading runs">
          {[0, 1, 2, 3, 4].map((idx) => (
            <div
              key={idx}
              className="h-14 animate-pulse rounded-lg border border-slate-800/60 bg-slate-950/50"
            />
          ))}
        </div>
      ) : filteredRuns.length === 0 ? (
        <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
          <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3 text-slate-500">
            <Inbox className="h-5 w-5" aria-hidden="true" />
          </div>
          <p className="mt-3 text-sm font-medium text-slate-200">
            No matching runs found
          </p>
          <p className="mt-1 max-w-sm text-xs text-slate-400">
            {runs.length === 0 && statusFilter === "all" && !normalizedQuery
              ? "Label a GitHub issue with the RepoPilot trigger label to kick off your first autonomous run."
              : "Try clearing the search query or selecting a different status filter."}
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800/80 bg-slate-950/40 text-[11px] font-medium tracking-wider text-slate-400 uppercase">
                <th className="py-2.5 pr-3 pl-4">Status</th>
                <th className="px-3 py-2.5">Repo &amp; Issue</th>
                <th className="px-3 py-2.5">Title</th>
                <th className="px-3 py-2.5">Draft PR</th>
                <th className="px-3 py-2.5 text-right">Tokens</th>
                <th className="px-3 py-2.5 text-right">Cost</th>
                <th className="py-2.5 pr-4 pl-3 text-right">Created</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {filteredRuns.map((run) => {
                const selected = run.run_id === selectedRunId;
                const totalTokens =
                  run.total_prompt_tokens + run.total_completion_tokens;
                return (
                  <tr
                    key={run.run_id}
                    onClick={() => onSelectRun(run.run_id)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        onSelectRun(run.run_id);
                      }
                    }}
                    tabIndex={0}
                    aria-selected={selected}
                    className={`cursor-pointer transition outline-none focus-visible:bg-slate-800/70 ${
                      selected
                        ? "bg-sky-500/10 hover:bg-sky-500/15"
                        : "hover:bg-slate-800/40"
                    }`}
                  >
                    <td className="py-3 pr-3 pl-4 align-middle">
                      <RunStatusBadge status={run.status} />
                    </td>
                    <td className="px-3 py-3 align-middle whitespace-nowrap">
                      <div className="font-mono text-xs font-medium text-slate-100">
                        {run.repo_full_name}{" "}
                        <span className="text-slate-400">#{run.issue_number}</span>
                      </div>
                      <div className="mt-0.5 font-mono text-[10px] text-slate-500">
                        {shortRunId(run.run_id)}
                      </div>
                    </td>
                    <td className="max-w-xs px-3 py-3 align-middle">
                      <div
                        className="truncate text-slate-200"
                        title={run.issue_title}
                      >
                        {run.issue_title}
                      </div>
                    </td>
                    <td className="px-3 py-3 align-middle whitespace-nowrap">
                      {run.pr_url ? (
                        <a
                          href={run.pr_url}
                          target="_blank"
                          rel="noreferrer"
                          onClick={(event) => event.stopPropagation()}
                          className="inline-flex items-center gap-1 rounded-md border border-violet-500/30 bg-violet-500/10 px-2 py-0.5 font-mono text-[11px] font-medium text-violet-300 transition hover:border-violet-400/50 hover:bg-violet-500/20"
                        >
                          <GitPullRequestDraft
                            className="h-3 w-3"
                            aria-hidden="true"
                          />
                          {run.pr_number ? `PR #${run.pr_number}` : "Draft PR"}
                        </a>
                      ) : (
                        <span className="text-slate-600">—</span>
                      )}
                    </td>
                    <td className="px-3 py-3 text-right align-middle font-mono text-slate-300 tabular-nums">
                      {totalTokens > 0 ? formatCompactTokens(totalTokens) : "—"}
                    </td>
                    <td className="px-3 py-3 text-right align-middle font-mono text-slate-300 tabular-nums">
                      {formatUsd(run.total_cost_usd)}
                    </td>
                    <td
                      className="py-3 pr-4 pl-3 text-right align-middle text-slate-400 whitespace-nowrap"
                      title={formatTimestamp(run.created_at)}
                    >
                      {formatRelativeTime(run.created_at)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
