# INC0012352 — SOP: BOM Import Failed

## Purpose
Standard procedure for diagnosing and correcting failed Bill of Material imports into ENOVIA.

## Procedure
1. Acknowledge the import failure alert and open the import job log.
2. Identify the offending row reported by the validator.
3. Compare the row value against the BOM import mapping configuration.
4. Correct the material reference in the source data or fix the mapping.
5. Re-validate the corrected row before rerunning.
6. Re-run the import and confirm the BOM loads completely.

## Time Targets
- Initial triage: 10 minutes
- Identify offending row: 20 minutes
- Data correction + mapping check: 30 minutes
- Import re-run complete: 1 hour

## Recurring Problem
If imports keep failing on the same material reference, the root cause is a mapping mismatch in the template. Update the mapping configuration so future rows resolve correctly.