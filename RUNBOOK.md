# Operational Runbook

## 1. Scope

This runbook covers the local Vault, PostgreSQL, and Nomad lab.

It includes startup, deployment, health checks, credential revocation,
automatic task recovery, and troubleshooting.

Do not use these development-mode procedures as a production
operational standard.

## 2. Safety rules

- Never commit `.env`, Vault data, unseal keys, root tokens,
  Nomad management tokens, or database passwords.
- Never print generated database passwords into terminal logs
  that will be shared.
- Do not run `docker-compose down -v`.
- Do not delete `vault/data` or the PostgreSQL named volume.
- Do not start a second Nomad agent while one is already running.
- Do not revoke a lease until its allocation ownership has been
  correlated using timestamps.
- Do not expose the allocation's `secrets/` directory.

## 3. Start the lab

From the repository root:

```bash
./scripts/setup-lab.sh
```

The script starts PostgreSQL and Vault and waits for PostgreSQL
health.

Check container status:

```bash
docker-compose ps
```

Check PostgreSQL:

```bash
docker inspect --format '{{.State.Health.Status}}' vault-lab-postgres
```

## 4. Unseal Vault

Check Vault status:

```bash
docker exec -e VAULT_ADDR=http://127.0.0.1:8200 \
  vault-learning vault status
```

If sealed, enter three different unseal key shares:

```bash
docker exec -it -e VAULT_ADDR=http://127.0.0.1:8200 \
  vault-learning vault operator unseal
```

Repeat the command for each required key share.

Never paste unseal keys or the Vault root token into a shared
terminal transcript.

For Vault CLI operations, open a shell:

```bash
docker exec -it -e VAULT_ADDR=http://127.0.0.1:8200 \
  vault-learning sh
```

Authenticate without echoing the token:

```sh
read -s -p "Vault token: " VAULT_TOKEN
echo
export VAULT_TOKEN
```

## 5. Start Nomad

Check whether a Nomad agent is already running before starting one:

```bash
pgrep -af 'nomad agent'
```

If no agent is running, start it:

```bash
sudo nomad agent -dev -config=nomad/config/agent.hcl
```

Keep this terminal open.

The development agent runs in the foreground. Do not start a second
agent on the same ports.

Check the cluster:

```bash
nomad node status
nomad setup vault -check
```

### Nomad ACL token

Development-mode ACL state is in memory. After a development agent
restart, a previously issued token may no longer work.

If required, bootstrap ACL again:

```bash
unset NOMAD_TOKEN
nomad acl bootstrap
```

Keep the resulting management token private. Set it in the current
shell without saving it in a script or repository file:

```bash
read -s -p "Nomad management token: " NOMAD_TOKEN
echo
export NOMAD_TOKEN
```

## 6. Deploy jobs

Deploy the identity smoke test:

```bash
nomad job run nomad/jobs/postgres-identity-smoke.nomad.hcl
```

Deploy the read-only application:

```bash
nomad job run nomad/jobs/postgres-app.nomad.hcl
```

Deploy the read-write application:

```bash
nomad job run nomad/jobs/postgres-write-app.nomad.hcl
```

Check status:

```bash
nomad job status postgres-identity-smoke
nomad job status postgres-app
nomad job status postgres-write-app
```

## 7. Monitor applications

Find allocation IDs:

```bash
nomad job status postgres-app
nomad job status postgres-write-app
```

Follow logs:

```bash
nomad alloc logs -f <allocation-id>
```

Check allocation and restart count:

```bash
nomad alloc status <allocation-id>
```

A healthy application should show:

```text
New credentials verified and activated.
Database health check: healthy.
```

The application checks PostgreSQL using `SELECT 1`.

## 8. Credential permissions

The database has separate access groups for read-only and read-write
applications.

Expected behavior:

| Operation | Read-only | Read-write |
|---|---|---|
| SELECT | Allowed | Allowed |
| INSERT | Denied | Allowed |
| UPDATE | Denied | Allowed |
| DELETE | Denied | Allowed |

Use a disposable test record and a transaction with rollback when
testing write permissions.

Do not put generated credentials in SQL command history or shared
logs.

## 9. Automatic lease renewal

Vault database credentials are issued as renewable leases.

To list active read-only credential leases from the Vault shell:

```sh
vault list sys/leases/lookup/database/creds/app-readonly
```

Inspect lease metadata:

```sh
vault lease lookup database/creds/app-readonly/<lease-id>
```

Relevant fields:

- `issue_time`: when Vault issued the lease.
- `last_renewal`: most recent successful renewal.
- `expire_time`: current lease expiry.
- `renewable`: whether the lease can be renewed.
- `ttl`: remaining lease lifetime.

Lease renewal was observed for the read-only, read-write, and
identity smoke workloads during lab testing.

Do not assume every lease belongs to the same allocation. Correlate
lease issue times with allocation and task startup times.

## 10. Credential revocation and automatic recovery test

### Objective

Verify that revoking an application's active PostgreSQL credential
causes the application to detect authentication failure and Nomad
to recover the same allocation using freshly rendered credentials.

### Before testing

1. Confirm both application jobs are healthy.
2. Identify the current read-only allocation:

   ```bash
   nomad job status postgres-app
   ```

3. Record the allocation ID and task start time:

   ```bash
   nomad alloc status <read-only-allocation-id>
   ```

4. In the Vault shell, list read-only leases:

   ```sh
   vault list sys/leases/lookup/database/creds/app-readonly
   ```

5. Inspect candidate lease metadata:

   ```sh
   vault lease lookup database/creds/app-readonly/<lease-id>
   ```

6. Match `issue_time` to the current allocation's startup time.
   If ownership is ambiguous, do not revoke the lease.

### Perform revocation

Start following the current allocation's logs:

```bash
nomad alloc logs -f <read-only-allocation-id>
```

In the Vault shell, revoke only the confirmed lease:

```sh
vault lease revoke database/creds/app-readonly/<lease-id>
```

### Expected application behavior

The application should report repeated database failures:

```text
Database health check failed.
Consecutive failures: 1/3
Database health check failed.
Consecutive failures: 2/3
Database health check failed.
Consecutive failures: 3/3
```

It should then exit:

```text
Maximum consecutive database failures reached.
Exiting so Nomad can recover the workload.
```

Nomad should restart the task and re-render the Vault template.

The new process should report:

```text
Database service starting.
Testing candidate database credentials...
New credentials verified and activated.
Database health check: healthy.
```

### Verify recovery

Check the original allocation ID:

```bash
nomad alloc status <read-only-allocation-id>
```

Check that:

- The client status is `running`.
- The task is `running`.
- The task restart count increased.
- The allocation ID is unchanged.
- The application loaded and verified fresh credentials.
- Database health checks are healthy.

The lab successfully demonstrated this behavior on the read-only
workload: the same allocation restarted and recovered after its
active database lease was revoked, without manually replacing the
allocation.

Both application jobs use the same restart and template-rendering
configuration. The read-write configuration was deployed and its
task restarted with the final Python code.

## 11. Recovery configuration

Both application job groups use:

```hcl
restart {
  attempts         = 2
  interval         = "30m"
  delay            = "10s"
  mode             = "fail"
  render_templates = true
}
```

Application behavior:

- Candidate credentials are tested before activation.
- Failed candidate credentials are retried.
- Previously active credentials are retained while candidates
  are being checked.
- Three consecutive active database health-check failures cause
  the application process to exit with status 1.
- Nomad restarts the task and re-renders the Vault template.
- The new process verifies the newly rendered credentials.

If the local restart budget is exhausted, the task group can fail
and the service job's rescheduling policy can take over.

## 12. SIGHUP reload

The application supports SIGHUP for template changes.

To test the handler without revoking credentials:

```bash
nomad alloc signal -s SIGHUP <allocation-id> python-service
```

Expected log messages:

```text
SIGHUP received. Credential reload requested.
Credentials unchanged.
Database health check: healthy.
```

This confirms signal handling. It is not a replacement for the
separate revocation-and-recovery test.

## 13. Troubleshooting

### Vault CLI uses HTTPS unexpectedly

Set the address explicitly:

```bash
docker exec -it -e VAULT_ADDR=http://127.0.0.1:8200 \
  vault-learning sh
```

### PostgreSQL is not healthy

```bash
docker logs --tail 100 vault-lab-postgres
docker inspect vault-lab-postgres
```

### Vault is sealed

Check status and enter the required unseal key shares.

### Nomad port is already in use

Do not start another agent. Inspect the existing process:

```bash
pgrep -af 'nomad agent'
```

### Nomad returns ACL permission errors

Check whether the development agent was restarted. Its in-memory
ACL state may have reset. Bootstrap ACL again if necessary.

### Vault JWT authentication fails

Check whether the Nomad WSL address used by the Vault JWKS URL
has changed.

Verify that the JWKS endpoint configured in Vault is reachable
from the Vault container.

### Application cannot connect to PostgreSQL

Check:

- PostgreSQL container health.
- Host port `5434`.
- Database role validity.
- Database role permissions.
- Application logs.

### `nomad alloc fs` returns 404 for `secrets/db.env`

The `secrets/` directory is protected by Nomad. A filesystem API
404 for this path does not by itself indicate template failure.

Use application logs and task status for verification instead.

## 14. Data preservation

The PostgreSQL database uses a named Docker volume.

Vault integrated storage is mounted at:

```text
./vault/data
```

Do not delete either data location as part of normal troubleshooting.

Never use:

```bash
docker-compose down -v
docker volume prune
```

These commands can destroy persistent lab data.

## 15. Lab completion evidence

The following behaviors have been demonstrated:

- Vault dynamic PostgreSQL credential issuance.
- Read-only database permission enforcement.
- Read-write database operations.
- Nomad workload identity authentication.
- Nomad template-based credential delivery.
- Automatic lease renewal.
- SIGHUP handling.
- Credential revocation.
- Database authentication failure after revocation.
- Automatic task restart.
- Template re-rendering during restart.
- Same-allocation recovery using newly issued credentials.
