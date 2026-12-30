export type RunStatus =
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "needs_human";

export type StepStatus = "started" | "succeeded" | "failed";

export interface RunRecord {
  run_id: string;
  delivery_id: string;
  installation_id: number;
  repo_owner: string;
  repo_name: string;
  repo_full_name: string;
  issue_number: number;
  issue_title: string;
  issue_url: string;
  status: RunStatus;
  pr_url: string | null;
  pr_number: number | null;
  error_message: string | null;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_cost_usd: number;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface RunStepRecord {
  step_id: string;
  run_id: string;
  step_name: string;
  status: StepStatus;
  model: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  latency_ms: number;
  summary: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface RunDetailResponse {
  run: RunRecord;
  steps: RunStepRecord[];
}

export interface RunMetricsResponse {
  total_runs: number;
  counts_by_status: Record<RunStatus, number>;
  prs_opened: number;
  success_rate: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_tokens: number;
  total_cost_usd: number;
}

export interface HealthReadyResponse {
  status: "ready" | "not_ready";
  mongodb: string;
}

export type StatusFilter = "all" | RunStatus;
