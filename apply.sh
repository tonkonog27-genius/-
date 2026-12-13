#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
export YC_TOKEN="$(yc iam create-token)"
terraform apply .local/lab.tfplan
terraform output -json lab >.local/lab.json
