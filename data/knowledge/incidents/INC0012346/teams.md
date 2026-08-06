# ENOVIA Login Failure - Teams Transcript

- **Elena:** The user keeps getting "Invalid credentials" and now the account is locked on the ENOVIA login page.
- **Omar:** That points at the auth service rejecting the stored credential hash, not a network problem.
- **Wei:** Before resetting anything, pull the failed sign-in timestamps so we know how the lockout started.
- **Elena:** Logs show the user is hitting the wrong IdP mapping. I am going to reset the password and unlock the account.
- **Wei:** After that, verify the SSO/IdP configuration references the right directory server.
- **Omar:** If the lockout does not clear, restart the authentication service and have them retry.
- **Elena:** The user is in now. Password reset plus the corrected IdP mapping cleared the block.