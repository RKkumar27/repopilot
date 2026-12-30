variable "project_name" {
  description = "Short project identifier used as a prefix for AWS resources."
  type        = string
  default     = "repopilot"
}

variable "environment" {
  description = "Deployment environment name (e.g., prod, staging)."
  type        = string
  default     = "prod"
}

variable "aws_region" {
  description = "AWS region for all provisioned infrastructure."
  type        = string
  default     = "ap-south-1"
}

variable "github_app_id" {
  description = "GitHub App ID used for installation token authentication."
  type        = string
  default     = ""
}

variable "llm_gateway_base_url" {
  description = "Base URL for the OpenAI-compatible LLM gateway."
  type        = string
  default     = ""
}

variable "llm_default_model" {
  description = "Default LLM model identifier passed to the worker."
  type        = string
  default     = "gpt-4o-mini"
}

variable "mongodb_db" {
  description = "MongoDB database name used by the API and worker."
  type        = string
  default     = "repopilot"
}

variable "cors_origins" {
  description = "Optional comma-separated CORS origins override for the API. Defaults to the CloudFront dashboard URL."
  type        = string
  default     = ""
}

variable "api_desired_count" {
  description = "Number of running API Fargate tasks (set to 0 to park compute cost at $0)."
  type        = number
  default     = 1

  validation {
    condition     = var.api_desired_count >= 0
    error_message = "api_desired_count must be greater than or equal to 0."
  }
}

variable "worker_desired_count" {
  description = "Number of running worker Fargate tasks (set to 0 to park compute cost at $0)."
  type        = number
  default     = 1

  validation {
    condition     = var.worker_desired_count >= 0
    error_message = "worker_desired_count must be greater than or equal to 0."
  }
}

variable "api_image_tag" {
  description = "Container image tag in ECR for repopilot-api."
  type        = string
  default     = "latest"
}

variable "worker_image_tag" {
  description = "Container image tag in ECR for repopilot-worker."
  type        = string
  default     = "latest"
}
