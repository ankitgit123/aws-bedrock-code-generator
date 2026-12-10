# API examples

These are sanitized documentation fixtures, not live responses or credentials. The JavaScript binary search request is based on the manually tested workflow. Generated source code is illustrative; it can vary across invocations and assumes a sorted ascending array. No generated code is executed by the application.

## HTTP API

- Method: `POST`
- Endpoint: `https://<api-id>.execute-api.us-west-2.amazonaws.com/dev/code-generation`
- Content-Type: `application/json`
- Authorization: AWS Signature V4, region `us-west-2`, service `execute-api`. Use your own authorized temporary credentials locally, including the session token. Do not export credentials or signed request headers.

| File | Purpose |
| --- | --- |
| [request.json](request.json) | HTTP request body; also usable as a direct Lambda test event. |
| [response.json](response.json) | Illustrative decoded HTTP 200 response body. |
| [forbidden-response.json](forbidden-response.json) | Expected HTTP 403 body when the deployed IAM-protected route receives an unsigned request. |
| [lambda-http-event.json](lambda-http-event.json) | Minimal synthetic HTTP API payload v2.0 event for the Lambda console. Not a full gateway event or a test of IAM authorization. |

## Usage

1. Follow the [AWS deployment guide](../docs/aws-setup.md) to configure your own resources.
2. Paste `request.json` into Postman's raw JSON body, configure AWS Signature authorization locally, and send it to your own deployed endpoint.
3. Compare the returned fields with `response.json`. The generated text, UUID, bucket and URL will differ. The sample URL is intentionally nonfunctional. The `expires_in` value is a requested validity of 900 seconds; signing credentials may expire earlier.
4. Send an unsigned request to verify HTTP 403. An authorized request should return HTTP 200 for a successful generation and upload.

Do not commit real response dumps, live presigned URLs, access keys, secret keys, session tokens or unredacted screenshots. These fixtures are not automated tests, and malformed inputs and other failures do not yet have a stable documented error contract.
