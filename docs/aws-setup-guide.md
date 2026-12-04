# Moving YunoPuck off this PC onto AWS: what you do yourself

This guide covers every step that needs your accounts, money or approval (decisions D24 and D25 in `plan.md`): one
AWS EC2 server runs the whole stack, and the raw data lives in an S3 bucket in the same AWS project. Claude built and
tested the code side: backups, the server stack, the CloudFormation template `infra/aws/server.yml` and the scripts.
The command reference is `docs/runbook.md`, section "Run it on AWS".

**There is no AWS access key anywhere.** The server gets rotating credentials from its IAM role; this PC uses your own
`aws login` sign-in (profile `puckiq`). Nobody stores or types a long-lived secret.

**Time:** about an hour of your time, plus waiting for the first build on the server.
**Cost (approximate):** the server is c7i-flex.large (2 vCPU, 4 GB) at about $62/month on the free plan, paid from
the $100 credit; on the paid plan a t3.medium is the same size for about $30/month. Disk, IP address and S3 add about
$7/month. A domain is $10–15/year if you don't own one.

**Two rules for the whole process:**
- Never paste a password or token into the chat, a commit or a screenshot. Type it into your own terminal or into
  `.env` on the server.
- Only one machine writes live picks at a time. This PC keeps running until the cutover (step 7).

---

## Step 0: Have these ready

- [ ] A domain you control, or a subdomain of one (for example `yunopuck.yourname.com`). Caddy needs it to get the HTTPS
      certificate. Any registrar works (Cloudflare, Namecheap, Porkbun…).
- [ ] **The Session Manager plugin** for the AWS CLI on this PC. It gives you a shell on the server and the Airflow UI
      without SSH keys or an open port. Install it from AWS's official page ("Install the Session Manager plugin on
      Windows"), then open a new PowerShell and check: `session-manager-plugin --version`.

## Step 1: Let Claude push the branch

The server downloads the code from GitHub at first launch, and the new commits exist only on this PC. Tell Claude
**"push"**. It pushes `puckiq-pipeline` to GitHub. That does **not** deploy anything: the old deploy workflow runs only
on `main`. The repo is public, so the server needs no GitHub token.

## Step 2: The AWS project and the bucket

### 2a. The project
Your AWS project (new AWS experience, free plan) already exists and the AWS CLI is signed in to it as profile
`yunopuck`. Sign-in goes through your social provider, so protect that provider account with 2-step verification.
- [ ] Confirm the Region in AWS Settings (settings.aws.com) → View all projects → Overview → Additional Info →
      Region: it should say **US East (Ohio), us-east-2**. Everything lives there. The project refuses S3 in any other
      Region (checked with the IAM policy simulator on 2026-12-03).
- [ ] **The free plan ends on 2027-06-03, or sooner once its $100 credit is used up** (the server uses most of it in
      about six weeks). Before then, upgrade to the paid plan in AWS Settings → Billing, or the project (with the lake
      and the server in it) is closed. On the paid plan, set a spend limit there, and switch the server to t3.medium
      (step 9).
- [ ] Optional: Billing and Cost Management console → Budgets → a monthly budget with an email alert.
- [ ] Your sign-in lasts 12 hours and renews itself for 90 days. When a command says the session expired, run:

```powershell
aws login --region us-east-2 --profile puckiq
```

### 2b. The bucket (done by Claude on 2026-12-03)
The lake bucket exists in us-east-2: public access blocked, versioning on, encrypted, and a lifecycle rule
`expire-backups` that expires `PREFIX/backups/` after 30 days (old versions 30 days later) and never touches the raw
NHL files. Its name and `PREFIX` (`lake`) are in Claude's notes, not in this public repo. Below, `BUCKET` means that
name.

## Step 3: Copy the data up from this PC

Run these in PowerShell on this PC:

```powershell
cd C:\Users\Atlas\Coding\SkateIQ
```

Copy the 2.8 GB lake with the AWS CLI, which renews your sign-in by itself (if it stops halfway, run it again and it
skips what is already there):

```powershell
aws s3 sync lake s3://BUCKET/lake --profile puckiq --region us-east-2 --only-show-errors
```

Then turn your sign-in into temporary credentials for this window only. They last about **15 minutes** and are never
written to disk, so run the next command right after (rerun this line if it says the credentials expired):

```powershell
aws configure export-credentials --profile puckiq --format powershell | ForEach-Object { Invoke-Expression $_ }; $env:AWS_REGION = "us-east-2"; $env:PYTHONPATH = "src;."
```

Back up the things that can't be re-downloaded (live picks, trained models, the app's picks and grades; a minute or
two):

```powershell
$env:YUNOPUCK_LAKE_URL = "s3://BUCKET/lake"; .venv\Scripts\python -m yunopuck.ops backup
```

- [ ] Check in the S3 console that `lake/nhl/`, `lake/moneypuck/` and `lake/backups/LATEST.json` exist.
- [ ] Close that PowerShell window afterwards.

From this point a lost or broken PC costs nothing: everything irreplaceable is in S3.

## Step 4: Create the server (one command)

`infra/aws/server.yml` describes everything: the IAM role (read/write on `BUCKET/lake/` only, no delete, plus Session
Manager), a security group that opens only 80 and 443, the server (Ubuntu 24.04, encrypted 30 GB disk, IMDSv2), and a
fixed Elastic IP. At first launch the server clones this repo and runs `infra/bootstrap-server.sh` (Docker, firewall,
swap, `.env` with random internal passwords and the lake URL). It starts nothing else.

```powershell
aws cloudformation deploy --stack-name puckiq-server --template-file infra/aws/server.yml --capabilities CAPABILITY_IAM --parameter-overrides LakeBucket=BUCKET --region us-east-2 --profile puckiq
```

It takes a few minutes. Then show the IP address and the two Session Manager commands:

```powershell
aws cloudformation describe-stacks --stack-name puckiq-server --region us-east-2 --profile puckiq --query "Stacks[0].Outputs" --output table
```

- [ ] Write down **PublicIp**. Claude can run this step with you and read the outputs.

To remove the server later (the bucket and the data stay): `aws cloudformation delete-stack --stack-name
puckiq-server --region us-east-2 --profile puckiq`.

## Step 5: Point your domain at the server

At your domain's DNS provider:
- [ ] Add an **A record**. Name: the subdomain (for example `yunopuck`, or `@` for the bare domain). Value: the
      **PublicIp** from step 4. TTL: 300 (5 minutes).
- [ ] Wait until it resolves. This usually takes minutes, sometimes an hour:

```powershell
Resolve-DnsName yunopuck.yourname.com
```

If you use Cloudflare, set the record to **DNS only** (grey cloud) at first, so Caddy can get its certificate.

## Step 6: Start the stack

Open a shell on the server (the **Shell** output from step 4, or):

```powershell
aws ssm start-session --target INSTANCE_ID --region us-east-2 --profile puckiq
```

Everything below runs **on the server**. Become root and check that the first-launch setup finished:

```bash
sudo -i
tail -n 3 /var/log/yunopuck-bootstrap.log
```

The last line should be `YunoPuck bootstrap finished`. Then set your domain:

```bash
cd /opt/yunopuck && nano .env
```

Set these lines (`Ctrl+O`, Enter to save, `Ctrl+X` to exit):

| Line | Value |
|---|---|
| `YUNOPUCK_DOMAIN=` | your domain from step 5, without `https://` (for example `yunopuck.yourname.com`) |
| `DISCORD_WEBHOOK_URL=` | optional: a Discord channel webhook for failure alerts (Channel → Edit → Integrations → Webhooks) |

`YUNOPUCK_LAKE_URL` and `AWS_REGION` are already filled in. Leave the generated ones alone (`YUNOPUCK_DB_PASSWORD`,
`AIRFLOW_*`, `JWT_SECRET_KEY`).

Start everything. This builds the images, rebuilds the warehouse from S3, restores your backup, re-scores the shots
and publishes. Expect 30–60 minutes:

```bash
bash infra/first-boot.sh
```

It's safe to run again if it stops partway. The DAGs stay **paused**: nothing writes live picks yet.

### Check it works
- [ ] `https://YOUR_DOMAIN/` loads with a padlock (valid certificate).
- [ ] `https://YOUR_DOMAIN/model` shows **53.8%** on the 2025-26 test and the lineup coefficients.
- [ ] `https://YOUR_DOMAIN/health` answers.
- [ ] The Airflow UI. On this PC (the **AirflowUi** output from step 4), keep this running:

```powershell
aws ssm start-session --target INSTANCE_ID --region us-east-2 --profile puckiq --document-name AWS-StartPortForwardingSession --parameters portNumber=8080,localPortNumber=8080
```

Open http://localhost:8080 and check that `yunopuck_daily`, `yunopuck_picks`, `yunopuck_game_time` and `yunopuck_backfill`
are listed with no import errors, all **paused**.

If anything looks wrong, tell Claude what you see (an error message or a screenshot, with no passwords in it).

## Step 7: Cutover (do this on a morning, before noon ET)

1. [ ] **Pause the DAGs on this PC.** In the local Airflow UI (`bash scripts/airflow_wsl.sh standalone` in WSL,
       http://localhost:8080), switch off `yunopuck_daily`, `yunopuck_picks` and `yunopuck_game_time`.
2. [ ] **Last backup from this PC** (same PowerShell setup as step 3):

```powershell
$env:YUNOPUCK_LAKE_URL = "s3://BUCKET/lake"; .venv\Scripts\python -m yunopuck.ops backup
```

3. [ ] **Pull it onto the server** (Session Manager shell, as root, in `/opt/yunopuck`):

```bash
docker compose -f infra/docker-compose.prod.yml --env-file .env exec -T airflow-scheduler bash -c "cd /opt/yunopuck && PYTHONPATH=src:. python -m yunopuck.ops restore"
```

4. [ ] **Unpause on the server:** in its Airflow UI (the port forward from step 6), switch on `yunopuck_daily`,
       `yunopuck_picks` and `yunopuck_game_time`.
5. [ ] **Next day:** check that `yunopuck_daily` ran at 10:00 UTC and `yunopuck_picks` at noon ET (green), that each ended
       with a green `backup` task, and that today's picks appear on the site.

From then on every run ends with a backup to S3. Leave this PC's Airflow off. Don't delete anything local: the
`*.pre-*` backups and the warehouse stay as an extra copy.

## Step 8: Things Claude needs your OK for

- [ ] **Deploy workflow:** `.github/workflows/deploy.yml` still deploys to Digital Ocean over SSH. Pointing it at the
      server (for example `aws ssm send-command` running `infra/deploy.sh`, with GitHub's OIDC sign-in to AWS) changes
      how deploys happen. Say the word when the server works. Until then, update by hand in a Session Manager shell:
      `cd /opt/yunopuck && bash infra/deploy.sh`.
- [ ] **Merging to `main`:** that triggers the deploy workflow.
- [ ] **The unused IAM user:** `puckiq-pipeline` and its policy `puckiq-pipeline-lake` were made for the access-key
      plan. Nothing uses them now (it has no key); Claude can delete them.
- [ ] **Résumé:** once the site is live and checked, Claude can update the bullets that depend on it (S3 landing,
      public FastAPI app on AWS, live forward-test record). Per the project rule, only what's live and logged in
      `metrics.md`.

## Step 9: After upgrading to the paid plan

Switch the server to the cheaper type of the same size. The disk, the data and the IP address stay:

```powershell
aws cloudformation deploy --stack-name puckiq-server --template-file infra/aws/server.yml --capabilities CAPABILITY_IAM --parameter-overrides LakeBucket=BUCKET InstanceType=t3.medium --region us-east-2 --profile puckiq
```

## If something goes wrong

| What you see | Likely cause | What to do |
|---|---|---|
| A command says the session expired, or "Unable to locate credentials" | your 12-hour sign-in ran out | `aws login --region us-east-2 --profile puckiq`, then rerun (in step 3, rerun the export line too) |
| `aws cloudformation deploy` fails with an instance type error | the free plan refused the type | keep the default `c7i-flex.large`; tell Claude the error |
| `start-session` says the target isn't connected | the server is still booting, or the plugin is missing | wait 2–3 minutes; check `session-manager-plugin --version` |
| `first-boot.sh` stops at "lake not reachable" | wrong `YUNOPUCK_LAKE_URL`, or the stack was created with a different `LakeBucket` | check `.env`; `describe-stacks` shows the parameters |
| The browser says the site isn't secure, or there's no response | DNS doesn't point at the server yet | `Resolve-DnsName` your domain; `docker compose -f infra/docker-compose.prod.yml logs caddy` |
| A build or a step dies with "Killed" | out of memory | redeploy the stack with `InstanceType=m7i-flex.large` (8 GB), then re-run `first-boot.sh` |
| `/model` says numbers aren't published | the summary step didn't run | re-run `bash infra/first-boot.sh` (it's idempotent) |
| Restore lists "conflicts" | the server already has its own version of a model file | expected after a retrain on the server; files are never overwritten. Tell Claude if unsure |
| "Access Denied" on things that worked before | the free plan's credit or a spend limit ran out | AWS Settings → Billing |

## Checkpoints to tell Claude

1. "Lake copied" (step 3). Claude can check the bucket.
2. "Stack created" or the error (step 4). Claude reads the outputs with you.
3. "first-boot finished" or the error text. Claude checks the site's numbers against `metrics.md`.
4. "Cutover done". Claude records it in `plan.md` and proposes the deploy-workflow change.
