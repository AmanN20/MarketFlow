# S3 data inventory for pipeline comparisons

This is the planned inventory of reference datasets that the pipeline compares with an incoming partner file. Store versioned source files in S3 and retain lightweight ownership, version, checksum, and approval metadata in the application database. Pipeline runs should pin exact object keys so later uploads cannot change the inputs of an existing run.

## Comparison datasets

| Dataset / current table | Pipeline use | Recommended S3 prefix | Comparison data needed |
| --- | --- | --- | --- |
| Partner member holdings (`member_populations`) | Widget 7, Universe assembly; identify existing customers and other-product holders | `reference/{partner}/member-holdings/` | Member ID, product code, name, standardized address, ZIP5; the configured match-key fields |
| FMG policyholder/member list (`policyholders`) | Widget 8 Member matching; Widget 10 Global drops for policyholders | `reference/global/policyholders/` (or partner scope when appropriate) | Product/partner ownership and the configured match-key fields |
| Deceased list (`deceased_records`) | Widget 10 Global drops | `reference/global/deceased/` | Match-key fields and deceased status/date |
| Do-not-mail list (`do_not_mail_records`) | Widget 10 Global drops | `reference/global/do-not-mail/` | Match-key fields and request date |
| Prior responder list (`prior_responders`) | Widget 10 Global drops | `reference/global/prior-responders/` | Match-key fields, campaign ID, response date |
| Partner opt-out, client do-not-mail, and JIT lists (`client_suppression_records`) | Widget 13 Client suppression | `reference/{partner}/client-suppression/{list-type}/` | Match-key fields, list type, added date |
| CASS postal reference (`ReferenceVersion`, `cass` service) | Widget 4 Address hygiene / CASS verification | `reference/cass/` | Address, city, state, ZIP5, DPV status, ZIP+4, optional corrected address |
| NCOA mover reference (`ReferenceVersion`, `ncoa` service) | Widget 5 NCOA move update | `reference/ncoa/` | Old-address match fields, move status, new address, effective/move date |

## Pipeline support data (not lookup lists)

| Dataset / current table | Use | Recommended S3 prefix | Notes |
| --- | --- | --- | --- |
| SD mailing records (`seed_address_files`) | Widget 14 SD file build | `reference/{partner}/sd-records/` | Controlled test mail addresses are added to a run and pass through pipeline filters. Keep separate from member and suppression comparisons. |
| Incoming partner files (`runs.raw_file_uri`) | Pipeline intake and comparison subject | `landing/{partner}/` | Preserve the received source file and checksum for audit/replay; do not treat it as a reference dataset. |

## Current implementation status

- Direct S3 object selection and run pinning are implemented for CASS and NCOA under their reference prefixes.
- Member holdings, FMG policyholders, global suppression lists, partner suppression lists, and SD records are currently represented by database records. Moving their source files to S3 and loading/pinning them from there is planned; removing the Member populations upload page does not migrate that data by itself.
- Campaigns, pipeline versions, rulesets, file layouts, and S3 object metadata remain application configuration. They are not comparison tables and should stay in the database.
- Use versioned object keys (for example, `.../v3/records.csv` or immutable content-addressed keys), plus a database manifest containing dataset type, owner/scope, version, checksum, row count, approval state, and object key. Avoid overwriting a published object in place.

## Migration checklist

1. Provision the S3 prefixes above and define encryption, access, retention, and lifecycle policy.
2. Export each currently published database dataset to a versioned S3 object; validate headers, row count, and checksum before marking it available.
3. Change pipeline configuration to select a published S3 dataset version and pin its object key to each run.
4. Update the comparison services to stream/read the pinned object, preserving the existing match-key behavior and partner scoping.
5. Keep database metadata and approval history. The Member populations upload page has been removed; migrate its published holdings into S3 and enable S3 version selection in Universe Assembly as a follow-up before removing the database-backed runtime path.
