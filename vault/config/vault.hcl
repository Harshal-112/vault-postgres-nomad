
ui = true

disable_mlock = true

api_addr = "http://vault-learning:8200"
cluster_addr = "http://vault-learning:8201"

storage "raft" {
  path    = "/vault/data"
  node_id = "vault-lab-1"
}

listener "tcp" {
  address         = "0.0.0.0:8200"
  cluster_address = "0.0.0.0:8201"

  tls_disable = true
}
