# Runbook: BOM Import Failed

## Symptom
Bill of Material (BOM) spreadsheet imports to ENOVIA fail with "BOM import
failed: invalid material reference in row N". Sporadic, typically product-
family specific.

## Affected Components
- BOM import service (import-service)
- BOM import template / mapping configuration
- Material master data

## Steps to Resolve
1. Open the import log and identify the failing row(s).
2. Correct the offending data (e.g., unknown material code) in the source file.
3. Verify the BOM import mapping configuration matches the spreadsheet columns.
4. Re-run the import after the data correction.

## Escalation
If the mapping itself is wrong, engage the PLM data team.

## Preventions
- Add validation rules for material references in the template.
- Publish the current material master list to template owners.