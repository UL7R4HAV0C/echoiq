"""Create 2 HTTP API Gateways (upload + results) and wire each to the matching Lambdas.

Run from repo root (PowerShell):
  python backend/lambdas/scripts/setup_api_gateways.py
"""
import os
import re
from pathlib import Path

import boto3


def _load_env():
    env_file = Path(__file__).resolve().parent.parent.parent / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

REGION = "ap-south-1"
ACCOUNT = os.environ["AWS_ACCOUNT_ID"]
api = boto3.client("apigatewayv2", region_name=REGION)
lmbd = boto3.client("lambda", region_name=REGION)


def _safe(route_key: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "_", route_key)


def find_api_by_name(name: str) -> str | None:
    for item in api.get_apis()["Items"]:
        if item["Name"] == name:
            return item["ApiId"]
    return None


def upsert_api(name: str, routes: list[tuple[str, str]]) -> str:
    existing = find_api_by_name(name)
    if existing:
        api_id = existing
        print(f"{name}: updating existing API {api_id}")
        existing_routes = {r["RouteKey"]: r for r in api.get_routes(ApiId=api_id).get("Items", [])}
    else:
        resp = api.create_api(
            Name=name,
            ProtocolType="HTTP",
            CorsConfiguration={
                "AllowOrigins": ["*"],
                "AllowMethods": ["*"],
                "AllowHeaders": ["*"],
            },
        )
        api_id = resp["ApiId"]
        print(f"{name}: created API {api_id}")
        existing_routes = {}

    for route_key, fn in routes:
        fn_arn = lmbd.get_function(FunctionName=fn)["Configuration"]["FunctionArn"]
        integ = api.create_integration(
            ApiId=api_id,
            IntegrationType="AWS_PROXY",
            IntegrationUri=fn_arn,
            PayloadFormatVersion="2.0",
        )
        target = f"integrations/{integ['IntegrationId']}"
        if route_key in existing_routes:
            api.update_route(ApiId=api_id, RouteId=existing_routes[route_key]["RouteId"],
                             Target=target)
        else:
            api.create_route(ApiId=api_id, RouteKey=route_key, Target=target)

        try:
            lmbd.add_permission(
                FunctionName=fn,
                StatementId=f"APIGWInvoke_{_safe(route_key)}",
                Action="lambda:InvokeFunction",
                Principal="apigateway.amazonaws.com",
                SourceArn=f"arn:aws:execute-api:{REGION}:{ACCOUNT}:{api_id}/*/*",
            )
        except lmbd.exceptions.ResourceConflictException:
            pass

    # Ensure $default stage exists
    try:
        api.create_stage(ApiId=api_id, StageName="$default", AutoDeploy=True)
    except api.exceptions.ConflictException:
        pass

    return api.get_api(ApiId=api_id)["ApiEndpoint"]


upload_ep = upsert_api("EchoIQ_upload_api", [
    ("POST /upload", "EchoIQ_receive_and_upload"),
    ("POST /metadata/{alert_id}", "EchoIQ_receive_and_upload"),
    ("POST /upload-transcription", "EchoIQ_receive_and_upload"),
    ("GET /presigned-url", "EchoIQ_presigned_url"),
])

results_ep = upsert_api("EchoIQ_results_api", [
    ("GET /results/{alert_id}", "EchoIQ_get_results"),
    ("GET /analysis/{alert_id}", "EchoIQ_get_results"),
    ("GET /full/{alert_id}", "EchoIQ_get_full"),
    ("GET /fusion/evaluation", "EchoIQ_get_full"),
    ("GET /list", "EchoIQ_get_list"),
    ("GET /summary", "EchoIQ_get_list"),
])

print("\n=== API endpoints ===")
print(f"Upload:  {upload_ep}")
print(f"Results: {results_ep}")
print("\nAdd to frontend/.env.production:")
print(f"  NEXT_PUBLIC_UPLOAD_API_BASE={upload_ep}")
print(f"  NEXT_PUBLIC_RESULTS_API_BASE={results_ep}")
