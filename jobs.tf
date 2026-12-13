locals {
  roles = {
    provision = ["ymq.admin"]
    sender    = ["ymq.writer"]
    worker    = ["ymq.reader", "storage.uploader", "storage.viewer"]
    manager   = ["compute.editor", "vpc.user", "monitoring.viewer"]
    proxy     = []
  }
  grants = merge([for user, roles in local.roles : {
    for role in roles : "${user}-${role}" => { user = user, role = role }
  }]...)
}
resource "yandex_iam_service_account" "sa" {
  for_each = local.jobs == 1 ? toset(keys(local.roles)) : toset([])
  name     = "${var.prefix}-${each.key}"
}
resource "yandex_resourcemanager_folder_iam_member" "grant" {
  for_each  = local.jobs == 1 ? local.grants : {}
  folder_id = var.folder_id
  role      = each.value.role
  member    = "serviceAccount:${yandex_iam_service_account.sa[each.value.user].id}"
}
resource "yandex_iam_service_account_iam_member" "attach" {
  count              = local.jobs
  service_account_id = yandex_iam_service_account.sa["worker"].id
  role               = "iam.serviceAccounts.user"
  member             = "serviceAccount:${yandex_iam_service_account.sa["manager"].id}"
}
resource "yandex_iam_service_account_static_access_key" "key" {
  for_each           = local.jobs == 1 ? toset(["provision", "sender", "worker"]) : toset([])
  service_account_id = yandex_iam_service_account.sa[each.key].id
  depends_on         = [yandex_resourcemanager_folder_iam_member.grant]
}
resource "yandex_message_queue" "tasks" {
  count                      = local.jobs
  name                       = "${var.prefix}-tasks"
  access_key                 = yandex_iam_service_account_static_access_key.key["provision"].access_key
  secret_key                 = yandex_iam_service_account_static_access_key.key["provision"].secret_key
  visibility_timeout_seconds = 150
  receive_wait_time_seconds  = 10
  message_retention_seconds  = 86400
}
resource "yandex_storage_bucket" "results" {
  folder_id     = var.folder_id
  count         = local.jobs
  bucket        = "${var.prefix}-results-${var.folder_id}"
  force_destroy = true
  anonymous_access_flags {
    read        = false
    list        = false
    config_read = false
  }
}
resource "yandex_lockbox_secret" "creds" {
  for_each = local.jobs == 1 ? toset(["sender", "worker"]) : toset([])
  name     = "${var.prefix}-${each.key}-ymq"
}
resource "yandex_lockbox_secret_version" "creds" {
  for_each  = yandex_lockbox_secret.creds
  secret_id = each.value.id
  entries {
    key        = "access"
    text_value = yandex_iam_service_account_static_access_key.key[each.key].access_key
  }
  entries {
    key        = "secret"
    text_value = yandex_iam_service_account_static_access_key.key[each.key].secret_key
  }
}
resource "yandex_lockbox_secret_iam_member" "read" {
  for_each  = yandex_lockbox_secret.creds
  secret_id = each.value.id
  role      = "lockbox.payloadViewer"
  member    = "serviceAccount:${yandex_iam_service_account.sa[each.key].id}"
}
resource "yandex_function" "api" {
  count              = local.jobs
  name               = "${var.prefix}-submit"
  runtime            = "python312"
  entrypoint         = "api.handler"
  memory             = 128
  execution_timeout  = 20
  service_account_id = yandex_iam_service_account.sa["sender"].id
  user_hash          = filesha256("${path.module}/api.zip")
  content { zip_filename = "${path.module}/api.zip" }
  environment = { QUEUE_URL = yandex_message_queue.tasks[0].id }
  dynamic "secrets" {
    for_each = toset(["access", "secret"])
    content {
      id                   = yandex_lockbox_secret.creds["sender"].id
      version_id           = yandex_lockbox_secret_version.creds["sender"].id
      key                  = secrets.value
      environment_variable = upper(secrets.value)
    }
  }
  depends_on = [yandex_lockbox_secret_iam_member.read]
}
resource "yandex_function_iam_member" "invoke" {
  count       = local.jobs
  function_id = yandex_function.api[0].id
  role        = "serverless.functions.invoker"
  member      = "serviceAccount:${yandex_iam_service_account.sa["proxy"].id}"
}
resource "yandex_vpc_security_group" "worker" {
  count      = local.jobs
  name       = "${var.prefix}-worker"
  network_id = yandex_vpc_network.lab.id
  egress {
    protocol       = "TCP"
    port           = 443
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
}
resource "yandex_compute_instance_group" "workers" {
  count              = local.jobs
  name               = "${var.prefix}-workers"
  folder_id          = var.folder_id
  service_account_id = yandex_iam_service_account.sa["manager"].id
  depends_on         = [yandex_iam_service_account_iam_member.attach, yandex_lockbox_secret_iam_member.read, yandex_lockbox_secret_version.creds]
  instance_template {
    name               = "${var.prefix}-worker-{instance.short_id}"
    platform_id        = "standard-v3"
    service_account_id = yandex_iam_service_account.sa["worker"].id
    resources {
      cores         = 2
      memory        = 2
      core_fraction = 20
    }
    scheduling_policy { preemptible = true }
    boot_disk {
      initialize_params {
        image_id = data.yandex_compute_image.ubuntu.id
        size     = 10
        type     = "network-hdd"
      }
    }
    network_interface {
      network_id         = yandex_vpc_network.lab.id
      subnet_ids         = [yandex_vpc_subnet.second[0].id]
      security_group_ids = [yandex_vpc_security_group.worker[0].id]
      nat                = false
    }
    metadata = { user-data = local.worker_init }
  }
  allocation_policy { zones = ["ru-central1-d"] }
  deploy_policy {
    max_unavailable = 1
    max_expansion   = 0
    max_creating    = 2
    max_deleting    = 2
  }
  scale_policy {
    auto_scale {
      auto_scale_type        = "REGIONAL"
      initial_size           = 1
      min_zone_size          = 1
      max_size               = 3
      measurement_duration   = 60
      warmup_duration        = 60
      stabilization_duration = 180
      custom_rule {
        rule_type   = "WORKLOAD"
        metric_type = "GAUGE"
        service     = "message-queue"
        folder_id   = var.folder_id
        metric_name = "queue.messages.stored_count"
        labels      = { queue = reverse(split("/", yandex_message_queue.tasks[0].id))[1] }
        target      = 15
      }
    }
  }
}
output "reader_secret_id" {
  value = try(yandex_lockbox_secret.creds["worker"].id, null)
}
