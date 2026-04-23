"""Make echoiq-demo-bucket's audio/ and audio_cleaned/ prefixes publicly readable + set CORS.

Rationale: the frontend needs direct-play access to both the original upload and the
librosa-cleaned copy. Presigning every GET would require backend involvement on every page
load — for a hackathon demo the bucket-policy approach is simpler.

Run from repo root (PowerShell):
  python backend/lambdas/scripts/setup_bucket_public.py
"""
import json

import boto3

REGION = "ap-south-1"
BUCKET = "echoiq-demo-bucket"

s3 = boto3.client("s3", region_name=REGION)

# 1. Block-Public-Access → allow BOTH bucket policy + ACL escalations. AWS enabled all 4 blocks
#    by default on new buckets (late 2023 change). Without unblocking, our policy below is ignored.
s3.put_public_access_block(
    Bucket=BUCKET,
    PublicAccessBlockConfiguration={
        "BlockPublicAcls": False,
        "IgnorePublicAcls": False,
        "BlockPublicPolicy": False,
        "RestrictPublicBuckets": False,
    },
)
print("Public-access block removed.")

# 2. Bucket policy — public read for /audio/* and /audio_cleaned/* only.
#    Everything else (transcriptions/, voice_features/, call_analysis/, fusion/, metadata/)
#    stays private — only the IAM role can read those.
policy = {
    "Version": "2012-10-17",
    "Statement": [{
        "Sid": "PublicReadAudioFiles",
        "Effect": "Allow",
        "Principal": "*",
        "Action": ["s3:GetObject"],
        "Resource": [
            f"arn:aws:s3:::{BUCKET}/audio/*",
            f"arn:aws:s3:::{BUCKET}/audio_cleaned/*",
        ],
    }],
}
s3.put_bucket_policy(Bucket=BUCKET, Policy=json.dumps(policy))
print("Bucket policy applied — audio/ and audio_cleaned/ are publicly GET-able.")

# 3. CORS — allow audio to be fetched from any origin (demo frontend isn't yet on a known domain).
cors = {
    "CORSRules": [{
        "AllowedHeaders": ["*"],
        "AllowedMethods": ["GET", "HEAD"],
        "AllowedOrigins": ["*"],
        "ExposeHeaders": ["ETag", "Content-Length", "Content-Type"],
        "MaxAgeSeconds": 3000,
    }],
}
s3.put_bucket_cors(Bucket=BUCKET, CORSConfiguration=cors)
print("CORS rules applied (GET/HEAD from any origin).")

print("\nDone. Sample URL:")
print(f"  https://{BUCKET}.s3.{REGION}.amazonaws.com/audio/<alert_id>__<file>.mp3")
print(f"  https://{BUCKET}.s3.{REGION}.amazonaws.com/audio_cleaned/<alert_id>__<stem>.wav")
