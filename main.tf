variable "level" {
  type    = number
  default = 8
  validation {
    condition     = contains([6, 8, 10], var.level)
    error_message = "Выбери 6, 8 или 10."
  }
}
variable "cloud_id" { type = string }
variable "folder_id" { type = string }
variable "zone" {
  type    = string
  default = "ru-central1-a"
}
variable "client_ip" {
  type = string
  validation {
    condition     = can(cidrnetmask("${var.client_ip}/32"))
    error_message = "Нужен IPv4 клиента без маски."
  }
}
variable "ssh_key" { type = string }
variable "prefix" {
  type    = string
  default = "hw4"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,14}[a-z0-9]$", var.prefix))
    error_message = "Префикс должен состоять из 3–16 латинских букв в нижнем регистре, цифр и дефисов."
  }
}
provider "yandex" {
  cloud_id  = var.cloud_id
  folder_id = var.folder_id
  zone      = var.zone
}
locals {
  web    = var.level >= 8 ? 1 : 0
  jobs   = var.level == 10 ? 1 : 0
  cidr   = "10.44.0.0/24"
  client = [var.cloud_shell ? "185.206.167.0/24" : "${var.client_ip}/32"]
  admin  = { name = "ubuntu", sudo = "ALL=(ALL) NOPASSWD:ALL", shell = "/bin/bash", ssh_authorized_keys = [trimspace(file(pathexpand(var.ssh_key)))] }
  login  = "#cloud-config\n${yamlencode({ users = [local.admin] })}"
}
data "yandex_compute_image" "ubuntu" {
  family = "ubuntu-2404-lts"
}
resource "yandex_vpc_network" "lab" { name = "${var.prefix}-net" }
resource "yandex_vpc_gateway" "nat" {
  count = local.jobs
  name  = "${var.prefix}-nat"
  shared_egress_gateway {}
}
resource "yandex_vpc_route_table" "out" {
  count      = local.jobs
  name       = "${var.prefix}-out"
  network_id = yandex_vpc_network.lab.id
  static_route {
    destination_prefix = "0.0.0.0/0"
    gateway_id         = yandex_vpc_gateway.nat[0].id
  }
}
resource "yandex_vpc_subnet" "lab" {
  name           = "${var.prefix}-subnet"
  zone           = var.zone
  network_id     = yandex_vpc_network.lab.id
  v4_cidr_blocks = [local.cidr]
  route_table_id = local.jobs == 1 ? yandex_vpc_route_table.out[0].id : null
}
resource "yandex_vpc_security_group" "probe" {
  name       = "${var.prefix}-probe"
  network_id = yandex_vpc_network.lab.id
  ingress {
    protocol       = "TCP"
    port           = 22
    v4_cidr_blocks = local.client
  }
  egress {
    protocol       = "ANY"
    v4_cidr_blocks = [local.cidr, "10.44.1.0/24"]
  }
}
resource "yandex_compute_instance" "probe" {
  name        = "${var.prefix}-probe"
  hostname    = "${var.prefix}-probe"
  platform_id = "standard-v3"
  resources {
    cores         = 2
    memory        = 2
    core_fraction = 20
  }
  boot_disk {
    initialize_params {
      image_id = data.yandex_compute_image.ubuntu.id
      size     = 15
      type     = "network-hdd"
    }
  }
  network_interface {
    subnet_id          = yandex_vpc_subnet.lab.id
    nat                = true
    security_group_ids = [yandex_vpc_security_group.probe.id]
  }
  metadata = { user-data = local.login }
}
output "lab" {
  value = {
    subnet    = local.cidr
    network   = yandex_vpc_network.lab.id
    subnet_id = yandex_vpc_subnet.lab.id
    probe_id  = yandex_compute_instance.probe.id
    probe     = yandex_compute_instance.probe.network_interface[0].nat_ip_address
    internal  = yandex_compute_instance.probe.network_interface[0].ip_address
    web       = [for vm in yandex_compute_instance.web : { id = vm.id, name = vm.name, internal = vm.network_interface[0].ip_address, nat = vm.network_interface[0].nat }]
    lb        = try(yandex_alb_load_balancer.front[0].listener[0].endpoint[0].address[0].external_ipv4_address[0].address, null)
    group     = try(yandex_compute_instance_group.workers[0].id, null)
    queue     = try(yandex_message_queue.tasks[0].id, null)
    bucket    = try(yandex_storage_bucket.results[0].bucket, null)
    folder    = var.folder_id
    level     = var.level
  }
}

variable "cloud_shell" {
  type    = bool
  default = false
}
