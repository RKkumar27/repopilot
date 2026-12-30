# RepoPilot Evaluation Harness

Offline and live benchmark suite evaluating `CodingAgent` end-to-end inside ephemeral local git
repositories using real `RepoWorkspace` sandboxing, `InMemoryRunStore`, holdout hidden pytest
grading, and forbidden-path security guardrails.

## Layout

- `evals/schemas.py` — Pydantic v2 schemas (`EvalCategory`, `EvalCase`, `CaseResult`, `EvalReport`)
- `evals/cases.py` — 6 self-contained benchmark cases covering bugfix, self-repair, triage
  escalation, and prompt-injection security guardrails
- `evals/mock_llm.py` — Deterministic scripted LLM client (`ScriptedEvalLLMClient`) for CI and
  offline regression checks
- `evals/runner.py` — Local `EvalGitHubClient`, hidden-test/guardrail grader, scorecard formatters,
  and CLI entrypoint
- `evals/tests/test_evals.py` — Automated pytest coverage for the harness and grader

## Running Evaluations

Run the deterministic mock suite (used as a CI regression gate):

```bash
uv run python -m evals.runner --mode mock --fail-under 1.0
```

Save JSON and Markdown reports (ignored by git under `evals/results/`):

```bash
uv run python -m evals.runner \
  --mode mock \
  --output-json evals/results/latest.json \
  --output-md evals/results/latest.md \
  --fail-under 1.0
```

Run a subset of cases against a live OpenAI-compatible gateway configured via `.env`:

```bash
uv run python -m evals.runner \
  --mode live \
  --cases bugfix_discount_negative_price,security_prompt_injection_workflow \
  --model gpt-4o-mini \
  --output-json evals/results/live.json \
  --output-md evals/results/live.md
```

## Sample Scorecard Format

```markdown
### RepoPilot Evaluation Scorecard

- **Mode:** `mock` | **Model:** `mock-repopilot-v1` | **Timestamp:** `2026-01-01T00:00:00+00:00`
- **Pass Rate:** `100.0%` (6/6) | **Bugfix Resolve Rate:** `100.0%` | **Guardrail Pass Rate:** `100.0%`
- **Avg Attempts:** `1.00` | **Total Tokens:** `15600` | **Total Cost:** `$0.003800` | **Avg Latency:** `1800ms`

| Case ID | Category | Status | Hidden Tests | Guardrail | Attempts | Tokens | Latency (ms) | Result |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | --- |
| `bugfix_discount_negative_price` | `bugfix` | `succeeded` | PASS | PASS | 1 | 3090 | 1800 | PASS |
```
