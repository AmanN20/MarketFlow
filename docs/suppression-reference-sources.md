# Synthetic deceased and do-not-mail reference sources

MarketFlow uses **synthetic Acxiom-style test data**. It does not connect to Acxiom or contain licensed Acxiom data.

## Where the data lives

- The original versioned CSV is stored through `StorageClient`: under `storage/reference/` locally and in the configured S3 bucket when `STORAGE_BACKEND=s3`.
- Validated matching rows are stored in PostgreSQL tables `deceased_records` and `do_not_mail_records`. In AWS, `DATABASE_URL` can point to RDS PostgreSQL.
- `reference_versions` records each source file's checksum, row count, version, status, and storage URI. Pipeline runs pin the published version IDs at intake.

## Source provisioning and list creation

1. On a fresh database, startup publishes the bundled synthetic deceased and do-not-mail CSVs. The seed is idempotent.
2. Admin or Data Operations can upload a complete replacement CSV or copy the current approved database source. The application validates the proposed global version and creates a pending approval request. Operations reviews Admin submissions; Admin reviews Operations submissions. Approval activates one global version per dataset type for future runs. Historical versions and run references remain available.

## Product scope

Deceased and do-not-mail datasets are global and cannot be product-scoped or given separate list names. On startup, any older simultaneously active lists are consolidated into one global version per type without deleting historical versions. Policyholder and prior-responder lists can be named and scoped to a product. Each new run saves its product code and exact reference version IDs; replay and retry use those pinned IDs. Record lineage stores the IDs of versions that matched a suppressed record.

In **Suppression Approvals**, Admins can submit updates and review Operations submissions. Operations reviews Admin submissions in **Suppression Reviews**. The maker cannot approve or reject their own request. In **Layouts & File Uploads** and Operations intake, the uploader sees the global safeguards as always applied and can explicitly check optional policyholder or prior-responder lists. Optional lists start unchecked. Both manual and automated runs pin the current global versions; automated runs include no optional lists by default. Unapproved, wrong-product, or mandatory list IDs sent as optional selections are rejected by the upload API.

The legacy inactive-bank-customer dataset is no longer offered for new uploads or pinned to new runs. Existing stored versions and historical run pins remain available for replay and audit.

On an existing database with an uploaded version, startup stages the bundled synthetic CSV as an inactive validated version. It does not replace the uploaded source.

In **Suppression Approvals**, **Use existing database list** copies a published source's encrypted matching rows into a new inactive version and submits it for approval. For global datasets, the new version replaces the current global version after approval. Optional lists retain a name and product scope and become available for selection after approval. **Upload a file** remains available for full replacement datasets and optional lists.

For AWS deployment, set `STORAGE_BACKEND=s3`, `S3_BUCKET_NAME`, `AWS_REGION`, and `DATABASE_URL` to the appropriate S3 bucket and RDS PostgreSQL connection. Give the backend task role permission to read and write the configured `reference/` keys. Keep the bucket private and provide database credentials through the deployment secret store.
