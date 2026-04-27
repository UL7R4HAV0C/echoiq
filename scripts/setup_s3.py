"""Create the echoiq-demo-bucket S3 bucket in ap-south-1 with required folder structure.

Run from repo root (PowerShell):
  python backend/lambdas/scripts/setup_s3.py
"""
import boto3

REGION = "ap-south-1"
BUCKET = "echoiq-demo-bucket"

s3 = boto3.client("s3", region_name=REGION)

try:
    s3.create_bucket(
        Bucket=BUCKET,
        CreateBucketConfiguration={"LocationConstraint": REGION},
    )
    print(f"Created bucket {BUCKET}")
except s3.exceptions.BucketAlreadyOwnedByYou:
    print(f"Bucket {BUCKET} already exists (owned by you)")
except s3.exceptions.BucketAlreadyExists:
    raise SystemExit(f"Bucket name {BUCKET} is taken globally. Change the suffix.")

# EventBridge event source — needed for the dialect_demographics trigger
s3.put_bucket_notification_configuration(
    Bucket=BUCKET,
    NotificationConfiguration={"EventBridgeConfiguration": {}},
)
print("EventBridge notifications enabled.")

for prefix in ["audio/", "transcriptions/", "voice_features/", "dialect_demographics/",
               "call_analysis/", "fusion/", "metadata/"]:
    s3.put_object(Bucket=BUCKET, Key=prefix)
print("Prefixes initialised.")
