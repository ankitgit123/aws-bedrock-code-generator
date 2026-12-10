from uuid import uuid4
from botocore.config import Config
import ast
import json
import os
import re
import boto3

bedrock = boto3.client('bedrock-runtime',region_name='us-west-2')

s3 = boto3.client(
    "s3",
    region_name="us-west-2",
    endpoint_url="https://s3.us-west-2.amazonaws.com",
    config=Config(
        signature_version="s3v4"
    )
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
    response=bedrock.converse(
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


    generated_code = "\n".join([
        block['text']
        for block in response['output']['message']['content']
        if 'text' in block
    ])

    return generated_code


def save_code_to_s3(code, language):
    # Generate a unique filename for the code file

    extensions = {
        "python":"py",
        "javascript":"js",
        "java":"java",
        "c++":"cpp",
        "c#":"cs",
        "ruby":"rb",
        "go":"go",
        "php":"php",
        "typescript":"ts"
    }

    extension=extensions.get(
        language.strip().lower(),
        "txt"  # Default to .txt if the language is not recognized
    )

    file_id=str(uuid4())
    file_name = f"main.{extension}"

    object_key = f"{S3_PREFIX.rstrip('/')}/{file_id}/{file_name}"

    # Save the code to S3
    s3.put_object(
        Bucket=S3_BUCKET_NAME,
        Key=object_key,
        Body=code.encode('utf-8'),
        ContentType='text/plain; charset=utf-8'
    )

    return object_key

def validate_generated_code(code, language):
    # For now, just return the code as is


    code=code.strip()  # Remove leading/trailing whitespace

    # Remove surrounding Markdown code fences
    match = re.fullmatch(
        r"```[^\n]*\n(.*?)\n?```",
        code,
        flags=re.DOTALL
    )

    if match:
        code = match.group(1).strip()  # Extract the code inside the fences


    if not code:
        raise ValueError("Generated code is empty after validation.")

    if language.strip().lower() == "python":
        # Basic validation for Python code
       ast.parse(code)  # This will raise a SyntaxError if the code is invalid

    return code

def generate_download_url(object_key):
    # Generate a pre-signed URL for the S3 object

    file_name = object_key.rsplit("/", 1)[-1]

    download_url=s3.generate_presigned_url(
        ClientMethod='get_object',
        Params={
            'Bucket': S3_BUCKET_NAME, 
            'Key': object_key,
            "ResponseContentDisposition": f"attachment; filename={file_name}"
        },
        ExpiresIn=DOWNLOAD_URL_EXPIRY
    )

    return download_url

def lambda_handler(event, context):

    if "body" in event:
        request_body = json.loads(event.get("body") or "{}")
    else:
        request_body = event

    language = request_body.get("key")
    message = request_body.get("message")

    # Generate code
    code = generate_code(language, message)

    # Validate code
    code = validate_generated_code(code, language)

    # Upload code to S3
    object_key = save_code_to_s3(code, language)

    storage_path = f"s3://{S3_BUCKET_NAME}/{object_key}"

    # Generate presigned download URL
    download_url = generate_download_url(object_key)

    return {
        "statusCode": 200,
        "body": json.dumps({
            "language": language,
            "generated_code": code,
            "storage_path": storage_path,
            "download_url": download_url,
            "expires_in": DOWNLOAD_URL_EXPIRY
        })
    }