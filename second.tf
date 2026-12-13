resource "yandex_vpc_subnet" "second" {
  count          = local.web
  name           = "${var.prefix}-second"
  zone           = "ru-central1-d"
  network_id     = yandex_vpc_network.lab.id
  v4_cidr_blocks = ["10.44.1.0/24"]
  route_table_id = local.jobs == 1 ? yandex_vpc_route_table.out[0].id : null
}
