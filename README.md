# Confluence HTML copy on AWS

A daily, readable copy of one Confluence Cloud space. People open it in a browser if Confluence is down. The site asks for one shared username and password.

This matches the choices we locked in:

- You can use **Space settings → Export space**, so the copy is Confluence’s own HTML export (page list, page links, and attachments).
- The space is hundreds of pages, with attachments under a few GB.
- The readable site is the goal. A restorable Confluence import is out of scope.
- One shared password is used for the demo and for production.
- 14 daily copies are kept. Older ones are deleted.

## What you get

1. A Python script you can run on Windows now and on the Mac later.
2. A private S3 bucket, served over HTTPS by CloudFront.
3. A home page that lists each day. Each day is a full HTML export.
4. An optional daily job that runs in AWS, so the laptop does not have to be on.

The job has to succeed while Confluence is up. During an outage the team reads the latest copy that already finished.

## What the copy contains

Confluence builds the zip. This project does not rewrite pages.

- `index.html` inside a date is the page tree. Pages themselves sit in one folder, and links between those pages are relative, so they keep working on the copy.
- Attachment links use the real file name as the label. The file on disk is named with Confluence’s id. Clicking the link still opens the file.
- You only get pages this user can see. A page restricted away from the exporter is skipped, with no error in the zip.
- Links to other Confluence spaces, Jira, and the public internet still point at those live sites.
- Whiteboards and databases do not come across as usable content.
- Page comments are often missing from Confluence’s HTML export.

There is no supported API for “export this space”. The script submits the same form as the Export space button. If Atlassian changes that form, the script fails and the copies already stored stay online.

## Cost, roughly

On a small test account, with the daily job left off:

- S3 storage is the main cost. A 3 GB export kept for 14 days is about 42 GB, around a dollar a month, plus a few cents to upload.
- CloudFront for a team reading the site is usually small. A new account may have credits. The Billing console is the real number.

Leave `enable_daily_job = false` until you want the unattended run. That job is Fargate, which is not part of the free tier. At about half an hour a day it is often around a dollar a month. This design uses the default VPC and a public IP so you do not pay for a NAT gateway (that alone is about $30 a month).

## Part A — prove the export on your laptop

Do this on Windows first. You do not need AWS for this part.

### 1. Install Python

Install Python 3.9 or newer from [python.org](https://www.python.org/downloads/). In the installer, turn on **Add python.exe to PATH**.

Check:

```powershell
py -3 --version
```

### 2. Create a classic API token

1. Open <https://id.atlassian.com/manage-profile/security/api-tokens>
2. Choose **Create API token**.
3. Use the button that does **not** say “with scopes”. A scoped token is rejected by the export page.
4. Copy the token. Atlassian shows it once.

The token is a password. Keep it in `.env` only.

### 3. Find the space key

Open the space in the browser. The address looks like:

```text
https://your-site.atlassian.net/wiki/spaces/TEAM/overview
```

`TEAM` is the space key. `https://your-site.atlassian.net` is the site address.

### 4. Configure and run

```powershell
cd C:\Users\furqa\confluence-dr
py -3 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
notepad .env
python export_space.py
```

Fill in the site, email, token, and space key. Leave `S3_BUCKET` blank for this part.

The script prints a percentage while Confluence builds the zip. A space of this size can take several minutes, sometimes longer. You need free disk space of about twice the export size.

### 5. Read it locally

```powershell
python export_space.py --preview
```

If you already have a fresh folder in `export\site` and only want the preview, the command above exports again. To preview the folder you just made, without a second export:

```powershell
py -3 -m http.server 8080 --bind 127.0.0.1 --directory export\site
```

Open <http://127.0.0.1:8080/index.html>

Check these before you touch AWS:

- The page list opens.
- A child page opens from that list.
- A link from one page to another page in the same space stays on `127.0.0.1`.
- An attachment opens.
- A page you know is restricted away from this user is absent. That is expected.

Stop the server with Ctrl+C.

On the Mac, the same steps are:

```bash
cd ~/confluence-dr
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python export_space.py --preview
```

## Part B — put one copy behind the shared password

This creates the bucket and the website. It does not create the daily job yet.

### 1. Install the AWS CLI and Terraform

```powershell
winget install Amazon.AWSCLI
winget install Hashicorp.Terraform
```

Close the terminal and open a new one so `aws` and `terraform` are on PATH.

### 2. Create an access key and configure the CLI

In the AWS console, use an IAM user with administrator access on this test account. Do not create an access key for the root user.

IAM → Users → your user → Security credentials → Create access key → Command Line Interface.

```powershell
aws configure
aws sts get-caller-identity
```

`aws configure` asks for the access key, the secret key, the region (`us-east-1` unless you chose another), and the output format (`json`). The identity command should print your account id.

### 3. Choose a bucket name and a password

S3 bucket names are unique across all AWS accounts. Pick something like `furqan-confluence-dr-test`.

```powershell
cd C:\Users\furqa\confluence-dr\terraform
copy terraform.tfvars.example terraform.tfvars
notepad terraform.tfvars
```

Set `bucket_name` and `basic_auth_password` (at least 12 characters, no colon). Leave `enable_daily_job = false`.

`terraform.tfvars` holds the password. It is gitignored. Terraform also saves it in `terraform.tfstate` on this PC, and CloudFront stores the check value in the function. Anyone who can read those can see the password. That is the shared gate the ticket asked for. Keep the state file on your machine.

### 4. Create the site

```powershell
terraform init
terraform apply
```

Type `yes` when asked. CloudFront often takes 5 to 15 minutes.

When it finishes, note `site_url`. It looks like `https://d111111abcdef8.cloudfront.net/`.

### 5. Publish today’s export

Put the same bucket name and region into `.env`:

```text
AWS_REGION=us-east-1
S3_BUCKET=the-bucket-name-from-terraform
```

From the project folder, with the virtual environment active:

```powershell
cd C:\Users\furqa\confluence-dr
.\.venv\Scripts\Activate.ps1
python export_space.py --publish
```

The script checks AWS before it asks Confluence for the zip, so a wrong bucket name fails in a few seconds.

### 6. Open the site

Open `site_url`. The browser asks for the username (`team`, unless you changed it) and the password.

You should see a short list of dates. Open today’s date, then repeat the same clicks as in Part A: page list, a page, an attachment.

Until the first publish finishes, the home page says that no copy has been published yet. An `AccessDenied` XML page after the password means the bucket has no page at that path yet.

Uploading hundreds of small files can take a while. The script prints `25/400` style progress.

## Part C — run it every day without the laptop

Do this after Part A and Part B look right. On the test account this starts Fargate charges.

You need Docker Desktop. The image is built for Linux on Intel (`linux/amd64`), including from an Apple Silicon Mac.

### 1. Turn the job on

In `terraform.tfvars`:

```hcl
enable_daily_job = true
```

The schedule is 06:00 UTC every day. Change `schedule_expression` if you want another hour. EventBridge uses UTC, and the day-of-week field stays `?`.

```powershell
cd C:\Users\furqa\confluence-dr\terraform
terraform apply
```

This uses the account’s default VPC. If apply says there is no default VPC, stop and say so; the fix is to create a small network, which is a separate step.

### 2. Store the Confluence token in AWS

Create `secret.json` in the terraform folder (it is gitignored):

```json
{
  "confluence_base_url": "https://your-site.atlassian.net",
  "confluence_email": "you@company.com",
  "confluence_api_token": "the-classic-token",
  "space_key": "TEAM"
}
```

```powershell
aws secretsmanager put-secret-value --secret-id confluence-dr/export --secret-string file://secret.json
Remove-Item secret.json
```

On the Mac, delete it with `rm secret.json`.

### 3. Build and push the image

From the project folder (`C:\Users\furqa\confluence-dr`), not the terraform folder. Use the `ecr_repository_url` value from `terraform output`.

```powershell
aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin 123456789012.dkr.ecr.us-east-1.amazonaws.com
docker buildx build --platform linux/amd64 -t 123456789012.dkr.ecr.us-east-1.amazonaws.com/confluence-dr:latest --push .
```

Replace the account id with yours. `--push` needs a recent Docker Desktop.

### 4. Run it once, on purpose

```powershell
cd C:\Users\furqa\confluence-dr\terraform
aws ecs run-task --cli-input-json file://run-task.generated.json
```

Watch the log in the AWS console: CloudWatch → Log groups → `/ecs/confluence-dr`.

Or:

```powershell
aws logs tail /ecs/confluence-dr --follow
```

A successful run ends with `Published daily/YYYY-MM-DD/`. Reload the site and confirm that date.

After that, EventBridge starts the same task every day. The home page keeps 14 dates. The script deletes older `daily/` folders.

## Moving the demo to the Mac

Copy the project folder, including `.env` and `terraform/terraform.tfvars`. Leave `.venv` behind and create a new one (`python3 -m venv .venv`).

For a company AWS account later: install the CLI, run `aws configure` with that account’s keys, pick a new `bucket_name`, keep `force_destroy = false`, and run Part B again. The Confluence script does not change.

## Changing the password

Edit `basic_auth_password` in `terraform.tfvars`, run `terraform apply`, and tell the team. The next browser request asks for the new password.

## If something fails

| What you see | What to do |
| --- | --- |
| Login page, or HTTP 401 / 403 | Create a classic API token without scopes. Check the email and the site address. |
| “export form did not include a token” | Check `CONFLUENCE_SPACE_KEY`. Confirm this user can open Export space in the UI. |
| Export still running at 90 minutes | `python export_space.py --timeout-minutes 180` |
| `Could not use S3 bucket` | `aws sts get-caller-identity`, then make `S3_BUCKET` match `bucket_name`. |
| Password prompt, then AccessDenied XML | Publish has not uploaded `index.html` yet, or you opened a date that is not in the list. |
| Password prompt repeats | The password does not match `terraform.tfvars`, or CloudFront is still finishing. Wait five minutes and try again. |
| `BucketNotEmpty` on destroy | The copies are still in the bucket. Empty the bucket in the S3 console, then run `terraform destroy` again. |
| Task fails immediately in CloudWatch | The image was not pushed, or `secret.json` was missing a field. The log line names which one. |

## Files

| File | Purpose |
| --- | --- |
| `export_space.py` | Export, local preview, and S3 upload |
| `.env` | Confluence token and bucket name on your machine |
| `terraform/` | Private bucket, CloudFront, shared password, optional daily job |
| `Dockerfile` | The image the daily job runs |
