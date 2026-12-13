# AWS Bedrock Code Generator

A serverless LLM-powered application that generates source code from natural-language instructions, stores the generated files in private Amazon S3 storage, and returns temporary download URLs through an IAM-protected HTTP API.

Built as a hands-on AI engineering project covering managed LLM inference, AWS security, observability, Docker containerization and automated CI/CD. The application was deployed and tested on AWS, including automatic image deployment and a manual rollback exercise. This is a learning MVP, not a production-ready service or an autonomous agent.

## Features

- Amazon Bedrock Converse API with the Amazon Ergo 1.0 US inference profile and native Python/Boto3 orchestration.
- Basic output normalization, empty-output checks and Python syntax validation using `ast.parse()`; generated code is never executed.
- Private S3 storage with UUID-based object keys, language-specific file extensions and configurable SigV4 presigned download URLs.
- API Gateway HTTP API with IAM authorization; direct Lambda and JSON proxy events supported.
- CloudWatch application logs with model ID, inference latency, token usage, stop reason and sanitized stage-based failures.
- Python 3.12 Lambda container deployed from private Amazon ECR.
- Automated pytest checks, Gitleaks scanning, Docker build and offline startup validation.
- GitHub Actions OIDC authentication, immutable image tags, digest-based deployment and live Lambda smoke testing.
- Manual image rollback and restoration of a known-good release.

## Architecture

![Original AWS request architecture](docs/architecture.svg)

The diagram illustrates the original runtime request flow. The deployment evolved from a manually deployed Lambda to a separate container-based Lambda, with the existing API integration redirected to the new function.

```mermaid
flowchart LR
    A[VS Code / Git] --> B[GitHub Actions CI]
    B --> C[Tested image artifact]
    C --> D[GitHub Actions CD]
    D --> E[OIDC / AWS STS]
    E --> F[Private ECR]
    F --> G[Container Lambda]
    H[SigV4 client] --> I[API Gateway]
    I --> G
    G --> J[Bedrock]
    G --> K[Private S3]
    G --> L[CloudWatch]
```

A signed `POST /dev/code-generation` request invokes Lambda through API Gateway. Lambda calls Bedrock, normalizes and validates the generated code, stores it in S3, and returns the generated code and a temporary download URL. The client downloads directly from S3 without another inference request.

## Technology stack

| Component | Technology |
| --- | --- |
| Language and runtime | Python 3.12, AWS Lambda |
| AWS SDK | Boto3 / Botocore |
| LLM inference | Amazon Bedrock Converse API, Amazon Ergo 1.0 US inference profile |
| API layer | Amazon API Gateway HTTP API |
| Storage | Private Amazon S3 |
| Security | IAM, IAM Identity Center, AWS SigV4, GitHub OIDC, AWS STS |
| Observability | Amazon CloudWatch Logs and native Lambda metrics |
| Packaging and registry | Docker, private Amazon ECR |
| CI/CD | GitHub Actions, immutable image deployment by digest |
| Testing | pytest, mocked AWS clients, Gitleaks, smoke tests, Postman |

## Repository structure

```text
aws-bedrock-code-generator/
├── .github/workflows/
│   ├── ci.yml
│   └── oidc-test.yml
├── src/
│   └── lambda_function.py
├── tests/
│   └── test_lambda_function.py
├── docs/
│   ├── architecture.svg
│   ├── aws-setup.md
│   ├── iam-permissions.md
│   ├── ci-cd.md
│   ├── iam/
│   └── screenshots/
├── examples/
├── Dockerfile
├── .dockerignore
├── .env.example
├── .gitignore
├── requirements.txt
├── requirements-dev.txt
├── LICENSE
└── README.md
```

## Configuration

See [`.env.example`](.env.example). Set the following in the Lambda environment; the application does not automatically load dotenv files.

| Variable | Example | Purpose |
| --- | --- | --- |
| `MODEL_ID` | `us.amazon.ergo-1.0` | Bedrock inference profile |
| `S3_BUCKET_NAME` | `your-s3-bucket-name` | Private bucket |
| `S3_PREFIX` | `code-output/` | Generated object prefix |
| `DOWNLOAD_URL_EXPIRY` | `900` | Requested URL lifetime in seconds |

The source uses `us-west-2` for Bedrock and S3, an explicit regional S3 endpoint and a maximum output budget of 2,048 tokens. Verify model availability in your account. If changing region, update the clients and IAM policies accordingly. Do not store AWS keys in source or Lambda environment variables; Lambda obtains temporary credentials from its execution role.

## Local development and testing

Prerequisites: Python 3.12, Git, Docker and optionally Gitleaks, AWS CLI v2 and a SigV4-capable API client.

```bash
python -m pip install -r requirements-dev.txt
python -m py_compile src/lambda_function.py
python -m pytest tests/ -v
```

The test suite mocks AWS clients and does not require real AWS credentials or inference. Nine test cases cover code normalization, validation, success responses and failure paths.

```bash
docker build --platform linux/amd64 --provenance=false -t aws-bedrock-code-generator:ci .
```

The image uses the AWS Lambda Python 3.12 base and packages the application with its runtime dependencies. GitHub Actions runs an offline container startup smoke test before deployment.

## AWS setup and deployment

Infrastructure was initially provisioned manually; infrastructure as code is not included. For setup, use an approved provisioning identity, configure a private S3 bucket and dedicated runtime IAM role, create a private immutable-tag ECR repository and deploy a compatible container image to Lambda. Configure the existing IAM-protected HTTP API to invoke the container function.

- [CI/CD and deployment guide](docs/ci-cd.md) — current container deployment, OIDC setup, pipeline, testing, observability and rollback runbook.
- [Original AWS setup guide](docs/aws-setup.md) — historical manual deployment and runtime infrastructure instructions. Use the CI/CD guide for the newer container deployment and current testing/telemetry status.
- [IAM permissions guide](docs/iam-permissions.md) — original runtime, human deployment and API caller policies; see the CI/CD guide for the separate GitHub deployment role.
- [Deployment and test evidence](docs/screenshots/README.md) — sanitized evidence from the original deployment.

### CI/CD behavior

| Trigger | CI | CD |
| --- | --- | --- |
| Push to `main` | Yes | After CI passes |
| Pull request targeting `main` | Yes | No |
| Manual dispatch | Yes | No |

The [workflow](.github/workflows/ci.yml) runs two jobs: `validate-and-build` and `deploy-to-aws`. CI checks syntax, runs unit tests, scans Git history, builds the image and performs a container startup check. CD downloads the same tested image, uses OIDC to obtain short-lived AWS credentials, pushes a unique image tag to ECR, updates Lambda by digest, verifies the resolved image and invokes a live smoke test.

The AWS authentication diagnostic is available as a [separate manual workflow](.github/workflows/oidc-test.yml). No permanent AWS access keys are required in GitHub. Provision AWS resources and configure the four repository variables described in the CI/CD guide before enabling deployment. A live AWS endpoint is not promised; the lab may be offline after cleanup.

## API usage

**Method:** `POST`

**Endpoint:** `https://<api-id>.execute-api.us-west-2.amazonaws.com/dev/code-generation`

**Authorization:** AWS Signature Version 4 (`execute-api`, `us-west-2`).

**Content-Type:** `application/json`

```json
{
  "key": "python",
  "message": "Implement a function that adds two numbers."
}
```

Illustrative response (not a live URL):

```json
{
  "language": "python",
  "generated_code": "def add(a, b):\n    return a + b",
  "storage_path": "s3://your-s3-bucket-name/code-output/<uuid>/main.py",
  "download_url": "<temporary-presigned-download-url>",
  "expires_in": 900
}
```

See [API examples](examples/README.md) for more requests, responses and Lambda events. Supported extension mappings include Python, JavaScript, TypeScript, Java, C++, C#, Ruby, Go and PHP; unknown names fall back to `.txt`. This is not a validated language allowlist.

For live testing, use fresh temporary credentials from an authorized AWS identity in a trusted local SigV4 client. Include the session token. An unauthorized POST was observed returning HTTP 403; an authorized POST returned HTTP 200. The original lab also verified direct S3 file download. Do not export credentials or signed URLs to shared collections, screenshots or Git.

## Verification performed

| Scenario | Result |
| --- | --- |
| IAM-protected API and private file delivery | Unauthorized 403, authorized 200, generated file downloaded |
| CloudWatch application telemetry | Inference latency/token usage and success/failure log messages observed |
| Local unit tests | 9 passed in 0.76s |
| GitHub OIDC authentication | Successful after correcting exact subject claim |
| Initial automated CI | Successful, 36s |
| First automated CI/CD | Successful, 1m 26s, commit `3253df7` |
| End-to-end source change | Operator confirmed the release marker reached CloudWatch |
| Manual image rollback and restoration | Operator confirmed successful testing and restoration |

These are individual lab verification results, not load benchmarks, a production reliability certification or a comprehensive LLM evaluation. For details and limitations, see the [CI/CD guide](docs/ci-cd.md) and [Actions history](https://github.com/ankitgit123/aws-bedrock-code-generator/actions).

## Security and engineering decisions

| Decision | Rationale and trade-off |
| --- | --- |
| Lambda and Bedrock | Managed, stateless application and inference; synchronous timeouts, quotas and usage costs apply |
| Private S3 with presigned URLs | Temporary object-specific access; holders of valid URLs can download until expiration or earlier credential expiry |
| Separate runtime and deployment roles | Limit direct permissions by responsibility; deployment authority remains sensitive |
| IAM-protected API | Requires signed requests from authorized callers |
| OIDC federation | Short-lived deployment credentials without stored permanent AWS keys; exact trust policy matters |
| Mocked AWS tests | Repeatable low-cost application checks without live services |
| Build once, deploy tested artifact | Avoids rebuilding different image content; requires artifact storage and transfer |
| Immutable tags and digest deployment | Release traceability and manual recovery; retained images incur storage costs |
| Syntax checking without execution | Avoids running untrusted generated code; does not prove correctness or safety |

## Known limitations and future improvements

- No comprehensive request input validation, Base64 request handling or structured application-level error responses. Malformed JSON is caught and logged but causes a generic execution failure.
- No explicit SDK timeout/retry policy or complete truncated-generation detection.
- Python syntax validation only; no functional correctness, security or semantic LLM evaluation. No generated code execution.
- No application-level rate limiting, dedicated prompt-injection controls, evaluation suite or load testing.
- No infrastructure as code, published-version/alias deployment or automated rollback. A failed live smoke test may leave a new image deployed.
- Application token and latency telemetry is logged; custom metric extraction, dashboards, cost alarms and comprehensive alerting are not implemented.
- Dependency locks, complete action SHA pinning, image vulnerability scanning, provenance/signing and stronger branch/deployment protections remain future improvements.

## Cost and cleanup

Bedrock inference, Lambda, API Gateway, S3, ECR and CloudWatch can incur usage/storage charges. Live deployment smoke tests consume AWS resources. Before teardown, stop deployments, preserve sanitized evidence, and remove only dedicated project resources; review shared roles, policies and the OIDC provider before deletion. See the [shutdown checklist](docs/ci-cd.md#10-cost-and-lab-shutdown). Billing may update with delay. The repository is intended to remain a reference implementation after the lab is shut down.

## References

- [Amazon Bedrock Converse API](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html)
- [AWS Lambda execution roles](https://docs.aws.amazon.com/lambda/latest/dg/lambda-intro-execution-role.html)
- [IAM PassRole](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_use_passrole.html)
- [API Gateway HTTP API Lambda integrations](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-lambda.html)
- [Amazon S3 presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)
- [GitHub Actions OIDC with AWS](https://docs.github.com/en/actions/security-for-github-actions/security-hardening-your-deployments/configuring-openid-connect-in-amazon-web-services)
- [AWS Lambda container images](https://docs.aws.amazon.com/lambda/latest/dg/images-create.html)

## License

MIT — see [LICENSE](LICENSE).
