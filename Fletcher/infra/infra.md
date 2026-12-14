# Fletcher infra (walking skeleton)

This folder deploys a minimal AWS Lambda (Python) that writes a small JSON payload to an **existing** S3 bucket.

## Common commands (prod)

Run these commands in `Fletcher/infra`.

### Terraform

- `terraform init -reconfigure -backend-config=backend-prod.hcl`
Run that only if you have never run terraform before, or if you have deleted your terraform state bucket.

- `terraform plan -var-file=prod.tfvars -out=prod.tfplan`
- `terraform apply prod.tfplan`

### Invoke the Lambda (smoke test)

- `aws lambda invoke --region eu-west-1 --function-name fletcher-walking-skeleton-prod out.json`
- `cat out.json`

### Build/update the Pillow layer (only when dependencies change)

The Lambda generates `walking-skeleton/latest.png` using Pillow, provided via a Lambda Layer.

In `Fletcher/infra`, build the layer contents into `layers/pillow/python/`:

- `python3 -m pip install --upgrade pip`
- `rm -rf layers/pillow/python/*`
- `python3 -m pip install --platform manylinux_2_28_aarch64 --only-binary=:all: --python-version 3.12 --target layers/pillow/python -r layers/pillow/requirements.txt`

Note: Pillow 13+ only publishes `manylinux_2_28` aarch64 wheels, so the older `manylinux2014_aarch64` tag no longer matches. The Lambda python3.12 runtime (Amazon Linux 2023, glibc 2.34) supports `manylinux_2_28`. Pin the version in `requirements.txt` and bump it deliberately; check for advisories with e.g. https://osv.dev/list?ecosystem=PyPI&q=pillow.

Then deploy normally with Terraform.

## Local image generation (one-off / for iteration)

If you want to generate `latest.json` and `latest.png` locally (without AWS), you can run:

- `python3 -m venv .venv`
- `source .venv/bin/activate`
- `python -m pip install --upgrade pip`
- `python -m pip install Pillow`
- `python Fletcher/generate_image.py --out-dir /tmp/fletcher-out`

## What gets created

- `aws_lambda_function`: `fletcher-walking-skeleton-*`
- `aws_iam_role` + inline policy:
  - `s3:PutObject` to your bucket (optionally restricted to a key prefix)
  - CloudWatch Logs permissions (`CreateLogStream`, `PutLogEvents`)
- `aws_cloudwatch_log_group` with 14-day retention

## Remote state (S3)

This setup stores Terraform state in S3 and uses S3-native locking (`use_lockfile = true`, Terraform >= 1.11), which writes a `.tflock` object next to the state file. It previously used a DynamoDB lock table (`dynamodb_table`), which Terraform has deprecated.

- **Backend configuration** is supplied at `terraform init` time via `backend-prod.hcl` (not via `prod.tfvars`).
- For additional environments, keep the same state bucket but change the backend `key`.

Example backend state keys:

- `fletcher/prod/terraform.tfstate`
- `fletcher/test/terraform.tfstate`

## Notes / gotchas

- **Name collisions**:
  - Lambda names are global per-region per-account. Keep `lambda_function_name` environment-specific.

- **Existing bucket policies**:
  - This code does not change your bucket policy.
  - If your bucket has a restrictive bucket policy, it may still block writes even if the Lambda role allows them.

- **Least privilege**:
  - If you set `bucket_key_prefix`, the IAM policy restricts writes to that prefix.
  - If you leave it empty, writes are allowed to `arn:aws:s3:::<bucket>/*`.

## Smoke test behavior

After invoking the Lambda, it should write a JSON object into your bucket under:

- `<bucket_key_prefix>/walking-skeleton/` (if a prefix is set)
- `walking-skeleton/` (if prefix is empty)

It also writes a PNG image at:

- `<bucket_key_prefix>/walking-skeleton/latest.png` (if a prefix is set)
- `walking-skeleton/latest.png` (if prefix is empty)

## Bootstrap remote state (one-time)

This repository includes a small bootstrap Terraform config at `bootstrap/` that creates:

- An S3 bucket to store Terraform state
- A DynamoDB table for state locking (no longer used by the main config, which now locks via S3)

S3 bucket naming constraints: bucket names must be globally unique and must use only lowercase letters, numbers, and hyphens.

Run these commands in `Fletcher/infra/bootstrap`:

- `terraform init`
- `terraform plan -var-file=prod.bootstrap.tfvars`
- `terraform apply -var-file=prod.bootstrap.tfvars`
