#!/usr/bin/env python3
"""Download a Confluence Cloud space as the HTML export and optionally publish it.

Confluence Cloud has no supported REST call for a whole-space HTML export.
This script submits the same form as Space settings → Export space → HTML.
Atlassian can change that form without notice. Pages you cannot view are left out.
"""

from __future__ import annotations

import argparse
import html
import os
import shutil
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parent
EXPORT_DIR = ROOT / "export"
MAX_UNCOMPRESSED_BYTES = 40 * 1024 * 1024 * 1024


class ExportError(Exception):
    pass


class FormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.atl_token: str | None = None
        self.poll_uri: str | None = None
        self.download_href: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = {key: value for key, value in attrs}
        if tag == "input" and data.get("name") == "atl_token" and data.get("value"):
            self.atl_token = data["value"]
        if tag == "meta" and data.get("name") == "ajs-pollURI" and data.get("content"):
            self.poll_uri = data["content"]
        if tag == "a" and "space-export-download-path" in (data.get("class") or ""):
            self.download_href = data.get("href")


def load_env_file(path: Path) -> None:
    """Fill variables that are not already set. The process environment wins."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ExportError(
            f"{name} is empty. Copy .env.example to .env and fill it in."
        )
    return value


def wiki_base(url: str) -> str:
    base = url.strip().rstrip("/")
    if base.endswith("/wiki"):
        base = base[: -len("/wiki")]
    parsed = urlparse(base)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise ExportError(
            "CONFLUENCE_BASE_URL should look like https://your-site.atlassian.net"
        )
    return base


def wiki_url(base: str, path: str) -> str:
    if path.startswith("http://") or path.startswith("https://"):
        return path
    if path.startswith("/wiki/") or path == "/wiki":
        return base + path
    if path.startswith("/"):
        return base + "/wiki" + path
    return base + "/wiki/" + path


def parse_form(page: str) -> FormParser:
    parser = FormParser()
    parser.feed(page)
    return parser


def content_type(path: Path) -> str:
    types = {
        ".html": "text/html; charset=utf-8",
        ".htm": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".svg": "image/svg+xml",
        ".webp": "image/webp",
        ".pdf": "application/pdf",
        ".txt": "text/plain; charset=utf-8",
        ".xml": "application/xml",
        ".json": "application/json",
        ".zip": "application/zip",
    }
    return types.get(path.suffix.lower(), "application/octet-stream")


def is_day(name: str) -> bool:
    try:
        datetime.strptime(name, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def dates_to_keep(found: list[str], today: str, retention: int) -> list[str]:
    days = sorted({day for day in found if is_day(day)} | {today})
    if retention < 1:
        raise ExportError("RETENTION_DAYS must be at least 1.")
    return days[-retention:]


def build_catalog(space_key: str, dates: list[str], generated_at: str) -> str:
    items = "\n".join(
        f'    <li><a href="daily/{html.escape(day, quote=True)}/index.html">{html.escape(day)}</a></li>'
        for day in sorted(dates, reverse=True)
    )
    if not items:
        items = "    <li>No copies yet.</li>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Confluence copy — {html.escape(space_key)}</title>
</head>
<body>
  <h1>Offline copies of {html.escape(space_key)}</h1>
  <p>Each link is a full HTML export. Open a date, then use its page list. The newest two copies are kept. Updated {html.escape(generated_at)} UTC.</p>
  <ul>
{items}
  </ul>
</body>
</html>
"""


def _requests():
    try:
        import requests
        from requests.auth import HTTPBasicAuth
    except ImportError as exc:
        raise ExportError("Install dependencies first: pip install -r requirements.txt") from exc
    return requests, HTTPBasicAuth


def make_session(email: str, token: str):
    requests, HTTPBasicAuth = _requests()
    session = requests.Session()
    session.auth = HTTPBasicAuth(email, token)
    session.headers["User-Agent"] = "confluence-dr-export/1.0"
    session.headers["X-Atlassian-Token"] = "no-check"
    return session


def _check(response, what: str) -> None:
    if response.status_code in (401, 403):
        raise ExportError(
            f"Confluence refused {what} ({response.status_code}). "
            "Use a classic API token (Create API token, without scopes), "
            "and confirm this user can open Space settings → Export space."
        )
    if response.status_code >= 400:
        raise ExportError(f"Confluence returned {response.status_code} while {what}.")


def begin_export(session, base: str, space_key: str) -> str:
    """Submit the HTML export form and return the absolute progress URL."""
    form_url = wiki_url(base, f"/spaces/exportspacehtml.action?key={space_key}")
    print(f"Asking Confluence for the HTML export form for {space_key}...")
    response = session.get(form_url, timeout=(30, 120), allow_redirects=True)
    _check(response, "opening the export form")
    if "id.atlassian.com" in response.url or "login" in urlparse(response.url).path:
        raise ExportError(
            "Confluence sent back a login page. Check the email, the classic API token, "
            "and CONFLUENCE_BASE_URL."
        )
    form = parse_form(response.text)
    if not form.atl_token:
        raise ExportError(
            "The export form did not include a token. Check the space key, and that "
            "this user can open Space settings → Export space."
        )

    print("Starting the export. Confluence builds the zip on its side...")
    posted = session.post(
        wiki_url(base, f"/spaces/doexportspace.action?key={space_key}"),
        headers={"Referer": form_url},
        data={
            "atl_token": form.atl_token,
            "exportType": "TYPE_HTML",
            "contentOption": "visibleOnly",
            "includeComments": "true",
            "confirm": "Export",
        },
        timeout=(30, 120),
        allow_redirects=True,
    )
    _check(posted, "starting the export")
    started = parse_form(posted.text)
    if not started.poll_uri:
        snippet = " ".join(posted.text.split())[:240]
        raise ExportError(
            "Confluence did not return an export progress link. "
            f"The page started with: {snippet}"
        )

    return wiki_url(base, started.poll_uri)


def check_export(session, base: str, poll_url: str) -> dict:
    """Ask Confluence once whether the export zip is ready."""
    progress = session.get(poll_url, timeout=(30, 120))
    _check(progress, "checking export progress")
    try:
        payload = progress.json()
    except ValueError as exc:
        raise ExportError("Confluence returned a progress page that was not JSON.") from exc
    message = str(payload.get("message") or "")
    if payload.get("complete"):
        link = parse_form(message).download_href
        if not link:
            raise ExportError(
                "The export finished without a download link. "
                f"Confluence said: {' '.join(message.split())[:300]}"
            )
        return {
            "complete": True,
            "download_url": wiki_url(base, link),
            "percent": payload.get("percentageComplete", 100),
            "message": "ready",
        }
    return {
        "complete": False,
        "download_url": "",
        "percent": payload.get("percentageComplete", "?"),
        "message": " ".join(message.split())[:120],
    }


def start_export(session, base: str, space_key: str, timeout_minutes: int) -> str:
    poll = begin_export(session, base, space_key)
    deadline = time.monotonic() + timeout_minutes * 60
    while True:
        if time.monotonic() > deadline:
            raise ExportError(
                f"The export was still running after {timeout_minutes} minutes. "
                "Run again later, or raise --timeout-minutes."
            )
        status = check_export(session, base, poll)
        if status["complete"]:
            print("Export zip is ready.")
            return status["download_url"]
        print(f"  {status['percent']}% {status['message']}", flush=True)
        time.sleep(5)


def download_zip(session, url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url}")
    with session.get(url, stream=True, timeout=(30, 600)) as response:
        _check(response, "downloading the zip")
        total = 0
        with dest.open("wb") as handle:
            for chunk in response.iter_content(1024 * 1024):
                if not chunk:
                    continue
                handle.write(chunk)
                total += len(chunk)
                print(f"\r  downloaded {total / 1_000_000:.1f} MB", end="", flush=True)
    print(f"\nSaved {dest} ({total / 1_000_000:.1f} MB)")
    if total < 128:
        raise ExportError("The download was almost empty. Confluence may have rejected it.")


def extract_site(zip_path: Path, dest: Path) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    root = dest.resolve()
    try:
        archive_cm = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as exc:
        raise ExportError(
            "The download was not a zip file. Confluence may have returned an error page."
        ) from exc
    with archive_cm as archive:
        uncompressed = sum(info.file_size for info in archive.infolist())
        if uncompressed > MAX_UNCOMPRESSED_BYTES:
            raise ExportError(
                f"The zip expands to {uncompressed / 1_000_000_000:.1f} GB, "
                "over the 40 GB safety stop."
            )
        for info in archive.infolist():
            name = info.filename.replace("\\", "/")
            if not name or name == "/" or name.endswith("/"):
                continue
            parts = [part for part in name.split("/") if part not in ("", ".")]
            if not parts or any(part == ".." for part in parts) or ":" in parts[0]:
                raise ExportError(f"Refusing unsafe zip entry: {info.filename}")
            target = (dest.joinpath(*parts)).resolve()
            if root != target and root not in target.parents:
                raise ExportError(f"Refusing unsafe zip entry: {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target.open("wb") as handle:
                shutil.copyfileobj(source, handle)

    indexes = [
        path
        for path in dest.rglob("index.html")
        if path.is_file() and root in path.resolve().parents
    ]
    if not indexes:
        raise ExportError("The zip did not contain index.html.")
    site = min(indexes, key=lambda path: len(path.relative_to(dest).parts)).parent
    pages = list(site.glob("*.html"))
    print(f"Unpacked {len(pages)} HTML files into {site}")
    return site


def check_aws(bucket: str, region: str) -> None:
    try:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError as exc:
        raise ExportError("Install dependencies first: pip install -r requirements.txt") from exc
    try:
        identity = boto3.client("sts", region_name=region).get_caller_identity()
        print(f"AWS account {identity['Account']}")
        boto3.client("s3", region_name=region).head_bucket(Bucket=bucket)
    except (BotoCoreError, ClientError) as exc:
        raise ExportError(
            f"Could not use S3 bucket {bucket}. On Windows run `aws sts get-caller-identity`. "
            f"On the work Mac run `gds aws <account-role> -- aws sts get-caller-identity`. "
            f"Then check S3_BUCKET. Details: {exc}"
        ) from exc


def _s3_client(region: str):
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        region_name=region,
        config=Config(retries={"max_attempts": 5, "mode": "standard"}),
    )


def list_daily_dates(client, bucket: str) -> list[str]:
    dates: list[str] = []
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix="daily/", Delimiter="/"):
        for prefix in page.get("CommonPrefixes", []):
            name = prefix["Prefix"].removeprefix("daily/").strip("/")
            if is_day(name):
                dates.append(name)
    return dates


def upload_tree(client, bucket: str, site: Path, prefix: str) -> None:
    files = [path for path in site.rglob("*") if path.is_file()]
    print(f"Uploading {len(files)} files to s3://{bucket}/{prefix}")
    for index, path in enumerate(files, start=1):
        key = prefix + path.relative_to(site).as_posix()
        client.upload_file(
            str(path),
            bucket,
            key,
            ExtraArgs={
                "ContentType": content_type(path),
                "CacheControl": "no-cache",
            },
        )
        if index % 25 == 0 or index == len(files):
            print(f"  {index}/{len(files)}")


def delete_prefix(client, bucket: str, prefix: str) -> None:
    paginator = client.get_paginator("list_objects_v2")
    batch: list[dict[str, str]] = []
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            batch.append({"Key": item["Key"]})
            if len(batch) == 1000:
                client.delete_objects(Bucket=bucket, Delete={"Objects": batch, "Quiet": True})
                batch = []
    if batch:
        client.delete_objects(Bucket=bucket, Delete={"Objects": batch, "Quiet": True})
    print(f"Deleted s3://{bucket}/{prefix}")


def _safe_zip_parts(name: str) -> list[str]:
    cleaned = name.replace("\\", "/")
    parts = [part for part in cleaned.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts) or ":" in parts[0]:
        raise ExportError(f"Refusing unsafe zip entry: {name}")
    return parts


def zip_site_root(archive: zipfile.ZipFile) -> list[str]:
    """Return the folder parts that contain the shallowest index.html."""
    indexes: list[list[str]] = []
    for info in archive.infolist():
        name = info.filename.replace("\\", "/")
        if not name or name.endswith("/"):
            continue
        parts = _safe_zip_parts(name)
        if parts[-1] == "index.html":
            indexes.append(parts[:-1])
    if not indexes:
        raise ExportError("The zip did not contain index.html.")
    return min(indexes, key=len)


def upload_zip(client, bucket: str, zip_path: Path, prefix: str) -> int:
    """Upload the HTML export straight from the zip, without unpacking it to disk."""
    uploaded = 0
    with zipfile.ZipFile(zip_path) as archive:
        uncompressed = sum(info.file_size for info in archive.infolist())
        if uncompressed > MAX_UNCOMPRESSED_BYTES:
            raise ExportError(
                f"The zip expands to {uncompressed / 1_000_000_000:.1f} GB, "
                "over the 40 GB safety stop."
            )
        root = zip_site_root(archive)
        print(f"Uploading zip contents to s3://{bucket}/{prefix}")
        for info in archive.infolist():
            name = info.filename.replace("\\", "/")
            if not name or name == "/" or name.endswith("/"):
                continue
            parts = _safe_zip_parts(name)
            if parts[: len(root)] != root:
                continue
            relative = parts[len(root) :]
            if not relative:
                continue
            key = prefix + "/".join(relative)
            with archive.open(info) as source, tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as body:
                shutil.copyfileobj(source, body)
                body.seek(0)
                client.upload_fileobj(
                    body,
                    bucket,
                    key,
                    ExtraArgs={
                        "ContentType": content_type(Path(relative[-1])),
                        "CacheControl": "no-cache",
                    },
                )
            uploaded += 1
            if uploaded % 25 == 0:
                print(f"  {uploaded} files")
    if uploaded == 0:
        raise ExportError("The zip contained no files to upload.")
    print(f"  {uploaded} files")
    return uploaded


def finish_publish(client, bucket: str, space_key: str, retention: int, today: str) -> None:
    keep = dates_to_keep(list_daily_dates(client, bucket), today, retention)
    catalog = build_catalog(space_key, keep, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"))
    client.put_object(
        Bucket=bucket,
        Key="index.html",
        Body=catalog.encode("utf-8"),
        ContentType="text/html; charset=utf-8",
        CacheControl="no-cache",
    )
    print(f"Catalog lists {len(keep)} copy(ies).")
    for day in list_daily_dates(client, bucket):
        if day not in keep:
            delete_prefix(client, bucket, f"daily/{day}/")


def publish(site: Path, bucket: str, region: str, space_key: str, retention: int, today: str) -> None:
    client = _s3_client(region)
    upload_tree(client, bucket, site, f"daily/{today}/")
    finish_publish(client, bucket, space_key, retention, today)


def preview(site: Path) -> None:
    import http.server

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(site), **kwargs)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 8080), Handler)
    print("Open http://127.0.0.1:8080/index.html")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export a Confluence Cloud space to HTML.")
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Upload the export to the private S3 bucket named in S3_BUCKET.",
    )
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Serve the export at http://127.0.0.1:8080 after it downloads.",
    )
    parser.add_argument("--timeout-minutes", type=int, default=90)
    args = parser.parse_args(argv)

    load_env_file(ROOT / ".env")
    base = wiki_base(require("CONFLUENCE_BASE_URL"))
    email = require("CONFLUENCE_EMAIL")
    token = require("CONFLUENCE_API_TOKEN")
    space_key = require("CONFLUENCE_SPACE_KEY")
    region = os.environ.get("AWS_REGION", "us-east-1").strip() or "us-east-1"
    bucket = os.environ.get("S3_BUCKET", "").strip()
    retention = int(os.environ.get("RETENTION_COPIES") or os.environ.get("RETENTION_DAYS") or "2")
    if args.publish and not bucket:
        raise ExportError("S3_BUCKET is empty. Set it in .env before using --publish.")

    if args.publish:
        check_aws(bucket, region)

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    session = make_session(email, token)
    download = start_export(session, base, space_key, args.timeout_minutes)
    zip_path = EXPORT_DIR / f"{space_key}-{today}.zip"
    download_zip(session, download, zip_path)
    site = extract_site(zip_path, EXPORT_DIR / "site")
    zip_path.unlink(missing_ok=True)

    if args.publish:
        publish(site, bucket, region, space_key, retention, today)
        print(f"Published daily/{today}/ . Open the CloudFront URL and choose that date.")
    else:
        print(f"Local copy is ready at {site / 'index.html'}")
        print("Next: python export_space.py --preview")

    if args.preview:
        preview(site)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ExportError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1)
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        raise SystemExit(130)
