# Confluence HTML copy on AWS

A weekly, readable copy of one Confluence Cloud space. People open it in a browser if Confluence is down. The site asks for one shared username and password.

This matches the current requirements:

- You can use **Space settings → Export space**, so the copy is Confluence’s own HTML export (page list, page links, and attachments).
- The readable site is the goal. A restorable Confluence import is out of scope.
- One shared password is used for the demo and for production.
- The copy runs once a week. S3 keeps two copies: this week and the previous week.

## What you get

1. A Python script you can run on Windows now and on the Mac later.
2. A private S3 bucket, served over HTTPS by CloudFront.
3. A home page that lists each copy. Each copy is a full HTML export.
4. An optional weekly job in AWS. Step Functions starts it, waits while Confluence builds the zip, and Lambda uploads the HTML files to S3. The laptop does not have to be on. The job emails you when the run succeeds or fails.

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

Prices below are London (`eu-west-2`) list prices in US dollars, before tax and before any account credits. The Billing console is the real number.

Your personal space export on this machine is about 0.15 MB. Two copies of that are far below one cent a month of S3 storage.

| Item | Rate used | Personal space, about 0.15 MB per copy | A 3 GB space, two copies |
| --- | --- | --- | --- |
| S3 storage | $0.024 per GB-month | under $0.01 | about $0.15 |
| S3 uploads | $0.0053 per 1,000 writes | under $0.01 | a few cents, depending on file count |
| CloudFront reads | first 1 TB a month free, then about $0.085 per GB in Europe | $0 while reads stay under 1 TB | $0 while reads stay under 1 TB |
| Step Functions | 4,000 state changes a month free, then $0.025 per 1,000 | $0 for one run a week | $0 for one run a week |
| Lambda | 1 million requests and 400,000 GB-seconds free each month, if that allowance still applies to the account | $0 if the free allowance applies | usually still inside that allowance for one run a week |
| Secrets Manager | $0.40 per secret per month | $0.40 once the weekly job is on | $0.40 once the weekly job is on |
| CloudWatch logs | small at this volume | under $0.05 | under $0.05 |
| SNS email | first 1,000 email notifications a month free | $0 | $0 |

With the weekly job off, the site is S3 plus CloudFront, and a space this small costs well under $1 a month.

With the weekly job on, the steady charge is mostly the Secrets Manager secret, about $0.40 a month, plus a few cents of storage for a larger space. A new AWS account may use credits instead of the older free allowances. Check Billing after the first week.

Lambda can hold a zip of up to 10 GB and one upload can run for up to 15 minutes. That is enough for the personal space. A work space of several GB also needs to finish the download and upload inside those limits.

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
py -3 -m http.server 8080 --bind 127.0.0.1 --directory export\site\Project
```

Use the folder that contains `index.html`. For the Project space that folder is `export\site\Project`.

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

This creates the bucket and the website. It does not create the weekly job yet.

### 1. Install the AWS CLI and Terraform

```powershell
winget install Amazon.AWSCLI
winget install Hashicorp.Terraform
```

Close the terminal and open a new one so `aws` and `terraform` are on PATH.

### 2. Sign in to AWS

The personal free-tier account on Windows uses the normal AWS CLI. The work Mac uses GDS AWS. Pick the path for the machine you are on.

#### Personal test account on Windows

In the AWS console, use an IAM user with administrator access on this test account. Do not create an access key for the root user.

IAM → Users → your user → Security credentials → Create access key → Command Line Interface.

```powershell
aws configure
aws sts get-caller-identity
```

`aws configure` asks for the access key, the secret key, the region (`eu-west-2` for London, which is what this test account uses), and the output format (`json`). The identity command should print your account id.

#### Work Mac with GDS AWS

The shell alias is `gds='gds-cli'`. Replace `<account-role>` with the account and role you already use, for example the name you pass to `gds aws`.

Load temporary credentials into this terminal session:

```bash
eval "$(gds aws <account-role> -e --art 8h)"
export AWS_REGION=eu-west-2
aws sts get-caller-identity
```

Use the region of that GDS account if it is not `eu-west-2`. The identity command should print the work account id.

Terraform and `python export_space.py --publish` use those exported credentials. Run them in the same terminal. The credentials expire, so run the `eval` again if AWS later says the session is invalid.

A single AWS CLI command can also be run without exporting credentials:

```bash
gds aws <account-role> -- aws sts get-caller-identity
```

### 3. Choose a bucket name and a password

S3 bucket names are unique across all AWS accounts. Pick something like `furqan-confluence-dr-test`.

```powershell
cd C:\Users\furqa\confluence-dr\terraform
copy terraform.tfvars.example terraform.tfvars
notepad terraform.tfvars
```

Set `bucket_name` and `basic_auth_password` (at least 12 characters, no colon). Leave `enable_weekly_job = false`.

`terraform.tfvars` holds the password. It is gitignored. Terraform also saves it in `terraform.tfstate` on this PC, and CloudFront stores the check value in the function. Anyone who can read those can see the password. That is the shared gate the ticket asked for. Keep the state file on your machine.

### 4. Create the site

On Windows, in the terminal where `aws sts get-caller-identity` worked:

```powershell
terraform init
terraform apply
```

On the work Mac, in the terminal where you ran the `gds` `eval`:

```bash
terraform init
terraform apply
```

Type `yes` when asked. CloudFront often takes 5 to 15 minutes.

When it finishes, note `site_url`. It looks like `https://d111111abcdef8.cloudfront.net/`.

### 5. Publish today’s export

Put the same bucket name and region into `.env`:

```text
AWS_REGION=eu-west-2
S3_BUCKET=the-bucket-name-from-terraform
RETENTION_COPIES=2
```

From the project folder, with the virtual environment active.

Windows:

```powershell
cd C:\Users\furqa\confluence-dr
.\.venv\Scripts\Activate.ps1
python export_space.py --publish
```

Work Mac, in the terminal where the `gds` credentials are loaded:

```bash
cd ~/confluence-dr
source .venv/bin/activate
python export_space.py --publish
```

The script checks AWS before it asks Confluence for the zip, so a wrong bucket name fails in a few seconds.

### 6. Open the site

Open `site_url`. The browser asks for the username (`team`, unless you changed it) and the password.

You should see a short list of dates. Open today’s date, then repeat the same clicks as in Part A: page list, a page, an attachment.

Until the first publish finishes, the home page says that no copy has been published yet. An `AccessDenied` XML page after the password means the bucket has no page at that path yet.

Uploading hundreds of small files can take a while. The script prints `25/400` style progress.

## Part C — run it every week without the laptop

Do this after Part A and Part B look right. Docker is not required.

The weekly run is automatic after this setup:

1. EventBridge starts the Step Functions workflow on Sunday at 06:00 UTC.
2. Lambda asks Confluence to build the HTML export.
3. Step Functions waits 15 seconds and checks again, until the zip is ready or 2 hours have passed.
4. Lambda downloads the zip and uploads the HTML files to S3.
5. The home page keeps the newest two dated copies. Older copies are deleted.
6. SNS emails `notification_email` when that run succeeds, fails, times out, or is stopped.

The laptop commands in Part A and Part B do not send email. Only the weekly AWS job does.

A run that never starts, for example because the Sunday schedule itself fails, does not produce a Step Functions result and therefore does not send this email.

### 1. Build the Lambda package

From the project folder:

```powershell
cd C:\Users\furqa\confluence-dr
py -3 build_lambda.py
```

This writes `terraform\lambda.zip`. Run it again whenever `export_space.py` or `lambda_handler.py` changes.

### 2. Turn the job on

In `terraform.tfvars`:

```hcl
enable_weekly_job  = true
retention_copies   = 2
notification_email = "you@example.com"
```

Use the address that should receive the success and failure emails.

The schedule is Sunday 06:00 UTC. Change `schedule_expression` if you want another day. EventBridge uses UTC.

On the work Mac, load GDS credentials first, then apply from the `terraform` folder:

```bash
eval "$(gds aws <account-role> -e --art 8h)"
export AWS_REGION=eu-west-2
terraform apply
```

On the personal Windows account:

```powershell
cd C:\Users\furqa\confluence-dr\terraform
terraform apply
```

### 3. Store the Confluence token in AWS

Create `secret.json` in the terraform folder (it is gitignored):

```json
{
  "confluence_base_url": "https://your-site.atlassian.net",
  "confluence_email": "you@company.com",
  "confluence_api_token": "the-classic-token",
  "space_key": "TEAM"
}
```

Personal Windows account:

```powershell
aws secretsmanager put-secret-value --secret-id confluence-dr/export --secret-string file://secret.json
Remove-Item secret.json
```

Work Mac, after the `gds` `eval`:

```bash
gds aws <account-role> -- aws secretsmanager put-secret-value --secret-id confluence-dr/export --secret-string file://secret.json
rm secret.json
```

### 4. Run it once, on purpose

```powershell
cd C:\Users\furqa\confluence-dr\terraform
terraform output -raw run_once_hint
```

Copy the printed command and run it. On the work Mac, prefix that command with `gds aws <account-role> --`. Then open the Step Functions console, open `confluence-dr-weekly`, and watch the execution. On the work Mac you can open the console with `gds aws <account-role> -l`.

Lambda logs are in CloudWatch.

Personal Windows account:

```powershell
aws logs tail /aws/lambda/confluence-dr-publish --follow
```

Work Mac:

```bash
gds aws <account-role> -- aws logs tail /aws/lambda/confluence-dr-publish --follow
```

A successful publish ends with `Catalog lists` and the date. Reload the site and confirm that date.

After `terraform apply`, AWS sends a subscription email to `notification_email`. Open it and choose **Confirm subscription**. Until that click, success and failure emails are not delivered.

After that, the Sunday schedule runs the same workflow. You do not need to start it by hand. A successful run sends an email whose status is `SUCCEEDED`. A failed run sends `FAILED`, `TIMED_OUT`, or `ABORTED`.

## Moving the demo to the Mac

Copy the project folder, including `.env` and `terraform/terraform.tfvars`. Leave `.venv` behind and create a new one (`python3 -m venv .venv`).

For the work GDS account: assume the role with `gds aws <account-role>`, pick a new `bucket_name`, keep `force_destroy = false`, and run Part B again. The Confluence script does not change. Do not run `aws configure` for that account.

## Changing the password

Edit `basic_auth_password` in `terraform.tfvars`, run `terraform apply`, and tell the team. On the work Mac, load the GDS credentials in that terminal before `terraform apply`. The next browser request asks for the new password.

## If something fails

| What you see | What to do |
| --- | --- |
| Login page, or HTTP 401 / 403 | Create a classic API token without scopes. Check the email and the site address. |
| “export form did not include a token” | Check `CONFLUENCE_SPACE_KEY`. Confirm this user can open Export space in the UI. |
| Export still running at 90 minutes | `python export_space.py --timeout-minutes 180` |
| `Could not use S3 bucket` | On Windows run `aws sts get-caller-identity`. On the work Mac run `gds aws <account-role> -- aws sts get-caller-identity`. Then make `S3_BUCKET` match `bucket_name`. |
| Password prompt, then AccessDenied XML | Publish has not uploaded `index.html` yet, or you opened a date that is not in the list. |
| Password prompt repeats | The password does not match `terraform.tfvars`, or CloudFront is still finishing. Wait five minutes and try again. |
| `BucketNotEmpty` on destroy | The copies are still in the bucket. Empty the bucket in the S3 console, then run `terraform destroy` again. |
| Terraform says to build the Lambda package | Run `py -3 build_lambda.py` in the project folder, then apply again. |
| Weekly execution fails immediately | The secret is missing or a field name is wrong. Check `/aws/lambda/confluence-dr-start`. |
| No success or failure email | Confirm the SNS subscription email. Check spam. Alerts start only after the weekly job is applied. |
| Publish fails with a disk or timeout error | The zip is over 10 GB, or the upload took longer than 15 minutes. |

## Files

| File | Purpose |
| --- | --- |
| `export_space.py` | Export, local preview, and S3 upload |
| `lambda_handler.py` | The three steps Step Functions calls |
| `build_lambda.py` | Builds `terraform/lambda.zip` |
| `.env` | Confluence token and bucket name on your machine |
| `terraform/` | Private bucket, CloudFront, shared password, optional weekly job |
