#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
level=${1:-8}
case "$level" in 6|8|10) ;; *) echo 'Укажи 6, 8 или 10'; exit 2 ;; esac
for cmd in terraform yc ssh ssh-keygen python3 curl; do
  command -v "$cmd" >/dev/null || { echo "Не установлен $cmd"; exit 1; }
done
mkdir -p .local
if [ ! -f .local/id ]; then
  ssh-keygen -q -t ed25519 -N '' -C hw4 -f .local/id
fi
export CLOUD_ID=${YC_CLOUD_ID:-$(yc config get cloud-id)}
export FOLDER_ID=${YC_FOLDER_ID:-$(yc config get folder-id)}
export CLIENT_IP=${CLIENT_IP:-$(curl -4fsS --max-time 10 https://api.ipify.org)}
export YC_TOKEN="$(yc iam create-token)"
python3 - "$level" <<'PY'
import os, sys, json, ipaddress, pathlib
ip = ipaddress.IPv4Address(os.environ["CLIENT_IP"].strip())
if not ip.is_global:
    sys.exit("Укажи внешний адрес клиента через CLIENT_IP")
v = dict(level=int(sys.argv[1]), client_ip=str(ip), cloud_id=os.environ["CLOUD_ID"],
         folder_id=os.environ["FOLDER_ID"], ssh_key=".local/id.pub")
if not v["cloud_id"] or not v["folder_id"]:
    sys.exit("Нужен профиль yc с облаком и каталогом")
p = pathlib.Path("terraform.tfvars.json")
if p.exists():
    old = json.loads(p.read_text())
    if any(v[k] != old[k] for k in ("cloud_id", "folder_id")):
        sys.exit("Изменился каталог. Сначала проверь состояние Terraform.")
p.write_text(json.dumps(v, indent=2))
print(v)
PY
python3 build.py
terraform init -input=false
terraform validate
terraform plan -input=false -out=.local/lab.tfplan
echo "Проверь план и остаток гранта перед запуском. Для применения выполни bash apply.sh."
