# Production Migration Plan

## 1. Purpose

This document describes how to move the Vault, PostgreSQL, and
Nomad dynamic-credential lab into a production environment.

The lab demonstrates the core credential lifecycle. Production
adoption requires additional availability, security, networking,
observability, and operational controls.

## 2. Current lab baseline

The lab currently demonstrates:

- Vault PostgreSQL database secrets engine.
- Dynamic read-only and read-write database roles.
- Nomad workload identity using JWT authentication.
- Vault JWT authentication and policy-based authorization.
- Nomad template delivery of database credentials.
- Renewable Vault credential leases.
- Application-side credential verification and health checks.
- Credential revocation.
- Automatic Nomad task restart and template re-rendering.
- Recovery of the same allocation following a revoked credential.

The current environment uses a Nomad development agent, local
Docker containers, WSL networking, Shamir unsealing, and a
`raw_exec` application task.

These are lab choices, not production recommendations.

## 3. Target production architecture

The intended production flow is:

1. A Nomad workload starts with a workload identity.
2. Nomad provides a signed JWT to the workload's Vault integration.
3. Vault validates the JWT using a trusted Nomad JWKS endpoint.
4. Vault authorizes the workload using a narrowly scoped role
   and policy.
5. Vault's database secrets engine creates a temporary PostgreSQL
   login.
6. Nomad renders the credentials into the task's protected
   secrets directory.
7. The application verifies the credentials before activation.
8. Vault renews renewable leases according to policy.
9. On revocation or persistent database failure, the application
   exits and Nomad restarts or reschedules the workload.
10. The replacement task receives newly rendered credentials.

## 4. Nomad production changes

Replace development mode with a production Nomad deployment.

Required work:

- Deploy a supported Nomad server cluster with quorum.
- Configure persistent server state and backups.
- Configure production ACLs and least-privilege tokens.
- Enable TLS for Nomad API, RPC, and gossip communications.
- Restrict the HTTP API to trusted networks.
- Use stable client node identities.
- Configure appropriate service restart and rescheduling policies.
- Monitor allocation health and repeated task failures.
- Use controlled deployment strategies and rollback procedures.

Do not expose Nomad HTTP endpoints publicly.

## 5. Vault production changes

Deploy Vault in a highly available configuration.

Required work:

- Use an appropriate HA storage backend, such as integrated
  Raft storage with a supported topology.
- Configure automated unsealing using an approved KMS or HSM.
- Enable and enforce TLS.
- Restrict administrative access.
- Use separate authentication roles and policies for each workload.
- Keep root-token use limited to initial administration and
  emergency recovery.
- Configure audit logging and protect audit log storage.
- Back up and regularly test Vault recovery procedures.
- Monitor seal state, storage health, token usage, and lease errors.

The Nomad JWT authentication configuration must use a stable,
trusted JWKS endpoint and validated issuer and audience claims.

The lab's WSL address must not be reused as a production endpoint.

## 6. PostgreSQL production changes

Use a production PostgreSQL service with network and storage
availability appropriate to the application.

Required work:

- Enable TLS and verify the PostgreSQL server certificate.
- Restrict database network access to authorized workloads.
- Use dedicated Vault database administration credentials.
- Limit the Vault database manager's privileges to the operations
  required for dynamic user creation, grants, revocation, and cleanup.
- Keep application database permissions least-privileged.
- Separate read-only and read-write roles.
- Review schema and sequence permissions.
- Monitor connection counts, authentication failures, and
  expired or orphaned roles.
- Define database backup and recovery objectives.

Use verified TLS settings in the Vault database connection
configuration. Do not use the lab's `sslmode=disable` setting
in production.

## 7. Application changes

The current lab uses `raw_exec`, the host PostgreSQL client,
and a local host path.

For production:

- Package the application as a versioned, immutable container.
- Run it as a non-root user.
- Use a supported PostgreSQL client library or a deliberately
  managed database client.
- Keep credentials out of image layers and environment logs.
- Read the Nomad-rendered credential file using restricted
  filesystem permissions.
- Verify candidate credentials before replacing active ones.
- Handle SIGHUP and graceful termination correctly.
- Use bounded connection and query timeouts.
- Apply retry limits and backoff to avoid rapid failure loops.
- Emit structured logs without passwords or tokens.
- Expose application health and readiness metrics.

The current Python implementation uses the `psql` executable.
The container dependency list and database client implementation
should be aligned during production packaging.

## 8. Credential lifecycle and policy

Define a credential policy for each workload.

Decisions required:

- Default lease TTL.
- Maximum lease TTL.
- Renewal behavior.
- Credential rotation expectations.
- Revocation behavior.
- Database account naming and cleanup.
- Maximum concurrent database connections.
- Emergency revocation procedures.

Use separate Vault policies and database roles for read-only and
read-write workloads.

Workloads should never receive broader access than their actual
database requirements.

## 9. Network and secret delivery

Production networking must allow only required communication:

- Nomad clients to Nomad servers.
- Nomad workload identity integration to Vault.
- Vault to the Nomad JWKS endpoint.
- Vault to PostgreSQL.
- Authorized application workloads to PostgreSQL.
- Monitoring and audit systems to their required endpoints.

Do not depend on ephemeral workstation or container IP addresses.

Use stable service discovery, certificates, and controlled
network routes.

Ensure rendered secret files are accessible only to the intended
task identity. Prevent secrets from entering logs, diagnostics,
support bundles, or container images.

## 10. Deployment strategy

A proposed rollout sequence:

### Phase 1: Platform readiness

- Deploy production Nomad and Vault.
- Configure TLS, ACLs, audit devices, storage, and backup.
- Configure JWT authentication.
- Validate network reachability.

### Phase 2: Database integration

- Configure the Vault PostgreSQL secrets engine.
- Create a dedicated database manager account.
- Create narrowly scoped dynamic database roles.
- Validate issuance, renewal, revocation, and role cleanup.

### Phase 3: Workload integration

- Package the application.
- Configure Nomad workload identity.
- Configure Vault policies and template delivery.
- Deploy a non-critical canary workload.
- Validate database access and credential reload.

### Phase 4: Failure testing

Test the following in a non-production environment:

- Vault temporarily unavailable.
- PostgreSQL temporarily unavailable.
- Credential expiry.
- Explicit lease revocation.
- Application task restart.
- Allocation rescheduling.
- Nomad client restart.
- Vault failover.
- Database failover.
- Recovery after network interruption.

Confirm that failures do not create uncontrolled restart loops
or expose stale credentials.

### Phase 5: Gradual rollout

- Enable dynamic credentials for a small workload group.
- Observe lease renewals and database connections.
- Expand gradually after operational sign-off.
- Keep a rollback procedure available throughout the rollout.

## 11. Rollback strategy

A rollback must not depend on silently restoring long-lived
credentials as the permanent solution.

Before migration:

- Preserve the existing application's deployment definition.
- Document current database permissions and connection settings.
- Establish a tested emergency access process.
- Define how existing and newly generated database roles
  will be revoked or cleaned up.

If the dynamic credential path fails:

1. Stop further workload rollout.
2. Inspect Vault, Nomad, network, and PostgreSQL health.
3. Identify whether failure is authentication, authorization,
   rendering, connectivity, or database permission related.
4. Restore the previous workload deployment if necessary.
5. Use an approved emergency credential process only for
   controlled continuity.
6. Rotate and revoke any temporary emergency credentials
   after recovery.
7. Record the incident and corrective actions.

## 12. Monitoring and operational acceptance

Production monitoring should include:

- Vault seal and cluster health.
- Vault database plugin health.
- JWT authentication failures.
- Lease renewal and revocation errors.
- Credential issuance rate.
- Nomad task restart and reschedule counts.
- Application database health.
- PostgreSQL authentication failures.
- Database connection saturation.
- Audit log delivery and storage health.

Production acceptance requires:

- Successful workload identity validation.
- Least-privilege database permissions.
- Successful dynamic credential issuance.
- Successful lease renewal.
- Successful explicit revocation.
- Automatic recovery without manual credential replacement.
- Tested failover and rollback.
- Verified backup restoration.
- Security and operational review.

## 13. Lab-to-production gaps

| Area | Lab implementation | Production requirement |
|---|---|---|
| Nomad | Development agent | HA cluster |
| Vault | Local Raft and Shamir unseal | HA, automated unseal |
| Transport | Local HTTP | TLS and certificate validation |
| Workload execution | `raw_exec` | Immutable container workload |
| Networking | WSL and Docker network | Stable segmented network |
| ACL | Development bootstrap | Managed least-privilege identities |
| Monitoring | CLI logs and manual checks | Central monitoring and alerting |
| Recovery | Demonstrated task restart | Failure-tested operational procedure |
| Backups | Local lab storage | Protected, tested backup and restore |

## 14. Conclusion

The lab establishes a working pattern for issuing temporary
PostgreSQL credentials to Nomad workloads through Vault.

Production adoption should proceed only after the platform,
security, availability, monitoring, and recovery requirements
described in this plan are implemented and tested.
