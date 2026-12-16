# PLM Application Service Outage Runbook

## Signals
For INC0012357, correlate the incident-specific service health log with monitoring availability. A failed health check and zero availability indicate a shared service outage.

## Safe response
Collect service and upstream dependency diagnostics. Escalate to PLM Operations when the service remains unavailable; do not mark the incident resolved without a passing verification.
