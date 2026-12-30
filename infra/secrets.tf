# Secret shell resources ONLY — populate actual values out-of-band via AWS CLI or Console.
# Never commit or store real secret values in Terraform files or state.

resource "aws_secretsmanager_secret" "github_private_key" {
  name                    = "${var.project_name}/${var.environment}/github-private-key"
  description             = "GitHub App RS256 private key PEM used by the RepoPilot worker."
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "github_webhook_secret" {
  name                    = "${var.project_name}/${var.environment}/github-webhook-secret"
  description             = "HMAC-SHA256 webhook signing secret verified by the RepoPilot API."
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "mongodb_uri" {
  name                    = "${var.project_name}/${var.environment}/mongodb-uri"
  description             = "MongoDB connection string for run trace persistence and delivery deduplication."
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "llm_gateway_api_key" {
  name                    = "${var.project_name}/${var.environment}/llm-gateway-api-key"
  description             = "API key used by the RepoPilot worker to call the LLM gateway."
  recovery_window_in_days = 7
}

locals {
  repopilot_secret_arns = [
    aws_secretsmanager_secret.github_private_key.arn,
    aws_secretsmanager_secret.github_webhook_secret.arn,
    aws_secretsmanager_secret.mongodb_uri.arn,
    aws_secretsmanager_secret.llm_gateway_api_key.arn,
  ]
}
