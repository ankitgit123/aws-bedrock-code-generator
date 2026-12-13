# CI/CD and deployment guide

This guide documents the container-based deployment of the AWS Bedrock Code Generator, a learning MVP. The original manually provisioned AWS resources are described in [aws-setup.md](aws-setup.md). The automated deployment targets an existing container-based Lambda; it does not provision infrastructure.

## 1. Architecture

```mermaid
flowchart TD
    A[VS Code: edit Python] --> B[Git push to main]
    B --> C[GitHub Actions: validate-and-build]
    C --> D[Python 3.12 syntax and unit tests]
    D --> E[Gitleaks Git history scan]
    E --> F[Build linux/amd64 image]
    F --> G[Offline container startup smoke test]
    G --> H[Export and upload image artifact]
    H --> I[GitHub Actions: deploy-to-aws]
    I --> J[Download and load tested image]
    J --> K[GitHub OIDC token / AWS STS credentials]
    K --> L[Push uniquely tagged image to private ECR]
    L --> M[Update Lambda by image digest]
    M --> N[Wait and verify resolved image digest]
    N --> O[Live Lambda smoke test]
    O --> P[Deployment summary]
    O --> Q[Bedrock inference and S3 upload]
    O --> R[CloudWatch logs]
    S[SigV4-authorized API caller] --> T[API Gateway HTTP API]
    T --> M
```

The runtime request flow is API Gateway → Lambda → Bedrock → S3. Lambda emits operational logs to CloudWatch and returns generated code and a temporary S3 download URL. The CI/CD deployment identity is separate from the application's execution identity.

## 2. Repository files

| File | Responsibility |
| --- | --- |
| [`../.github/workflows/ci.yml`](../.github/workflows/ci.yml) | Two-job CI/CD workflow |
| [`../.github/workflows/oidc-test.yml`](../.github/workflows/oidc-test.yml) | Manually triggered AWS authentication diagnostic |
| [`../Dockerfile`](../Dockerfile) | AWS Lambda Python 3.12 container image |
| [`../.dockerignore`](../.dockerignore) | Exclusions from the Docker build context |
| [`../requirements.txt`](../requirements.txt) | Application dependencies |
| [`../requirements-dev.txt`](../requirements-dev.txt) | Development and testing dependencies |
| [`../tests/test_lambda_function.py`](../tests/test_lambda_function.py) | Mocked Python tests |
| [`../src/lambda_function.py`](../src/lambda_function.py) | LLM generation, validation, storage and logging |

## 3. Prerequisites and one-time infrastructure setup

Use an authorized AWS provisioning identity and review current service availability, quotas and pricing. The lab used the following settings:

| Resource | Configuration |
| --- | --- |
| Region | `us-west-2` |
| Private ECR repository | `aws-bedrock-code-generator`; immutable tags, AES-256 encryption |
| Container Lambda | `bedrock-code-generation-container`; x86_64, Python 3.12 image, handler `lambda_function.lambda_handler` |
| Lambda settings | 128 MB memory and 28-second timeout observed during lab testing; not a production sizing recommendation |
| Runtime role | `bedrock-code-generation-role` |
| GitHub deployment role | `github-actions-codegen-deployment-role` |
| API | IAM-protected HTTP API, `POST /dev/code-generation`, proxy payload format 2.0 |
| Runtime configuration | `MODEL_ID`, `S3_BUCKET_NAME`, `S3_PREFIX`, `DOWNLOAD_URL_EXPIRY` |

The original Lambda used a ZIP/runtime-editor deployment. Lambda package type cannot be changed in place; the lab created a separate container function, reused the approved execution role and runtime configuration, and redirected the existing API integration. For a new lab, create the ECR repository, build and push an initial compatible single-architecture image, create the image-based Lambda, configure environment variables, and verify a direct invocation. Attach API Gateway's resource-based invocation permission and keep the route's IAM authorization enabled. Deploy the `dev` stage if automatic stage deployment is disabled. Ensure Lambda has the ECR repository permissions required to retrieve the image (a provisioning administrator may need to configure the repository policy). Do not grant broad IAM management access to the CI/CD role.

The pipeline updates code only; it does not recreate the API, change the execution role, or manage Lambda environment settings. See the [original AWS setup guide](aws-setup.md) for the runtime infrastructure and [IAM guide](iam-permissions.md) for the original runtime/caller policies.

## 4. OIDC authentication and authorization

```mermaid
sequenceDiagram
    participant R as GitHub Actions runner
    participant G as GitHub OIDC issuer
    participant S as AWS STS
    participant I as AWS IAM trust configuration
    participant E as ECR / Lambda
    R->>G: Request identity token (audience sts.amazonaws.com)
    G-->>R: Signed OIDC JWT
    R->>S: AssumeRoleWithWebIdentity (JWT + role ARN)
    S->>I: Evaluate issuer trust, signature and role conditions
    I-->>S: Matching trust conditions
    S-->>R: Temporary access key, secret key, session token
    R->>E: Signed AWS requests (role permissions apply)
    E-->>R: Operation result
```

GitHub issues the OIDC identity token; AWS STS issues the temporary AWS credentials. The workflow requests `id-token: write` only for jobs that need federation. The deployment requests a 900-second role session. The credentials action exports temporary credentials to subsequent runner steps. No permanent AWS access keys are required in GitHub.

### AWS identity provider and trust policy

Register the IAM OpenID Connect provider with issuer `https://token.actions.githubusercontent.com` and audience `sts.amazonaws.com`. Create a dedicated deployment role that trusts this provider for the exact repository and `main` branch.

The lab initially failed with `Not authorized to perform sts:AssumeRoleWithWebIdentity`. The diagnostic workflow printed selected decoded claims (not the raw token). The actual `sub` included numeric owner and repository identifiers, unlike the initial name-only trust policy. Matching the exact observed subject resolved the failure.

Example trust policy template (replace placeholders locally; copy the exact verified subject for your own repository, because subject formats can differ):

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {
      "Federated": "arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com"
    },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:<owner>@<owner-id>/<repository>@<repository-id>:ref:refs/heads/main"
      }
    }
  }]
}
```

Run the manual OIDC diagnostic from `main` and confirm `aws sts get-caller-identity` succeeds. Never print the raw JWT or session credentials. The subject restriction trusts qualifying workflows on the branch, not just one YAML file; protect changes to `main` and workflow files in a production deployment.

### Separation of deployment and runtime identities

| Identity | Purpose |
| --- | --- |
| GitHub deployment role | Authenticate to ECR, upload/retrieve images in the dedicated repository, update/read/invoke the dedicated Lambda |
| Lambda execution role | Invoke the selected Bedrock model/profile, read/write approved S3 objects, emit CloudWatch logs |
| Human provisioning identity | Create/configure resources and assign approved roles |
| API caller | Invoke the authorized API route via SigV4 |

Example deployment permissions template, representing the operations needed for this workflow (not an export of the lab's live policy). Replace account and resource placeholders locally; check any additional applicable restrictions.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ECRAuthentication",
      "Effect": "Allow",
      "Action": "ecr:GetAuthorizationToken",
      "Resource": "*"
    },
    {
      "Sid": "ECRImageOperations",
      "Effect": "Allow",
      "Action": [
        "ecr:BatchCheckLayerAvailability",
        "ecr:InitiateLayerUpload",
        "ecr:UploadLayerPart",
        "ecr:CompleteLayerUpload",
        "ecr:PutImage",
        "ecr:BatchGetImage",
        "ecr:GetDownloadUrlForLayer",
        "ecr:DescribeImages"
      ],
      "Resource": "arn:aws:ecr:us-west-2:<account-id>:repository/aws-bedrock-code-generator"
    },
    {
      "Sid": "LambdaDeployment",
      "Effect": "Allow",
      "Action": [
        "lambda:UpdateFunctionCode",
        "lambda:GetFunction",
        "lambda:GetFunctionConfiguration",
        "lambda:InvokeFunction"
      ],
      "Resource": "arn:aws:lambda:us-west-2:<account-id>:function:bedrock-code-generation-container"
    }
  ]
}
```

`ecr:GetAuthorizationToken` requires `Resource: "*"`; scope the image operations to the repository. Restrict Lambda operations to the named function. The deploy role does not need direct Bedrock or S3 access, although the Lambda it deploys executes with its runtime permissions. Treat deployment authority as sensitive.

### GitHub repository variables

Under **Settings → Secrets and variables → Actions → Variables**, configure:

| Name | Value |
| --- | --- |
| `AWS_ROLE_ARN` | `arn:aws:iam::<account-id>:role/github-actions-codegen-deployment-role` |
| `AWS_REGION` | `us-west-2` |
| `ECR_REPOSITORY` | `aws-bedrock-code-generator` |
| `LAMBDA_FUNCTION_NAME` | `bedrock-code-generation-container` |

These are configuration identifiers, not credentials. Do not add AWS access keys or session tokens to the repository or workflow configuration. Use placeholders in public documentation.

## 5. Continuous Integration (CI)

The `validate-and-build` job uses a GitHub-hosted Ubuntu runner and read-only repository permissions. It checks out full Git history, installs development dependencies under Python 3.12, validates syntax, runs pytest, scans Git history using Gitleaks, builds a Linux AMD64 image and imports the handler in an isolated container. A failed step stops the job and prevents CD.

The Dockerfile starts with the AWS Lambda Python 3.12 base image, installs runtime dependencies before copying the application source, then sets the Lambda handler. Keeping dependency installation in an earlier layer enables build-cache reuse when available. Development dependencies are not installed in the runtime image. The build uses `--provenance=false` for the Lambda-compatible image packaging used by this lab.

### Local testing

```bash
python -m pip install -r requirements-dev.txt
python -m py_compile src/lambda_function.py
python -m pytest tests/ -v
gitleaks dir . --redact
gitleaks git . --redact
docker build --platform linux/amd64 --provenance=false -t aws-bedrock-code-generator:ci .
```

The nine test cases cover Markdown fence removal, empty output, invalid Python syntax, direct Lambda events, API Gateway events, malformed JSON, Bedrock failure, invalid model output and S3 failure. AWS clients are mocked before importing the module, and tests assert that downstream uploads or URL generation do not execute after upstream failures. No real inference or storage calls occur in these tests.

| Verification layer | What it proves | What it does not prove |
| --- | --- | --- |
| Python syntax check | Application parses | Imports, behavior or correctness |
| Mocked unit tests | Expected application behavior for tested cases | Real AWS connectivity or model quality |
| Gitleaks | No configured detector matches in scanned history | Absence of all secrets, including image/screenshot content |
| Offline container smoke test | Runtime image imports the module and handler | Full live Lambda execution |
| Live Lambda smoke test | Real invocation and expected response shape | API Gateway authorization, download validity, load capacity or semantic correctness |

The container startup smoke test uses dummy configuration and AWS credentials with `--network none`; no AWS access is needed in CI.

## 6. Continuous Deployment (CD)

| Trigger | CI | CD |
| --- | --- | --- |
| Push to `main` | Yes | Yes, only after CI succeeds |
| Pull request targeting `main` | Yes | No |
| Manual dispatch | Yes | No |

For main-branch pushes, CI exports the tested image using `docker save` and gzip, then uploads the artifact `lambda-image` with one-day retention. A fresh deployment runner downloads and loads it with `docker load`. This avoids rebuilding a different image during deployment.

The CD job `deploy-to-aws` depends on `validate-and-build` via `needs`. It assumes the AWS deployment role with OIDC, authenticates Docker to ECR, and pushes the tested image with the unique tag:

```bash
IMAGE_TAG="${GITHUB_SHA}-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
```

ECR tag immutability prevents replacing an existing tag; unique run/attempt suffixes avoid collision on retries. The workflow then retrieves the ECR image digest using `describe-images` and deploys the digest-qualified image URI, not a mutable tag:

```bash
aws lambda update-function-code --function-name "$LAMBDA_FUNCTION_NAME" --image-uri "$DEPLOY_IMAGE_URI"
aws lambda wait function-updated-v2 --function-name "$LAMBDA_FUNCTION_NAME"
aws lambda get-function --function-name "$LAMBDA_FUNCTION_NAME" --query 'Code.ResolvedImageUri' --output text
```

The resolved URI must match the intended URI. A live synchronous invocation then verifies the absence of `FunctionError`, the application status code 200, and the expected language, nonempty generated code and download URL. It avoids logging the full response because it contains a presigned URL. This smoke test consumes real Bedrock tokens and creates an S3 object.

The workflow uses a per-ref concurrency group with `cancel-in-progress: false` to reduce overlap. This is not a strict FIFO deployment queue and does not prevent manual console updates or older-run replays. Avoid concurrent manual updates and rerunning obsolete commits.

## 7. Observability and verification evidence

CloudWatch receives Lambda lifecycle and application logs, including `code_generation_started`, `bedrock_inference_completed`, `code_generation_completed` and sanitized `code_generation_failed` messages. Inference logs include model ID, latency in milliseconds, input/output/total tokens and stop reason. Failure logs include the processing stage and exception type. Raw prompts, credentials and signed URLs should not be added to log messages.

Use native Lambda metrics for Invocations, Errors, Duration and Throttles. The original log group retention was set to seven days; verify retention separately for the container function's log group (`/aws/lambda/bedrock-code-generation-container`). These logs do not constitute custom CloudWatch metrics, dashboards or alarms. HTTP errors outside Lambda require API Gateway monitoring.

| Exercise | Recorded result |
| --- | --- |
| OIDC authentication | Successful workflow in 5 seconds after exact subject correction |
| Local unit tests | 9 passed in 0.76 seconds (Windows Python 3.14.7) |
| Initial automated CI | Successful run in 36 seconds; runner configured for Python 3.12 |
| First automated CI/CD | Successful run #2, commit `3253df7`, total 1m 26s (CI 46s, CD 35s) |
| Source-change deployment | Operator confirmed release marker `release=ci-cd-demo-v2` reached Lambda/CloudWatch |
| Manual rollback and restoration | Operator reported successful rollback test and confirmed the five restoration checks |

The timings are individual observed runs, not performance benchmarks or SLA measurements. The rollback and final restoration were operator-confirmed, not independently re-executed for this guide. See the repository's Actions history for workflow evidence, subject to log retention. Do not publish unsanitized AWS console or Postman screenshots.

## 8. Manual rollback runbook

This lab practices restoring an existing image, not automated rollback. Before changing Lambda, stop or suspend conflicting deployment activity and record the current digest, previous known-good digest and relevant successful workflow run. Use the same region and function throughout. Confirm the old image still exists in ECR.

1. In ECR, select the image associated with the previous successful deployment, not simply the previous upload by date. Copy its digest-qualified URI.
2. Open Lambda → `bedrock-code-generation-container` → Code → Deploy new image → Browse images. Select the known-good digest and save/deploy. Alternatively, use the CLI commands below from an authorized shell.
3. Wait for the update to succeed and confirm the resolved image URI equals the rollback target.
4. Invoke a small test event (e.g. `{"key":"python","message":"Implement a simple function to add two numbers."}`). Check the Lambda response and the corresponding new CloudWatch request logs. Do not expose the returned signed URL.
5. For the lab, restore the recorded latest healthy digest using the same procedure and check that the release marker appears again. In a real incident, restore a newer release only after it is verified healthy and approved.

CLI equivalent (Bash, AWS CLI v2, authenticated authorized operator; replace the placeholder URI):

```bash
export AWS_REGION=us-west-2
FUNCTION_NAME=bedrock-code-generation-container
ROLLBACK_URI='<account-id>.dkr.ecr.us-west-2.amazonaws.com/aws-bedrock-code-generator@sha256:<known-good-digest>'
aws lambda get-function --function-name "$FUNCTION_NAME" --query 'Code.ResolvedImageUri' --output text
aws lambda update-function-code --function-name "$FUNCTION_NAME" --image-uri "$ROLLBACK_URI" --query LastUpdateStatus --output text
aws lambda wait function-updated-v2 --function-name "$FUNCTION_NAME"
aws lambda get-function --function-name "$FUNCTION_NAME" --query 'Code.ResolvedImageUri' --output text
```

During the exercise, the first CI/CD image (tag beginning `3253df7`) was the rollback target. The previous code emitted `code_generation_started` without the demo marker; the restored newer image emitted `code_generation_started release=ci-cd-demo-v2`. Compare fresh invocation logs, not historical log entries.

A deployment rollback changes the running image but does not change Git history. A Git revert creates a new commit and normally triggers a new build/deployment. After a manual rollback, coordinate the repository fix and subsequent deployment to prevent reintroducing a faulty version. Image rollback does not undo S3 writes, database migrations, configuration or permission changes.

## 9. Design trade-offs and remaining production work

- Build once and transfer the image: consistent tested artifact, at the expense of temporary artifact storage and transfer time.
- OIDC and narrowly scoped roles: no stored long-lived AWS keys, but trust conditions and protected branches must be managed carefully.
- Immutable images and digest deployment: precise traceability and manual rollback, with ECR storage retention to manage.
- Mocked tests and small live smoke test: fast and inexpensive checks, not a comprehensive evaluation of LLM output quality.
- Manual AWS provisioning and rollback: adequate for this lab, not infrastructure as code or automated recovery. A failed live smoke test can leave the newly deployed image active.
- Pin all actions to reviewed commit SHAs, lock runtime dependencies and base images, add image vulnerability scanning and provenance/signing, protect deployment branches, and establish artifact retention and alarm-driven rollback before production use. The AWS credentials action in CD is SHA-pinned; other actions and base images use tags.
- Add request validation, explicit retry/timeout budgets, rate limits, evaluation datasets, safety checks, token/cost monitoring, load tests and backward-compatible migrations where appropriate. Python AST validation is not code execution, functional testing or a security guarantee.

## 10. Cost and lab shutdown

CI uses no AWS credentials or live inference. Each real deployment smoke test uses Lambda, Bedrock, S3 and CloudWatch; ECR stores images until removed. Actual charges depend on service prices, usage and free allowances. Preserve sanitized documentation and verification evidence before removing project resources.

The workflow deploys on any push to `main`, including documentation-only changes. For this lab, a docs-only commit can use `[skip ci]` to avoid a needless build and deployment (not suitable if a required check would remain pending). Before teardown, disable the CI/CD workflow and manual OIDC test, ensure no jobs are running, and remove the dedicated API, both project Lambda functions if still present, ECR repository, generated S3 objects/bucket, CloudWatch log groups and dedicated IAM role/policy grants. Remove the GitHub OIDC provider only if no other workloads use it. Remove obsolete repository variables and review billing; preserve shared resources. Do not delete an ECR image still required by an active function or planned rollback. The repository can retain the workflow definitions as a reference even when the lab is offline.
