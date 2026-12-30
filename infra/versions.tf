terraform {
  required_version = ">= 1.8.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  # Optional remote state backend — uncomment and configure after creating the bucket and table.
  # backend "s3" {
  #   bucket         = "repopilot-terraform-state-<account-id>"
  #   key            = "repopilot/prod/terraform.tfstate"
  #   region         = "ap-south-1"
  #   dynamodb_table = "repopilot-terraform-locks"
  #   encrypt        = true
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
