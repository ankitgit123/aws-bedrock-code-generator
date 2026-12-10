# AWS deployment guide

This guide reproduces the manually deployed AWS Bedrock Code Generator learning MVP. It uses a Python Lambda function, the Bedrock Converse API, private S3 storage, and an IAM-protected API Gateway HTTP API. See the [project README](../README.md) and [architecture diagram](architecture.png) for the system overview.

The original project was verified through direct Lambda invocations, signed and unsigned HTTP requests, and browser downloads. The instructions below use new resources and sanitized IAM templates; they have not been rerun against a separate AWS account. Console labels, model availability, quotas, and permissions can vary.

## 1. Prerequisites and deployment plan

- An AWS account with billing enabled and access to the Bedrock inference profile used below.
- An administrator or authorized infrastructure provisioning identity to create IAM roles and permissions; a separate restricted developer identity for development and testing. IAM Identity Center temporary credentials are preferred for human access.
- Python 3.12, Git, and optionally AWS CLI v2 and Postman for local verification.
- The repository source at `src/lambda_function.py` and configuration template at `.env.example`.

| Resource | Example configuration |
| --- | --- |
| AWS Region | `us-west-2` (Oregon) |
| S3 bucket | `<bucket-name>` (choose a globally unique name) |
| S3 object prefix | `code-output/` |
| Execution role | `bedrock-code-generation-role` |
| Lambda function | `bedrock-code-generation` |
| Model inference profile | `us.amazon.ergo-1.0` |
| HTTP API | `bedrock-codegen-api` |
| Route | `POST /code-generation` |
| Stage | `dev`, manual deployment |

All angle-bracket placeholders in this document must be replaced locally with values for your own account. Do not publish populated policies, credential exports, or real signed URLs. Review AWS service charges and configure a budget alert before making inference requests; budget alerts are not hard spending limits.

## 2. Verify the Bedrock inference profile

Open Amazon Bedrock in `us-west-2`. Locate the chosen model and verify that your account can invoke it and use its US cross-region inference profile. Complete any required access or subscription setup through the authorized provisioning identity.

With AWS CLI v2 and an appropriate SSO profile, inspect the profile:

```bash
aws bedrock get-inference-profile --region us-west-2 --inference-profile-identifier us.amazon.ergo-1.0 --profile <sso-profile>
```

The original deployment used the US profile for Amazon Ergo 1.0. Its reported destinations were `us-east-1`, `us-east-2`, `us-west-1`, and `us-west-2`. Use the returned `inferenceProfileArn` and `models[].modelArn` values to build your own policy in section 4. Do not assume the destination list stays fixed. If the model/profile is unavailable, choose an available Converse-compatible model, update `MODEL_ID` and the policy, and retest. Cross-region routing can process requests outside the source region.

## 3. Create a private S3 bucket

In Amazon S3, choose **Create bucket**, then configure:

| Setting | Value |
| --- | --- |
| Bucket type | General purpose |
| Region | `us-west-2` |
| Bucket name | Your unique bucket name |
| Object Ownership | Bucket owner enforced (ACLs disabled) |
| Block Public Access | All settings enabled |
| Default encryption | SSE-S3 (S3-managed keys) |
| Storage class | Standard |
| Object Lock | Disabled for this disposable lab |

Versioning is optional; leaving it disabled simplifies lab cleanup. No folder needs to be created manually: the application writes keys under `code-output/<uuid>/main.<extension>`.

Keep the bucket private. The application uses presigned URLs rather than public object access. An optional S3 lifecycle expiration rule for the generated-object prefix helps control retained storage; a URL expiring does not delete the object.

The current code explicitly uses `us-west-2` and `https://s3.us-west-2.amazonaws.com` for S3 signing. If you choose another bucket region, change both the S3 client region and endpoint in the source. The Bedrock client region is a separate setting.

## 4. Create the Lambda execution role

Use the authorized infrastructure administrator. In **IAM → Roles → Create role**, select AWS service / Lambda and name the role `bedrock-code-generation-role`.

The trust policy must allow the Lambda service to assume the role:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Service": "lambda.amazonaws.com"},
    "Action": "sts:AssumeRole"
  }]
}
```

Attach the AWS-managed `AWSLambdaBasicExecutionRole` policy for basic CloudWatch logging. For this lab, it is a convenient starting point; a stricter production configuration can scope logging permissions to the intended log group.

Add an inline policy for S3 access. Substitute the bucket name and keep the prefix consistent with `S3_PREFIX`:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "GeneratedObjectAccess",
    "Effect": "Allow",
    "Action": ["s3:PutObject", "s3:GetObject"],
    "Resource": "arn:aws:s3:::<bucket-name>/code-output/*"
  }]
}
```

`PutObject` stores the generated code; `GetObject` authorizes downloads signed with the role's credentials. The Lambda does not need bucket-wide listing, deletion, or public-access permissions.

Add a separate inline policy for Bedrock inference. The following template matches the original US profile's reported model destinations. Replace `<account-id>` and verify every ARN against the profile response in section 2.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "InvokeSelectedProfile",
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": "arn:aws:bedrock:us-west-2:<account-id>:inference-profile/us.amazon.ergo-1.0"
    },
    {
      "Sid": "InvokeModelsThroughSelectedProfile",
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": [
        "arn:aws:bedrock:us-east-1::foundation-model/amazon.ergo-1.0",
        "arn:aws:bedrock:us-east-2::foundation-model/amazon.ergo-1.0",
        "arn:aws:bedrock:us-west-1::foundation-model/amazon.ergo-1.0",
        "arn:aws:bedrock:us-west-2::foundation-model/amazon.ergo-1.0"
      ],
      "Condition": {
        "StringEquals": {
          "bedrock:InferenceProfileArn": "arn:aws:bedrock:us-west-2:<account-id>:inference-profile/us.amazon.ergo-1.0"
        }
      }
    }
  ]
}
```

The condition restricts this model access to the selected inference profile. The profile and destination model resources must be authorized, including by applicable organization policies and permission boundaries. The app uses non-streaming Converse, so `bedrock:InvokeModelWithResponseStream` is not needed. Do not grant Bedrock or S3 full access just to resolve an error.

## 5. Permit the developer to assign the role

This permission belongs to the deployment identity, **not** the Lambda execution role. In IAM Identity Center, update the intended developer permission set through its administrator if needed. Keep other existing IAM restrictions intact.

Add the following statement to an appropriate developer identity policy (replace the role ARN with the exact ARN, including any path):

```json
{
  "Sid": "PassCodeGeneratorRoleToLambda",
  "Effect": "Allow",
  "Action": "iam:PassRole",
  "Resource": "arn:aws:iam::<account-id>:role/bedrock-code-generation-role",
  "Condition": {
    "StringEquals": {
      "iam:PassedToService": "lambda.amazonaws.com"
    }
  }
}
```

The deployer also needs separately approved permissions for Lambda creation and updates, API Gateway configuration/deployment, and integration setup. These management permissions depend on the account's provisioning model and are not granted by this PassRole statement. If an administrator owns deployment, a developer who only invokes the API does not need PassRole at all.

An explicit `Deny` on `iam:*` also denies `iam:PassRole` and overrides this Allow. Have the administrator review the existing permission set and design a narrow exception or use a separate approved deployment identity. Do not remove all IAM restrictions or modify the reserved SSO role directly. Reprovision the permission set as needed and verify using the restricted identity.

## 6. Create and configure Lambda

In Lambda, create a function from scratch in `us-west-2`:

| Setting | Value |
| --- | --- |
| Function name | `bedrock-code-generation` |
| Runtime | Python 3.12 |
| Architecture | x86_64 |
| Execution role | Use existing `bedrock-code-generation-role` |
| Function URL | Disabled (API Gateway is the entry point) |
| VPC | Not required for this lab |
| Handler | `lambda_function.lambda_handler` |
| Memory | 256 MB suggested starting point |
| Ephemeral storage | 512 MB suggested starting point |
| Timeout | 28 seconds suggested starting point |

The sizing and timeout are initial recommendations, not a measured production requirement. One original execution log showed 128 MB configured; no benchmark established the optimal settings. The synchronous HTTP integration has its own timeout; measure latency and choose compatible budgets. A timeout does not necessarily prevent downstream work already started.

Use the **Code** editor to copy the latest reviewed `src/lambda_function.py` into `lambda_function.py` and deploy. Alternatively, create a ZIP with `lambda_function.py` at its root, not nested under `src/`. Use the current repository version, which includes the return from `generate_download_url()`, JSON request body parsing, and explicit SigV4 configuration.

The original Python runtime supplied Boto3/Botocore. If the bundled SDK does not support the needed model/API, or for deterministic deployments, package a tested compatible SDK version with its dependencies; the repository's unpinned requirements are not a reproducible dependency lock.

Under **Configuration → Environment variables**, add:

```dotenv
MODEL_ID=us.amazon.ergo-1.0
S3_BUCKET_NAME=<bucket-name>
S3_PREFIX=code-output/
DOWNLOAD_URL_EXPIRY=900
```

The Lambda code reads these four variables. `.env.example` documents them; the Lambda does not automatically read dotenv files. The current source sets the 2,048 output-token limit directly in code. Do not set AWS access keys or session tokens as application environment variables. Lambda obtains its own temporary credentials through the execution role.

Deploy the code and run this direct test event:

```json
{
  "key": "python",
  "message": "Implement a function that adds two numbers."
}
```

Expect a response with `statusCode: 200` and a JSON-encoded `body` containing `language`, `generated_code`, `storage_path`, `download_url`, and `expires_in`. Inspect the actual object in S3 and open the decoded download URL before proceeding. Never execute generated source solely because syntax validation passed.

## 7. Create an IAM-protected HTTP API

In API Gateway, in the same region:

1. Create an **HTTP API** (not a REST API) named `bedrock-codegen-api` with IPv4 and a Lambda integration targeting `bedrock-code-generation`.
2. Add `POST /code-generation`; use Lambda proxy payload format `2.0`.
3. Remove the automatically proposed `$default` stage if the creation wizard allows. Create the API without a deployed stage so the inference route is not exposed anonymously.
4. In **Authorization → Attach authorizers to routes**, select the POST route, choose **IAM (built-in)**, and attach it. Confirm the authorization type is IAM (`AWS_IAM`).
5. Verify the Lambda function resource policy authorizes the API Gateway service to invoke this function for the intended API/route. Do not deploy until authorization and integration are correctly configured.

If the console creates an invocation permission automatically, review it under **Lambda → Configuration → Permissions → Resource-based policy statements**. If no suitable statement exists, an authorized administrator can add a route- and stage-specific permission (AWS CLI example; substitute the actual IDs):

```bash
aws lambda add-permission --region us-west-2 --function-name bedrock-code-generation --statement-id AllowCodegenDevApi --action lambda:InvokeFunction --principal apigateway.amazonaws.com --source-arn 'arn:aws:execute-api:us-west-2:<account-id>:<api-id>/dev/POST/code-generation' --profile <deployment-profile>
```

This is a Lambda **resource-based permission** for API Gateway, distinct from the Lambda execution role. Avoid duplicate statements; inspect any existing broader grants and narrow them where appropriate, without disrupting other integrations.

## 8. Grant the API caller permission and deploy

Add the following statement to the intended restricted caller's identity policy or IAM Identity Center permission set:

```json
{
  "Sid": "InvokeCodeGeneratorDevRoute",
  "Effect": "Allow",
  "Action": "execute-api:Invoke",
  "Resource": "arn:aws:execute-api:us-west-2:<account-id>:<api-id>/dev/POST/code-generation"
}
```

This authorizes the caller to invoke the chosen endpoint. It does not grant permission to deploy the API or invoke Bedrock directly. A narrow Allow does not remove broader permissions granted by other policies; verify the caller's effective permissions separately.

In **API Gateway → Stages**, create the `dev` stage with automatic deployment disabled, then manually deploy the API to it. Confirm the deployment is active. The route URL is:

```text
https://<api-id>.execute-api.us-west-2.amazonaws.com/dev/code-generation
```

Use the complete path and POST method. Opening only the stage URL in a browser sends a GET and normally returns `Not Found` because there is no matching route.

## 9. End-to-end verification

### Negative authorization test

In Postman create a POST request to the route URL with **No Auth** and `Content-Type: application/json`. Send:

```json
{
  "key": "javascript",
  "message": "Implement binary search."
}
```

Expect HTTP 403 Forbidden. If the request succeeds anonymously, stop testing and correct the route authorization and deployment immediately. An unauthorized request should not trigger model inference; API Gateway requests may still incur charges.

### Authorized request test

Obtain fresh temporary credentials for the intended restricted developer/caller via IAM Identity Center. In the Postman Authorization tab, choose **AWS Signature** and configure:

| Field | Value |
| --- | --- |
| AccessKey | Temporary access key ID |
| SecretKey | Temporary secret access key |
| Session Token | Complete temporary session token |
| AWS Region | `us-west-2` |
| Service Name | `execute-api` |
| Authorization placement | Request headers |

Use credentials only in a trusted local client; do not export them to collections, logs, screenshots, or Git. Do not use permanent administrator keys or embed AWS keys in a browser frontend. Send the same request body and expect HTTP 200.

Illustrative response (not a live URL):

```json
{
  "language": "javascript",
  "generated_code": "function binarySearch(arr, target) { let left = 0, right = arr.length - 1; while (left <= right) { const mid = Math.floor((left + right) / 2); if (arr[mid] === target) return mid; if (arr[mid] < target) left = mid + 1; else right = mid - 1; } return -1; }",
  "storage_path": "s3://<bucket-name>/code-output/<uuid>/main.js",
  "download_url": "<temporary-presigned-download-url>",
  "expires_in": 900
}
```

The illustrative response is not a captured model output. Verify the actual code addresses the request. Open the actual `download_url` in a private browser window, then compare the downloaded file contents with `generated_code`. S3 checks permissions at download time; generating a signed URL alone is not evidence of download access. The URL may expire earlier than the requested 900 seconds if the signing credentials expire.

| Verification | Expected result |
| --- | --- |
| Direct Lambda test | HTTP-style statusCode 200 and generated code |
| S3 object | Unique object key, private bucket |
| No Auth POST | 403 Forbidden |
| SigV4 POST | 200 OK and populated response |
| Browser download | File content matches returned source |
| CloudWatch | Lambda invocation logs and runtime report |

These are the original project's manually verified happy-path and negative-auth scenarios. They are not evidence that every configuration, error case, or security control has been tested.

## 10. Troubleshooting

| Symptom | Check |
| --- | --- |
| `iam:CreateRole` or `iam:ListRoles` denied | Developer IAM administration may intentionally be restricted. Use an approved precreated execution role ARN or authorized provisioning identity. |
| `iam:PassRole` denied | Verify exact role ARN, service condition, and effective policy including explicit denies. |
| Bedrock `AccessDeniedException` | Check profile ARN, destination model resources, account/model access, and cross-region restrictions. |
| Bedrock `ValidationException` | Verify model ID, inference API compatibility, and supported parameters. |
| `download_url: null` | Verify `generate_download_url()` returns the generated string. |
| Extra slash in object path | Normalize `S3_PREFIX` with `rstrip('/')` before joining the key. |
| S3 region/signature error | Verify actual bucket region, regional endpoint, and `signature_version="s3v4"`. |
| S3 `SignatureDoesNotMatch` | Use the complete decoded URL; do not append JSON escape characters or edit signed parameters. |
| API 404 | Verify stage, path, HTTP method, and deployment. |
| API 403 with signed request | Check temporary credential expiry, session token, signing service/region, and caller's `execute-api:Invoke` permission. |
| API 500/502/504 | Review API integration permissions, Lambda execution logs, proxy response shape, SDK failures, and timeout budgets. |

## 11. Security, cost, and cleanup

The deployment demonstrates IAM authorization, private storage, role-based service access, and temporary signed downloads. It is a learning MVP, not a hardened production service. Comprehensive request validation, graceful error handling, rate limiting, token/latency telemetry, automated tests, and IaC remain future work. Configure throttling and monitoring before wider use. Generated code is untrusted and is never executed by the Lambda.

When the lab is no longer needed, first preserve only sanitized source, documentation, and test evidence locally. If credentials were exposed, use the appropriate IAM Identity Center / IAM role-session revocation process and review CloudTrail and billing promptly; signing out or requesting new credentials alone does not revoke old role credentials. Do not wait for resource cleanup to address exposure.

Delete only resources dedicated to this project, in this order:

1. Delete the API Gateway HTTP API (or its stages if retaining the API) to stop new requests.
2. Delete the dedicated Lambda function and remove any project-specific invocation permissions if retaining the function instead.
3. Empty and delete the dedicated S3 bucket, including versions/delete markers if versioning was enabled. Do not delete shared data.
4. Delete the project's CloudWatch log group if logs are no longer needed; Lambda deletion does not automatically remove it.
5. Remove the project-specific caller and PassRole grants, reprovision affected permission sets, and delete the dedicated execution role and unused policies after checking dependencies. Do not delete shared permission sets or AWS-managed policies.
6. Check billing and remaining resources in relevant regions. Costs may be reported with delay. The system-defined Bedrock inference profile is not a project-owned model deployment to delete.

## References

- [Amazon Bedrock Converse API](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html)
- [Bedrock inference profiles](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles.html)
- [Lambda execution role](https://docs.aws.amazon.com/lambda/latest/dg/lambda-intro-execution-role.html)
- [IAM PassRole](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_use_passrole.html)
- [HTTP API Lambda integrations](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-lambda.html)
- [S3 presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)
