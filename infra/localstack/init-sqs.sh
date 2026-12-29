#!/usr/bin/env bash
set -euo pipefail

export AWS_DEFAULT_REGION=ap-south-1

awslocal sqs create-queue --queue-name repopilot-jobs-dlq
DLQ_ARN=$(awslocal sqs get-queue-attributes \
  --queue-url http://localhost:4566/000000000000/repopilot-jobs-dlq \
  --attribute-names QueueArn \
  --query 'Attributes.QueueArn' \
  --output text)

awslocal sqs create-queue \
  --queue-name repopilot-jobs \
  --attributes "{\"RedrivePolicy\":\"{\\\"deadLetterTargetArn\\\":\\\"${DLQ_ARN}\\\",\\\"maxReceiveCount\\\":\\\"3\\\"}\"}"

echo "SQS queues initialized: repopilot-jobs + repopilot-jobs-dlq"
