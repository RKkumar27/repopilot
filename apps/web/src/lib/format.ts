import type { RunStatus } from "../types";

export const ALL_RUN_STATUSES: readonly RunStatus[] = [
  "succeeded",
  "running",
  "queued",
  "needs_human",
  "failed",
];

export const STATUS_LABELS: Record<RunStatus, string> = {
  succeeded: "Succeeded",
  running: "Running",
  queued: "Queued",
  needs_human: "Needs Human",
  failed: "Failed",
};

export function formatNumber(value: number): string {
  return new Intl.NumberFormat("en-US").format(value);
}

export function formatCompactTokens(value: number): string {
  if (value >= 1_000_000) {
    return `${(value / 1_000_000).toFixed(2)}M`;
  }
  if (value >= 1_000) {
    return `${(value / 1_000).toFixed(1)}k`;
  }
  return formatNumber(value);
}

export function formatUsd(amount: number): string {
  if (amount === 0) {
    return "$0.00";
  }
  if (amount < 0.01) {
    return `$${amount.toFixed(4)}`;
  }
  return `$${amount.toFixed(2)}`;
}

export function formatPercent(ratio: number): string {
  return `${(ratio * 100).toFixed(1)}%`;
}

export function formatLatency(latencyMs: number): string {
  if (latencyMs <= 0) {
    return "—";
  }
  if (latencyMs < 1_000) {
    return `${latencyMs} ms`;
  }
  return `${(latencyMs / 1_000).toFixed(2)} s`;
}

export function formatRelativeTime(isoString: string, nowMs = Date.now()): string {
  const timestamp = Date.parse(isoString);
  if (Number.isNaN(timestamp)) {
    return "—";
  }
  const diffSeconds = Math.round((nowMs - timestamp) / 1_000);
  if (diffSeconds < 5) {
    return "just now";
  }
  if (diffSeconds < 60) {
    return `${diffSeconds}s ago`;
  }
  const diffMinutes = Math.round(diffSeconds / 60);
  if (diffMinutes < 60) {
    return `${diffMinutes}m ago`;
  }
  const diffHours = Math.round(diffMinutes / 60);
  if (diffHours < 24) {
    return `${diffHours}h ago`;
  }
  const diffDays = Math.round(diffHours / 24);
  if (diffDays < 30) {
    return `${diffDays}d ago`;
  }
  return new Date(timestamp).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
  });
}

export function formatTimestamp(isoString: string | null): string {
  if (!isoString) {
    return "—";
  }
  const timestamp = Date.parse(isoString);
  if (Number.isNaN(timestamp)) {
    return "—";
  }
  return new Date(timestamp).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function shortRunId(runId: string): string {
  return runId.length > 10 ? `${runId.slice(0, 8)}…` : runId;
}

export function formatDurationBetween(
  startIso: string,
  endIso: string | null,
): string {
  if (!endIso) {
    return "In progress";
  }
  const startMs = Date.parse(startIso);
  const endMs = Date.parse(endIso);
  if (Number.isNaN(startMs) || Number.isNaN(endMs) || endMs < startMs) {
    return "—";
  }
  return formatLatency(endMs - startMs);
}
