import importlib.util
import json
from pathlib import Path
from unittest.mock import MagicMock

import boto3
import pytest


@pytest.fixture
def app(monkeypatch):

    # Configure fake environment variables
    monkeypatch.setenv(
        "S3_BUCKET_NAME", "test-bucket"
    )
    monkeypatch.setenv(
        "S3_PREFIX", "code-output/"
    )
    monkeypatch.setenv(
        "MODEL_ID", "test-model"
    )
    monkeypatch.setenv(
        "DOWNLOAD_URL_EXPIRY", "900"
    )

    # Create mock AWS clients
    bedrock_mock = MagicMock()
    s3_mock = MagicMock()

    clients = {
        "bedrock-runtime": bedrock_mock,
        "s3": s3_mock
    }

    # Replace boto3.client before importing Lambda
    monkeypatch.setattr(
        boto3,
        "client",
        lambda service_name, **kwargs:
            clients[service_name]
    )

    module_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "lambda_function.py"
    )

    spec = importlib.util.spec_from_file_location(
        "lambda_function",
        module_path
    )

    module = importlib.util.module_from_spec(spec)

    spec.loader.exec_module(module)

    # Configure predictable Bedrock output
    bedrock_mock.converse.return_value = {
        "output": {
            "message": {
                "content": [
                    {
                        "text": "def add(a, b):\n    return a + b"
                    }
                ]
            }
        },
        "usage": {
            "inputTokens": 10,
            "outputTokens": 20,
            "totalTokens": 30
        },
        "metrics": {
            "latencyMs": 100
        },
        "stopReason": "end_turn"
    }

    s3_mock.generate_presigned_url.return_value = (
        "https://example.com/test-download"
    )

    return module


# Test 1: Remove Markdown code fences
def test_remove_markdown_code_fences(app):

    code = "```python\ndef add(a, b):\n    return a + b\n```"

    result = app.validate_generated_code(
        code, "python"
    )

    assert result == "def add(a, b):\n    return a + b"


# Test 2: Reject empty generated code
def test_reject_empty_code(app):

    with pytest.raises(ValueError):

        app.validate_generated_code(
            "   ", "python"
        )


# Test 3: Reject invalid Python syntax
def test_reject_invalid_python(app):

    with pytest.raises(SyntaxError):

        app.validate_generated_code(
            "def broken(", "python"
        )


# Tests 4 and 5:
# Direct Lambda event and API Gateway event
@pytest.mark.parametrize(
    "event",
    [
        {
            "key": "python",
            "message": "Implement addition"
        },
        {
            "body": json.dumps({
                "key": "python",
                "message": "Implement addition"
            })
        }
    ]
)
def test_lambda_handler_success(app, event):

    response = app.lambda_handler(event, None)

    assert response["statusCode"] == 200

    body = json.loads(response["body"])

    assert body["language"] == "python"

    assert body["generated_code"] == (
        "def add(a, b):\n    return a + b"
    )

    assert body["download_url"] == (
        "https://example.com/test-download"
    )

    assert body["expires_in"] == 900

    app.bedrock.converse.assert_called_once()

    app.s3.put_object.assert_called_once()

    app.s3.generate_presigned_url.assert_called_once()

    upload_args = app.s3.put_object.call_args.kwargs

    assert upload_args["Bucket"] == "test-bucket"

    assert upload_args["Key"].startswith(
        "code-output/"
    )

    assert upload_args["Key"].endswith("/main.py")

    assert upload_args["ContentType"] == (
        "text/plain; charset=utf-8"
    )

    assert upload_args["Body"] == (
        body["generated_code"].encode("utf-8")
    )

    assert body["storage_path"] == (
        f"s3://test-bucket/{upload_args['Key']}"
    )


# Test 6: Reject malformed request JSON
def test_invalid_request_json(app):

    event = {
        "body": "invalid-json"
    }

    with pytest.raises(
        RuntimeError,
        match="Code generation failed"
    ):
        app.lambda_handler(event, None)

    app.bedrock.converse.assert_not_called()

    app.s3.put_object.assert_not_called()


# Test 7: Handle Bedrock failure
def test_bedrock_failure(app):

    app.bedrock.converse.side_effect = (
        Exception("Simulated Bedrock failure")
    )

    event = {
        "key": "python",
        "message": "Implement addition"
    }

    with pytest.raises(
        RuntimeError,
        match="Code generation failed"
    ):
        app.lambda_handler(event, None)

    app.s3.put_object.assert_not_called()


# Test 8: Reject invalid LLM output
def test_invalid_llm_output(app):

    app.bedrock.converse.return_value = {
        "output": {
            "message": {
                "content": [
                    {"text": "def broken("}
                ]
            }
        }
    }

    event = {
        "key": "python",
        "message": "Implement addition"
    }

    with pytest.raises(
        RuntimeError,
        match="Code generation failed"
    ):
        app.lambda_handler(event, None)

    app.s3.put_object.assert_not_called()


# Test 9: Handle S3 upload failure
def test_s3_upload_failure(app):

    app.s3.put_object.side_effect = (
        Exception("Simulated S3 failure")
    )

    event = {
        "key": "python",
        "message": "Implement addition"
    }

    with pytest.raises(
        RuntimeError,
        match="Code generation failed"
    ):
        app.lambda_handler(event, None)

    app.s3.generate_presigned_url.assert_not_called()
