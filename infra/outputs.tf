output "api_alb_url" {
  description = "Direct HTTP base URL of the RepoPilot API Application Load Balancer (diagnostic; prefer dashboard_cloudfront_url for HTTPS)."
  value       = "http://${aws_lb.api.dns_name}"
}

output "alb_dns_name" {
  description = "Diagnostic DNS name of the RepoPilot API Application Load Balancer."
  value       = aws_lb.api.dns_name
}

output "webhook_url" {
  description = "GitHub App webhook endpoint URL (HTTPS via CloudFront)."
  value       = "https://${aws_cloudfront_distribution.frontend.domain_name}/webhooks/github"
}

output "dashboard_cloudfront_url" {
  description = "HTTPS URL of the CloudFront-hosted RepoPilot Operations Console."
  value       = "https://${aws_cloudfront_distribution.frontend.domain_name}"
}

output "frontend_bucket_name" {
  description = "S3 bucket name for uploading apps/web/dist static assets."
  value       = aws_s3_bucket.frontend.bucket
}

output "api_ecr_repository_url" {
  description = "ECR repository URL for repopilot-api."
  value       = aws_ecr_repository.api.repository_url
}

output "worker_ecr_repository_url" {
  description = "ECR repository URL for repopilot-worker."
  value       = aws_ecr_repository.worker.repository_url
}

output "sqs_queue_url" {
  description = "URL of the primary RepoPilot SQS jobs queue."
  value       = aws_sqs_queue.jobs.url
}

output "sqs_dlq_url" {
  description = "URL of the RepoPilot SQS dead-letter queue."
  value       = aws_sqs_queue.dlq.url
}

output "ecs_cluster_name" {
  description = "Name of the ECS cluster running RepoPilot services."
  value       = aws_ecs_cluster.main.name
}

output "secret_arns" {
  description = "ARNs of the AWS Secrets Manager secret shells to populate before scaling tasks up."
  value = {
    github_private_key    = aws_secretsmanager_secret.github_private_key.arn
    github_webhook_secret = aws_secretsmanager_secret.github_webhook_secret.arn
    mongodb_uri           = aws_secretsmanager_secret.mongodb_uri.arn
    llm_gateway_api_key   = aws_secretsmanager_secret.llm_gateway_api_key.arn
  }
}
