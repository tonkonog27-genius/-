"""Два независимых опыта: python3 demo.py load и python3 demo.py failure."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from check import stamp
sys.path.insert(0, "app")
from ymq import Queue


def event(*args):
    line = " ".join(str(x) for x in (stamp(), *args))
    print(line, flush=True)
    with (directory / "events.txt").open("a") as out:
        print(line, file=out)


def cloud(url, data=None):
    body = None if data is None else json.dumps(data).encode()
    req = Request(url, body, {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urlopen(req, timeout=20) as response:
        return json.load(response)


def tick():
    vms = cloud(group + "/instances").get("instances", [])
    active = [v for v in vms if v["status"] == "RUNNING_ACTUAL"]
    ready, inflight = queue.depth()
    with (directory / "metrics.csv").open("a", newline="") as out:
        csv.writer(out).writerow([stamp(), ready, inflight, len(active), len(vms)])
    event(f"В очереди {ready}, в работе {inflight}, ВМ {len(active)}/{len(vms)}",
          [(vm.get("instanceId", "-"), vm["status"]) for vm in vms])
    return active, len(vms), ready + inflight


def send(value, seconds):
    req = Request("http://" + lab["lb"] + "/tasks",
                  json.dumps(dict(value=value, seconds=seconds)).encode(),
                  {"Content-Type": "application/json"})
    with urlopen(req, timeout=32) as response:
        if response.status != 202:
            raise RuntimeError(f"HTTP {response.status}")
        task = json.load(response)["task_id"]
    event(req.full_url, 202, task, value, seconds)
    return task


def fetch(key):
    try:
        return cloud(f"https://storage.yandexcloud.net/{lab['bucket']}/{key}.json")
    except HTTPError as exc:
        if exc.code != 404:
            raise
        return None


def wait_results(jobs, lost=None):
    peak, results = 1, {}
    limit = time.monotonic() + 1800
    while time.monotonic() < limit:
        active, total, depth = tick()
        peak = max(peak, len(active))
        if depth <= 3:
            for task in jobs.keys() - results.keys():
                result = fetch("results/" + task)
                if result:
                    if result["task_id"] != task or result["result"] != jobs[task] ** 2:
                        raise ValueError(f"Некорректный результат {task}")
                    results[task] = result
                    event("Результат", json.dumps(result))
            (directory / "results.json").write_text(json.dumps(results, indent=2))
        if len(results) == len(jobs) and depth == 0 and len(active) == total == 1:
            ids = {x["worker_id"] for x in results.values()}
            if lost:
                if lost in ids or active[0]["instanceId"] == lost:
                    raise RuntimeError("Замена обработчика не подтверждена")
                event("Повторная доставка подтверждена", lost, "→", sorted(ids))
            elif peak < 2 or len(ids) < 2:
                raise RuntimeError("Не зафиксированы рост группы и работа двух разных ВМ")
            event("Проверка пройдена. Максимум ВМ", peak, "Обработчики", sorted(ids))
            return
        time.sleep(12)
    raise TimeoutError("Не все условия выполнены за 30 минут. Проверь группу, очередь и расходы.")


def experiment(mode):
    active, total, depth = tick()
    if depth or len(active) != 1 or total != 1:
        raise RuntimeError("Сначала нужна одна ВМ и пустая очередь")
    if mode == "load":
        jobs = {send(i, 20): i for i in range(1, 49)}
        return wait_results(jobs)
    vm = active[0]
    old = vm["instanceId"]
    print(f"Опыт удалит одну worker-ВМ {old} с автоматической заменой.")
    if input("Введи DELETE для продолжения: ") != "DELETE":
        return
    task = send(37, 100)
    for _ in range(30):
        first = fetch(f"attempts/{task}/1-{old}")
        if first:
            event("Первая попытка", first)
            if fetch("results/" + task) is not None:
                raise RuntimeError("Задача уже завершена")
            op = cloud(group + ":deleteInstances", {"managedInstanceIds": [vm["id"]],
                                                    "createAnother": True})
            event("Замена ВМ", old, "операция", op["id"])
            return wait_results({task: 37}, old)
        time.sleep(2)
    raise RuntimeError("Нет записи о начале обработки. Удаление отменено.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["load", "failure"])
    args = parser.parse_args()
    lab = json.loads(Path(".local/lab.json").read_text())
    if not lab["group"]:
        sys.exit("Для опыта нужен level=10")
    directory = Path("evidence") / (args.mode + "-" + time.strftime("%Y%m%d-%H%M%S"))
    directory.mkdir(parents=True)
    (directory / "metrics.csv").write_text("time_msk,ready,inflight,running,total\n")
    group = "https://compute.api.cloud.yandex.net/compute/v1/instanceGroups/" + lab["group"]
    token = subprocess.check_output(["yc", "iam", "create-token"], text=True).strip()
    sid = subprocess.check_output(["terraform", "output", "-raw", "reader_secret_id"], text=True).strip()
    payload = cloud("https://payload.lockbox.api.cloud.yandex.net/lockbox/v1/secrets/" + sid + "/payload")
    keys = {x["key"]: x["textValue"] for x in payload["entries"]}
    queue = Queue(lab["queue"], keys["access"], keys["secret"])
    experiment(args.mode)
