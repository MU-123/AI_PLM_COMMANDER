# ENOVIA Login Failure - Runbook

## Symptom
The user navigates to the ENOVIA login screen, enters their credentials, and is met with an
"Invalid credentials" message. The account then becomes locked after several bad attempts, so the
user can no longer sign in even with the correct password. No ENOVIA functionality is reachable
until the lockout is lifted.

## Affected Components
- Authentication service that validates ENOVIA sign-in requests
- Identity provider configuration used for the user's session
- The locked user account held in the directory service

## Steps to Resolve
1. Reset the user password and unlock the account in the directory service:
   `Set-ADAccountPassword -Identity "user_principal_name" -Reset`
   `Unlock-ADAccount -Identity "user_principal_name"`
2. Verify the SSO/IdP configuration for the user:
   `Get-AzureADUser -ObjectId "user_principal_name" | Select-Object -ExpandProperty AssignedLicenses`
3. Restart the authentication service if the lockout is not lifted cleanly:
   `Restart-Service -Name "EnoviaAuthService"`

## Escalation
If the account is still blocked after a password reset and IdP review, escalate to the identity
management team. Provide the failed sign-in timestamps from the auth service logs.

## Preventons
Enable self-service password reset, adjust the failed-attempt threshold to a higher count, and add
the ENOVIA login page to the monitored list so repeated invalid-sign-in bursts trigger an alert.