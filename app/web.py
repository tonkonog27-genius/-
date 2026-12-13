from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import socket
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

META = "http://169.254.169.254/computeMetadata/v1/instance/"


def forward(body):
    req = Request(META + "service-accounts/default/token", headers={"Metadata-Flavor": "Google"})
    with urlopen(req, timeout=3) as response:
        token = json.load(response)["access_token"]
    req = Request("https://functions.yandexcloud.net/" + os.environ["FUNCTION_ID"],
                  data=body, headers={"Authorization": "Bearer " + token,
                                      "Content-Type": "application/json"})
    with urlopen(req, timeout=23) as response:
        return response.status, response.read()


class Web(BaseHTTPRequestHandler):
    def reply(self, status, body, mime="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, b"ok\n")
        elif self.path == "/":
            name = socket.gethostname().split(".")[0]
            self.reply(200, f"Hello from {name}\n".encode())
        else:
            self.reply(404, b"Not found")

    def do_POST(self):
        if self.path != "/tasks" or not os.getenv("FUNCTION_ID"):
            return self.reply(404, b"Not found")
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            if not 0 < size <= 1024:
                return self.reply(413, b"Invalid size")
            status, body = forward(self.rfile.read(size))
        except HTTPError as exc:
            status, body = exc.code, b'{"error":"function request failed"}'
        except (ValueError, URLError, TimeoutError, KeyError):
            status, body = 502, b'{"error":"upstream unavailable"}'
        self.reply(status, body, "application/json")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Web).serve_forever()
