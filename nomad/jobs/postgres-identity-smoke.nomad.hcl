job "postgres-identity-smoke" {
  datacenters = ["dc1"]
  type        = "service"

  group "database-access" {
    task "credential-check" {
      driver = "raw_exec"

      vault {
        role = "nomad-postgres-smoke"
      }

      config {
        command = "/bin/sh"
        args = [
          "-c",
          "test -s secrets/db.env && echo 'SUCCESS: database credentials rendered' && sleep 3600"
        ]
      }

      template {
        data = <<-EOF
          {{ with secret "database/creds/app-readonly" }}
          DB_USERNAME={{ .Data.username }}
          DB_PASSWORD={{ .Data.password }}
          {{ end }}
        EOF

        destination = "secrets/db.env"
        perms       = "0600"
        change_mode = "noop"
      }

      resources {
        cpu    = 100
        memory = 64
      }
    }
  }
}
