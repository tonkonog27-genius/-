resource "yandex_vpc_security_group" "lb" {
  count      = local.web
  name       = "${var.prefix}-lb"
  network_id = yandex_vpc_network.lab.id
  ingress {
    protocol       = "TCP"
    port           = 80
    v4_cidr_blocks = local.client
  }
  ingress {
    protocol          = "TCP"
    port              = 30080
    predefined_target = "loadbalancer_healthchecks"
  }
  egress {
    protocol       = "TCP"
    port           = 8080
    v4_cidr_blocks = [local.cidr, "10.44.1.0/24"]
  }
}
resource "yandex_vpc_security_group" "web" {
  count      = local.web
  name       = "${var.prefix}-web"
  network_id = yandex_vpc_network.lab.id
  ingress {
    protocol          = "TCP"
    port              = 8080
    security_group_id = yandex_vpc_security_group.lb[0].id
  }
  ingress {
    protocol          = "TCP"
    port              = 22
    security_group_id = yandex_vpc_security_group.probe.id
  }
  egress {
    protocol       = "TCP"
    port           = 443
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
}
resource "yandex_compute_instance" "web" {
  count              = 2 * local.web
  name               = "${var.prefix}-web-${count.index + 1}"
  zone               = count.index == 0 ? var.zone : "ru-central1-d"
  hostname           = "${var.prefix}-web-${count.index + 1}"
  platform_id        = "standard-v3"
  service_account_id = local.jobs == 1 ? yandex_iam_service_account.sa["proxy"].id : null
  resources {
    cores         = 2
    memory        = 2
    core_fraction = 20
  }
  boot_disk {
    initialize_params {
      image_id = data.yandex_compute_image.ubuntu.id
      size     = 10
      type     = "network-ssd"
    }
  }
  network_interface {
    subnet_id          = count.index == 0 ? yandex_vpc_subnet.lab.id : yandex_vpc_subnet.second[0].id
    nat                = false
    security_group_ids = [yandex_vpc_security_group.web[0].id]
  }
  metadata = { user-data = local.web_init }
  lifecycle {
    replace_triggered_by = [terraform_data.web_config]
  }
}
resource "terraform_data" "web_config" {
  input = sha256(local.web_init)
}
resource "yandex_alb_target_group" "web" {
  count = local.web
  name  = "${var.prefix}-targets"
  dynamic "target" {
    for_each = yandex_compute_instance.web
    content {
      subnet_id  = target.value.network_interface[0].subnet_id
      ip_address = target.value.network_interface[0].ip_address
    }
  }
}
resource "yandex_alb_backend_group" "web" {
  count = local.web
  name  = "${var.prefix}-backends"
  http_backend {
    name             = "web"
    port             = 8080
    weight           = 1
    target_group_ids = [yandex_alb_target_group.web[0].id]
    load_balancing_config {
      panic_threshold = 0
    }
    healthcheck {
      interval            = "3s"
      timeout             = "2s"
      healthy_threshold   = 2
      unhealthy_threshold = 2
      http_healthcheck { path = "/health" }
    }
  }
}
resource "yandex_alb_http_router" "router" {
  count = local.web
  name  = "${var.prefix}-router"
}
resource "yandex_alb_virtual_host" "host" {
  count          = local.web
  name           = "${var.prefix}-host"
  http_router_id = yandex_alb_http_router.router[0].id
  route {
    name = "all"
    http_route {
      http_route_action {
        backend_group_id = yandex_alb_backend_group.web[0].id
        timeout          = "30s"
      }
    }
  }
}
resource "yandex_alb_load_balancer" "front" {
  count              = local.web
  name               = "${var.prefix}-alb"
  network_id         = yandex_vpc_network.lab.id
  security_group_ids = [yandex_vpc_security_group.lb[0].id]
  allocation_policy {
    location {
      zone_id   = var.zone
      subnet_id = yandex_vpc_subnet.lab.id
    }
  }
  listener {
    name = "http"
    endpoint {
      address {
        external_ipv4_address {}
      }
      ports = [80]
    }
    http {
      handler {
        http_router_id = yandex_alb_http_router.router[0].id
      }
    }
  }
  depends_on = [yandex_alb_virtual_host.host]
}
