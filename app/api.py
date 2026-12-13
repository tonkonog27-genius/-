import base64
import json
import os
import uuid
from ymq import Queue


def reply(status, **data):
    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(data)}


def handler(event, context):
    if event.get("httpMethod") != "POST":
        return reply(405, error="POST required")
    try:
        body = event["body"]
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body, validate=True)
        data = json.loads(body)
        value = data["value"]
        duration = data.get("seconds", 15)
        if type(value) is not int or abs(value) > 10**6:
            raise ValueError
        if type(duration) is not int or not 1 <= duration <= 100:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return reply(400, error="Expected integer value and seconds in [1,100]")
    task_id = uuid.uuid4().hex
    job = dict(task_id=task_id, value=value, seconds=duration)
    queue = Queue(os.environ["QUEUE_URL"], os.environ["ACCESS"], os.environ["SECRET"])
    if not queue.send(json.dumps(job)):
        return reply(502, error="Message ID missing")
    return reply(202, task_id=task_id)
