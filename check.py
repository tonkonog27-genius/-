"""Проверки сети и балансировщика. Запускать после apply.sh."""
import json
from pathlib import Path
import subprocess
import time
from datetime import datetime, timezone, timedelta
from urllib.request import urlopen


def stamp():
    return datetime.now(timezone(timedelta(hours=3))).isoformat(timespec="seconds")


def log(message):
    line = f"{stamp()}  {message}"
    print(line, flush=True)
    with Path("evidence/checks.txt").open("a") as out:
        print(line, file=out)


def ssh(host, command):
    proc = subprocess.run(["ssh", "-F", ".local/ssh", host, command],
                          text=True, capture_output=True, timeout=60)
    log(f"ssh {host} '{command}'\n{proc.stdout.strip()}\n{proc.stderr.strip()}")
    proc.check_returncode()
    return proc.stdout


def requests(address, count):
    results = set()
    for _ in range(count):
        with urlopen(f"http://{address}/", timeout=6) as response:
            reply = response.read().decode().strip()
        log(f"GET http://{address}/ → {reply}")
        results.add(reply)
    return results


def check(lab):
    Path("evidence").mkdir(exist_ok=True)
    hosts = {"probe": lab["probe"]}
    for index, vm in enumerate(lab["web"], 1):
        hosts[f"web{index}"] = vm["internal"]
    config = """Host *
    User ubuntu
    IdentityFile .local/id
    IdentitiesOnly yes
    BatchMode yes
    ConnectTimeout 8
    UserKnownHostsFile .local/known_hosts
    StrictHostKeyChecking accept-new
Host web*
    ProxyJump probe
"""
    for host, ip in hosts.items():
        config += f"Host {host}\n    HostName {ip}\n"
    Path(".local/ssh").write_text(config)
    log(f"Сеть {lab['network']}, подсеть {lab['subnet_id']} {lab['subnet']}, "
        f"ВМ {lab['probe_id']} внутри {lab['internal']}, снаружи {lab['probe']}")
    if lab["internal"] not in ssh("probe", "hostname && ip -brief address"):
        raise RuntimeError("IP не совпадает с Terraform")
    log("SSH OK")
    if lab["level"] < 8:
        return
    for vm in lab["web"]:
        log(vm)
        if vm["nat"]:
            raise RuntimeError("Есть прямой публичный IP")
    for host in ("web1", "web2"):
        ssh(host, "hostname && systemctl is-active hw4 && curl -fsS http://127.0.0.1:8080/health")
    names = ["Hello from " + vm["name"] for vm in lab["web"]]
    if requests(lab["lb"], 14) != set(names):
        raise RuntimeError("Нужны ответы обоих серверов")
    log("BALANCE OK")
    for vm in lab["web"]:
        cmd = ("curl --noproxy '*' -sS -v --connect-timeout 4 --max-time 6 "
               f"http://{vm['internal']}:8080/; code=$?; echo curl=$code; test $code -eq 28")
        ssh("probe", cmd)
    log("ISOLATION OK")
    try:
        ssh("web1", "sudo systemctl stop hw4 && systemctl show hw4 -p ActiveState")
        time.sleep(20)
        if requests(lab["lb"], 12) != {names[1]}:
            raise RuntimeError("Балансировщик не исключил первую ВМ")
        log("FAILOVER OK")
    finally:
        ssh("web1", "sudo systemctl start hw4 && systemctl is-active hw4")
    time.sleep(15)
    if requests(lab["lb"], 12) != set(names):
        raise RuntimeError("ВМ не вернулась в балансировку")
    log("RECOVERY OK")


if __name__ == "__main__":
    check(json.loads(Path(".local/lab.json").read_text()))
