locals {
  web_init = "#cloud-config\n${yamlencode({
    users = [local.admin]
    write_files = [
      { path = "/opt/hw4/web.py", content = file("${path.module}/app/web.py") },
      { path = "/etc/systemd/system/hw4.service", content = templatefile("${path.module}/unit.tftpl", {
        entry = "web", env = { FUNCTION_ID = try(yandex_function.api[0].id, "") }
      }) }
    ]
    runcmd = ["systemctl daemon-reload", "systemctl enable --now hw4"]
  })}"
  worker_init = local.jobs == 1 ? "#cloud-config\n${yamlencode({
    write_files = [
      { path = "/opt/hw4/worker.py", content = file("${path.module}/app/worker.py") },
      { path = "/opt/hw4/ymq.py", content = file("${path.module}/app/ymq.py") },
      { path = "/etc/systemd/system/hw4.service", content = templatefile("${path.module}/unit.tftpl", {
        entry = "worker", env = {
          QUEUE_URL = yandex_message_queue.tasks[0].id
          BUCKET    = yandex_storage_bucket.results[0].bucket
          SECRET_ID = yandex_lockbox_secret.creds["worker"].id
        }
      }) }
    ]
    runcmd = ["systemctl daemon-reload", "systemctl enable --now hw4"]
  })}" : ""
}
