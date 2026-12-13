"""Yandex Message Queue Query API. No external dependencies on VM startup."""
from datetime import datetime, timezone
from hashlib import sha256
import hmac
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

HOST = "message-queue.api.cloud.yandex.net"


def signed_request(access, secret, params, now):
    body = urlencode(params).encode()
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    date = stamp[:8]
    scope = f"{date}/ru-central1/sqs/aws4_request"
    mime = "application/x-www-form-urlencoded"
    names = "content-type;host;x-amz-date"
    headers = f"content-type:{mime}\nhost:{HOST}\nx-amz-date:{stamp}\n"
    canonical = f"POST\n/\n\n{headers}\n{names}\n{sha256(body).hexdigest()}"
    to_sign = f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{sha256(canonical.encode()).hexdigest()}"
    key = ("AWS4" + secret).encode()
    for part in scope.split("/"):
        key = hmac.digest(key, part.encode(), "sha256")
    signature = hmac.digest(key, to_sign.encode(), "sha256").hex()
    auth = (f"AWS4-HMAC-SHA256 Credential={access}/{scope}, "
            f"SignedHeaders={names}, Signature={signature}")
    return Request(f"https://{HOST}/", body, {
        "Content-Type": mime, "X-Amz-Date": stamp, "Authorization": auth
    })


class Queue:
    def __init__(self, url, access, secret):
        self.url = url
        self.access = access
        self.secret = secret

    def call(self, action, **args):
        params = dict(Action=action, Version="2012-11-05", QueueUrl=self.url, **args)
        req = signed_request(self.access, self.secret, params, datetime.now(timezone.utc))
        with urlopen(req, timeout=25 if action == "ReceiveMessage" else 10) as response:
            xml = ET.fromstring(response.read())
        for node in xml.iter():
            node.tag = node.tag.split("}")[-1]
        if xml.tag != action + "Response":
            raise ValueError(f"Unexpected queue response to {action}")
        return xml

    def send(self, body):
        return self.call("SendMessage", MessageBody=body).findtext(".//MessageId")

    def receive(self):
        xml = self.call("ReceiveMessage", WaitTimeSeconds=10, MaxNumberOfMessages=1,
                        **{"AttributeName.1": "All"})
        msg = xml.find(".//Message")
        if msg is None:
            return None
        attrs = attributes(msg)
        return (msg.findtext("Body"), msg.findtext("ReceiptHandle"),
                int(attrs.get("ApproximateReceiveCount", 1)))

    def delete(self, handle):
        self.call("DeleteMessage", ReceiptHandle=handle)

    def depth(self):
        attrs = attributes(self.call("GetQueueAttributes", **{"AttributeName.1": "All"}))
        return int(attrs["ApproximateNumberOfMessages"]), int(attrs["ApproximateNumberOfMessagesNotVisible"])


def attributes(xml):
    return {x.findtext("Name"): x.findtext("Value") for x in xml.findall(".//Attribute")}
