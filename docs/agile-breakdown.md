# MarketFlow Platform — Epics & User Stories (Aligned to `build design.txt`)

**Target Deadline:** **Friday, Dec 11, 2026 at 11:00 AM** (~2.5-day rapid build, **including AWS ECS Fargate deployment**).  
This plan maps **1-to-1** to the **12 Modules** in [build design.txt](file:///c:/Users/aman.mn/Desktop/MarketFlow/docs/build%20design.txt), plus **Epic 13** (Foundations, Synthetic Data & Testing) and **Epic 14** (AWS ECS Fargate Deployment, Terraform IaC & GitHub Actions CI/CD).

**Queue Architecture Decision (vs. `build design.txt`):**  
`build design.txt` allows **Celery + Redis** or **AWS SQS + Step Functions**. Given the **Friday 11:00 AM** deadline, **Celery + ElastiCache Redis on ECS Fargate** is selected so the exact same Python worker code runs identically in local Docker Compose and on AWS ECS Fargate without maintaining separate Step Functions state machines.

Stories are numbered sequentially (`MF-1` to `MF-40`) and prioritized:
* **High (`mvp-friday`):** End-to-end 9-station pipeline, config-driven tolerances + `NEEDS_REVIEW` gate, 1M synthetic data, React UI + waterfall/downloads, RBAC/PII masking, audit & lineage, **plus Terraform + GitHub Actions + ECS Fargate + S3/CloudFront deployment**.
* **Medium (`stretch-friday`):** Maker-checker UI, partner trend charts, versioned rules/reference UI, rules sandbox, `pytest` (≥80%) + Playwright E2E.
* **Low (`phase-2`):** Automated S3/SFTP polling, email/Teams notifications, and scheduled retention purge jobs.

---

## Rapid Execution Schedule (Tue Dec 8 → Fri Dec 11, 11:00 AM)

| Window | Milestone | Focus Stories |
| :--- | :--- | :--- |
| **Tue PM (Today)** | Foundations, Synthetic Data, Auth, Intake & Terraform Base | `MF-33`, `MF-34`, `MF-21`, `MF-1`, `MF-2`, `MF-36` |
| **Wed AM** | Layout Mapping, Validation, Hygiene & CASS/NCOA Sim | `MF-3`, `MF-4`, `MF-5`, `MF-6`, `MF-7`, `MF-8` |
| **Wed PM** | Dedupe, Suppression, Tolerance Gate & ECS/ECR Terraform | `MF-10`, `MF-11`, `MF-12`, `MF-13`, `MF-14`, `MF-15`, `MF-37` |
| **Thu AM** | Waterfall/Exports, DBM Scoring, Async, Lineage & CloudFront | `MF-16`, `MF-17`, `MF-18`, `MF-24`, `MF-27`, `MF-28`, `MF-38` |
| **Thu PM** | Dashboard, Admin/Rules, Maker-Checker & GitHub Actions CI/CD | `MF-19`, `MF-20`, `MF-22`, `MF-23`, `MF-30`, `MF-31`, `MF-32`, `MF-39` |
| **Fri 9:00–11:00 AM** | 1M-Record Scale Test on ECS, Monitoring, Runbook & Demo | `MF-35`, `MF-40`, `MF-9` (1-pager), Final Live Demo |

---

## Epic 1: File Intake and Layout Mapping (Module 1)
* **Epic ID:** `EPIC-1`
* **Goal:** Accept partner files in different layouts, map columns to one standard schema, reject invalid files, and preserve raw files untouched.

### MF-1: Upload Partner File via UI
* **Epic Link / Parent:** `EPIC-1`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Frontend / Backend
* **Labels:** `mvp-friday`, `module-1`, `intake`, `ui`
* **User Story:** As a Data Operations user, I want to upload CSV and Excel files (with optional fixed-width support) capturing file name, partner, campaign, and received date, so that I can start a pipeline run from the UI.
* **Acceptance Criteria:**
  * **Given:** A Data Operations user is logged in and on the Upload Run screen (Analyst and Read-only users are blocked).
  * **When:** The user selects a valid `.csv` or `.xlsx` file, enters Partner, Campaign, and Received Date, and clicks Upload.
  * **Then:** The system stores the raw file untouched with a SHA-256 checksum, creates a `Run` record, and returns a unique `run_id`.

### MF-2: Reject Empty, Corrupt, or Incomplete Files
* **Epic Link / Parent:** `EPIC-1`
* **Story Points:** 2
* **Priority:** High
* **Assignee:** TBD - Backend
* **Labels:** `mvp-friday`, `module-1`, `intake`
* **User Story:** As a Data Operations user, I want empty, unreadable, or column-missing files rejected immediately with a clear reason, so that bad files do not enter the pipeline.
* **Acceptance Criteria:**
  * **Given:** A partner file is empty (0 data rows), unreadable/corrupt, or missing a mandatory mapped column.
  * **When:** The file is submitted to the intake endpoint.
  * **Then:** The system rejects the file with status `REJECTED_INTAKE` and displays the exact reason (e.g., "Missing mandatory column: ZIP").

### MF-3: Reusable Partner Layout Mapping
* **Epic Link / Parent:** `EPIC-1`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Backend / Frontend
* **Labels:** `mvp-friday`, `module-1`, `config`
* **User Story:** As a Data Operations user, I want to use existing partner layouts and submit new layout configurations for Admin approval, so that incoming files map to the standard layout under governance.
* **Acceptance Criteria:**
  * **Given:** A Data Operations user is configuring a new layout for Partner A (or an Admin is managing layouts).
  * **When:** The user maps source columns (e.g., `FNAME` → `first_name`, `POSTAL` → `zip`) and submits for approval.
  * **Then:** Once approved, the layout map is saved for Partner A and auto-applied on subsequent uploads while storing raw rows unchanged.

---

## Epic 2: Record Validation (Module 2)
* **Epic ID:** `EPIC-2`
* **Goal:** Validate required fields, formats, and junk values, tagging every failed record with a reason code.

### MF-4: Required Field, Format & Junk Validation
* **Epic Link / Parent:** `EPIC-2`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Data/Pipeline
* **Labels:** `mvp-friday`, `module-2`, `validation`
* **User Story:** As a Data Operations user, I want every record checked for required fields, valid formats, and obvious junk, so that malformed records are caught before postal processing.
* **Acceptance Criteria:**
  * **Given:** Mapped records enter Validation with configured age bounds and a junk-value list.
  * **When:** A record has missing required fields (`first_name`, `last_name`, `address_1`, `city`, `state`, `zip`), invalid 5/9-digit ZIP, invalid US state code, invalid/future DOB, out-of-range age, or junk values (`TEST`, `N/A`).
  * **Then:** The system marks the record `FAILED_VALIDATION` without halting the batch.

### MF-5: Validation Reason Code Tagging
* **Epic Link / Parent:** `EPIC-2`
* **Story Points:** 2
* **Priority:** High
* **Assignee:** TBD - Data/Pipeline
* **Labels:** `mvp-friday`, `module-2`, `audit`
* **User Story:** As a Campaign Analyst, I want each failed record tagged with a reason code rather than silently dropped, so that I can report exact data quality issues to partners.
* **Acceptance Criteria:**
  * **Given:** A record fails one or more validation checks.
  * **When:** Validation completes for that record.
  * **Then:** The system tags the record with explicit reason codes (e.g., `VAL_INVALID_ZIP`, `VAL_JUNK_VALUE`), logs it in lineage, and routes it to the rejects file.

---

## Epic 3: Standardisation and Simulated Postal Processing (Module 3)
* **Epic ID:** `EPIC-3`
* **Goal:** Clean and standardise names/addresses, simulate CASS/DPV and NCOA using reference tables, and document real USPS certification requirements.

### MF-6: Name & Address Standardisation (Hygiene)
* **Epic Link / Parent:** `EPIC-3`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Data/Pipeline
* **Labels:** `mvp-friday`, `module-3`, `hygiene`
* **User Story:** As a system, I want to normalise names and addresses (case, spacing, prefixes/suffixes, street/unit abbreviations, and splitting combined fields), so that postal matching and deduplication work reliably.
* **Acceptance Criteria:**
  * **Given:** A validated record contains mixed case, extra spaces, combined fields, or unabbreviated terms (e.g., `123 north main street apartment 4b`).
  * **When:** The Hygiene step runs.
  * **Then:** The system splits combined fields where needed, standardises it to `123 N MAIN ST APT 4B`, and keeps the original value in lineage.

### MF-7: Simulated CASS & DPV Processing
* **Epic Link / Parent:** `EPIC-3`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Data/Pipeline
* **Labels:** `mvp-friday`, `module-3`, `cass`
* **User Story:** As a Campaign Analyst, I want addresses matched against a CASS reference table to assign `ZIP+4` and a DPV flag, so that undeliverable or missing-unit addresses are flagged.
* **Acceptance Criteria:**
  * **Given:** A standardised address enters CASS simulation with the active CASS reference table loaded.
  * **When:** The address is looked up in the CASS reference table.
  * **Then:** The system appends `ZIP+4` and sets DPV status (`CONFIRMED`, `MISSING_UNIT`, or `NOT_DELIVERABLE`), routing `NOT_DELIVERABLE` (and configured `MISSING_UNIT`) records to rejects with reason codes.

### MF-8: Simulated NCOA (Change of Address) Processing
* **Epic Link / Parent:** `EPIC-3`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Data/Pipeline
* **Labels:** `mvp-friday`, `module-3`, `ncoa`
* **User Story:** As a Campaign Analyst, I want records matched against a movers reference table to replace old addresses with new ones while keeping the old address for audit, so that mail follows movers.
* **Acceptance Criteria:**
  * **Given:** A CASS-processed record matches an entry in the NCOA movers reference table.
  * **When:** The NCOA step executes.
  * **Then:** The system updates the address to the new address, increments the step's `changed` count, and preserves the old address in record lineage.

### MF-9: One-Page CASS & NCOALink Research Note
* **Epic Link / Parent:** `EPIC-3`
* **Story Points:** 2
* **Priority:** High
* **Assignee:** TBD - Analyst / Team
* **Labels:** `mvp-friday`, `module-3`, `docs`
* **User Story:** As a stakeholder, I want a one-page note explaining real CASS certification and NCOALink licensing, so that LBG understands what in-house ownership requires.
* **Acceptance Criteria:**
  * **Given:** The team has researched USPS CASS, DPV, LACSLink, and NCOALink.
  * **When:** The document is reviewed before Friday 11:00 AM.
  * **Then:** A concise 1-page note in `docs/` covers CASS certification, 18- vs. 48-month NCOALink tiers, the 95-day Move Update rule, and USPS security/audit obligations.

---

## Epic 4: Deduplication (Module 4)
* **Epic ID:** `EPIC-4`
* **Goal:** Build match keys and deduplicate records within a file and across files in the same campaign.

### MF-10: Configurable Match Key Generation
* **Epic Link / Parent:** `EPIC-4`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Data/Pipeline
* **Labels:** `mvp-friday`, `module-4`, `dedupe`
* **User Story:** As a Data Operations user, I want match keys built from standardised fields (e.g., last name + address + ZIP+4), so that duplicate people or households are detected consistently.
* **Acceptance Criteria:**
  * **Given:** Standardised/NCOA-updated records enter Deduplication with a configured match-key rule.
  * **When:** The match-key generator runs.
  * **Then:** Every record receives a deterministic `match_key` stored for grouping and lineage.

### MF-11: Intra-File & Cross-File Deduplication
* **Epic Link / Parent:** `EPIC-4`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Data/Pipeline
* **Labels:** `mvp-friday`, `module-4`, `dedupe`
* **User Story:** As a Campaign Analyst, I want duplicates within a file and across files in the same campaign merged using a documented survivorship rule, so that we never mail the same person twice.
* **Acceptance Criteria:**
  * **Given:** Two or more records in the same campaign share an identical `match_key`.
  * **When:** Deduplication applies the survivorship rule (most recent, then most complete).
  * **Then:** One survivor continues as `PASSED` and the remaining duplicates are logged as `DEDUP_DUPLICATE` linked to `survivor_record_id`.

---

## Epic 5: Suppression (Module 5)
* **Epic ID:** `EPIC-5`
* **Goal:** Maintain suppression lists and regulatory/frequency rules so restricted individuals are excluded with full traceability.

### MF-12: Suppression List Management & Matching
* **Epic Link / Parent:** `EPIC-5`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Backend / Pipeline
* **Labels:** `mvp-friday`, `module-5`, `suppression`
* **User Story:** As a Data Operations user, I want to maintain suppression lists (do-not-mail, deceased, existing customers, prior responders) through the UI and apply them in the pipeline, so that restricted people are never mailed.
* **Acceptance Criteria:**
  * **Given:** Active suppression lists exist (`DO_NOT_MAIL`, `DECEASED`, `EXISTING_CUSTOMER`, `PRIOR_RESPONDER`).
  * **When:** A deduplicated record matches any active suppression list.
  * **Then:** The system removes the record and tags it with the exact list ID and reason code (e.g., `SUPP_DECEASED`).

### MF-13: Configurable State, Product & Contact-Frequency Exclusions
* **Epic Link / Parent:** `EPIC-5`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Backend / Pipeline
* **Labels:** `mvp-friday`, `module-5`, `compliance`
* **User Story:** As a Compliance Analyst, I want configurable state/product exclusions and contact-frequency rules, so that offers are only mailed where approved and within contact limits.
* **Acceptance Criteria:**
  * **Given:** Configuration excludes states `["NY", "CA"]` for Product X and sets a contact-frequency cooldown window.
  * **When:** A record from `NY` or mailed within the cooldown window reaches Suppression.
  * **Then:** The system suppresses the record with `SUPP_STATE_EXCLUDED` or `SUPP_CONTACT_FREQ` and records the rule ID in lineage.

---

## Epic 6: Error-Rate Tolerances, Run Control and Reporting (Module 6 — Core Priority)
* **Epic ID:** `EPIC-6`
* **Goal:** Track step counts, enforce config-driven warn/stop tolerances, pause breached runs for review, and produce waterfall reports + downloadable files.

### MF-14: Config-Driven Step Counts & Tolerance Evaluation
* **Epic Link / Parent:** `EPIC-6`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Backend / Pipeline
* **Labels:** `mvp-friday`, `module-6`, `tolerance-engine`
* **User Story:** As a Data Operations Lead, I want each step to publish in/passed/changed/rejected counts and check them against config-stored warn/stop tolerances, so that quality gates are never hard-coded in Python.
* **Acceptance Criteria:**
  * **Given:** A pipeline step finishes and warn/stop tolerance rules are stored in configuration.
  * **When:** The tolerance evaluator calculates the step's error/duplicate rate.
  * **Then:** The system stores `in_count`, `passed_count`, `changed_count`, `rejected_count`, and records `OK`, `WARN`, or `STOP` status.

### MF-15: Pause on Stop Breach ("Needs Review") & Approval
* **Epic Link / Parent:** `EPIC-6`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Backend / Frontend
* **Labels:** `mvp-friday`, `module-6`, `tolerance-engine`, `ui`
* **User Story:** As a Data Operations user, I want a run to pause with status `NEEDS_REVIEW` when a stop level is breached so I can investigate the breach and submit an override/reject decision for Admin approval.
* **Acceptance Criteria:**
  * **Given:** A step breaches its configured `stop` threshold (e.g., 10% undeliverable > 8% stop limit).
  * **When:** The tolerance check executes.
  * **Then:** The run pauses as `NEEDS_REVIEW`, alerts Data Operations in the UI, and waits until investigated and approved/rejected with a mandatory comment (subject to Maker-Checker).

### MF-16: Waterfall Run Report & Mail/Rejects Downloads
* **Epic Link / Parent:** `EPIC-6`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Backend / Frontend
* **Labels:** `mvp-friday`, `module-6`, `reporting`, `ui`
* **User Story:** As a Campaign Analyst, I want a waterfall report showing counts per step and reason code, plus downloadable Final Mail and Rejects files, so that I can account for every record.
* **Acceptance Criteria:**
  * **Given:** A run reaches `COMPLETED` (or `REJECTED`).
  * **When:** The Analyst opens the Run Report and clicks Download Final Mail File / Download Rejects File.
  * **Then:** The UI displays a reconciled waterfall (`raw_in = final_mail + sum(rejects_by_step_and_reason)`) and downloads both CSVs.

---

## Epic 7: Selection and Scoring (Module 7)
* **Epic ID:** `EPIC-7`
* **Goal:** Segment, score, cap, and assign key codes to the final mailable records.

### MF-17: Segmentation, Propensity Scoring & Control Group
* **Epic Link / Parent:** `EPIC-7`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Data/Pipeline
* **Labels:** `mvp-friday`, `module-7`, `dbm`
* **User Story:** As a DBM Analyst, I want segmentation rules (age band, state, partner) and a propensity score (deciles 1–10) applied to clean records, so that the campaign targets top prospects.
* **Acceptance Criteria:**
  * **Given:** Clean mailable records reach Selection with configured segmentation and scoring rules.
  * **When:** The scoring step runs.
  * **Then:** Each record receives a propensity score and `decile` (1–10), with an optional random holdout tagged `CONTROL_GROUP`.

### MF-18: Mail Quantity Cap & Key Code Assignment
* **Epic Link / Parent:** `EPIC-7`
* **Story Points:** 2
* **Priority:** High
* **Assignee:** TBD - Data/Pipeline
* **Labels:** `mvp-friday`, `module-7`, `dbm`
* **User Story:** As a Campaign Analyst, I want to cap the mail quantity by top scores and assign a key code to each selected record, so that the drop stays within budget and responses are attributable.
* **Acceptance Criteria:**
  * **Given:** Scored records and a campaign `max_mail_quantity`.
  * **When:** The selection cap runs.
  * **Then:** Top-scoring records up to `max_mail_quantity` enter the Final Mail File with a `key_code` (`campaign_partner_decile`), and excess records are tagged `SEL_OVER_CAP`.

---

## Epic 8: Dashboard and History (Module 8)
* **Epic ID:** `EPIC-8`
* **Goal:** Show all runs with status/counts/breaches and partner error-rate trends over time.

### MF-19: Run History Home Dashboard
* **Epic Link / Parent:** `EPIC-8`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Frontend
* **Labels:** `mvp-friday`, `module-8`, `ui`
* **User Story:** As a Campaign Analyst, I want a home screen listing all runs with status, counts, and tolerance breaches, so that I can monitor operations at a glance.
* **Acceptance Criteria:**
  * **Given:** Runs exist across partners in various states.
  * **When:** The Analyst opens the Home Dashboard.
  * **Then:** The UI displays a filterable table of runs with partner, campaign, status, in/out counts, and warn/stop badges linking to each run report.

### MF-20: Partner Error-Rate Trend Chart
* **Epic Link / Parent:** `EPIC-8`
* **Story Points:** 3
* **Priority:** Medium
* **Assignee:** TBD - Frontend / Backend
* **Labels:** `stretch-friday`, `module-8`, `analytics`
* **User Story:** As a Data Operations Manager, I want a trend chart of error rates per partner over time, so that consistently dirty partners stand out.
* **Acceptance Criteria:**
  * **Given:** Multiple historical runs exist per partner.
  * **When:** The Manager opens Partner Trends.
  * **Then:** The UI renders a time-series chart of rejection/error rates per partner across runs.

---

## Epic 9: Security and Access Control (Module 9)
* **Epic ID:** `EPIC-9`
* **Goal:** Enforce RBAC, maker-checker approvals, encryption/PII masking, and partner data isolation.

### MF-21: User Login, RBAC & Partner Data Isolation
* **Epic Link / Parent:** `EPIC-9`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Backend
* **Labels:** `mvp-friday`, `module-9`, `security`
* **User Story:** As a Security Admin, I want login with `Admin`, `Data Operations`, `Analyst`, and `Read-only` roles plus partner-level isolation, so that users only access authorized actions and their own partner's data.
* **Acceptance Criteria:**
  * **Given:** User A is scoped to Partner 1 (`Analyst`) and User B is `Read-only`.
  * **When:** User A requests Partner 2's run, or User A / User B attempts to upload a partner file or modify rules.
  * **Then:** User A receives 403/404 for Partner 2's data, and upload/config actions are blocked with 403 Forbidden for both `Analyst` and `Read-only` (only `Data Operations` and `Admin` can upload/run).

### MF-22: Maker-Checker Approval Workflow
* **Epic Link / Parent:** `EPIC-9`
* **Story Points:** 5
* **Priority:** Medium
* **Assignee:** TBD - Backend / Frontend
* **Labels:** `stretch-friday`, `module-9`, `security`
* **User Story:** As an Admin, I want sensitive changes submitted by Data Operations (new layouts, suppression uploads, tolerance/rule changes, and stopped-run overrides) to require approval from another user, so that no single user can approve their own sensitive requests.
* **Acceptance Criteria:**
  * **Given:** A Data Operations user (or Admin) submits a sensitive change as Maker.
  * **When:** The Maker attempts to approve their own request vs. an Admin (Checker) approving it.
  * **Then:** Self-approval is blocked with 403 Forbidden; the change only activates after a different Admin approves with a comment, and both users are audited.

### MF-23: PII Encryption & Field Masking
* **Epic Link / Parent:** `EPIC-9`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Backend / Frontend
* **Labels:** `mvp-friday`, `module-9`, `pii`
* **User Story:** As a Security Admin, I want PII encrypted at rest/in transit and masked in screens and exports for roles that do not need raw PII, so that customer privacy is protected.
* **Acceptance Criteria:**
  * **Given:** A `Read-only` user views record lineage or downloads a rejects export.
  * **When:** The API returns personal fields (`first_name`, `last_name`, `address_1`, `dob`).
  * **Then:** PII fields are masked (e.g., `J*** S****`), while authorized roles see unmasked values over TLS/encrypted storage.

---

## Epic 10: Ingestion and Orchestration (Module 10)
* **Epic ID:** `EPIC-10`
* **Goal:** Run large files asynchronously with resumable checkpoints, automated landing intake, scheduling, and notifications.

### MF-24: Asynchronous, Resumable Pipeline Execution
* **Epic Link / Parent:** `EPIC-10`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Backend / Pipeline
* **Labels:** `mvp-friday`, `module-10`, `async`
* **User Story:** As a Data Operations user, I want runs executed asynchronously with step checkpoints, so that the UI stays responsive and a failed step can be retried without re-running completed steps.
* **Acceptance Criteria:**
  * **Given:** A 1,000,000-record file is queued via Celery/Redis and fails at Step 4.
  * **When:** The Data Operations user clicks Retry on the failed run.
  * **Then:** Execution resumes from Step 4 using saved checkpoints from Steps 1–3, while the UI remains responsive.

### MF-25: Automated Landing Intake & Scheduled Runs
* **Epic Link / Parent:** `EPIC-10`
* **Story Points:** 5
* **Priority:** Low
* **Assignee:** TBD - Backend / DevOps
* **Labels:** `phase-2`, `module-10`, `automation`
* **User Story:** As a Data Operations Engineer, I want automated intake from S3/SFTP landing folders (with checksum/duplicate-file checks) and a campaign run calendar, so that weekly drops run automatically.
* **Acceptance Criteria:**
  * **Given:** A partner drops a file in its S3/SFTP landing location or a scheduled drop time arrives.
  * **When:** The watcher/scheduler runs and checks SHA-256 checksums.
  * **Then:** Duplicate files are flagged and skipped; new valid files trigger a pipeline run automatically.

### MF-26: Run Notifications (Email / Teams)
* **Epic Link / Parent:** `EPIC-10`
* **Story Points:** 2
* **Priority:** Low
* **Assignee:** TBD - Backend
* **Labels:** `phase-2`, `module-10`, `notifications`
* **User Story:** As a Campaign Analyst, I want email or Teams notifications when a run completes, breaches a tolerance, or fails, so that I can act immediately.
* **Acceptance Criteria:**
  * **Given:** A run transitions to `COMPLETED`, `NEEDS_REVIEW`, or `FAILED`.
  * **When:** The notification hook fires.
  * **Then:** A structured alert with `run_id`, partner, and status (containing zero PII) is sent to the configured channel.

---

## Epic 11: Audit, Observability and Operations (Module 11)
* **Epic ID:** `EPIC-11`
* **Goal:** Provide an immutable audit log, record-level lineage, PII-free structured logs/monitoring, and data retention purges.

### MF-27: Immutable Audit Log
* **Epic Link / Parent:** `EPIC-11`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Backend
* **Labels:** `mvp-friday`, `module-11`, `audit`
* **User Story:** As an Auditor, I want an immutable audit log of every user action and config change (who, what, when, old value, new value), so that every decision is verifiable.
* **Acceptance Criteria:**
  * **Given:** A user uploads a file, changes a rule, or approves a stopped run.
  * **When:** The action completes.
  * **Then:** An append-only `audit_logs` record is persisted with timestamp, `user_id`, action, entity, `old_value`, and `new_value`, with no update/delete APIs.

### MF-28: Record-Level Lineage Query
* **Epic Link / Parent:** `EPIC-11`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Backend / Frontend
* **Labels:** `mvp-friday`, `module-11`, `lineage`, `ui`
* **User Story:** As a Campaign Analyst, I want to query any record by ID, file, run, or partner and view its step-by-step lineage, so that I can answer "why was this person not mailed?".
* **Acceptance Criteria:**
  * **Given:** A completed run with processed records.
  * **When:** The Analyst searches a `record_id` in the Lineage Inspector.
  * **Then:** The UI displays the full journey from raw input through Validation, CASS, NCOA (old & new address), Dedupe, Suppression, and Selection.

### MF-29: PII-Free Structured Logs, Alerts, Runbook & Retention Purge
* **Epic Link / Parent:** `EPIC-11`
* **Story Points:** 3
* **Priority:** Low
* **Assignee:** TBD - Backend / DevOps
* **Labels:** `phase-2`, `module-11`, `observability`
* **User Story:** As an SRE, I want PII-free JSON logs, health/slow-run alerts, an operations runbook, and configurable data retention purges, so that MarketFlow is observable and compliant.
* **Acceptance Criteria:**
  * **Given:** Expired runs past the configured retention period and active health monitoring.
  * **When:** The retention purge runs or a run fails/stalls.
  * **Then:** Raw files and PII are purged with an audit entry, alerts fire on failed/slow runs, and logs contain zero PII.

---

## Epic 12: Administration and Configuration (Module 12)
* **Epic ID:** `EPIC-12`
* **Goal:** Enable UI-driven partner onboarding, versioned rulesets, reference data management, and a what-if rules sandbox.

### MF-30: Partner Onboarding UI
* **Epic Link / Parent:** `EPIC-12`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Frontend / Backend
* **Labels:** `mvp-friday`, `module-12`, `admin`
* **User Story:** As an Admin, I want to onboard partners (profile, file layouts, delivery schedule, contacts, and partner-specific tolerances) in the UI, so that new partners require no code changes.
* **Acceptance Criteria:**
  * **Given:** An Admin is on the Partner Administration screen.
  * **When:** The Admin enters partner profile, contacts, delivery schedule, and custom tolerances and clicks Save.
  * **Then:** The partner is created and its tolerances are applied on its next run.

### MF-31: Versioned Business Rules & Reference Data Management
* **Epic Link / Parent:** `EPIC-12`
* **Story Points:** 5
* **Priority:** Medium
* **Assignee:** TBD - Backend / Frontend
* **Labels:** `stretch-friday`, `module-12`, `config`
* **User Story:** As an Admin, I want to manage reference datasets (CASS, NCOA, Suppression) and version business rules with effective dates, so that any historical run can be replayed identically.
* **Acceptance Criteria:**
  * **Given:** A rule or reference table (CASS, NCOA, Suppression) is uploaded, validated, and published as Version 2.
  * **When:** A historical run from Version 1 is replayed.
  * **Then:** The run uses `ruleset_version_id = 1` and reproduces identical counts and outputs.

### MF-32: Rules Sandbox (What-If Simulation)
* **Epic Link / Parent:** `EPIC-12`
* **Story Points:** 5
* **Priority:** Medium
* **Assignee:** TBD - Backend / Frontend
* **Labels:** `stretch-friday`, `module-12`, `sandbox`
* **User Story:** As a Campaign Analyst, I want to test a draft rule or tolerance against a past file and compare results before going live, so that I avoid breaking production runs.
* **Acceptance Criteria:**
  * **Given:** The Analyst selects a historical `run_id` and edits a draft tolerance or suppression rule.
  * **When:** The Analyst clicks **Run Sandbox Simulation**.
  * **Then:** The system executes a non-destructive simulation and displays a side-by-side count diff without altering live data.

---

## Epic 13: Platform Foundations, Synthetic Data & Testing
* **Epic ID:** `EPIC-13`
* **Goal:** Deliver the local Docker environment, 1M-record synthetic dataset, and automated unit/integration/E2E test suite.

### MF-33: Local Docker Stack & Documentation
* **Epic Link / Parent:** `EPIC-13`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - Backend
* **Labels:** `mvp-friday`, `infra`, `docs`
* **User Story:** As a developer, I want a Docker Compose setup (FastAPI, React, PostgreSQL, Redis/Celery) plus README, architecture doc, and AI prompt log, so that anyone can run MarketFlow locally on day one.
* **Acceptance Criteria:**
  * **Given:** Docker Desktop is installed and the repo is cloned.
  * **When:** The developer runs `docker compose up --build`.
  * **Then:** All services start cleanly with `/health` and OpenAPI `/docs` accessible, and `README.md` + `docs/architecture.md` + prompt log are present.

### MF-34: Synthetic 1M-Record Data & Reference Table Generator
* **Epic Link / Parent:** `EPIC-13`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - Data/Pipeline
* **Labels:** `mvp-friday`, `synthetic-data`
* **User Story:** As a QA/Data Engineer, I want a `Faker`-based generator creating ≥1,000,000 prospect records across ≥5 partners with planted defects and reference tables, so that we can verify scale (<30 min) and rule accuracy.
* **Acceptance Criteria:**
  * **Given:** Generator parameters for 5+ partners (distinct layouts/schedules) and 1,000,000+ records.
  * **When:** The engineer runs the generator CLI.
  * **Then:** It outputs 5+ partner files, synthetic CASS/NCOA/Suppression reference tables, and a defect manifest JSON documenting planted bad ZIPs, missing units, duplicates, deceased flags, and movers.

### MF-35: Pytest (≥80% Coverage) & Playwright E2E Test Suite
* **Epic Link / Parent:** `EPIC-13`
* **Story Points:** 3
* **Priority:** Medium
* **Assignee:** TBD - QA / DevOps
* **Labels:** `stretch-friday`, `testing`
* **User Story:** As a developer, I want unit/integration tests (`pytest` ≥80% coverage on pipeline/rules) and Playwright for Python E2E tests, so that core journeys are verified automatically.
* **Acceptance Criteria:**
  * **Given:** Pipeline rules, DB models, and React UI flows are implemented.
  * **When:** The test suite runs (`pytest --cov` and Playwright).
  * **Then:** All unit, DB integration, and E2E tests pass with ≥80% coverage on pipeline and rules code.

---

## Epic 14: AWS ECS Fargate Deployment, Terraform IaC & CI/CD
* **Epic ID:** `EPIC-14`
* **Goal:** Provision isolated `dev`/`qa`/`prod` AWS environments via Terraform, deploy FastAPI + Celery Workers on ECS Fargate, host React on S3 + CloudFront, and automate via GitHub Actions by Friday 11:00 AM.

### MF-36: Terraform AWS Core Network, RDS, ElastiCache Redis, S3 & Secrets Manager
* **Epic Link / Parent:** `EPIC-14`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - DevOps
* **Labels:** `mvp-friday`, `deployment`, `terraform`, `aws`
* **User Story:** As a DevOps Engineer, I want Terraform modules for VPC, encrypted RDS PostgreSQL, ElastiCache Redis, S3 buckets, and AWS Secrets Manager per environment (`dev`, `qa`, `prod`), so that zero AWS resources are created manually.
* **Acceptance Criteria:**
  * **Given:** Valid AWS credentials and environment tfvars (`dev`, `qa`, `prod`).
  * **When:** The engineer runs `terraform apply`.
  * **Then:** VPC, private subnets, encrypted RDS PostgreSQL, ElastiCache Redis, S3 buckets (raw/mail/rejects + static UI), and Secrets Manager entries are provisioned cleanly with zero hard-coded secrets.

### MF-37: Terraform ECS Fargate Cluster, ECR, ALB & Services (FastAPI + Celery Worker)
* **Epic Link / Parent:** `EPIC-14`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - DevOps / Backend
* **Labels:** `mvp-friday`, `deployment`, `ecs-fargate`, `terraform`
* **User Story:** As a DevOps Engineer, I want an ECS Fargate cluster with ECR repositories, an HTTPS Application Load Balancer, and separate Fargate services for FastAPI and Celery Workers, so that the API and async pipeline scale independently.
* **Acceptance Criteria:**
  * **Given:** Core AWS network, RDS, Redis, and Docker images pushed to ECR.
  * **When:** Terraform provisions the ECS Fargate cluster, task definitions (injecting secrets from Secrets Manager), and ALB target groups.
  * **Then:** The FastAPI service passes `/health` checks behind the ALB, and Celery Worker tasks connect to ElastiCache Redis and RDS to process pipeline jobs.

### MF-38: React Frontend Deployment to S3 + CloudFront
* **Epic Link / Parent:** `EPIC-14`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - DevOps / Frontend
* **Labels:** `mvp-friday`, `deployment`, `cloudfront`, `s3`
* **User Story:** As a DevOps Engineer, I want the React production build hosted on S3 behind CloudFront (with `/api/*` routed to the ECS ALB), so that users access MarketFlow over HTTPS with low latency.
* **Acceptance Criteria:**
  * **Given:** Terraform has provisioned the S3 UI bucket and CloudFront distribution.
  * **When:** The React app is built (`npm run build`) and synced to S3 with a CloudFront invalidation.
  * **Then:** Opening the CloudFront HTTPS URL loads the React UI and routes `/api/*` requests to the FastAPI ECS Fargate service.

### MF-39: GitHub Actions CI/CD Pipeline (PR Checks, ECR Build & ECS/S3 Deploy)
* **Epic Link / Parent:** `EPIC-14`
* **Story Points:** 5
* **Priority:** High
* **Assignee:** TBD - DevOps
* **Labels:** `mvp-friday`, `deployment`, `ci-cd`, `github-actions`
* **User Story:** As a DevOps Engineer, I want a GitHub Actions pipeline that lints, runs tests, builds Docker images on PRs, and deploys to QA/Prod ECS Fargate and S3/CloudFront on approval, so that releases are automated and repeatable.
* **Acceptance Criteria:**
  * **Given:** A pull request is opened against `main` or approved for release.
  * **When:** The GitHub Actions workflow runs.
  * **Then:** It runs linting and `pytest`, builds and pushes Docker images to ECR, updates ECS Fargate task definitions/services, and syncs the React build to S3 + CloudFront (with manual approval gate for `prod`).

### MF-40: CloudWatch Monitoring, Alerts & Operations Runbook
* **Epic Link / Parent:** `EPIC-14`
* **Story Points:** 3
* **Priority:** High
* **Assignee:** TBD - DevOps
* **Labels:** `mvp-friday`, `deployment`, `observability`, `docs`
* **User Story:** As an SRE, I want CloudWatch dashboards/alarms for ECS Fargate tasks, RDS, and failed/slow runs plus an operations runbook, so that someone outside the team can operate the deployed platform.
* **Acceptance Criteria:**
  * **Given:** MarketFlow is running on ECS Fargate, RDS, and S3/CloudFront.
  * **When:** An ECS task crashes, CPU/memory spikes, or a pipeline run fails/stalls.
  * **Then:** CloudWatch logs (verified zero PII) and alarms trigger, and `docs/runbook.md` documents how to deploy, inspect logs, and recover failed runs.
