# Vault + PostgreSQL + Nomad: Dynamic Database Credentials

A lab implementation demonstrating how HashiCorp Vault can issue
short-lived PostgreSQL credentials to Nomad workloads using workload
identity and template-based secret delivery.

The objective is to remove long-lived database passwords from
application configuration and make credential issuance, renewal,
revocation, and recovery manageable through Vault and Nomad.

## Architecture

```text
                  Nomad workload
                        |
                        | Workload identity JWT
                        v
                 Vault JWT auth
                        |
                        v
                Vault database engine
                        |
                 Dynamic credentials
                        |
                        v
                 Nomad template
                        |
                 secrets/db.env
                        |
                        v
                 Python application
                        |
               PostgreSQL connection
                        |
                        v
                    PostgreSQL
```

### Main components

- **HashiCorp Vault:** Validates workload identity and generates
  temporary PostgreSQL credentials.
- **Nomad:** Runs the application, provides workload identity,
  retrieves Vault secrets, and renders templates.
- **PostgreSQL:** Provides separate read-only and read-write database
  permissions.
- **Python application:** Loads credentials, verifies database
  connectivity, handles SIGHUP, and exits after repeated database
  failures so Nomad can recover the task.

## Features

- Nomad workload identity using JWT authentication.
- Vault PostgreSQL database secrets engine.
- Dynamically generated read-only and read-write database users.
- Automatic database credential lease renewal.
- Template-based credential delivery.
- File permissions restricted to the task.
- SIGHUP-based credential reload.
- Candidate credential verification before activation.
- Database health checks using actual PostgreSQL queries.
- Automatic task restart after repeated database failures.
- Template re-rendering during task restarts.
- Credential revocation and recovery demonstration.

## Repository structure

```text
.
├── app/
│   ├── db_service.py
│   ├── Dockerfile
│   └── requirements.txt
├── backups/
├── docs/
│   └── production-migration-plan.md
├── nomad/
│   ├── config/
│   │   └── agent.hcl
│   └── jobs/
│       ├── postgres-app.nomad.hcl
│       ├── postgres-write-app.nomad.hcl
│       └── postgres-identity-smoke.nomad.hcl
├── scripts/
│   └── setup-lab.sh
├── vault/
│   ├── config/
│   │   └── vault.hcl
│   └── policies/
├── compose.yaml
├── RUNBOOK.md
└── README.md
```

Local Vault data, environment files, and backups are excluded from Git.

## Prerequisites

- Ubuntu or Ubuntu under WSL2.
- Docker Engine.
- Docker Compose.
- HashiCorp Vault CLI available inside the Vault container.
- HashiCorp Nomad installed on the host.
- PostgreSQL client (`psql`) installed on the Nomad host.
- A configured `.env` file containing the Compose environment
  variables required by `compose.yaml`.

The lab uses these local endpoints:

| Component | Host endpoint |
|---|---|
| PostgreSQL | `127.0.0.1:5434` |
| Vault | `127.0.0.1:8200` |
| Nomad HTTP API/UI | `127.0.0.1:4646` |

## Setup

### 1. Start Docker infrastructure

Run:

```bash
./scripts/setup-lab.sh
```

This creates the external Docker network if necessary, starts the
PostgreSQL and Vault containers, and waits for PostgreSQL health.

It does not initialize or unseal Vault, or start Nomad.

### 2. Check and unseal Vault

```bash
docker exec -e VAULT_ADDR=http://127.0.0.1:8200 \
  vault-learning vault status
```

If Vault is sealed, enter three separate unseal key shares:

```bash
docker exec -it -e VAULT_ADDR=http://127.0.0.1:8200 \
  vault-learning vault operator unseal
```

Do not commit or share unseal keys or the Vault root token.

### 3. Start Nomad

Start the development agent in a separate terminal:

```bash
sudo nomad agent -dev -config=nomad/config/agent.hcl
```

Keep the terminal running.

If Nomad ACL state has reset after restarting the development
agent, bootstrap a new management token and keep it private.

Check workload identity integration:

```bash
nomad setup vault -check
```

### 4. Deploy the workloads

In another terminal:

```bash
nomad job run nomad/jobs/postgres-identity-smoke.nomad.hcl

nomad job run nomad/jobs/postgres-app.nomad.hcl

nomad job run nomad/jobs/postgres-write-app.nomad.hcl
```

The Vault JWT authentication mount, roles, policies, database
secrets engine, database configuration, and dynamic roles must be
configured before these jobs can retrieve credentials.

See [RUNBOOK.md](RUNBOOK.md) for operational procedures.

## Credential lifecycle

1. Nomad creates a workload identity JWT for a task.
2. Vault validates the JWT against its configured JWKS endpoint.
3. The Vault database secrets engine creates a temporary PostgreSQL
   login with the permissions associated with the requested role.
4. Nomad retrieves the credentials through a template.
5. The template renders the credentials into the task's protected
   `secrets/db.env` file.
6. The Python application verifies the credentials and connects.
7. Vault renews renewable leases according to their TTL and renewal
   policy.
8. When credentials are revoked or become unusable, the application
   detects database failures.
9. After three consecutive failures, the application exits with
   status 1.
10. Nomad restarts the task and re-renders its Vault templates.
11. The application verifies the newly rendered credentials.

## Recovery configuration

Both application jobs use this restart policy:

```hcl
restart {
  attempts         = 2
  interval         = "30m"
  delay            = "10s"
  mode             = "fail"
  render_templates = true
}
```

The `render_templates` option is important because the restarted task
must receive a fresh rendering of its Vault template.

The read-only workload was tested by revoking its active database
lease. The same allocation restarted, received fresh credentials,
and returned to healthy database checks without manually replacing
the allocation.

The read-write workload has the same recovery configuration.

## Verification

Check application jobs:

```bash
nomad job status postgres-app
nomad job status postgres-write-app
```

Check the relevant allocation:

```bash
nomad alloc status <allocation-id>
```

View task logs:

```bash
nomad alloc logs -f <allocation-id>
```

Successful startup should include:

```text
Testing candidate database credentials...
New credentials verified and activated.
Database health check: healthy.
```

After a successful automatic recovery, the expected evidence is:
- A failed database health check.
- Three consecutive failures.
- Application exit with status 1.
- Nomad task restart.
- Fresh credentials rendered.
- Successful credential verification.
- Healthy database checks.

## Important lab limitations

This is a development lab, not a production deployment.

- Nomad runs in development mode.
- Nomad ACL state is not persistent across development agent restarts.
- Vault uses Shamir unseal keys and requires manual unsealing after
  a restart.
- The application currently uses `raw_exec` and the host
  PostgreSQL client.
- Local WSL network addresses can change.
- Nomad HTTP access is configured for the lab environment and must
  be restricted and protected before production use.
- The Docker Compose and Vault storage configuration is intended
  for this lab.

See `docs/production-migration-plan.md` for the proposed production
design.

## Security

Never commit:

- `.env` files.
- Vault unseal keys.
- Vault root tokens.
- Nomad management tokens.
- Database passwords.
- Vault persistent data.
- Infrastructure or database backup archives.

The `secrets/` directory rendered inside a Nomad allocation is
intentionally protected and should not be exposed in logs or
documentation.

## Documentation

- [Operational Runbook](RUNBOOK.md)
- [Production Migration Plan](docs/production-migration-plan.md)
