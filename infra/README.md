# RepoPilot AWS Infrastructure (`infra/`)

Modular Terraform (`>= 1.8`, AWS provider `~> 5.0`) targeting `ap-south-1` by default.

## Architecture Provisioned
- **Networking (`network.tf`)**: Reuses the account default VPC/public subnets (no NAT Gateway cost) with strict security groups:
  - ALB: inbound `80`/`443`, outbound `8000` to API SG only.
  - API tasks: inbound `8000` from ALB SG only.
  - Worker tasks: egress-only (zero inbound ports).
- **Messaging (`messaging.tf`)**: SQS `repopilot-jobs` + `repopilot-jobs-dlq` (`maxReceiveCount = 3`, `visibility_timeout_seconds = 300`, SSE enabled) and a CloudWatch alarm for DLQ visible messages `> 0`.
- **Secrets (`secrets.tf`)**: Empty Secrets Manager secret shells only (`github-private-key`, `github-webhook-secret`, `mongodb-uri`, `llm-gateway-api-key`). Real values are never stored in Terraform.
- **Compute (`ecs.tf`)**: ECR repos (`repopilot-api`, `repopilot-worker`, last 5 images retained), 14-day CloudWatch Log Groups, least-privilege IAM roles, ECS Fargate cluster (`repopilot-cluster`), task definitions, ALB (`/health`), and ECS services controlled by `api_desired_count` / `worker_desired_count`.
- **Frontend & Edge (`frontend.tf`)**: Single HTTPS CloudFront Distribution fronting both the private S3 static dashboard (with Origin Access Control on `/`) and the FastAPI ALB (`/api/*`, `/webhooks/*`, and `/health*` with managed `CachingDisabled` and `AllViewer` policies so GitHub webhook headers and query strings pass through untouched). Global `403`/`404` → `/index.html` error overrides are omitted so API error responses are returned unmodified (the React dashboard renders at `/` with no client-side sub-routes).

> **TLS Note:** CloudFront terminates HTTPS for both the dashboard and FastAPI (`/api/*`, `/webhooks/*`, `/health*`) over a single same-origin domain. For stricter origin hardening, you can optionally attach an ACM certificate to an HTTPS (`443`) ALB listener and switch the CloudFront `alb-api` origin protocol to `https-only`, and/or restrict ALB ingress to the AWS CloudFront managed prefix list.

## Prerequisites
- AWS CLI v2 configured with SSO (recommended) or least-privilege deployer credentials
- Terraform `>= 1.8`
- Docker (with Buildx if deploying from Apple Silicon for `linux/amd64` Fargate tasks)
- Node.js 22+ (to build `apps/web/dist`)

## 1. Authenticate via AWS SSO
```bash
aws sso login --profile repopilot
export AWS_PROFILE=repopilot
export AWS_REGION=ap-south-1
aws sts get-caller-identity
```

## 2. Configure & Apply Infrastructure (Phase 1: Bootstrap at 0 Tasks)
Start with `api_desired_count = 0` and `worker_desired_count = 0` so ECS does not pull missing images before your first push.

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your non-secret values (github_app_id, llm_gateway_base_url, etc.)

terraform init
terraform plan -out=repopilot.tfplan
terraform apply repopilot.tfplan
rm -f repopilot.tfplan
```

(Optional) To use remote state, create an S3 bucket + DynamoDB lock table, uncomment the `backend "s3"` block in `versions.tf`, and re-run `terraform init -migrate-state`.

## 3. Build & Push Container Images to ECR
Run from the **monorepo root**. Include `--platform linux/amd64` when building on Apple Silicon (ARM64) so images match the `X86_64` Fargate task definitions:

```bash
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
REGION=ap-south-1
REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"

aws ecr get-login-password --region "$REGION" \
  | docker login --username AWS --password-stdin "$REGISTRY"

docker build --platform linux/amd64 -f apps/api/Dockerfile -t "${REGISTRY}/repopilot-api:latest" .
docker push "${REGISTRY}/repopilot-api:latest"

docker build --platform linux/amd64 -f apps/worker/Dockerfile -t "${REGISTRY}/repopilot-worker:latest" .
docker push "${REGISTRY}/repopilot-worker:latest"
```

## 4. Populate AWS Secrets Manager Values
Populate all four secret shells created by Terraform (never put these in `terraform.tfvars`):

```bash
aws secretsmanager put-secret-value \
  --secret-id repopilot/prod/github-private-key \
  --secret-string file:///path/to/github-app-private-key.pem

aws secretsmanager put-secret-value \
  --secret-id repopilot/prod/github-webhook-secret \
  --secret-string "<your-webhook-secret>"

aws secretsmanager put-secret-value \
  --secret-id repopilot/prod/mongodb-uri \
  --secret-string "<your-mongodb-atlas-uri>"

aws secretsmanager put-secret-value \
  --secret-id repopilot/prod/llm-gateway-api-key \
  --secret-string "<your-llm-gateway-api-key>"
```

## 5. Scale ECS Services Up
Set `api_desired_count = 1` and `worker_desired_count = 1` in `infra/terraform.tfvars`, then apply:

```bash
cd infra
terraform apply
```

Verify health via CloudFront (the ALB DNS name is also available via `terraform output -raw alb_dns_name` for diagnostics):
```bash
curl -fsS "$(terraform output -raw dashboard_cloudfront_url)/health"
```

## 6. Deploy the React Operations Console (`apps/web`)
Because CloudFront serves both the SPA and FastAPI from the same HTTPS origin, build with an empty `VITE_API_BASE_URL` so browser requests use relative paths (`/api/*`, `/health/ready`). Run from the **monorepo root**:

```bash
BUCKET=$(terraform -chdir=infra output -raw frontend_bucket_name)

cd apps/web
npm ci
VITE_API_BASE_URL="" npm run build
aws s3 sync dist/ "s3://${BUCKET}/" --delete
```

## 7. Update GitHub App Webhook URL
In your GitHub App settings:
1. Copy the output of `terraform -chdir=infra output -raw webhook_url` (`https://<cloudfront-domain>/webhooks/github`).
2. Set it as the **Webhook URL** and confirm the **Webhook secret** matches `repopilot/prod/github-webhook-secret`.
3. Ensure `Issues` events are subscribed and send a test ping or label an issue with `repopilot`.

## Scale to Zero & Teardown
To park ECS Fargate compute cost at **$0** while keeping queues, ECR, secrets, and dashboard config intact:

```bash
cd infra
terraform apply -var="api_desired_count=0" -var="worker_desired_count=0"
```

To remove **all** AWS resources created by Terraform (ALB, ECS, ECR, SQS, S3, CloudFront, IAM, and secret shells):

```bash
cd infra
terraform destroy
```
