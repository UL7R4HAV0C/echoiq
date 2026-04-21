"""Thin boto3 wrappers for S3 and DynamoDB."""
from __future__ import annotations

import boto3

from app.config import settings

_s3 = boto3.client("s3", region_name=settings.region)
_dynamodb = boto3.resource("dynamodb", region_name=settings.region)


def s3_put(key: str, body: bytes, content_type: str = "application/octet-stream") -> str:
    if not settings.s3_bucket:
        raise RuntimeError("S3_BUCKET not configured")
    _s3.put_object(Bucket=settings.s3_bucket, Key=key, Body=body, ContentType=content_type)
    return f"s3://{settings.s3_bucket}/{key}"


def s3_get(key: str) -> bytes:
    if not settings.s3_bucket:
        raise RuntimeError("S3_BUCKET not configured")
    return _s3.get_object(Bucket=settings.s3_bucket, Key=key)["Body"].read()


def s3_presigned_url(key: str, expires_in: int = 3600) -> str:
    if not settings.s3_bucket:
        raise RuntimeError("S3_BUCKET not configured")
    return _s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.s3_bucket, "Key": key},
        ExpiresIn=expires_in,
    )


def ddb_table():
    if not settings.dynamo_table:
        raise RuntimeError("DYNAMO_TABLE not configured")
    return _dynamodb.Table(settings.dynamo_table)
