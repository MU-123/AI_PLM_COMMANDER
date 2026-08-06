# Runbook: ENOVIA Login Failure / Account Lockout

## Symptom
Users receive "Invalid credentials" or "Login failed" and are locked out of the
ENOVIA 3DEXPERIENCE platform. Authentication against SSO/IdP is rejected.

## Affected Components
- Authentication service (auth-service)
- SSO / IdP integration
- 3DEXPERIENCE user directory

## Steps to Resolve
1. Confirm whether the user account is locked.
   `enovia-ctl auth status --user <id>`
2. Reset the password and unlock the account.
   `enovia-ctl auth reset --user <id>`
3. Verify the SSO/IdP configuration for the user (attribute mapping).
4. Restart the authentication service if lockout is widespread.
   `systemctl restart auth-service`
5. Check the account lockout threshold policy and adjust if misconfigured.

## Escalation
If multiple users are locked out, treat as a service-wide auth issue and engage
the identity team.

## Preventions
- Review lockout policy thresholds.
- Enable self-service password reset.