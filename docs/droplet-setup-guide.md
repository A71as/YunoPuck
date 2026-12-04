# Moving PuckIQ off this PC: what you do yourself

This guide covers every step that needs your accounts, money, credentials or approval (decision D24 in `plan.md`):
one Digital Ocean droplet runs the whole stack, and the raw data lives in AWS S3. Claude has already built and tested
the code side (backups, the server stack, the scripts). The command reference is `docs/runbook.md`, section "Run it on
the droplet".

**Time:** about 2 hours of your time, plus waiting for the first build on the server.
**Cost (approximate, check the current prices):** droplet $24/month (4 GB) or $48/month (8 GB); S3 under $1/month;
a domain $10–15/year if you don't own one.

**Two rules for the whole process:**
- Never paste a key, password or token into the chat, a commit or a screenshot. Type it into your own terminal or into
  `.env` on the server.
- Only one machine writes live picks at a time. This PC keeps running until the cutover (step 8).

---

## Step 0: Have these ready

- [ ] A payment card for AWS and Digital Ocean.
- [ ] A password manager (or another safe place) for the AWS keys and the server's IP address.
- [ ] A domain you control, or a subdomain of one (for example `puckiq.yourname.com`). Caddy needs it to get the HTTPS
      certificate. Any registrar works (Cloudflare, Namecheap, Porkbun…).

## Step 1: Let Claude push the branch

The droplet downloads the code from GitHub, and the new commits exist only on this PC. Tell Claude **"push"**. It
pushes `puckiq-pipeline` to GitHub. That does **not** deploy anything: the old deploy workflow runs only on `main`.

- [ ] Check whether `github.com/A71as/SkateIQ` is public or private (GitHub → the repo → Settings → General →
      Danger Zone shows the visibility).
  - Public: nothing else to do.
  - Private: in step 6 the droplet needs read access. Create a fine-grained token (GitHub → Settings → Developer
    settings → Fine-grained tokens → only this repository → Contents: Read-only → expires in 30 days), and type it
    only on the droplet when `git clone` asks for a password.

## Step 2: AWS (the S3 lake)

### 2a. The project
Your AWS project (new AWS experience, free plan) already exists and the AWS CLI is signed in to it as profile
`puckiq`. Sign-in goes through your social provider, so protect that provider account with 2-step verification.
- [ ] Confirm the Region in AWS Settings (settings.aws.com) → View all projects → Overview → Additional Info →
      Region: it should say **US East (Ohio), us-east-2**. Use it throughout (top right of the console). The
      project refuses S3 in any other Region (checked with the IAM policy simulator on 2026-12-03).
- [ ] **The free plan ends on 2027-06-03, or sooner once its $100 credit is used up.** Before then, upgrade to the
      paid plan in AWS Settings → Billing, or the project (and the lake in it) is closed. On the paid plan, set a
      spend limit there (for example $5 a month). The lake is about 3 GB, so it costs cents a month.
- [ ] Optional: Billing and Cost Management console → Budgets → a $5 monthly budget with an email alert.

### 2b. The bucket
S3 → Create bucket:
- [ ] **Name:** globally unique, lowercase, for example `puckiq-lake-<something-random>`. Write it down as `BUCKET`.
- [ ] **Block all public access:** leave ON (the default).
- [ ] **Bucket versioning:** Enable. If something is ever overwritten by mistake, the old version can be recovered.
- [ ] **Default encryption:** leave SSE-S3 (the default).
- [ ] Create it.
- [ ] Pick a folder name inside it for PuckIQ, for example `lake`. Write it down as `PREFIX`.
      Your lake URL is now **`s3://BUCKET/PREFIX`**, for example `s3://puckiq-lake-x7q2/lake`.

### 2c. Expire old backups (lifecycle rule)
Bucket → Management → Create lifecycle rule:
- [ ] Name `expire-backups`. Scope: limit to prefix **`PREFIX/backups/`** (for example `lake/backups/`).
- [ ] Actions: "Expire current versions of objects" after **30** days, and "Permanently delete noncurrent versions"
      after **30** days.
- [ ] Do **not** make a rule for the whole bucket. The raw NHL files must never expire.

### 2d. The pipeline's own user (least privilege)
IAM → Policies → Create policy → JSON tab:
- [ ] Paste the contents of `infra/aws/pipeline-policy.json`, replacing **every** `BUCKET` (2 places) and `PREFIX`
      (3 places) with yours. Name it `puckiq-pipeline-lake`.
      It allows listing, reading and writing in that one folder only: no deleting, no other buckets.

IAM → Users → Create user. This is a machine identity for the droplet, not a person: people join a project as
invited team members, and the project allows IAM users only without console access and outside groups (both are
blocked by its managed policies), which is exactly what the pipeline needs.
- [ ] Name `puckiq-pipeline`. Leave **"Provide user access to the AWS Management Console" unchecked**.
- [ ] Permissions: "Attach policies directly" → `puckiq-pipeline-lake` only.
- [ ] Open the user → Security credentials → Create access key → use case "Application running outside AWS".
- [ ] Save the **Access key ID** and **Secret access key** in your password manager. AWS shows the secret only once.
      If it's ever exposed, deactivate it here and make a new one.

## Step 3: Copy the data up from this PC

Run these in PowerShell on this PC, from the project folder. The keys are typed at a prompt, so they don't land in
your command history.

```powershell
cd C:\Users\Atlas\Coding\SkateIQ
```

```powershell
$env:PYTHONPATH = "src;."; $env:AWS_REGION = "us-east-2"; $env:AWS_ACCESS_KEY_ID = Read-Host "Access key ID"
```

```powershell
$s = Read-Host "Secret access key" -AsSecureString; $env:AWS_SECRET_ACCESS_KEY = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
```

Copy the 2.8 GB lake (if it stops halfway, run it again and it continues):

```powershell
.venv\Scripts\python -m puckiq.ops sync-lake --to s3://BUCKET/PREFIX
```

Back up the things that can't be re-downloaded (live picks, trained models, the app's picks and grades):

```powershell
$env:PUCKIQ_LAKE_URL = "s3://BUCKET/PREFIX"; .venv\Scripts\python -m puckiq.ops backup
```

- [ ] Check in the S3 console that `PREFIX/nhl/`, `PREFIX/moneypuck/` and `PREFIX/backups/LATEST.json` exist.
- [ ] Close that PowerShell window afterwards, so the keys leave memory.

From this point a lost or broken PC costs nothing: everything irreplaceable is in S3.

## Step 4: Digital Ocean (the droplet)

### 4a. An SSH key on this PC (skip if you already have `~\.ssh\id_ed25519.pub`)

```powershell
ssh-keygen -t ed25519 -C "puckiq-droplet"
```

Accept the default location and choose a passphrase. Show the public half (this one is safe to share):

```powershell
Get-Content $HOME\.ssh\id_ed25519.pub
```

### 4b. Create the droplet
Create a Digital Ocean account (digitalocean.com), then Create → Droplets:
- [ ] **Region:** New York (close to the NHL API and us-east-2).
- [ ] **Image:** Ubuntu **24.04 (LTS) x64**.
- [ ] **Size:** Basic → Regular → **2 vCPU / 4 GB** at minimum (the setup script adds 4 GB of swap). **8 GB** is safer
      for the warehouse build and the xG scoring.
- [ ] **Authentication:** SSH Key → "New SSH Key" → paste the `.pub` line from 4a. No password login.
- [ ] Optional: weekly Backups (about +20%); Monitoring (free) is worth ticking.
- [ ] Hostname `puckiq`. Create it, then write down its **IPv4 address**.

Optional but good: Networking → Firewalls → create one with inbound SSH (22) from your IP only, and HTTP (80) and
HTTPS (443) from anywhere. Apply it to the droplet. The setup script also turns on Ubuntu's own firewall.

## Step 5: Point your domain at the droplet

At your domain's DNS provider:
- [ ] Add an **A record**. Name: the subdomain (for example `puckiq`, or `@` for the bare domain). Value: the droplet's
      IPv4 address. TTL: 300 (5 minutes).
- [ ] Wait until it resolves to the droplet. This usually takes minutes, sometimes an hour:

```powershell
Resolve-DnsName puckiq.yourname.com
```

If you use Cloudflare, set the record to **DNS only** (grey cloud) at first, so Caddy can get its certificate.

## Step 6: Set up the droplet

Connect from PowerShell:

```powershell
ssh root@YOUR_DROPLET_IP
```

Everything below runs **on the droplet**:

```bash
git clone https://github.com/A71as/SkateIQ.git /opt/puckiq && cd /opt/puckiq && git checkout puckiq-pipeline
bash infra/bootstrap-droplet.sh
```

The bootstrap script installs Docker, opens only SSH/80/443, adds swap on small droplets, and creates `.env` with
random internal passwords (never printed). Then fill in your values:

```bash
nano .env
```

Set these lines (`Ctrl+O`, Enter to save, `Ctrl+X` to exit):

| Line | Value |
|---|---|
| `PUCKIQ_DOMAIN=` | your domain from step 5, without `https://` (for example `puckiq.yourname.com`) |
| `PUCKIQ_LAKE_URL=` | `s3://BUCKET/PREFIX` |
| `AWS_ACCESS_KEY_ID=` | the pipeline user's access key ID |
| `AWS_SECRET_ACCESS_KEY=` | its secret |
| `AWS_REGION=` | `us-east-2` |
| `DISCORD_WEBHOOK_URL=` | optional: a Discord channel webhook for failure alerts (Channel → Edit → Integrations → Webhooks) |

Leave the generated ones alone (`PUCKIQ_DB_PASSWORD`, `AIRFLOW_*`, `JWT_SECRET_KEY`).

Start everything. This builds the images, rebuilds the warehouse from S3, restores your backup, re-scores the shots
and publishes. It takes a while (expect 30–60 minutes on a small droplet):

```bash
bash infra/first-boot.sh
```

It's safe to run again if it stops partway. The DAGs stay **paused**: nothing writes live picks yet.

## Step 7: Check it works

- [ ] `https://YOUR_DOMAIN/` loads with a padlock (valid certificate).
- [ ] `https://YOUR_DOMAIN/model` shows **53.8%** on the 2025-26 test and the lineup coefficients.
- [ ] `https://YOUR_DOMAIN/health` answers.
- [ ] The Airflow UI through a tunnel. On this PC:

```powershell
ssh -L 8080:127.0.0.1:8080 root@YOUR_DROPLET_IP
```

Open http://localhost:8080 and check that `puckiq_daily`, `puckiq_picks`, `puckiq_game_time` and `puckiq_backfill`
are listed with no import errors, all **paused**.

If anything looks wrong, tell Claude what you see (an error message or a screenshot, with no keys in it).

## Step 8: Cutover (do this on a morning, before noon ET)

1. [ ] **Pause the DAGs on this PC.** In the local Airflow UI (`bash scripts/airflow_wsl.sh standalone` in WSL,
       http://localhost:8080), switch off `puckiq_daily`, `puckiq_picks` and `puckiq_game_time`.
2. [ ] **Last backup from this PC** (same PowerShell setup as step 3, keys typed again):

```powershell
$env:PUCKIQ_LAKE_URL = "s3://BUCKET/PREFIX"; .venv\Scripts\python -m puckiq.ops backup
```

3. [ ] **Pull it onto the droplet** (on the droplet, in `/opt/puckiq`):

```bash
docker compose -f infra/docker-compose.prod.yml --env-file .env exec -T airflow-scheduler bash -c "cd /opt/puckiq && PYTHONPATH=src:. python -m puckiq.ops restore"
```

4. [ ] **Unpause on the droplet:** in its Airflow UI (the tunnel from step 7), switch on `puckiq_daily`,
       `puckiq_picks` and `puckiq_game_time`.
5. [ ] **Next day:** check that `puckiq_daily` ran at 10:00 UTC and `puckiq_picks` at noon ET (green), that each ended
       with a green `backup` task, and that today's picks appear on the site.

From then on every run ends with a backup to S3. Leave this PC's Airflow off. Don't delete anything local: the
`*.pre-*` backups and the warehouse stay as an extra copy.

## Step 9: Things Claude needs your OK for

- [ ] **Deploy workflow:** `.github/workflows/deploy.yml` still uses the old deploy flow. Pointing it at
      `infra/deploy.sh` and adding the droplet as a GitHub secret changes how deploys happen. Say the word when the
      droplet works. Until then, update by hand: `cd /opt/puckiq && bash infra/deploy.sh`.
- [ ] **Merging to `main`:** that triggers the deploy workflow.
- [ ] **Résumé:** once the site is live and checked, Claude can update the bullets that depend on it (S3 landing,
      public FastAPI app, live forward-test record). Per the project rule, only what's live and logged in `metrics.md`.

## If something goes wrong

| What you see | Likely cause | What to do |
|---|---|---|
| `first-boot.sh` stops at "lake not reachable" | wrong `PUCKIQ_LAKE_URL`, a key typo, or `BUCKET`/`PREFIX` not replaced in the policy | check `.env` and the policy JSON (every `BUCKET` and `PREFIX` replaced), then re-run |
| The browser says the site isn't secure, or there's no response | DNS doesn't point at the droplet yet, or 80/443 are blocked | `Resolve-DnsName` your domain; check the DO firewall; `docker compose -f infra/docker-compose.prod.yml logs caddy` |
| A build or a step dies with "Killed" | out of memory | resize the droplet to 8 GB (Droplet → Resize, CPU and RAM only), then re-run `first-boot.sh` |
| `/model` says numbers aren't published | the summary step didn't run | re-run `bash infra/first-boot.sh` (it's idempotent) |
| Restore lists "conflicts" | the droplet already has its own version of a model file | expected after a retrain on the droplet; files are never overwritten. Tell Claude if unsure |
| An AWS key may have leaked | — | IAM → Users → `puckiq-pipeline` → deactivate the key, create a new one, update `.env`, then run `bash infra/deploy.sh` |

## Checkpoints to tell Claude

1. "Bucket and pipeline user are ready". Claude can walk you through step 3, or check the result after you run it.
2. "Droplet is up at <IP>, domain is <domain>". Claude can help read any error from step 6.
3. "first-boot finished" or the error text. Claude checks the site's numbers against `metrics.md`.
4. "Cutover done". Claude records it in `plan.md` and proposes the deploy-workflow change.
