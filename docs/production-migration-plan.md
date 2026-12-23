# Production Migration Plan: Vault Dynamic PostgreSQL Credentials

## 1. Purpose

This document describes a proposed migration from static PostgreSQL credentials to short-lived, dynamically generated credentials issued by HashiCorp Vault.

The goal is to reduce the risk associated with long-lived database passwords, automate credential rotation, and ensure that application workloads recover safely when credentials are renewed or revoked.

This is a production migration proposal based on the Vault, PostgreSQL, and Nomad lab implementation. The production environment must be validated before rollout.

## 2. Current Problem

Applications commonly use static database usernames and passwords stored in environment files, configuration files, or deployment secrets.

This creates several risks:

- Credentials may remain valid for months or years.
- A leaked password can provide prolonged database access.
- Manual password rotation requires coordination between application and database teams.
- Applications may continue using old credentials after a password change.
- Static credentials are harder to audit and revoke consistently.

## 3. Proposed Architecture

The proposed architecture uses Vault to generate temporary PostgreSQL credentials for each application workload.

### Authentication and credential flow

1. Nomad starts an application allocation.
2. The workload receives a Nomad workload identity token.
3. Nomad uses the workload identity to authenticate with Vault.
4. Vault validates the token and maps it to an authorized Vault role.
5. The application requests credentials from the Vault PostgreSQL database secrets engine.
6. Vault creates a temporary PostgreSQL role with the required permissions.
7. Nomad renders the credentials into a protected file accessible to the application.
8. The application connects to PostgreSQL using the temporary credentials.
9. Vault renews the lease when supported and appropriate, or the application obtains replacement credentials before expiry.
10. When the lease is revoked or expires, Vault executes the configured database revocation statements.

### Components

| Component | Responsibility |
|---|---|
| Nomad | Runs application workloads and provides workload identity |
| Vault | Authenticates workloads and generates dynamic credentials |
| PostgreSQL | Stores application data and enforces database permissions |
| Nomad template | Renders credentials into a protected file |
| Application | Loads credentials, manages database connections, and handles rotation |

## 4. Nomad Job Specification Changes

The application job specification must be updated to use Vault workload identity instead of static database credentials.

### Required changes

- Configure the job with the appropriate Vault role.
- Remove static database passwords from job environment variables.
- Use a Vault template to retrieve dynamic database credentials.
- Store rendered credentials in a file with restrictive permissions.
- Configure template changes to notify the application.
- Configure task recovery so that a failed application can restart and receive newly rendered credentials.

### Illustrative Nomad configuration

The following is a conceptual example. The exact syntax and supported options must be checked against the deployed Nomad version.

```hcl
vault {
  role = "service-postgres"
}

template {
  destination = "secrets/db.env"
  perms       = "0600"

  change_mode   = "signal"
  change_signal = "SIGHUP"

  data = <<-TEMPLATE
    {{ with secret "database/creds/service-readonly" }}
    DB_USERNAME={{ .Data.username }}
    DB_PASSWORD={{ .Data.password }}
    {{ end }}
  TEMPLATE
}

restart {
  attempts         = 2
  interval         = "30m"
  delay            = "10s"
  mode             = "fail"
  render_templates = true
}
```

The Vault role must only permit the workload identity associated with the intended application to access the required database credential path.

The application must not receive broad Vault administrative permissions.

### Security requirements

- Do not store static database passwords in the job specification.
- Do not commit rendered credential files to Git.
- Restrict credential file permissions.
- Avoid logging usernames and passwords together with sensitive connection details.
- Use separate Vault roles for applications requiring different database permissions.
- Use TLS for Vault and PostgreSQL connections in production.
- Prefer workload identity over long-lived Vault tokens.

## 5. Database Connection Pool Configuration

Credential TTL and database connection lifetime must be configured together.

A credential lease expiring does not automatically close database connections that were already authenticated.

If an application keeps connections open indefinitely, it may continue using connections established with credentials that are no longer valid for new authentication.

### Example configuration

The following values are illustrative and must be adjusted according to application traffic and operational requirements.

| Setting | Example value |
|---|---:|
| Vault credential TTL | 60 minutes |
| Connection pool maximum lifetime | 45 minutes |
| Safety margin | 15 minutes |
| Connection validation timeout | 5 seconds |
| Database connection timeout | 5 seconds |

The connection pool maximum lifetime must be shorter than the credential TTL.

For example, if Vault issues credentials with a TTL of 60 minutes, connections should have a maximum lifetime of 45 minutes.

This provides time for connections to be retired and recreated before the credential lease expires.

### Application connection pool requirements

The application should:

1. Read the newly rendered credentials.
2. Validate the new credentials by establishing a database connection.
3. Create or reconfigure the connection pool using the new credentials.
4. Stop assigning new work to the old connection pool.
5. Allow existing transactions to finish within a defined timeout.
6. Close old connections and retire the old pool.
7. Use the new pool for subsequent database operations.

The application should also configure idle connection limits and connection validation.

Connection lifetime should include some random variation where supported. This helps prevent all connections from expiring simultaneously and creating a sudden load spike on PostgreSQL.

The exact configuration depends on the database driver and connection pool library. A setting called `maxLifetime` is not universally available or implemented identically across libraries.

## 6. Credential Rotation and Reload Strategy

Credential rotation must not interrupt normal application operations unnecessarily.

The recommended approach is to validate replacement credentials before activating them.

### Rotation procedure

1. Vault issues replacement credentials.
2. Nomad renders the updated credentials into the protected file.
3. Nomad sends the configured signal to the application.
4. The application detects the reload request.
5. The application reads the new credentials.
6. The application tests the new credentials against PostgreSQL.
7. If validation succeeds, the application activates the new credentials.
8. The application retires connections created with the previous credentials.
9. If validation fails, the application retains its last working configuration temporarily and reports the failure.

The application should never replace working credentials with unverified credentials.

### Failure handling

If the active database credentials are revoked and database authentication or queries fail repeatedly:

- The application should record the failure.
- It should use a bounded retry strategy.
- It should avoid an infinite loop with invalid credentials.
- If recovery through credential reload is unsuccessful, the application should exit with a non-zero status.
- Nomad should restart the task and re-render the required templates.
- The application should validate the newly rendered credentials before serving requests again.

The restart policy must be configured carefully to avoid continuous restart loops when Vault or PostgreSQL is unavailable.

## 7. Risks and Mitigations

### 7.1 Existing connections after credential expiry

**Risk:**

Expiring a PostgreSQL password does not necessarily terminate sessions that were authenticated earlier.

An application may continue using an existing connection even after the associated Vault credential lease has expired.

**Mitigation:**

- Configure connection pool maximum lifetime below the credential TTL.
- Retire old connections before the lease expires.
- Drain active transactions safely.
- Monitor connection age.
- Test credential expiry while the application is under load.

If immediate session termination is required, explicitly identify and terminate the affected PostgreSQL sessions through an approved administrative process.

### 7.2 Revocation does not guarantee immediate session termination

**Risk:**

Revoking a dynamic database role prevents future authentication according to the configured database operations, but existing sessions may remain active.

Database role dependencies or active connections may also affect role deletion.

**Mitigation:**

- Verify the Vault revocation statements.
- Test revocation against active sessions.
- Monitor `pg_stat_activity`.
- Define whether existing sessions must be terminated immediately or may drain.
- Ensure revocation procedures handle role dependencies safely.

### 7.3 Vault outage

**Risk:**

If Vault becomes unavailable, workloads may be unable to obtain replacement credentials.

**Mitigation:**

- Deploy Vault with production-grade availability and storage.
- Monitor Vault health and authentication failures.
- Configure appropriate retry and backoff behavior.
- Keep connection lifetimes and credential TTLs aligned.
- Define an incident procedure for Vault outages.

### 7.4 PostgreSQL outage

**Risk:**

The application may be unable to validate newly issued credentials while PostgreSQL is unavailable.

**Mitigation:**

- Use bounded retries with backoff.
- Avoid activating credentials that have not been validated.
- Configure Nomad restart limits.
- Monitor database availability separately from application health.

### 7.5 Connection pool exhaustion

**Risk:**

If all connections are retired simultaneously, the application may create a large number of new connections at once.

**Mitigation:**

- Use connection lifetime jitter where supported.
- Configure maximum pool size.
- Use gradual connection replacement.
- Monitor active and idle database connections.

### 7.6 Secret exposure

**Risk:**

Credentials may leak through logs, environment inspection, debugging output, or incorrectly permissioned files.

**Mitigation:**

- Use restrictive file permissions.
- Do not log credential values.
- Avoid including secrets in error messages.
- Restrict access to Nomad allocation directories.
- Use TLS for network communication.
- Rotate credentials immediately if exposure is suspected.

### 7.7 Incorrect Vault permissions

**Risk:**

An application may receive more database privileges than required.

**Mitigation:**

- Use separate Vault database roles for read-only and read-write workloads.
- Grant only the required PostgreSQL permissions.
- Bind Vault roles to specific workload identities.
- Test both permitted and denied database operations.

## 8. Production Rollout Plan

The migration should be performed gradually rather than changing every application at once.

### Phase 1: Preparation

- Identify applications using static PostgreSQL credentials.
- Record their database permissions and connection pool settings.
- Identify application owners and operational dependencies.
- Define credential TTL and rotation requirements.
- Create the required Vault database roles and policies.

### Phase 2: Integration

- Configure Nomad workload identity.
- Configure Vault authentication and role bindings.
- Configure the PostgreSQL database secrets engine.
- Update the Nomad job specification.
- Remove static credentials from the application configuration.
- Implement application credential reload and connection pool rotation.

### Phase 3: Testing

Test the following scenarios in a non-production environment:

- Initial credential issuance.
- Successful database authentication.
- Read-only and read-write permission enforcement.
- Credential renewal.
- Credential rotation without restarting the task.
- Credential revocation.
- Existing connections after credential expiry.
- Application recovery after invalid credentials.
- Vault unavailability.
- PostgreSQL unavailability.
- Application restart and recovery.

### Phase 4: Gradual Deployment

- Start with one low-risk application.
- Monitor authentication failures and connection pool behavior.
- Verify that old credentials are no longer being used.
- Expand migration to additional services after successful validation.
- Keep a rollback procedure available throughout the rollout.

### Phase 5: Completion

- Remove obsolete static credentials.
- Update operational documentation.
- Confirm monitoring and alerting.
- Review Vault policies and PostgreSQL privileges.
- Obtain application owner approval.

## 9. Monitoring and Observability

The following metrics and events should be monitored:

| Area | What to monitor |
|---|---|
| Vault | Authentication failures, lease issuance, renewal and revocation |
| Nomad | Allocation restarts, task failures and template rendering |
| PostgreSQL | Authentication failures, active sessions and connection count |
| Application | Database health, credential reload failures and pool replacement |
| Security | Unexpected access attempts and secret exposure indicators |

Alerts should be configured for:

- Repeated Vault authentication failures.
- Credential renewal or issuance failures.
- Repeated database authentication failures.
- Unexpected application restarts.
- Connection pool exhaustion.
- Database connections remaining open beyond the intended lifetime.

Logs should contain enough information to diagnose failures without exposing passwords or tokens.

## 10. Rollback Plan

If the migration causes application instability:

1. Stop further migration rollout.
2. Identify whether the issue is related to Vault, Nomad, PostgreSQL, or application connection handling.
3. Restore the last known working application deployment if necessary.
4. Use an approved emergency credential procedure only if required.
5. Restrict and audit any temporary static credential usage.
6. Resolve the underlying issue before attempting the migration again.
7. Rotate and remove temporary credentials after recovery.

Rollback credentials must be stored securely and must not be committed to source control.

## 11. Acceptance Criteria

The migration is considered successful when:

- Applications authenticate to Vault using workload identity.
- Static database passwords are removed from application job specifications.
- Vault issues short-lived PostgreSQL credentials.
- Database permissions follow the principle of least privilege.
- Credential updates are validated before activation.
- The application reloads credentials without unnecessary task restarts.
- Connection pools retire connections before credential expiry.
- Revoked credentials cannot authenticate new database sessions.
- Existing session behavior after revocation is understood and tested.
- Nomad can recover workloads after credential failures.
- Monitoring and operational documentation are available.

## 12. Lab Validation vs Production Requirements

The lab implementation demonstrated:

- Nomad workload identity authentication with Vault.
- Dynamic PostgreSQL credential generation.
- Separate read-only and read-write database access.
- Protected credential rendering through Nomad templates.
- Application credential reload using SIGHUP.
- Credential revocation failure detection.
- Application exit after repeated database failures.
- Nomad task recovery and successful activation of newly rendered credentials.

The production items in this document are design recommendations, not claims of completed production deployment.

Production adoption still requires environment-specific validation of:

- Vault high availability and storage.
- TLS and certificate management.
- PostgreSQL connection termination behavior.
- Application-specific connection pool configuration.
- Credential rotation under production traffic.
- Monitoring, alerting, and incident response.
- Backup and rollback procedures.

## 13. Conclusion

Vault dynamic database credentials reduce the risks associated with long-lived PostgreSQL passwords by providing short-lived credentials tied to workload identity.

However, issuing temporary credentials alone is not sufficient. Applications must also manage credential reloads, connection pool lifetimes, active sessions, and failure recovery correctly.

The recommended approach combines Vault dynamic credentials, Nomad workload identity, protected template rendering, connection pool rotation, and monitored workload recovery.

A gradual rollout with explicit testing and rollback procedures will reduce the operational risks of migrating production services.
