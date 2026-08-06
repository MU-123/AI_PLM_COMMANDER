# ENOVIA Login Failure - Engineer Notes

## Investigation Notes
- 10:03 a user reported "Invalid credentials" on the ENOVIA login screen after several attempts.
- 10:05 the auth service log showed a lockout flag set on the account due to repeated failed authentication.
- 10:08 the IdP mapping for the user pointed to a decommissioned directory server, so valid passwords were rejected.
- 10:11 the password was reset and the lock flag cleared on the account record.
- 10:14 the SSO/IdP configuration was corrected to reference the current directory authority.
- 10:18 the user signed in successfully and the auth service remained stable.

## Known Fixes
- `Set-ADAccountPassword -Identity "user_principal_name" -Reset` — resets the password so the stale hash no longer blocks the user.
- `Unlock-ADAccount -Identity "user_principal_name"` — clears the lockout flag so the account accepts a fresh sign-in.
- `Restart-Service -Name "EnoviaAuthService"` — re-initializes the authentication service if the lock persists after the reset.