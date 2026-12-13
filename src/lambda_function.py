
from uuid import uuid4
from botocore.config import Config
import ast
import json
import os
import re
import boto3
import logging


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

bedrock = boto3.client(
    "bedrock-runtime",
    region_name="us-west-2"
)

s3 = boto3.client(
    "s3",
    region_name="us-west-2",
    endpoint_url="https://s3.us-west-2.amazonaws.com",
    config=Config(signature_version="s3v4")
)

S3_BUCKET_NAME = os.environ["S3_BUCKET_NAME"]
S3_PREFIX = os.environ["S3_PREFIX"]
MODEL_ID = os.environ["MODEL_ID"]

DOWNLOAD_URL_EXPIRY = int(
    os.environ["DOWNLOAD_URL_EXPIRY"]
)


def generate_code(language, message):

    prompt = f"""
    Generate {language} code that accomplishes the following task: {message}

    Return only the code without any explanations or comments.
    """

    response = bedrock.converse(
        modelId=MODEL_ID,
        messages=[
            {
                "role": "user",
                "content": [
                    {"text": prompt}
                ]
            }
        ],
        inferenceConfig={
            "maxTokens": 2048
        }
    )

    usage = response.get("usage", {})
    metrics = response.get("metrics", {})

    logger.info(
        "bedrock_inference_completed "
        "model_id=%s latency_ms=%s "
        "input_tokens=%s output_tokens=%s total_tokens=%s "
        "stop_reason=%s",
        MODEL_ID,
        metrics.get("latencyMs"),
        usage.get("inputTokens"),
        usage.get("outputTokens"),
        usage.get("totalTokens"),
        response.get("stopReason")
    )

    generated_code = "\n".join([
        block["text"]
        for block in response["output"]["message"]["content"]
        if "text" in block
    ])

    return generated_code


def save_code_to_s3(code, language):

    extensions = {
        "python": "py",
        "javascript": "js",
        "java": "java",
        "c++": "cpp",
        "c#": "cs",
        "ruby": "rb",
        "go": "go",
        "php": "php",
        "typescript": "ts"
    }

    extension = extensions.get(
        language.strip().lower(),
        "txt"
    )

    file_id = str(uuid4())
    file_name = f"main.{extension}"

    object_key = (
        f"{S3_PREFIX.rstrip('/')}/{file_id}/{file_name}"
    )

    s3.put_object(
        Bucket=S3_BUCKET_NAME,
        Key=object_key,
        Body=code.encode("utf-8"),
        ContentType="text/plain; charset=utf-8"
    )

    return object_key


def validate_generated_code(code, language):

    code = code.strip()

    # Remove surrounding Markdown code fences
    match = re.fullmatch(
        r"```[^\n]*\n(.*?)\n?```",
        code,
        flags=re.DOTALL
    )

    if match:
        code = match.group(1).strip()

    if not code:
        raise ValueError(
            "Generated code is empty after validation."
        )

    # Perform basic Python syntax validation
    if language.strip().lower() == "python":
        ast.parse(code)

    return code


def generate_download_url(object_key):

    file_name = object_key.rsplit("/", 1)[-1]

    download_url = s3.generate_presigned_url(
        ClientMethod="get_object",
        Params={
            "Bucket": S3_BUCKET_NAME,
            "Key": object_key,
            "ResponseContentDisposition":
                f"attachment; filename={file_name}"
        },
        ExpiresIn=DOWNLOAD_URL_EXPIRY
    )

    return download_url


def lambda_handler(event, context):

    logger.info("code_generation_started release=ci-cd-demo-v2")

    stage = "parse_request"

    try:
        if "body" in event:
            request_body = json.loads(
                event.get("body") or "{}"
            )
        else:
            request_body = event

        language = request_body.get("key")
        message = request_body.get("message")

        stage = "generate_code"
        code = generate_code(language, message)

        stage = "validate_code"
        code = validate_generated_code(code, language)

        stage = "s3_upload"
        object_key = save_code_to_s3(code, language)

        storage_path = f"s3://{S3_BUCKET_NAME}/{object_key}"

        stage = "generate_download_url"
        download_url = generate_download_url(object_key)

        stage = "build_response"

        response = {
            "statusCode": 200,
            "body": json.dumps({
                "language": language,
                "generated_code": code,
                "storage_path": storage_path,
                "download_url": download_url,
                "expires_in": DOWNLOAD_URL_EXPIRY
            })
        }

        logger.info("code_generation_completed")

        return response

    except Exception as exc:

        logger.error(
            "code_generation_failed stage=%s error_type=%s",
            stage,
            type(exc).__name__
        )

        raise RuntimeError("Code generation failed") from None
