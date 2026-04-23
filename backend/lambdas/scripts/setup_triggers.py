"""Wire S3 triggers + EventBridge rule for the EchoIQ pipeline.

Pipeline:
  audio/            → EchoIQ_gemini_transcription   (S3 notification)
  transcriptions/   → EchoIQ_voice_features         (S3 notification)
  transcriptions/   → EchoIQ_dialect_demographics   (EventBridge — S3 only allows one prefix-filter per config entry, and we already use that slot for voice_features)
  voice_features/   → EchoIQ_call_analysis          (S3 notification)

Run from repo root (PowerShell):
  python backend/lambdas/scripts/setup_triggers.py
"""
import json

import boto3

REGION = "ap-south-1"
BUCKET = "echoiq-demo-bucket"

s3 = boto3.client("s3", region_name=REGION)
lmbd = boto3.client("lambda", region_name=REGION)
events = boto3.client("events", region_name=REGION)

S3_NOTIFICATIONS = [
    {"prefix": "audio/", "lambda": "EchoIQ_gemini_transcription"},
    {"prefix": "transcriptions/", "lambda": "EchoIQ_voice_features"},
    {"prefix": "voice_features/", "lambda": "EchoIQ_call_analysis"},
]

for n in S3_NOTIFICATIONS:
    try:
        lmbd.add_permission(
            FunctionName=n["lambda"],
            StatementId=f"S3Invoke_{n['prefix'].rstrip('/')}",
            Action="lambda:InvokeFunction",
            Principal="s3.amazonaws.com",
            SourceArn=f"arn:aws:s3:::{BUCKET}",
        )
        print(f"Granted S3 invoke permission on {n['lambda']}")
    except lmbd.exceptions.ResourceConflictException:
        print(f"S3 invoke permission on {n['lambda']} already exists")

cfg = {"LambdaFunctionConfigurations": [], "EventBridgeConfiguration": {}}
for n in S3_NOTIFICATIONS:
    arn = lmbd.get_function(FunctionName=n["lambda"])["Configuration"]["FunctionArn"]
    cfg["LambdaFunctionConfigurations"].append({
        "Id": f"{n['lambda']}Trigger",
        "LambdaFunctionArn": arn,
        "Events": ["s3:ObjectCreated:*"],
        "Filter": {"Key": {"FilterRules": [{"Name": "prefix", "Value": n["prefix"]}]}},
    })

s3.put_bucket_notification_configuration(Bucket=BUCKET, NotificationConfiguration=cfg)
print("S3 notifications configured.")

# EventBridge rule for dialect_demographics (also on transcriptions/)
rule_name = "EchoIQ_trigger_dialect_demographics"
events.put_rule(
    Name=rule_name,
    EventPattern=json.dumps({
        "source": ["aws.s3"],
        "detail-type": ["Object Created"],
        "detail": {
            "bucket": {"name": [BUCKET]},
            "object": {"key": [{"prefix": "transcriptions/"}]},
        },
    }),
    State="ENABLED",
)
dd_arn = lmbd.get_function(FunctionName="EchoIQ_dialect_demographics")["Configuration"]["FunctionArn"]
events.put_targets(Rule=rule_name, Targets=[{"Id": "1", "Arn": dd_arn}])

try:
    lmbd.add_permission(
        FunctionName="EchoIQ_dialect_demographics",
        StatementId="EventBridgeInvoke",
        Action="lambda:InvokeFunction",
        Principal="events.amazonaws.com",
        SourceArn=events.describe_rule(Name=rule_name)["Arn"],
    )
    print("Granted EventBridge invoke permission on EchoIQ_dialect_demographics")
except lmbd.exceptions.ResourceConflictException:
    print("EventBridge invoke permission on EchoIQ_dialect_demographics already exists")

# EventBridge rule for call_analysis re-fire when dialect_demographics lands
# (voice_features/ is already wired via S3 direct — this covers the race where dialect finishes after voice_features)
ca_rule_name = "EchoIQ_trigger_call_analysis_on_dialect"
events.put_rule(
    Name=ca_rule_name,
    EventPattern=json.dumps({
        "source": ["aws.s3"],
        "detail-type": ["Object Created"],
        "detail": {
            "bucket": {"name": [BUCKET]},
            "object": {"key": [{"prefix": "dialect_demographics/"}]},
        },
    }),
    State="ENABLED",
)
ca_arn = lmbd.get_function(FunctionName="EchoIQ_call_analysis")["Configuration"]["FunctionArn"]
events.put_targets(Rule=ca_rule_name, Targets=[{"Id": "1", "Arn": ca_arn}])

try:
    lmbd.add_permission(
        FunctionName="EchoIQ_call_analysis",
        StatementId="EventBridgeInvokeOnDialect",
        Action="lambda:InvokeFunction",
        Principal="events.amazonaws.com",
        SourceArn=events.describe_rule(Name=ca_rule_name)["Arn"],
    )
    print("Granted EventBridge invoke permission on EchoIQ_call_analysis (dialect re-fire)")
except lmbd.exceptions.ResourceConflictException:
    print("EventBridge invoke permission on EchoIQ_call_analysis (dialect re-fire) already exists")

print("Triggers wired. Pipeline is live on new uploads.")
