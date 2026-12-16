# MarketFlow pilot S3 data manifest

This manifest records synthetic fixtures found in the workspace. It includes headers, counts, and SHA-256 checksums only; it does not repeat record contents. Upload references under immutable versioned keys. Do not copy the complete local `storage/` tree.

## Canonical upload candidates

| Kind | Partner scope | Workspace source | Rows | SHA-256 | S3 destination |
| --- | --- | --- | ---: | --- | --- |
| CASS postal lookup | Global/demo | `storage/reference/cass/v2_cass-expanded.csv` | 22 | `0483d5da0d8348a448075a00542739b9d9e774b43377818d87c5cc184e643bf0` | `reference/cass/v2_cass-expanded.csv` |
| NCOA mover lookup | Global/demo | `storage/reference/ncoa_movers.csv` | 2 | `f620f16c5f3fa8f6974801a2b3d5ca3d765c1f034d9484bdd3776434cd11bacc` | `reference/ncoa/v1/ncoa_movers.csv` |
| Member holdings | AXIS | `test-data/AXIS_MEMBER_POPULATION.csv` | 8 | `fb886d4a91f96e9b2c8970a5ec6190b7e941d5c1b75cf7bfd919849f59f2ebb9` | `reference/AXIS/member-holdings/v1/records.csv` |
| Member holdings | ICICI | `sample-data/ICICI_MEMBER_HOLDINGS_TEST.csv` | 12 | `837dccd87b9cad6bd11c628e00817efd94702c86d110e23880acd4436021def5` | `reference/ICICI/member-holdings/v1/records.csv` |
| Client JIT suppression | AXIS | `test-data/AXIS_CLIENT_JIT_SUPPRESSION_20261214.csv` | 1 | `8ca93c58ae7634332ca70468f9f74a1b85ebcac0f20cbc5c2fa9dfebfdcace35` | `reference/AXIS/client-suppression/jit/v1/records.csv` |
| SD addresses | AXIS | `test-data/AXIS_SD_FILE_TEST_20261214.csv` | 2 | `a5587ce8ef772d807366056055609e4399f94007fbcd1fbfba2807ca46c45769` | `reference/AXIS/sd-records/v1/records.csv` |
| SD addresses | ICICI | `test-data/ICICI_SD_FILE_RECORDS_TEST.csv` | 5 | `ce48e83a9a34c4058279d1a869132504b84b9596ff9da2de2db8476dec74c05a` | `reference/ICICI/sd-records/v1/records.csv` |
| Intake prospect file | ICICI | `test-data/ICICI_PROSPECTS_20261215.csv` | 10 | `fbfcd1ba606cab4b37c922b25778377556a9e55f300b9728ed198deea1850da0` | `landing/ICICI/ICICI_PROSPECTS_20261215.csv` |
| Intake prospect file | AXIS | `test-data/AXIS_PROSPECTS_20261214.csv` | 16 | `eb3ca303a3c112b91270d71a3fa4e2ef8806db014b1dd1ba37be0ce00669b918` | `landing/AXIS/AXIS_PROSPECTS_20261214.csv` |
| Demo-only deceased suppression (synthetic) | Global/demo | `test-data/DEMO_ONLY_DECEASED_SUPPRESSION.csv` | 50 | — | `reference/global/deceased/demo-only/DEMO_ONLY_DECEASED_SUPPRESSION.csv` |
| Demo-only policyholders (synthetic) | Global/demo | `test-data/DEMO_ONLY_POLICYHOLDERS.csv` | 50 | — | `reference/global/policyholders/demo-only/DEMO_ONLY_POLICYHOLDERS.csv` |
| Demo-only do-not-mail (synthetic) | Global/demo | `test-data/DEMO_ONLY_DO_NOT_MAIL.csv` | 50 | — | `reference/global/do-not-mail/demo-only/DEMO_ONLY_DO_NOT_MAIL.csv` |
| Demo-only prior responders (synthetic) | Global/demo | `test-data/DEMO_ONLY_PRIOR_RESPONDERS.csv` | 50 | — | `reference/global/prior-responders/demo-only/DEMO_ONLY_PRIOR_RESPONDERS.csv` |
| Demo-only client suppression (synthetic) | SBI_1 | `test-data/SBI_1_DEMO_CLIENT_SUPPRESSION.csv` | 50 | — | `reference/SBI_1/client-suppression/demo-only/SBI_1_DEMO_CLIENT_SUPPRESSION.csv` |
| Demo-only member holdings (synthetic) | SBI_1 | `test-data/SBI_1_DEMO_MEMBER_HOLDINGS.csv` | 50 | — | `reference/SBI_1/member-holdings/demo-only/SBI_1_DEMO_MEMBER_HOLDINGS.csv` |

## Duplicate fixtures: upload one copy only

| Canonical source above | Duplicate source | SHA-256 match |
| --- | --- | --- |
| `storage/reference/cass/v2_cass-expanded.csv` | `backend/app/db/demo_data/cass_axis_expanded.csv` | Yes |
| `storage/reference/ncoa_movers.csv` | `backend/app/db/demo_data/ncoa_axis_expanded.csv` | Yes |
| `test-data/AXIS_MEMBER_POPULATION.csv` | `backend/app/db/demo_data/member_population_axis.csv` | Yes |

`sample-data/ICICI_PROSPECTS_20261214.csv` (30 rows) is another ICICI intake candidate; use the dated `test-data/ICICI_PROSPECTS_20261215.csv` for the run whose received date is 2026-12-15.

## Not present as workspace files

The repo does not contain canonical CSV files for the current global deceased, do-not-mail, prior-responder, or FMG policyholder datasets. The suppression inventory is represented by database reference/list rows and must be exported from the application database with its scope and approval history, then reviewed before any S3 upload. Do not create synthetic replacements that appear to be approved global safeguard lists.

The AXIS/ICICI member, JIT, and SD files above are staged candidates. Universe assembly lists CSV member holdings from `reference/{partner-code}/member-holdings/`; upload the member file under the exact configured partner code. Suppression submission lists files from the documented global/partner prefixes and imports the selected file into the approval workflow. SD files still require database registration. CASS and NCOA also support direct S3 object selection.
