#!/usr/bin/env bash
# One-command deployment to Vultr from your machine (Linux/macOS/Git Bash on Windows).
#
#   1. Vultr dashboard -> Account -> API -> enable API, copy the key, and allow your IP under Access Control.
#   2. Save the key (never commit it):   echo "<key>" > .vultr-api-key      (repo root, git-ignored)
#   3. bash deploy/vultr/deploy.sh                  # create (or reuse) the server and deploy
#      bash deploy/vultr/deploy.sh --update         # push new code/weights/.env to the existing server
#      bash deploy/vultr/deploy.sh --status | --destroy
#
# Options (env vars): VULTR_REGION (default bom = Mumbai), VULTR_PLAN (default vc2-4c-8gb: 4 vCPU / 8 GB),
#   DLA_DOMAIN (your domain with an A record to the server; default <ip>.sslip.io), VULTR_LABEL (dla-prod).
# Secrets are generated once into deploy/vultr/.env.production (git-ignored) — it holds the admin password.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
API="https://api.vultr.com/v2"
REGION="${VULTR_REGION:-bom}"
PLAN="${VULTR_PLAN:-vc2-4c-8gb}"
LABEL="${VULTR_LABEL:-dla-prod}"
KEY_FILE="${HOME}/.ssh/dla_vultr_ed25519"
ENV_FILE="deploy/vultr/.env.production"
MODE="${1:-deploy}"

for c in python3 python "$ROOT/.venv/Scripts/python" "$ROOT/.venv/bin/python"; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c "import json" 2>/dev/null; then PY="$c"; break; fi
done
: "${PY:?python is required}"
log() { printf '\033[1;34m==> %s\033[0m\n' "$*"; }
die() { printf '\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
json() { "$PY" -c "import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1], {'d': d}))" "$1"; }

VULTR_API_KEY="${VULTR_API_KEY:-$(cat .vultr-api-key 2>/dev/null | tr -d '[:space:]' || true)}"
[ -n "$VULTR_API_KEY" ] || die "No API key: put it in $ROOT/.vultr-api-key or export VULTR_API_KEY"
vultr() {  # vultr METHOD PATH [JSON]
  local out code
  out=$(curl -sS -w '\n%{http_code}' -X "$1" "$API$2" -H "Authorization: Bearer $VULTR_API_KEY" \
        -H "Content-Type: application/json" ${3:+--data "$3"})
  code=$(tail -n1 <<<"$out"); out=$(sed '$d' <<<"$out")
  [[ "$code" =~ ^2 ]] || die "Vultr API $1 $2 -> HTTP $code: $out"
  printf '%s' "$out"
}

find_instance() {
  vultr GET "/instances?label=$LABEL&per_page=100" | json "next((i['id'] for i in d['instances'] if i['label']=='$LABEL'), '')"
}

instance_ip() { vultr GET "/instances/$1" | json "d['instance']['main_ip']"; }

ssh_run() { ssh -i "$KEY_FILE" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 "root@$IP" "$@"; }

case "$MODE" in
  --status)
    ID=$(find_instance); [ -n "$ID" ] || die "No instance labelled $LABEL"
    vultr GET "/instances/$ID" | json "{k: d['instance'][k] for k in ('label','region','plan','main_ip','status','power_status','server_status')}"
    exit 0 ;;
  --destroy)
    ID=$(find_instance); [ -n "$ID" ] || die "No instance labelled $LABEL"
    read -r -p "Permanently delete Vultr instance $LABEL ($ID) and ALL its data? Type the label to confirm: " ans
    [ "$ans" = "$LABEL" ] || die "aborted"
    vultr DELETE "/instances/$ID" >/dev/null; log "Deleted $LABEL"; exit 0 ;;
  deploy|--update) ;;
  *) die "unknown option $MODE" ;;
esac

ls models/weights/*.pt >/dev/null 2>&1 || die "models/weights/ has no YOLO .pt weights (yolov8_publaynet_seg.pt)"
log "Vultr account: $(vultr GET /account | json "d['account']['email'] + ' — balance ' + str(d['account']['balance']) + ', pending ' + str(d['account']['pending_charges'])")"

ID=$(find_instance)
if [ -z "$ID" ]; then
  [ "$MODE" = "--update" ] && die "No instance labelled $LABEL to update; run without --update first"
  [ -f "$KEY_FILE" ] || { log "Creating SSH key $KEY_FILE"; ssh-keygen -t ed25519 -N "" -C "dla-deploy" -f "$KEY_FILE" >/dev/null; }
  PUB=$(cat "$KEY_FILE.pub")
  SSH_ID=$(vultr GET "/ssh-keys?per_page=100" | json "next((k['id'] for k in d['ssh_keys'] if k['ssh_key'].strip()=='''$PUB'''.strip()), '')")
  if [ -z "$SSH_ID" ]; then
    SSH_ID=$(vultr POST /ssh-keys "{\"name\":\"dla-deploy\",\"ssh_key\":\"$PUB\"}" | json "d['ssh_key']['id']")
  fi
  OS_ID=$(vultr GET "/os?per_page=500" | json "next(o['id'] for o in d['os'] if o['name']=='Ubuntu 24.04 LTS x64')")
  AVAIL=$(vultr GET "/plans?per_page=500" | json "'$REGION' in next((p['locations'] for p in d['plans'] if p['id']=='$PLAN'), [])")
  [ "$AVAIL" = "True" ] || die "Plan $PLAN is not available in region $REGION (try VULTR_REGION=blr or del)"
  log "Creating $PLAN in $REGION (Ubuntu 24.04)"
  ID=$(vultr POST /instances "{\"region\":\"$REGION\",\"plan\":\"$PLAN\",\"os_id\":$OS_ID,\"label\":\"$LABEL\",\"hostname\":\"$LABEL\",\"sshkey_id\":[\"$SSH_ID\"],\"enable_ipv6\":true,\"backups\":\"disabled\",\"tags\":[\"document-layout-analyzer\"]}" | json "d['instance']['id']")
fi

log "Waiting for instance $ID to be running"
for i in $(seq 1 90); do
  STATE=$(vultr GET "/instances/$ID" | json "d['instance']['status'] + '/' + d['instance']['power_status'] + '/' + d['instance']['server_status'] + '/' + d['instance']['main_ip']")
  [[ "$STATE" == active/running/ok/* && "$STATE" != */0.0.0.0 ]] && break
  sleep 10
done
IP=$(instance_ip "$ID")
log "Server IP: $IP"
for i in $(seq 1 30); do ssh_run true 2>/dev/null && break; sleep 10; done
ssh_run true || die "SSH to $IP failed (key $KEY_FILE)"

DOMAIN="${DLA_DOMAIN:-$(echo "$IP" | tr . -).sslip.io}"
if [ ! -f "$ENV_FILE" ]; then
  log "Generating production secrets -> $ENV_FILE"
  "$PY" - "$ENV_FILE" "$DOMAIN" <<'PYEOF'
import secrets, sys
path, domain = sys.argv[1], sys.argv[2]
tok = lambda n: secrets.token_urlsafe(n)
open(path, "w", newline="\n").write(f"""# Production environment for the Vultr server (generated; keep private).
DLA_ENVIRONMENT=production
DLA_DOMAIN={domain}
DLA_PUBLIC_URL=https://{domain}
DLA_JWT_SECRET={tok(48)}
DLA_BOOTSTRAP_ADMIN_EMAIL=admin@dla.local
DLA_BOOTSTRAP_ADMIN_PASSWORD={tok(18)}
POSTGRES_USER=dla
POSTGRES_PASSWORD={tok(24)}
POSTGRES_DB=dla
MINIO_ROOT_USER=dla-s3
MINIO_ROOT_PASSWORD={tok(30)}
DLA_YOLO_WEIGHTS=yolov8_publaynet_seg.pt
DLA_DEVICE=auto
DLA_TORCH_VARIANT=cpu
DLA_WORKER_REPLICAS=1
""")
PYEOF
else
  sed -i.bak "s|^DLA_DOMAIN=.*|DLA_DOMAIN=$DOMAIN|; s|^DLA_PUBLIC_URL=.*|DLA_PUBLIC_URL=https://$DOMAIN|" "$ENV_FILE" && rm -f "$ENV_FILE.bak"
fi

log "Packaging release (code + production weights)"
REL="$(mktemp -d)/dla-release.tgz"
tar czf "$REL" --exclude=.git --exclude=.venv --exclude=node_modules --exclude=frontend/dist --exclude=./data \
  --exclude=./runs --exclude='samples/out_*' --exclude=models/weights/smoke --exclude=models/weights/finetune --exclude=.env --exclude='*.pyc' \
  --exclude=__pycache__ --exclude=.ruff_cache --exclude=.pytest_cache --exclude=.vultr-api-key \
  --exclude=deploy/vultr/.env.production --exclude=./notebooks \
  .
log "Uploading $(du -h "$REL" | cut -f1)"
scp -i "$KEY_FILE" -o StrictHostKeyChecking=accept-new -q "$REL" "root@$IP:/opt/dla-release.tgz"
scp -i "$KEY_FILE" -q "$ENV_FILE" "root@$IP:/opt/dla.env"
ssh_run "mkdir -p /opt/dla && tar xzf /opt/dla-release.tgz -C /opt/dla && install -m 600 /opt/dla.env /opt/dla/.env && rm -f /opt/dla.env && cd /opt/dla && bash deploy/vultr/provision.sh"

PASS=$(grep '^DLA_BOOTSTRAP_ADMIN_PASSWORD=' "$ENV_FILE" | cut -d= -f2-)
log "Done → https://$DOMAIN   (admin@dla.local / password in $ENV_FILE)"
[ -n "$PASS" ] && echo "Change the admin password after first login (Users API) if this file is shared."
