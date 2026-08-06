# ENOVIA Login Failure - SOP

## Purpose
Standard operating procedure for restoring ENOVIA sign-in when a user receives "Invalid credentials"
and their account becomes locked out of the platform.

## Procedure
- Confirm the affected account and note the lockout timestamp from the auth service log.
- Reset the password and clear the lock flag on the user record in the directory service.
- Review the SSO/IdP mapping for the user to ensure the identity provider is still authoritative.
- Restart the authentication service if the account remains blocked after the reset.
- Ask the user to sign in with the new credentials and confirm the session is established.

## Time Targets
- Account unlocked and password reset: within 15 minutes of the report.
- SSO/IdP verification: within 30 minutes.
- Full sign-in restoration target: under 1 hour from ticket creation.

## Recurring Problem
Repeated lockouts occur when the IdP mapping drifts out of sync after directory migrations. Recommend
scheduling an account-mapping audit, tightening the lockout policy to allow more retries, and verifying
the IdP configuration for every user during onboarding.