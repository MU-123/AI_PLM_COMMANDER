# PLM Worker CPU Saturation Runbook

## Signals
For INC0012356, inspect the incident-linked monitoring sample and worker log. Sustained CPU above 90% during the synthetic batch job indicates worker saturation.

## Safe remediation
Stop only the identified synthetic runaway workload, then verify worker health and user-facing service availability. Do not restart shared services based only on CPU load.
