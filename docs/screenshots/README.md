# Deployment and manual test evidence

These images are cropped and redacted from actual AWS Console, Postman, and Notepad screenshots captured during the project. Dark bars cover private values; original screenshots are not included. No test results were changed.

## 1. API Gateway deployment

The AWS Console reports an active deployment for the `dev` stage, with automatic deployment disabled.

![Active development stage deployment](01-api-deployment.png)

## 2. Unauthorized API request

A manual POST request without authorization returned `403 Forbidden`.

![Unauthorized API request rejected](02-unauthorized-request.png)

## 3. Authorized API request

A manual AWS Signature V4 authenticated POST request returned `200 OK`, generated JavaScript code, a storage path, and a presigned URL. The observed Postman response time was 2.51 seconds for this single request, not a benchmark. Request headers and sensitive response values have been omitted or redacted.

![Successful authenticated code generation](03-authorized-request.png)

## 4. Downloaded source code

The generated JavaScript binary search implementation was downloaded and opened in Notepad. The image shows its contents, not a correctness or security test of the generated code.

![Downloaded JavaScript source](04-downloaded-code.png)

## Scope of verification

These are manual smoke-test artifacts, not automated tests, a comprehensive security assessment, or a load test. The screenshots do not prove that exposed credentials have been revoked. Do not publish raw screenshots, session credentials, or signed URLs.
