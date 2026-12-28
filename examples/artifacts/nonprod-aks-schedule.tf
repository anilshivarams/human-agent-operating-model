# Synthetic example: off-hours scale-down for a non-production AKS user node pool.
resource "azurerm_kubernetes_cluster_node_pool" "user" {
  name                  = "user"
  kubernetes_cluster_id = var.nonprod_cluster_id
  vm_size               = "Standard_D4s_v5"
  auto_scaling_enabled  = true
  min_count             = 1
  max_count             = 4
  tags = {
    environment = "nonprod"
    schedule    = "weekdays-0700-2000-utc"
    cost_center = "platform"
  }
}
