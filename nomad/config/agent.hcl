addresses {
  http = "127.0.0.1 172.21.0.1"
  rpc  = "127.0.0.1"
  serf = "127.0.0.1"
}

vault {
  enabled = true
  address = "http://127.0.0.1:8200"
  jwt_auth_backend_path = "jwt-nomad"

  default_identity {
    aud = ["vault.io"]
    ttl = "1h"
  }
}
