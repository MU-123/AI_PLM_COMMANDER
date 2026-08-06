# INC0012352 — BOM Import Failed

## Symptom
Bill of Material import to ENOVIA fails. The import job aborts with a validation error before any items are created.

## Affected Components
- ENOVIA BOM import service
- Import template / mapping configuration
- Source Microsoft Excel BOM workbook
- Material reference master data

## Steps to Resolve
1. Review the import job log to identify the offending row:
   `bom_import log --latest`
2. Locate the bad material reference:
   `enovia item validate --field material_reference`
3. Inspect the mapping configuration:
   `enovia bom mapping get --name default_import`
4. Cross-check the offending row in the source data:
   `Get-Content bom_import.xlsx` (inspect Material column)
5. Correct the material reference or mapping in the source data.
6. Re-validate the corrected entry: `enovia item validate --row 87`
7. Re-run the import:
   `enovia bom-import run --input bom_import.xlsx`

## Escalation
Escalate to the ENOVIA data steward if the material master is missing values, and to the CAD/PDM team if the mapping configuration is outdated.

## Prevention
- Add data validation rules to block unknown material references at import time.
- Reconcile the BOM template mapping against ENOVIA master data before each import.