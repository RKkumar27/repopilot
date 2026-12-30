import { useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  Cpu,
  ExternalLink,
  GitPullRequestDraft,
  Loader2,
  Terminal,
  X,
  XCircle,
} from "lucide-react";
import {
  formatDurationBetween,
  formatLatency,
  formatNumber,
  formatTimestamp,
  formatUsd,
} from "../lib/format";
import type { RunDetailResponse, RunStepRecord } from "../types";
import { RunStatusBadge, StepStatusBadge } from "./StatusBadge";

interface RunTraceInspectorProps {
  detail: RunDetailResponse | null;
  selectedRunId: string | null;
  loading: boolean;
  error: string | null;
  onClose?: () => void;
}

function StepIcon({ status }: { status: RunStepRecord["status"] }) {
  if (status === "succeeded") {
    return (
      <span className="flex h-6 w-6 items-center justify-center rounded-full border border-emerald-500/40 bg-emerald-500/15 text-emerald-400">
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
      </span>
    );
  }
  if (status === "failed") {
    return (
      <span className="flex h-6 w-6 items-center justify-center rounded-full border border-rose-500/40 bg-rose-500/15 text-rose-400">
        <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
      </span>
    );
  }
  return (
    <span className="flex h-6 w-6 items-center justify-center rounded-full border border-sky-500/40 bg-sky-500/15 text-sky-400">
      <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
    </span>
  );
}

function StepTimelineItem({
  step,
  isLast,
}: {
  step: RunStepRecord;
  isLast: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const hasDetails = Object.keys(step.details ?? {}).length > 0;
  const totalTokens = step.prompt_tokens + step.completion_tokens;

  return (
    <li className="relative flex gap-3 pb-5 last:pb-0">
      {!isLast ? (
        <span
          aria-hidden="true"
          className="absolute top-6 bottom-0 left-3 w-px bg-slate-800"
        />
      ) : null}
      <div className="relative z-10 shrink-0 pt-0.5">
        <StepIcon status={step.status} />
      </div>
      <div className="min-w-0 flex-1 rounded-lg border border-slate-800/80 bg-slate-950/60 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs font-semibold text-slate-100">
              {step.step_name}
            </span>
            <StepStatusBadge status={step.status} />
          </div>
          <span className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-400 tabular-nums">
            <Clock className="h-3 w-3 text-slate-500" aria-hidden="true" />
            {formatLatency(step.latency_ms)}
          </span>
        </div>

        {(step.model || totalTokens > 0) ? (
          <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
            {step.model ? (
              <span className="inline-flex items-center gap-1 rounded border border-slate-700/80 bg-slate-900 px-1.5 py-0.5 font-mono text-slate-300">
                <Cpu className="h-3 w-3 text-sky-400" aria-hidden="true" />
                {step.model}
              </span>
            ) : null}
            {totalTokens > 0 ? (
              <span className="rounded border border-slate-800 bg-slate-900/70 px-1.5 py-0.5 font-mono text-slate-400 tabular-nums">
                +{formatNumber(step.prompt_tokens)} in / +
                {formatNumber(step.completion_tokens)} out
              </span>
            ) : null}
          </div>
        ) : null}

        {step.summary ? (
          <p className="mt-2 text-xs leading-relaxed text-slate-300">
            {step.summary}
          </p>
        ) : null}

        {hasDetails ? (
          <div className="mt-2.5 border-t border-slate-800/70 pt-2">
            <button
              type="button"
              onClick={() => setExpanded((prev) => !prev)}
              aria-expanded={expanded}
              className="inline-flex items-center gap-1 text-[11px] font-medium text-sky-400 transition hover:text-sky-300"
            >
              {expanded ? (
                <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              Details JSON
            </button>
            {expanded ? (
              <pre className="mt-2 max-h-64 overflow-auto rounded-md border border-slate-800 bg-slate-950 p-2.5 font-mono text-[11px] leading-relaxed text-slate-300">
                {JSON.stringify(step.details, null, 2)}
              </pre>
            ) : null}
          </div>
        ) : null}
      </div>
    </li>
  );
}

export function RunTraceInspector({
  detail,
  selectedRunId,
  loading,
  error,
  onClose,
}: RunTraceInspectorProps) {
  const [copiedId, setCopiedId] = useState(false);

  async function handleCopyRunId(runId: string) {
    try {
      await navigator.clipboard.writeText(runId);
      setCopiedId(true);
      window.setTimeout(() => setCopiedId(false), 1500);
    } catch {
      // Clipboard may be unavailable in insecure contexts.
    }
  }

  return (
    <aside
      aria-label="Run trace inspector"
      className="flex h-full min-w-0 flex-col rounded-xl border border-slate-800/90 bg-slate-900/70 shadow-sm"
    >
      {/* Header bar */}
      <div className="flex items-center justify-between border-b border-slate-800/80 px-4 py-3">
        <div className="flex items-center gap-2">
          <Terminal className="h-4 w-4 text-sky-400" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-slate-100">
            Run Trace Inspector
          </h2>
        </div>
        {onClose ? (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close trace inspector"
            className="rounded-md p-1 text-slate-400 transition hover:bg-slate-800 hover:text-slate-100 xl:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        ) : null}
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto p-4">
        {!selectedRunId ? (
          <div className="flex flex-col items-center justify-center py-16 text-center">
            <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3 text-slate-500">
              <Terminal className="h-5 w-5" aria-hidden="true" />
            </div>
            <p className="mt-3 text-sm font-medium text-slate-200">
              No run selected
            </p>
            <p className="mt-1 max-w-xs text-xs text-slate-400">
              Click any run in the table to inspect its GitHub links, token
              accounting, and step-by-step execution trace.
            </p>
          </div>
        ) : error ? (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3.5 text-xs text-rose-200"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <div>
              <p className="font-semibold">Failed to load run trace</p>
              <p className="mt-0.5 text-rose-300/90">{error}</p>
            </div>
          </div>
        ) : loading && (!detail || detail.run.run_id !== selectedRunId) ? (
          <div className="space-y-4" aria-label="Loading run trace">
            <div className="h-24 animate-pulse rounded-lg bg-slate-800/60" />
            <div className="h-16 animate-pulse rounded-lg bg-slate-800/50" />
            <div className="h-16 animate-pulse rounded-lg bg-slate-800/50" />
            <div className="h-16 animate-pulse rounded-lg bg-slate-800/40" />
          </div>
        ) : detail ? (
          <div className="space-y-5">
            {/* Run summary card */}
            <div className="rounded-lg border border-slate-800/90 bg-slate-950/70 p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="truncate font-mono text-xs font-semibold text-slate-200">
                      {detail.run.repo_full_name} #{detail.run.issue_number}
                    </span>
                    <RunStatusBadge status={detail.run.status} />
                  </div>
                  <h3 className="mt-1.5 text-sm font-medium text-slate-50">
                    {detail.run.issue_title}
                  </h3>
                </div>
              </div>

              <div className="mt-3 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void handleCopyRunId(detail.run.run_id)}
                  className="inline-flex items-center gap-1.5 rounded border border-slate-800 bg-slate-900 px-2 py-1 font-mono text-[11px] text-slate-300 transition hover:border-slate-700 hover:text-slate-100"
                  title="Copy full run ID"
                >
                  <span>{detail.run.run_id}</span>
                  {copiedId ? (
                    <Check className="h-3 w-3 text-emerald-400" />
                  ) : (
                    <Copy className="h-3 w-3 text-slate-500" />
                  )}
                </button>
              </div>

              <div className="mt-3 flex flex-wrap items-center gap-2">
                <a
                  href={detail.run.issue_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-md border border-slate-700/80 bg-slate-900 px-2.5 py-1 text-xs font-medium text-slate-200 transition hover:border-slate-600 hover:bg-slate-800"
                >
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                  Issue #{detail.run.issue_number}
                </a>
                {detail.run.pr_url ? (
                  <a
                    href={detail.run.pr_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-md border border-violet-500/40 bg-violet-500/15 px-2.5 py-1 text-xs font-medium text-violet-200 transition hover:border-violet-400/60 hover:bg-violet-500/25"
                  >
                    <GitPullRequestDraft
                      className="h-3.5 w-3.5"
                      aria-hidden="true"
                    />
                    {detail.run.pr_number
                      ? `Open Draft PR #${detail.run.pr_number}`
                      : "Open Draft PR"}
                  </a>
                ) : null}
              </div>

              {/* Token / Cost / Timing Breakdown */}
              <dl className="mt-4 grid grid-cols-2 gap-3 border-t border-slate-800/80 pt-3 text-xs sm:grid-cols-4">
                <div>
                  <dt className="text-[11px] text-slate-500">Prompt</dt>
                  <dd className="mt-0.5 font-mono text-slate-200 tabular-nums">
                    {formatNumber(detail.run.total_prompt_tokens)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-slate-500">Completion</dt>
                  <dd className="mt-0.5 font-mono text-slate-200 tabular-nums">
                    {formatNumber(detail.run.total_completion_tokens)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-slate-500">Est. Cost</dt>
                  <dd className="mt-0.5 font-mono text-slate-200 tabular-nums">
                    {formatUsd(detail.run.total_cost_usd)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-slate-500">Duration</dt>
                  <dd className="mt-0.5 font-mono text-slate-200 tabular-nums">
                    {formatDurationBetween(
                      detail.run.created_at,
                      detail.run.completed_at,
                    )}
                  </dd>
                </div>
              </dl>

              <p className="mt-2.5 text-[11px] text-slate-500">
                Started {formatTimestamp(detail.run.created_at)}
                {detail.run.completed_at
                  ? ` · Completed ${formatTimestamp(detail.run.completed_at)}`
                  : ""}
              </p>
            </div>

            {/* Error callout */}
            {detail.run.error_message ? (
              <div
                role="alert"
                className="flex items-start gap-2.5 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-200"
              >
                <AlertTriangle
                  className="mt-0.5 h-4 w-4 shrink-0 text-rose-400"
                  aria-hidden="true"
                />
                <div className="min-w-0">
                  <p className="font-semibold text-rose-200">Run Error</p>
                  <p className="mt-0.5 break-words text-rose-300/95">
                    {detail.run.error_message}
                  </p>
                </div>
              </div>
            ) : null}

            {/* Vertical Step Timeline */}
            <div>
              <div className="mb-3 flex items-center justify-between">
                <h3 className="text-xs font-semibold tracking-wider text-slate-400 uppercase">
                  Execution Timeline
                </h3>
                <span className="font-mono text-[11px] text-slate-500">
                  {detail.steps.length}{" "}
                  {detail.steps.length === 1 ? "step" : "steps"}
                </span>
              </div>
              {detail.steps.length === 0 ? (
                <p className="rounded-lg border border-dashed border-slate-800 px-4 py-6 text-center text-xs text-slate-500">
                  No steps recorded for this run yet.
                </p>
              ) : (
                <ol aria-label="Run step timeline">
                  {detail.steps.map((step, index) => (
                    <StepTimelineItem
                      key={step.step_id}
                      step={step}
                      isLast={index === detail.steps.length - 1}
                    />
                  ))}
                </ol>
              )}
            </div>
          </div>
        ) : null}
      </div>
    </aside>
  );
}
