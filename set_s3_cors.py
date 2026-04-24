import boto3

s3 = boto3.client("s3", region_name="ap-south-1")

s3.put_bucket_cors(
    Bucket="echoiq-demo-bucket",
    CORSConfiguration={
        "CORSRules": [
            {
                "AllowedHeaders": ["*"],
                "AllowedMethods": ["GET", "PUT", "POST", "HEAD"],
                "AllowedOrigins": ["*"],
                "ExposeHeaders": ["ETag"],
                "MaxAgeSeconds": 3000,
            }
        ]
    },
)

print("CORS policy set successfully.")
