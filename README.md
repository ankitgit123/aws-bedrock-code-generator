# AWS Bedrock Code Generator

A serverless LLM-powered application that generates source code from natural-language instructions, stores the generated files in a private Amazon S3 bucket, and returns temporary download URLs through an IAM-protected HTTP API.

Built as a hands-on AI engineering project to understand managed LLM inference, AWS deployment, service-to-service permissions, and secure file delivery. The application was manually deployed and tested on AWS.

## Features

- Code generation using Amazon Ergo 1.0 through the Amazon Bedrock Converse API.
- Native Python orchestration with Boto3; no agent framework required.
- Basic output normalization, empty-output checks, and Python syntax validation using `ast.parse()` without executing generated code.
- Private S3 object storage with UUID-based object keys and language-specific file extensions.
- S3 presigned download URLs with Signature Version 4 and a configurable expiration.
- API Gateway HTTP API with IAM authorization.
- Support for direct Lambda test events and standard JSON API Gateway proxy events.

## Architecture

![AWS Bedrock Code Generator Architecture](docs/architecture.svg)

### Request lifecycle

1. A client sends a signed `POST /dev/code-generation` request.
2. API Gateway checks the caller's IAM authorization and invokes Lambda.
3. Lambda constructs a prompt and calls Bedrock through the Converse API.
4. The application extracts text from the model response, removes surrounding Markdown fences when present, rejects empty output, and parses Python output for syntax errors.
5. Lambda stores the generated source code in S3 using a unique object key.
6. Lambda creates a presigned GET URL and returns it alongside the S3 storage path and generated code.
7. The client downloads the file directly from S3 without another Lambda or Bedrock invocation.

## Technology stack

| Component | Technology |
| --- | --- |
| Language and runtime | Python 3.12, AWS Lambda |
| AWS SDK | Boto3 / Botocore |
| LLM inference | Amazon Bedrock Converse API |
| Model | Amazon Ergo 1.0, US cross-region inference profile |
| API layer | Amazon API Gateway HTTP API |
| Storage | Amazon S3, private bucket |
| Security | IAM, IAM Identity Center, AWS Signature Version 4 |
| Logging | Amazon CloudWatch Logs |
| API testing | Postman |

## Repository structure

```text
aws-bedrock-code-generator/
├── src/
│   └── lambda_function.py
├── docs/
│   ├── architecture.svg
│   ├── aws-setup.md
│   ├── iam-permissions.md
│   ├── iam/
│   │   ├── api-caller-policy.json
│   │   ├── developer-passrole-policy.json
│   │   ├── lambda-bedrock-policy.json
│   │   ├── lambda-s3-policy.json
│   │   └── lambda-trust-policy.json
│   └── screenshots/
│       ├── 01-api-deployment.png
│       ├── 02-unauthorized-request.png
│       ├── 03-authorized-request.png
│       ├── 04-downloaded-code.png
│       └── README.md
├── examples/
│   ├── request.json
│   ├── response.json
│   ├── forbidden-response.json
│   ├── lambda-http-event.json
│   └── README.md
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

## Configuration

See [`.env.example`](.env.example) for the required application variables. Set them in **Lambda → Configuration → Environment variables** before invoking the function.

| Variable | Example | Description |
| --- | --- | --- |
| `MODEL_ID` | `us.amazon.ergo-1.0` | Bedrock inference profile ID |
| `S3_BUCKET_NAME` | `your-s3-bucket-name` | Your private S3 bucket |
| `S3_PREFIX` | `code-output/` | Generated object key prefix |
| `DOWNLOAD_URL_EXPIRY` | `900` | Requested presigned URL lifetime, in seconds |

The current source uses `us-west-2` for Bedrock and S3, an explicit regional S3 endpoint, and a maximum output budget of 2,048 tokens. If you choose a different region, update the client configuration and IAM resources accordingly. Verify model availability in your own AWS account.

The example environment file is documentation; the application does not automatically load dotenv files. AWS credentials must not be stored in source code or committed to this repository. Lambda obtains temporary credentials from its execution role.

## Deployment overview

This project was deployed manually through the AWS Management Console. Infrastructure as code is not included.
For detailed AWS infrastructure configuration,
IAM permissions, deployment instructions, and testing,
see the [AWS Deployment Guide](docs/aws-setup.md).

For detailed IAM security configuration and reusable
policy templates, see the
[IAM Permissions Guide](docs/iam-permissions.md).

### Prerequisites

- An AWS account with appropriate deployment permissions and access to the selected Bedrock inference profile.
- Python 3.12 for local development and an HTTP client supporting AWS SigV4, such as Postman.

### Local source setup

```bash
python -m pip install -r requirements.txt
python -m py_compile src/lambda_function.py
```

The compilation command checks Python syntax without invoking AWS. The requirements file documents local dependencies; the tested Lambda runtime includes Boto3 and Botocore.

### AWS setup

1. Create a general-purpose S3 bucket in `us-west-2`, enable Block Public Access, and use SSE-S3 encryption.
2. Create a dedicated Lambda execution role with a trust policy allowing `lambda.amazonaws.com` to assume it. Grant CloudWatch logging access, `s3:PutObject` and `s3:GetObject` for the chosen bucket prefix, and `bedrock:InvokeModel` for the selected inference profile and its required underlying model resources.
3. Ensure the deployment identity can create Lambda functions and pass the approved execution role to Lambda using narrowly scoped `iam:PassRole` permissions.
4. Create a Python 3.12 Lambda function. Suggested starting settings: 256 MB memory, 512 MB ephemeral storage, and a 28-second timeout. Copy the contents of `src/lambda_function.py` into the Lambda code editor, use handler `lambda_function.lambda_handler`, set the environment variables, and deploy. If using a ZIP instead, place `lambda_function.py` at its root.
5. Create an API Gateway HTTP API with a Lambda proxy integration (payload format 2.0) and the route `POST /code-generation`. Ensure the function's resource policy allows API Gateway to invoke it for the intended API/route.
6. Attach built-in IAM authorization (`AWS_IAM`) to the route. Grant the intended caller `execute-api:Invoke` on the specific API, stage, method, and path.
7. Create the `dev` stage and deploy the API after authorization is configured. Verify unauthorized requests are rejected before testing signed requests.

## Deployment and Verification

The application was deployed and manually tested
in a real AWS environment.

Verification included:

- Successful API Gateway deployment
- Unauthorized request rejection (403 Forbidden)
- Authenticated code generation (200 OK)
- S3 storage and presigned URL generation
- Successful generated file download

See the [Deployment and Test Evidence](docs/screenshots/README.md)
for sanitized screenshots.

## API usage

**Method:** `POST`

**Endpoint:** `https://<api-id>.execute-api.us-west-2.amazonaws.com/dev/code-generation`

**Authorization:** AWS Signature Version 4 (`execute-api` service, `us-west-2` region).

**Content-Type:** `application/json`

For sample API requests, responses, authorization
failures, and Lambda test events, see the
[API Examples](examples/README.md).

### Example request

```json
{
  "key": "python",
  "message": "Implement a function that adds two numbers."
}
```

### Example response — HTTP 200

The following response is illustrative. The bucket, object identifier, and URL are placeholders, not live resources or credentials.

```json
{
  "language": "python",
  "generated_code": "def add(a, b):\n    return a + b",
  "storage_path": "s3://your-s3-bucket-name/code-output/<uuid>/main.py",
  "download_url": "<temporary-presigned-download-url>",
  "expires_in": 900
}
```

The file extension is selected from a mapping that includes Python, JavaScript, TypeScript, Java, C++, C#, Ruby, Go, and PHP. Unrecognized language names fall back to `.txt`. This mapping is not a validated language allowlist.

### Testing with Postman

Use the API endpoint above with your own API ID. Select **AWS Signature** authorization and configure region `us-west-2`, service `execute-api`, and fresh temporary credentials for an authorized AWS identity. Include the session token when using temporary credentials. Send the JSON request body. Do not save credentials in shared collections or export them to GitHub.

To verify security, send the same request with **No Auth**; the deployed IAM-protected route was observed returning HTTP 403. A correctly authorized request was observed returning HTTP 200. To verify file delivery, open the returned presigned URL in an incognito browser and compare the downloaded code to the response.

## Security and engineering decisions

| Decision | Rationale and trade-off |
| --- | --- |
| Lambda instead of a persistent server | Minimal infrastructure for a short, stateless workflow; constrained by synchronous request timeouts. |
| Bedrock instead of self-hosting an LLM | Managed inference and IAM integration; model availability, quotas, and costs depend on AWS. |
| US inference profile | Restricts inference routing to supported US regions; requests may execute outside the source region. |
| Private S3 with presigned URLs | Temporary object-specific access without making the bucket public; anyone holding a valid URL can use it until expiration or earlier credential expiry. |
| Dedicated execution role | Separates application runtime permissions from developer deployment permissions. |
| IAM-protected HTTP API | Prevents anonymous invocation of the deployed route; authenticated clients must sign requests. |
| UUID object keys | Avoids accidental collisions between generated files; does not provide request idempotency. |
| Syntax checking instead of execution | Avoids executing untrusted generated code; syntax validity does not prove correctness or safety. |

## Implementation lessons

- **Role assignment vs. runtime access:** `iam:PassRole` authorizes the deploying identity to assign an approved role; the execution role grants Lambda access to Bedrock and S3 at runtime. An explicit IAM deny overrides an allow.
- **Cross-region inference:** the selected Bedrock profile and its underlying foundation-model resources must be authorized.
- **S3 signing:** use SigV4 with the correct regional endpoint; mismatched signing regions can invalidate URLs.
- **JSON response parsing:** decode the Lambda response body before extracting a URL; copying JSON escape characters can break the signature.
- **Object keys:** normalize trailing separators in the prefix to avoid unintended double slashes.
- **API Gateway integration:** a proxy request carries JSON in the event's `body`, unlike a direct Lambda test event.

## Verification performed

| Scenario | Observed result |
| --- | --- |
| Direct Lambda invocation and Bedrock inference | Successful generated source code |
| S3 object creation | Successful upload and storage path |
| Presigned file download | Successful browser download |
| API Gateway request without authorization | HTTP 403 Forbidden |
| API Gateway request with AWS SigV4 authorization | HTTP 200 OK |
| End-to-end download from API response | File downloaded and inspected |

These are manual AWS tests performed during the learning project, not an automated test suite or production reliability certification.

## Known limitations and future improvements

- No comprehensive input validation, malformed JSON handling, or Base64 body handling.
- No explicit SDK timeout/retry policy, application-level error responses, or incomplete-generation detection.
- Python-only syntax validation; no functional correctness or security evaluation of generated code. Generated code is not executed by the application.
- No dedicated prompt-injection controls, automated evaluation, or application-level rate limiting.
- No persistent job tracking, automated deployment, or infrastructure as code.
- No custom LLM telemetry for token usage, inference latency, or cost. CloudWatch provides basic Lambda logs and metrics.

This is a learning MVP and a fixed-orchestration LLM-powered workflow, **not an autonomous AI agent or a production-ready service**.

## Cost and cleanup

Bedrock inference, Lambda execution, API Gateway requests, S3 storage/downloads, and CloudWatch usage may incur AWS charges. When finished, remove unused API Gateway, Lambda, S3 objects/bucket, dedicated IAM policies/roles, and CloudWatch log groups as appropriate. Review dependencies before deleting shared resources. Do not publish real account identifiers, live API endpoints, credentials, or signed download links in documentation or screenshots.

## References

- [Amazon Bedrock Converse API](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html)
- [AWS Lambda execution roles](https://docs.aws.amazon.com/lambda/latest/dg/lambda-intro-execution-role.html)
- [IAM PassRole](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_use_passrole.html)
- [API Gateway HTTP API Lambda integrations](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-lambda.html)
- [Amazon S3 presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)

## License

This project is licensed under the MIT License.
See the [LICENSE](LICENSE) file for details.
