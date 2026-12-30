"""Step Functions entry points for the weekly Confluence HTML copy."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import export_space


def _load_secret() -> dict:
    import boto3

    secret_arn = os.environ["SECRET_ARN"]
    payload = boto3.client("secretsmanager").get_secret_value(SecretId=secret_arn)
    data = json.loads(payload["SecretString"])
    required = (
        "confluence_base_url",
        "confluence_email",
        "confluence_api_token",
        "space_key",
    )
    missing = [key for key in required if not str(data.get(key, "")).strip()]
    if missing:
        raise export_space.ExportError(
            "The secret is missing: " + ", ".join(missing)
        )
    return data


def _session(data: dict):
    base = export_space.wiki_base(data["confluence_base_url"])
    session = export_space.make_session(
        data["confluence_email"].strip(),
        data["confluence_api_token"].strip(),
    )
    return session, base, data["space_key"].strip()


def start(event, context):
    session, base, space_key = _session(_load_secret())
    poll_url = export_space.begin_export(session, base, space_key)
    return {"poll_url": poll_url, "space_key": space_key}


def check(event, context):
    session, base, _space_key = _session(_load_secret())
    return export_space.check_export(session, base, event["poll_url"])


def publish(event, context):
    data = _load_secret()
    session, _base, space_key = _session(data)
    download_url = event["download_url"]
    if not download_url:
        raise export_space.ExportError("Publish was called without a download URL.")

    bucket = os.environ["S3_BUCKET"]
    region = os.environ.get("AWS_REGION", "eu-west-2")
    retention = int(os.environ.get("RETENTION_COPIES", "2"))
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    zip_path = Path("/tmp") / f"{space_key}-{today}.zip"

    export_space.download_zip(session, download_url, zip_path)
    client = export_space._s3_client(region)
    uploaded = export_space.upload_zip(client, bucket, zip_path, f"daily/{today}/")
    export_space.finish_publish(client, bucket, space_key, retention, today)
    zip_path.unlink(missing_ok=True)
    return {"published": today, "files": uploaded, "bucket": bucket}
