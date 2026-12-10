# CASS and NCOALink ownership note

**Scope:** MarketFlow design reference  
**Reviewed:** 10 December 2026  
**Status:** Research summary; MarketFlow does not operate a USPS-licensed CASS or NCOALink service.

## CASS, DPV, LACSLink, and address quality

CASS (Coding Accuracy Support System) is the USPS certification program for address-matching and postal-code software. It evaluates software that standardizes addresses and applies postal coding elements such as Five-Digit ZIP, ZIP+4, delivery-point coding, carrier route, DPV, LACSLink, SuiteLink, eLOT, and RDI. CASS certification is a quality and eligibility control for address-processing software; it is not itself a promise that every address in a customer file is deliverable.

The USPS CASS program uses answer-bearing and answer-free test stages. A participant processes USPS test files and must meet the applicable accuracy thresholds for the certification cycle. The USPS currently describes minimum thresholds including 98.5% for ZIP+4, carrier route, Five-Digit ZIP, and LACSLink, and 100% for delivery-point coding, DPV/DSF2, eLOT, RDI, and Perfect Address. Certification is tied to a biennial cycle and requires reapplication and successful testing for continued certification.

DPV (Delivery Point Validation) confirms whether the specific address represents a deliverable delivery point; a street-level match alone is not enough. LACSLink supports conversion of certain rural-style addresses to current locatable forms. Both are relevant to the CASS processing ecosystem and require current USPS-licensed data and compliant software when used for production mail qualification.

## NCOALink and Move Update

NCOALink is a USPS licensed product used to match mailing records against change-of-address information and update addresses before mailing. A production implementation needs an appropriate USPS license category, certified software or interface, approved data handling, and a processing relationship with the mailer/list owner. USPS documentation describes licensee categories including end users, limited-service providers, full-service providers, interface developers, and distributors.

The commonly referenced 18-month and 48-month tiers are license-category capabilities:

| Coverage | Typical license category | Delivery cadence | Practical meaning |
| --- | --- | --- | --- |
| 18 months of COA data | End User Licensee and Limited Service Provider | Monthly for end users; weekly for limited-service providers | Internal use or permitted limited third-party processing |
| 48 months of COA data | Full Service Provider | Weekly | Broader third-party processing under the full-service agreement |

The exact rights, fees, data-delivery terms, and performance requirements come from the current USPS agreement and license documents. They must be confirmed with USPS before a production purchase or integration; the tier should not be treated as an interchangeable configuration value.

For commercial presorted/automation First-Class Mail and USPS Marketing Mail, the Move Update standard requires each address and addressee to be updated using an approved method within 95 days before the mailing date. NCOALink is one approved method; other approved methods include ACS and certain ancillary-service or USPS-approved alternative processes. MarketFlow should therefore retain the reference-data version, processing date, match outcome, and resulting address decision for every production record.

## Security, audit, and ownership obligations

Real USPS licensed processing is not equivalent to loading a public CSV. The organization would need to select a license category, complete the applicable application and certification process, provide confidentiality and self-certification materials, identify key personnel, request controlled web access, and submit security documentation. Licensee performance requirements, audit/test decks, required text, processing acknowledgements, territory restrictions, and data-protection obligations also apply.

Operational ownership would include:

- controlled access to USPS data and processing systems;
- encryption and secret management for customer and postal reference data;
- current-data and certification-cycle monitoring;
- immutable audit records for file, license, version, user, and processing decisions;
- retention and destruction controls consistent with the license and privacy obligations; and
- documented exception handling when an address cannot be confirmed or a move cannot be applied.

## MarketFlow implementation decision

The build design explicitly excludes real licensed CASS and NCOALink integrations. MarketFlow therefore uses project-owned simulated CASS and NCOA reference datasets to exercise the same control points: standardized address output, ZIP+4/DPV-style outcomes, mover matches, old-value preservation, version pinning, reason codes, tolerance checks, and reproducible historical runs. The simulated services must never be described as USPS-certified, USPS-supplied, or suitable for claiming postal discounts.

If the product later moves toward production postal processing, the simulated services should be replaced or supplemented only after a licensing, security, legal, data-retention, and certification workstream has approved the selected USPS licensee/provider. The pipeline contracts and audit/version boundaries should remain stable so that the provider can be changed without weakening lineage or historical reproducibility.

## Authoritative references

- [USPS CASS program and certification overview](https://postalpro.usps.com/node/83)
- [USPS CASS certification resources](https://postalpro.usps.com/certifications/cass)
- [USPS NCOALink product and license categories](https://postalpro.usps.com/mailing-and-shipping-services/NCOALink)
- [USPS NCOALink licensing and security resources](https://postalpro.usps.com/mailing-and-shipping-services/ncoalink)
- [USPS Domestic Mail Manual, section 602: Move Update](https://pe.usps.com/cpim/ftp/manuals/dmm300/602.pdf)
