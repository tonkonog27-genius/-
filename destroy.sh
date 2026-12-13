#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
echo 'Будут удалены ресурсы этого проекта, включая результаты в бакете. Сохрани доказательства заранее.'
export YC_TOKEN="$(yc iam create-token)"
terraform destroy
