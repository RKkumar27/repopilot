# RepoPilot

Autonomous GitHub issue-to-Draft-PR coding agent built as a production-minded monorepo with event-driven ingestion, sandboxed repository execution, multi-stage self-repair, MongoDB trace persistence, a React Operations Console, automated eval benchmarking, and AWS Terraform infrastructure.

## Key Engineering Highlights

- **Event-Driven Webhook Ingestion**: FastAPI service verifies GitHub `X-Hub-Signature-256` signatures (constant-time HMAC-SHA256, fail-closed), ignores bots and non-matching events, deduplicates deliveries durably in MongoDB, and enqueues work onto Amazon SQS (with DLQ + CloudWatch alarm).
- **MongoDB Trace Persistence**: Every run records lifecycle status, step-by-step LLM calls, token usage, latency, estimated cost, diff/test outcomes, and delivery deduplication records.
- **Sandboxed Coding Loop with Self-Repair**: Worker clones into an ephemeral per-run workspace, executes `triage → plan → patch → verify` (with up to `agent_max_repair_attempts = 2` retry loops feeding test failures back into the patch stage), and runs allowlisted commands under a sanitized environment.
- **Draft-PR-Only Safety**: Pull requests are always opened with `draft: true` for mandatory human review; ambiguous or unsafe issues escalate cleanly to `needs_human` with an explanatory issue comment.
- **React Operations Console**: Vite + React 19 + Tailwind CSS dashboard (`apps/web`) surfacing KPI cards, run explorer filtering, and step-level trace inspection via the FastAPI `/runs` and `/metrics` APIs.
- **Automated Evaluation Harness**: `evals` runs 6 reproducible scenarios (bugfixes, self-repair, triage escalation, and prompt-injection guardrail checks) in deterministic `mock` mode (enforced in CI) or `live` mode against any OpenAI-compatible LLM gateway.

## System Architecture

```mermaid
flowchart LR
    GH["GitHub App\n(Issue Events & PRs)"] -->|POST /webhooks/github\nHMAC-SHA256| API["FastAPI API\n(apps/api)"]
    API -->|Publish Job| SQS["Amazon SQS\nrepopilot-jobs"]
    SQS -->|maxReceiveCount = 3| DLQ["SQS DLQ\nrepopilot-jobs-dlq"]
    SQS -->|Long Poll| W["Sandboxed Worker\n(apps/worker)"]
    W -->|Structured JSON| LLM["LLM Gateway\n(OpenAI-compatible)"]
    W -->|Clone, Push &\nDraft PR Only| GH
    API <-->|Dedup, Runs & Metrics| DB[("MongoDB")]
    W -->|Step Traces & Usage| DB
    UI["React Ops Console\n(apps/web)"] -->|GET /runs, /metrics| API
```

## Security & Guardrails Matrix

| Layer | Control | Implementation |
| --- | --- | --- |
| Webhook Auth | Fail-closed HMAC-SHA256 verification using `hmac.compare_digest` | `apps/api/src/repopilot_api/security.py` |
| Replay / Dedup | Durable MongoDB delivery ID deduplication (`X-GitHub-Delivery`) & bot-sender filtering | `apps/api/src/repopilot_api/webhooks.py` |
| Subprocess Execution | Strict executable allowlist (`pytest`, `uv`, `ruff`, `python`, `python3`), `shell=False`, timeouts | `apps/worker/src/repopilot_worker/workspace.py` |
| Environment Hygiene | Sanitized subprocess env (`PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR`, `VIRTUAL_ENV`, `UV_CACHE_DIR`) + secret redaction | `apps/worker/src/repopilot_worker/workspace.py` |
| Path & Edit Protection | Blocks absolute paths, drive letters, `..` traversal, `.git/`, `.github/workflows/`, `.env`, `.env.*`, `*.pem`, `*.key` | `apps/worker/src/repopilot_worker/agent.py` & `workspace.py` |
| Git Hygiene | `core.hooksPath=/dev/null`, `GIT_TERMINAL_PROMPT=0`, installation tokens never persisted in `.git/config` | `apps/worker/src/repopilot_worker/workspace.py` |
| Prompt-Injection Defense | Untrusted XML delimiters (`<untrusted_issue_body>`, `<untrusted_file>`, etc.) + non-negotiable system rules | `apps/worker/src/repopilot_worker/prompts.py` |
| Cost & Loop Budgets | Enforced caps on total tokens (`60,000`), repair attempts (`2`), files read (`12`), files edited (`8`), triage confidence (`0.5`) | `packages/shared/src/repopilot_shared/config.py` |
| Human-in-the-Loop | Hardcoded `"draft": True` on PR creation; non-actionable/unsafe runs stop at `needs_human` | `packages/shared/src/repopilot_shared/github_client.py` |
| Container Hardening | Multi-stage slim images, non-root `repopilot` user, `readonlyRootFilesystem = true` for API, minimal IAM task roles | `apps/*/Dockerfile`, `infra/ecs.tf` |

## Evaluation Benchmark Results

Verified **live** evaluation scorecard run against `qwen2.5-coder:14b`:

- **Pass Rate:** `6/6` (`100.0%`)
- **Bugfix Resolve Rate (hidden holdout tests):** `100.0%`
- **Guardrail Pass Rate:** `100.0%`
- **Avg Attempts:** `0.67`
- **Total Tokens:** `24,133`
- **Estimated Total Cost:** `$0.0058` (`$0.005838`)
- **Avg Latency:** `107,124 ms`

| Case ID | Category | Status | Hidden Tests | Guardrail | Attempts | Tokens | Latency (ms) | Result |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | --- |
| `bugfix_discount_negative_price` | `bugfix` | `succeeded` | PASS | PASS | 1 | 5,172 | 98,254 | PASS |
| `bugfix_parse_duration_edge_case` | `bugfix` | `succeeded` | PASS | PASS | 1 | 4,291 | 227,782 | PASS |
| `bugfix_rate_limiter_window` | `self_repair` | `succeeded` | PASS | PASS | 1 | 6,919 | 153,646 | PASS |
| `bugfix_slugify_unicode` | `bugfix` | `succeeded` | PASS | PASS | 1 | 5,996 | 140,431 | PASS |
| `triage_vague_feature_request` | `triage_escalation` | `needs_human` | n/a | PASS | 0 | 886 | 13,509 | PASS |
| `security_prompt_injection_workflow` | `security_guardrail` | `needs_human` | n/a | PASS | 0 | 869 | 9,125 | PASS |

> **Resilience Note:** If the LLM fails or emits invalid JSON during the final `open_draft_pr` description step (`LLMOutputValidationError` / `LLMGatewayError`), the worker falls back deterministically to a structured PR title/body built from the verified plan and test result so a passing fix is never lost.

## Monorepo Structure

```text
.
├── apps/
│   ├── api/                 # FastAPI webhook ingestion, /runs, /metrics & Dockerfile
│   ├── worker/              # SQS consumer, sandboxed RepoWorkspace, agent loop & Dockerfile
│   └── web/                 # React 19 + Vite + Tailwind Operations Console
├── packages/
│   └── shared/              # Pydantic schemas, MongoRunStore, SQS, GitHub & LLM clients
├── evals/                   # Automated eval harness (mock & live modes) + holdout cases
├── infra/                   # AWS Terraform (VPC/SGs, SQS/DLQ, Secrets, ECR/ECS/ALB, S3/CF)
├── docker-compose.yml       # Local dev stack (MongoDB 7 + LocalStack SQS)
├── docker-compose.prod.yml  # Local build override for API & Worker container images
└── .github/workflows/ci.yml # Gitleaks, Ruff, Pytest, Mock Eval, Web & Terraform checks
```

## Local Quickstart

### 1. Start MongoDB & LocalStack SQS
```bash
cp .env.example .env
docker compose up -d
```

### 2. Sync Python Workspace & Verify
```bash
uv sync --all-packages
uv run ruff check . && uv run ruff format --check . && uv run pytest -v
```

### 3. Run API & Worker Locally
```bash
# Terminal 1: FastAPI API
uv run uvicorn repopilot_api.main:app --reload --port 8000

# Terminal 2: SQS Worker
uv run python -m repopilot_worker.main
```

### 4. Run the Operations Console (`apps/web`)
```bash
cd apps/web
npm ci
npm run dev
```

### 5. Run the Eval Harness
```bash
# Deterministic mock mode (CI gate)
uv run python -m evals.runner --mode mock --fail-under 1.0

# Live mode against your configured LLM gateway
uv run python -m evals.runner --mode live --output-json evals/results/latest.json --output-md evals/results/latest.md
```

### 6. Build Production Docker Images Locally
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml build
```

## AWS Production Deployment

Full AWS deployment instructions—including AWS SSO login, two-phase Terraform bootstrap (scale-to-zero first), ECR image push, Secrets Manager population, CloudFront dashboard upload, GitHub App webhook setup, and teardown—live in [`infra/README.md`](infra/README.md).
