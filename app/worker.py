from datetime import datetime, timezone
import json
import os
import re
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from ymq import Queue

META = "http://169.254.169.254/computeMetadata/v1/instance/"


def metadata(path):
    req = Request(META + path, headers={"Metadata-Flavor": "Google"})
    with urlopen(req, timeout=4) as response:
        return response.read().decode().strip()


def auth():
    token = json.loads(metadata("service-accounts/default/token"))["access_token"]
    return {"Authorization": "Bearer " + token}


def credentials():
    url = "https://payload.lockbox.api.cloud.yandex.net/lockbox/v1/secrets/"
    req = Request(url + os.environ["SECRET_ID"] + "/payload", headers=auth())
    with urlopen(req, timeout=8) as response:
        return {x["key"]: x["textValue"] for x in json.load(response)["entries"]}


def store(path, data):
    url = f'https://storage.yandexcloud.net/{os.environ["BUCKET"]}/{path}.json'
    headers = {**auth(), "Content-Type": "application/json", "If-None-Match": "*"}
    try:
        with urlopen(Request(url, json.dumps(data).encode(), headers, method="PUT"),
                     timeout=12) as response:
            if response.status != 200:
                raise RuntimeError("Storage write failed")
    except HTTPError as exc:
        if exc.code != 412:
            raise
        # A previous delivery has already committed the object.
        with urlopen(Request(url, headers=auth()), timeout=8) as response:
            saved = json.load(response)
        if saved["task_id"] != data["task_id"] or saved.get("result") != data.get("result"):
            raise ValueError("Object conflict")


def now():
    return datetime.now(timezone.utc).isoformat()


def process(queue, worker_id, message):
    body, handle, attempt = message
    job = json.loads(body)
    task = job["task_id"]
    if not re.fullmatch("[0-9a-f]{32}", task):
        raise ValueError("Invalid id")
    record = dict(task_id=task, worker_id=worker_id, attempt=attempt,
                  value=job["value"], started=now())
    store(f"attempts/{task}/{attempt}-{worker_id}", record)
    print("start", record)
    time.sleep(job["seconds"])
    result = dict(record, result=job["value"] ** 2, finished=now())
    store("results/" + task, result)
    queue.delete(handle)
    print("ack", task)


if __name__ == "__main__":
    creds = credentials()
    queue = Queue(os.environ["QUEUE_URL"], creds["access"], creds["secret"])
    worker_id = metadata("id")
    while True:
        msg = queue.receive()
        if msg:
            process(queue, worker_id, msg)
