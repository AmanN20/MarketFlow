# Simulated postal references for AXIS pipeline testing

`cass_axis_expanded.csv` contains the original demo CASS entries plus the state variants and additional addresses in the AXIS mixed pipeline test file. `ncoa_axis_expanded.csv` contains the original DOE mover and the AXIS Anderson mover. The files are deliberately small so pipeline tests can exercise CASS, NCOA, and later stations without a multi-gigabyte address collection.

These are synthetic fixtures. A `DELIVERABLE` or `CONFIRMED` value here only means the simulated lookup should match; it is not a USPS delivery-point validation result. Some state and ZIP combinations are intentionally fictitious to match the test input.

For a local run, upload each CSV in Admin reference data management and publish the validated version. New runs pin the published reference versions at intake; existing runs retain their earlier versions and must be uploaded again to use these fixtures.
