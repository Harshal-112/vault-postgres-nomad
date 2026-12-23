
job "postgres-write-app" {
  datacenters = ["dc1"]
  type        = "service"

  group "database-service" {
    restart {
      attempts         = 2
      interval         = "30m"
      delay            = "10s"
      mode             = "fail"
      render_templates = true
    }

    task "python-service" {
      driver = "raw_exec"

      vault {
        role = "nomad-postgres-readwrite"
      }

      config {
        command = "/usr/bin/python3"
        args = [
          "-u",
          "/home/harshal/vault-postgres-nomad/app/db_service.py"
        ]
      }

      template {
        data = <<-EOF
          {{ with secret "database/creds/app-readwrite" }}
          DB_USERNAME={{ .Data.username }}
          DB_PASSWORD={{ .Data.password }}
          {{ end }}
        EOF

        destination = "secrets/db.env"
        perms       = "0600"

        change_mode   = "signal"
        change_signal = "SIGHUP"
      }

      resources {
        cpu    = 100
        memory = 128
      }
    }
  }
}
