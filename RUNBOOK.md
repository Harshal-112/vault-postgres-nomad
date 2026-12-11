## Dynamic Credential Revocation Test

**Objective:** Verify that Vault can revoke dynamically generated PostgreSQL credentials.

**Procedure:**
1. Generate credentials using `database/creds/app-readonly`.
2. Connect to PostgreSQL using the generated username and password.
3. Verify that SELECT succeeds and INSERT is denied.
4. Revoke the complete lease ID using `vault lease revoke`.
5. Query `pg_roles` to verify that the generated role no longer exists.
6. Attempt a new PostgreSQL connection using the revoked username.
7. Run `vault lease lookup` on the revoked lease ID.

**Expected results:**
- PostgreSQL role lookup returns zero rows.
- New authentication fails because the role does not exist.
- Vault lease lookup returns an invalid lease error.

**Result:** PASS. Dynamic credential issuance, read-only access enforcement, and lease revocation verified.
