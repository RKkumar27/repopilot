import {
  Activity,
  CheckCircle2,
  Coins,
  GitPullRequestDraft,
} from "lucide-react";
import {
  formatCompactTokens,
  formatNumber,
  formatPercent,
  formatUsd,
} from "../lib/format";
import type { RunMetricsResponse } from "../types";

interface KpiCardsProps {
  metrics: RunMetricsResponse | null;
  loading: boolean;
}

export function KpiCards({ metrics, loading }: KpiCardsProps) {
  if (loading && !metrics) {
    return (
      <section
        aria-label="Key metrics loading"
        className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
      >
        {[0, 1, 2, 3].map((idx) => (
          <div
            key={idx}
            className="h-28 animate-pulse rounded-xl border border-slate-800/80 bg-slate-900/60 p-5"
          >
            <div className="h-3 w-24 rounded bg-slate-800" />
            <div className="mt-4 h-7 w-20 rounded bg-slate-800" />
            <div className="mt-3 h-3 w-36 rounded bg-slate-800/70" />
          </div>
        ))}
      </section>
    );
  }

  const counts = metrics?.counts_by_status ?? {
    queued: 0,
    running: 0,
    succeeded: 0,
    failed: 0,
    needs_human: 0,
  };
  const totalRuns = metrics?.total_runs ?? 0;
  const activeCount = counts.running;
  const queuedCount = counts.queued;
  const succeededCount = counts.succeeded;
  const terminalCount =
    counts.succeeded + counts.failed + counts.needs_human;
  const prsOpened = metrics?.prs_opened ?? 0;
  const totalTokens = metrics?.total_tokens ?? 0;
  const totalCostUsd = metrics?.total_cost_usd ?? 0;

  const cards = [
    {
      label: "Total Runs",
      value: formatNumber(totalRuns),
      subtitle: `${formatNumber(activeCount)} active · ${formatNumber(queuedCount)} queued`,
      icon: Activity,
      accent: "text-sky-400 bg-sky-500/10 border-sky-500/20",
    },
    {
      label: "Success Rate",
      value: formatPercent(metrics?.success_rate ?? 0),
      subtitle:
        terminalCount > 0
          ? `${formatNumber(succeededCount)} of ${formatNumber(terminalCount)} terminal runs`
          : "No terminal runs yet",
      icon: CheckCircle2,
      accent: "text-emerald-400 bg-emerald-500/10 border-emerald-500/20",
    },
    {
      label: "Draft PRs Opened",
      value: formatNumber(prsOpened),
      subtitle:
        totalRuns > 0
          ? `${formatPercent(prsOpened / totalRuns)} of all runs`
          : "Awaiting first PR",
      icon: GitPullRequestDraft,
      accent: "text-violet-400 bg-violet-500/10 border-violet-500/20",
    },
    {
      label: "Tokens & Est. Cost",
      value: formatCompactTokens(totalTokens),
      subtitle: `${formatUsd(totalCostUsd)} estimated spend`,
      icon: Coins,
      accent: "text-amber-400 bg-amber-500/10 border-amber-500/20",
    },
  ];

  return (
    <section
      aria-label="Key metrics"
      className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      {cards.map((card) => {
        const Icon = card.icon;
        return (
          <div
            key={card.label}
            className="rounded-xl border border-slate-800/90 bg-slate-900/70 p-5 shadow-sm transition-colors hover:border-slate-700"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-medium tracking-wider text-slate-400 uppercase">
                  {card.label}
                </p>
                <p className="mt-2 font-mono text-2xl font-semibold tracking-tight text-slate-50">
                  {card.value}
                </p>
              </div>
              <div className={`rounded-lg border p-2 ${card.accent}`}>
                <Icon className="h-4 w-4" aria-hidden="true" />
              </div>
            </div>
            <p className="mt-3 text-xs text-slate-400">{card.subtitle}</p>
          </div>
        );
      })}
    </section>
  );
}
