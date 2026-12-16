# SBI 30 row stage test setup

Use `SBI_PROSPECTS_20261216.csv` as the partner upload. It contains 30 prospect records. CASS and NCOA are shared global postal references; the refreshed files in `CASS andncoa` contain matching keys for this fixture and campaign-eligible destinations.

## Upload and select the companion sources

- Upload and select `SBI_CASS_REFERENCE_500.csv` from `CASS andncoa` in the CASS widget. It has 500 rows, with one deliberate prospect miss for the CASS case.
- Upload and select `SBI_NCOA_REFERENCE_350.csv` from `CASS andncoa` in the NCOA widget. Prospect keys are included for address updates; the California state-filter case remains in California after NCOA.
- Upload `SBI_STAGE_TEST_30_MEMBER_HOLDINGS.csv` as a member population and select it in Universe Assembly.
- Upload `SBI_STAGE_TEST_30_GLOBAL_DO_NOT_MAIL.csv` as a global Do Not Mail dataset, complete Operations approval, and make it active for the run.
- Upload `SBI_STAGE_TEST_30_CLIENT_SUPPRESSION.csv` for SBI, complete Operations approval, and select it in Client Suppression.
- Upload `SBI_STAGE_TEST_30_SD_RECORDS.csv` as an SBI SD file and select it in SD File Build.

For postal references, use the S3 prefixes `reference/cass/` and `reference/ncoa/`. Use the member-holdings folder shown by Universe Assembly. Publish a new pipeline version after saving these source selections.

## Run settings for the intended counts

- Use the SBI_Term_LIFE campaign target states supplied by Operations. The single deliberate state-filter reject is the California (CA) prospect.
- Set the campaign maximum mail quantity to 24 for this run and the control-group percentage to 0.
- Set SD File Build quantity to 1 and `cap_mode` to `inside`. The second SD row will be rejected at Seed Build; one seed will count inside the campaign cap.
- Keep the Validation minimum age at 18 and the CASS stop threshold above one mismatch. The default CASS stop threshold of 8% is enough for this fixture.

The case map is in `SBI_STAGE_TEST_30_CASE_MAP.csv`. UI input rows 32-34 are the three appended member rows; rows 35-36 are the two appended SD records. They are not part of the 30-row prospect upload. Selection order is score-based, so the single over-cap prospect is not fixed to one particular input row.

All data is synthetic. The CASS and NCOA files are shaped for this application's simulated lookup; they are not certified postal/NCOA data.
