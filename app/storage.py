"""Private Cloudflare R2 object storage helpers for learning resources."""
import os

import boto3
from botocore.config import Config


class StorageNotConfigured(RuntimeError):
    """Raised when the R2 bucket credentials are not configured."""


def r2_settings():
    account_id = os.getenv("R2_ACCOUNT_ID", "").strip()
    access_key = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    secret_key = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    bucket = os.getenv("R2_BUCKET_NAME", "").strip()
    if not all((account_id, access_key, secret_key, bucket)):
        raise StorageNotConfigured(
            "Cloudflare R2 is not connected yet. Add the four R2 variables in Railway."
        )
    return account_id, access_key, secret_key, bucket


def get_r2_client():
    account_id, access_key, secret_key, _bucket = r2_settings()
    return boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


def get_r2_bucket():
    return r2_settings()[3]


def r2_is_configured():
    try:
        r2_settings()
        return True
    except StorageNotConfigured:
        return False
