# Deploying to Vultr

One script creates the server, uploads the code and model weights, and starts everything over HTTPS.

## What you get

| Part | Detail |
|---|---|
| Server | Vultr Cloud Compute `vc2-4c-8gb` (4 vCPU, 8 GB RAM, 160 GB SSD), Ubuntu 24.04, Mumbai (`bom`) by default |
| Stack | Caddy (HTTPS) → nginx (React UI) → FastAPI; PostgreSQL 16; S3-compatible storage (RustFS); inference worker (YOLOv8-seg + OCR) |
| Security | Firewall allows only 22/80/443. The database, object storage and worker are on a Docker network with **no internet access**. Containers are read-only and non-root. Secrets are generated randomly. HSTS and CSP headers are set. |
| Address | `https://<ip-with-dashes>.sslip.io`, with a free automatic certificate. To use your own domain, set `DLA_DOMAIN`. |
| Backups | Nightly `pg_dump` to `/var/backups/dla`, kept for 14 days |

**Cost.** The `vc2-4c-8gb` plan lists at about $40/month, billed hourly. `--destroy` stops all charges.

## Steps

1. In the Vultr dashboard, go to **Account → API**. Enable the API, copy the key, and add your IP under
   *Access Control*.
2. In the repo root, save the key to a file. Git ignores this file.
   ```bash
   echo "YOUR_KEY" > .vultr-api-key
   ```
3. Run the deploy script from Git Bash, Linux or macOS. The first run takes about 10–15 minutes while the images build.
   ```bash
   bash deploy/vultr/deploy.sh
   ```
4. Open the printed `https://…sslip.io` URL. Log in as `admin@dla.local`. The password is in
   `deploy/vultr/.env.production`, which is generated, git-ignored and private.

## Day-2 commands

| Task | Command |
|---|---|
| Ship new code, weights or `.env` | `bash deploy/vultr/deploy.sh --update` |
| Server state | `bash deploy/vultr/deploy.sh --status` |
| Delete the server and all its data | `bash deploy/vultr/deploy.sh --destroy` |
| SSH | `ssh -i ~/.ssh/dla_vultr_ed25519 root@<ip>` |
| Logs | `cd /opt/dla && docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml logs -f api worker` |
| More workers | Set `DLA_WORKER_REPLICAS=2` in `.env.production`, then run `--update` |
| GPU server | Choose a Vultr GPU plan (`VULTR_PLAN=…`) and add `-f docker-compose.gpu.yml` in `provision.sh` |

The deploy refuses to start unless `scripts/verify_weights.py` passes. That script checks that the weights'
SHA-256 matches the manifest and that the evaluated mIoU is ≥ 0.75. So copy the `.json` manifest along with the `.pt` file.
