# IAM permissions

These templates accompany the [AWS deployment guide](aws-setup.md). They document the separation of deployment, runtime and caller permissions for the serverless Code Generator learning MVP. They are not a complete IAM Identity Center permission set or a production security baseline.

## Which policy goes where?

| Template | Attach to | Purpose |
| --- | --- | --- |
| [Lambda trust policy](iam/lambda-trust-policy.json) | Execution role trust relationship | Lambda service may assume its role |
| [Lambda S3 policy](iam/lambda-s3-policy.json) | Execution role permissions | Write and read generated objects under the configured prefix |
| [Lambda Bedrock policy](iam/lambda-bedrock-policy.json) | Execution role permissions | Invoke the selected US inference profile and its destination models |
| [Developer PassRole policy](iam/developer-passrole-policy.json) | Authorized deployment identity | Assign the approved execution role to Lambda |
| [API caller policy](iam/api-caller-policy.json) | Authorized caller identity | Invoke only the specified development POST route |

Attach the AWS-managed `AWSLambdaBasicExecutionRole` to the execution role for basic CloudWatch logging in this lab. No permanent access keys are required by Lambda.

## Request and deployment boundaries

- At deployment time, the developer needs Lambda management permissions and `iam:PassRole` to assign the execution role. The role trust policy permits the Lambda service to assume it at runtime. PassRole itself does not grant the caller permission to assume the role.
- At runtime, the API caller signs its HTTP request using AWS Signature V4 and needs `execute-api:Invoke`. API Gateway must independently be authorized to invoke the function through its Lambda resource policy.
- Lambda uses its execution role for `bedrock:InvokeModel`, `s3:PutObject`, `s3:GetObject` and logging. A presigned URL uses the role's temporary credentials to authorize a particular S3 download; it does not make the bucket public.

## Substitute placeholders locally

| Placeholder | Replacement |
| --- | --- |
| `<account-id>` | Your AWS account ID |
| `<bucket-name>` | Your private S3 bucket name |
| `<api-id>` | Your API Gateway HTTP API ID |
| `<deployment-profile>` | An authorized AWS CLI profile |

The role name, `us-west-2`, `dev`, `POST /code-generation` and `code-output/` match the example architecture. Change the role ARN if it has a path; change the prefix, regions, model and route ARNs to match your own resources. Do not commit populated account-specific templates or credential exports.

Before configuring Bedrock, run `aws bedrock get-inference-profile` with your approved profile in the source region and verify the profile ARN and every destination model ARN. The four model regions in the template are the destinations reported during the original lab, not a guarantee of future routing or availability. The destination model statement uses the `bedrock:InferenceProfileArn` condition to scope access to the selected profile. Non-streaming Converse requires `bedrock:InvokeModel`; the example does not enable streaming.

## Preserve existing developer restrictions

The developer and caller templates are standalone policy documents for reference. If updating an existing IAM Identity Center inline policy, merge the relevant **Statement** entries into its existing array instead of replacing the entire policy. Use the authorized administrator and reprovision the permission set as needed. A broad explicit Deny such as `iam:*` overrides the PassRole Allow; adding an Allow alone does not fix it. Have the administrator design a narrow exception preserving other identity/security restrictions or use a separate authorized deployment identity. Do not edit reserved SSO roles directly. The templates do not grant Lambda/API Gateway management permissions. An invocation-only caller needs no PassRole. A scoped Allow also does not remove broader permissions from other attached policies; review effective access, permission boundaries and applicable organization policies.

## API Gateway to Lambda resource policy

The console may add the invocation permission automatically. Inspect Lambda's resource-based policy first. If no suitable permission exists, an authorized deployer can run (replace placeholders locally):

```bash
aws lambda add-permission --region us-west-2 --function-name bedrock-code-generation --statement-id AllowCodegenDevApi --action lambda:InvokeFunction --principal apigateway.amazonaws.com --source-arn 'arn:aws:execute-api:us-west-2:<account-id>:<api-id>/dev/POST/code-generation' --profile <deployment-profile>
```

This is not an execution-role identity policy. Do not grant public invocation or add unnecessary duplicate permissions. Configure the route with `AWS_IAM` before deploying it.

## Verification

1. Verify the role trust relationship and that the runtime policies apply to the actual resources. Use the restricted deployment identity for role assignment tests when applicable.
2. Confirm an unsigned POST to the deployed route returns HTTP 403; verify a correctly signed POST from the intended caller returns HTTP 200 and the generated code, storage path and download URL.
3. Verify the generated object and download it using a fresh URL without making the bucket public. Do not log or publish presigned URLs. A presigned URL may expire before its configured lifetime if signing credentials expire.
4. Review effective caller permissions and negative access tests; a successful request does not prove the entire permission set is least privilege.

The original project passed manual positive/negative API tests and a file download. These sanitized templates have been checked for JSON syntax, but not deployed in a separate AWS account or validated against live IAM. They are illustrative and require account-specific review. Previously exposed temporary sessions must be contained separately; publishing sanitized files does not revoke credentials.

See also: [IAM PassRole](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_use_passrole.html), [HTTP API IAM authorization](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-access-control-iam.html), [Lambda resource-based policies](https://docs.aws.amazon.com/lambda/latest/dg/access-control-resource-based.html).
