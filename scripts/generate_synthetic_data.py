"""Synthetic data generator for MarketFlow (MKT-47).

Generates:
1. Synthetic USPS-style reference tables (CASS/DPV, NCOALink Movers, Suppression lists)
2. 5 partner prospect files with distinct layouts (CSV & XLSX) and planted defects
3. A defect_manifest.json proving exact planted counts for pipeline verification

Usage:
    python scripts/generate_synthetic_data.py --reference-only
    python scripts/generate_synthetic_data.py --total-records 1000000
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import random

from faker import Faker
import openpyxl
import polars as pl

US_STATES = [
    "IL", "OH", "MI", "WI", "IN", "MN", "IA", "MO", "TX", "FL",
    "PA", "NC", "GA", "VA", "AZ", "CO", "WA", "OR", "NY", "CA",
]
STREET_TYPES_RAW = ["Street", "Avenue", "Road", "Boulevard", "Drive", "Lane"]
STREET_TYPES_STD = {"Street": "ST", "Avenue": "AVE", "Road": "RD", "Boulevard": "BLVD", "Drive": "DR", "Lane": "LN"}
DIR_RAW = ["North", "South", "East", "West"]
DIR_STD = {"North": "N", "South": "S", "East": "E", "West": "W"}


def build_pools(fake: Faker, pool_size: int = 5000) -> dict:
    """Pre-generate Faker pools so large datasets generate in seconds."""
    return {
        "first_names": [fake.first_name() for _ in range(pool_size)],
        "last_names": [fake.last_name() for _ in range(pool_size)],
        "street_names": [fake.street_name().split()[0].upper() for _ in range(pool_size)],
        "cities": [fake.city() for _ in range(500)],
        "zips": [f"{random.randint(10001, 99950):05d}" for _ in range(1000)],
    }


def generate_reference_tables(
    pools: dict,
    ref_dir: Path,
    cass_size: int = 20000,
    ncoa_size: int = 2000,
    supp_size: int = 2000,
) -> dict:
    """Create synthetic CASS, NCOA Movers, and Suppression reference tables."""
    ref_dir.mkdir(parents=True, exist_ok=True)

    cass_rows = []
    for i in range(cass_size):
        num = str(100 + (i % 9800))
        d_raw = DIR_RAW[i % len(DIR_RAW)]
        st_name = pools["street_names"][i % len(pools["street_names"])]
        st_type_raw = STREET_TYPES_RAW[i % len(STREET_TYPES_RAW)]
        addr_std = f"{num} {DIR_STD[d_raw]} {st_name} {STREET_TYPES_STD[st_type_raw]}"
        city_std = pools["cities"][i % len(pools["cities"])].upper()
        state = US_STATES[i % len(US_STATES)]
        zip5 = pools["zips"][i % len(pools["zips"])]
        zip4 = f"{1000 + (i % 8999):04d}"

        if i % 20 == 0:
            dpv = "NOT_DELIVERABLE"
        elif i % 15 == 0:
            dpv = "MISSING_UNIT"
        else:
            dpv = "CONFIRMED"

        cass_rows.append({
            "address_std": addr_std,
            "city_std": city_std,
            "state": state,
            "zip5": zip5,
            "zip4": zip4,
            "dpv_status": dpv,
            "lacs_converted": (i % 50 == 0),
        })

    cass_df = pl.DataFrame(cass_rows).unique(subset=["address_std", "zip5"])
    cass_df.write_parquet(ref_dir / "cass_reference.parquet")
    cass_df.write_csv(ref_dir / "cass_reference.csv")
    print(f"Generated CASS reference: {cass_df.height:,} rows -> {ref_dir / 'cass_reference.parquet'}")

    ncoa_rows = []
    for i in range(min(ncoa_size, cass_df.height)):
        row = cass_df.row(i, named=True)
        lname = pools["last_names"][i % len(pools["last_names"])].upper()
        new_num = str(200 + (i % 7000))
        new_st = pools["street_names"][(i + 77) % len(pools["street_names"])]
        new_addr = f"{new_num} N {new_st} AVE"
        new_city = pools["cities"][(i + 13) % len(pools["cities"])].upper()
        new_state = US_STATES[(i + 3) % len(US_STATES)]
        new_zip5 = pools["zips"][(i + 19) % len(pools["zips"])]
        new_zip4 = f"{2000 + (i % 7999):04d}"
        move_dt = (date(2026, 10, 1) - timedelta(days=i % 90)).isoformat()

        ncoa_rows.append({
            "last_name_std": lname,
            "old_address_std": row["address_std"],
            "old_zip5": row["zip5"],
            "new_address_std": new_addr,
            "new_city_std": new_city,
            "new_state": new_state,
            "new_zip5": new_zip5,
            "new_zip4": new_zip4,
            "move_date": move_dt,
        })

    ncoa_df = pl.DataFrame(ncoa_rows)
    ncoa_df.write_parquet(ref_dir / "ncoa_movers.parquet")
    ncoa_df.write_csv(ref_dir / "ncoa_movers.csv")
    print(f"Generated NCOA movers: {ncoa_df.height:,} rows -> {ref_dir / 'ncoa_movers.parquet'}")

    supp_types = ["DO_NOT_MAIL", "DECEASED", "EXISTING_CUSTOMER", "PRIOR_RESPONDER"]
    supp_rows = []
    offset = min(ncoa_size + 100, cass_df.height - 1)
    for i in range(supp_size):
        idx = (offset + i) % cass_df.height
        row = cass_df.row(idx, named=True)
        fname = pools["first_names"][(i + 5) % len(pools["first_names"])].upper()
        lname = pools["last_names"][(i + 5) % len(pools["last_names"])].upper()
        supp_rows.append({
            "list_type": supp_types[i % len(supp_types)],
            "first_name_std": fname,
            "last_name_std": lname,
            "address_std": row["address_std"],
            "zip5": row["zip5"],
            "added_date": "2026-11-01",
        })

    supp_df = pl.DataFrame(supp_rows)
    supp_df.write_parquet(ref_dir / "suppression_lists.parquet")
    supp_df.write_csv(ref_dir / "suppression_lists.csv")
    print(f"Generated Suppression lists: {supp_df.height:,} rows -> {ref_dir / 'suppression_lists.parquet'}")

    # Publish named exclusion datasets as separate reusable inputs. The
    # combined file is retained for backwards compatibility with older runs.
    standard = supp_df.select([
        pl.col("first_name_std").alias("first_name"),
        pl.col("last_name_std").alias("last_name"),
        "address_std",
        "zip5",
        "added_date",
    ])
    for source_type, output_name in [
        ("DO_NOT_MAIL", "do_not_mail_records"),
        ("DECEASED", "deceased_records"),
        ("EXISTING_CUSTOMER", "policyholders"),
        ("PRIOR_RESPONDER", "prior_responders"),
    ]:
        named = standard.filter(supp_df.get_column("list_type") == source_type)
        if source_type == "DECEASED":
            named = named.rename({"added_date": "date_of_death"})
        elif source_type == "EXISTING_CUSTOMER":
            named = named.with_columns(pl.Series("policy_number", [f"POLICY-{i:08d}" for i in range(1, named.height + 1)]))
        elif source_type == "PRIOR_RESPONDER":
            named = named.rename({"added_date": "response_date"})
        else:
            named = named.rename({"added_date": "requested_date"})
        named.write_parquet(ref_dir / f"{output_name}.parquet")
        named.write_csv(ref_dir / f"{output_name}.csv")
        print(f"Generated named exclusion data: {output_name} -> {ref_dir / (output_name + '.parquet')}")

    policyholders = pl.read_parquet(ref_dir / "policyholders.parquet")
    inactive = policyholders.select([
        pl.col("policy_number").alias("customer_id"),
        "first_name", "last_name", "address_std", "zip5",
    ]).with_columns(pl.lit("INACTIVE").alias("customer_status"), pl.lit("2026-11-01").alias("inactive_date"))
    inactive.write_parquet(ref_dir / "inactive_bank_customers.parquet")
    inactive.write_csv(ref_dir / "inactive_bank_customers.csv")

    return {"cass_df": cass_df, "ncoa_df": ncoa_df, "supp_df": supp_df}


def make_dirty_address(addr_std: str, i: int) -> str:
    """Convert standardized address into realistic dirty input for Hygiene testing."""
    parts = addr_std.split()
    if len(parts) >= 4:
        num, d_std, st_name, st_type_std = parts[0], parts[1], parts[2], parts[3]
        d_map = {v: k for k, v in DIR_STD.items()}
        t_map = {v: k for k, v in STREET_TYPES_STD.items()}
        d_raw = d_map.get(d_std, d_std).lower()
        t_raw = t_map.get(st_type_std, st_type_std).lower()
        if i % 3 == 0:
            return f"  {num}  {d_raw} {st_name.lower()} {t_raw}  "
        if i % 5 == 0:
            return f"{num} {d_raw} {st_name.title()} {t_raw} apartment {(i % 12) + 1}b"
    return addr_std.lower()


def generate_partner_records(total_records: int, pools: dict, refs: dict, out_dir: Path) -> dict:
    """Generate 5 partner files with distinct layouts and planted defects."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cass_df: pl.DataFrame = refs["cass_df"]
    ncoa_df: pl.DataFrame = refs["ncoa_df"]
    supp_df: pl.DataFrame = refs["supp_df"]

    cass_confirmed = cass_df.filter(pl.col("dpv_status") == "CONFIRMED")
    cass_undeliv = cass_df.filter(pl.col("dpv_status") == "NOT_DELIVERABLE")
    cass_missing_unit = cass_df.filter(pl.col("dpv_status") == "MISSING_UNIT")

    partner_specs = [
        ("FIRST_MIDWEST_BANK", 0.25, "csv"),
        ("HARBOR_CREDIT_UNION", 0.25, "csv"),
        ("PINNACLE_SAVINGS", 0.20, "csv"),
        ("SUMMIT_COMMUNITY_CU", 0.10, "xlsx"),
        ("LAKEVIEW_TRUST", 0.20, "csv"),
    ]

    manifest = {
        "total_records": total_records,
        "partners": {},
        "planted_defects": {
            "bad_zip": 0,
            "invalid_state": 0,
            "junk_value": 0,
            "age_out_of_range": 0,
            "cass_not_deliverable": 0,
            "cass_missing_unit": 0,
            "ncoa_movers": 0,
            "intra_file_duplicates": 0,
            "cross_file_duplicates": 0,
            "suppressed": 0,
        },
    }

    cross_dup_seed_rows = []
    c_conf_n, c_undel_n, c_miss_n = cass_confirmed.height, cass_undeliv.height, cass_missing_unit.height
    ncoa_n, supp_n = ncoa_df.height, supp_df.height

    for p_idx, (partner_code, share, fmt) in enumerate(partner_specs):
        n_rows = int(total_records * share) if p_idx < len(partner_specs) - 1 else (
            total_records - sum(int(total_records * s) for _, s, _ in partner_specs[:-1])
        )
        rows = []

        for i in range(n_rows):
            fn = pools["first_names"][(i + p_idx * 17) % len(pools["first_names"])]
            ln = pools["last_names"][(i + p_idx * 17) % len(pools["last_names"])]
            dob = f"{1945 + (i % 55):04d}-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}"
            last_mailed = "2026-06-01"
            mod = i % 100

            if mod == 0:
                base = cass_confirmed.row(i % c_conf_n, named=True)
                addr_raw, city, state, zip_val = make_dirty_address(base["address_std"], i), base["city_std"], base["state"], "ABCDE"
                manifest["planted_defects"]["bad_zip"] += 1
            elif mod == 1:
                base = cass_confirmed.row(i % c_conf_n, named=True)
                addr_raw, city, state, zip_val = make_dirty_address(base["address_std"], i), base["city_std"], "XX", base["zip5"]
                manifest["planted_defects"]["invalid_state"] += 1
            elif mod == 2:
                base = cass_confirmed.row(i % c_conf_n, named=True)
                fn, addr_raw, city, state, zip_val = "TEST", make_dirty_address(base["address_std"], i), base["city_std"], base["state"], base["zip5"]
                manifest["planted_defects"]["junk_value"] += 1
            elif mod == 3:
                base = cass_confirmed.row(i % c_conf_n, named=True)
                addr_raw, city, state, zip_val, dob = make_dirty_address(base["address_std"], i), base["city_std"], base["state"], base["zip5"], "2018-05-10"
                manifest["planted_defects"]["age_out_of_range"] += 1
            elif mod in (4, 5):
                base = cass_undeliv.row(i % c_undel_n, named=True)
                addr_raw, city, state, zip_val = make_dirty_address(base["address_std"], i), base["city_std"], base["state"], base["zip5"]
                manifest["planted_defects"]["cass_not_deliverable"] += 1
            elif mod == 6:
                base = cass_missing_unit.row(i % c_miss_n, named=True)
                addr_raw, city, state, zip_val = make_dirty_address(base["address_std"], i), base["city_std"], base["state"], base["zip5"]
                manifest["planted_defects"]["cass_missing_unit"] += 1
            elif mod in (7, 8, 9):
                mv = ncoa_df.row(i % ncoa_n, named=True)
                ln, addr_raw, city, state, zip_val = mv["last_name_std"].title(), make_dirty_address(mv["old_address_std"], i), "SPRINGFIELD", "IL", mv["old_zip5"]
                manifest["planted_defects"]["ncoa_movers"] += 1
            elif mod in (10, 11):
                sp = supp_df.row(i % supp_n, named=True)
                fn, ln, addr_raw, city, state, zip_val = sp["first_name_std"].title(), sp["last_name_std"].title(), make_dirty_address(sp["address_std"], i), "CHICAGO", "IL", sp["zip5"]
                manifest["planted_defects"]["suppressed"] += 1
            elif mod == 12 and len(rows) > 0:
                rows.append(dict(rows[-1]))
                manifest["planted_defects"]["intra_file_duplicates"] += 1
                continue
            else:
                base = cass_confirmed.row(i % c_conf_n, named=True)
                addr_raw, city, state, zip_val = make_dirty_address(base["address_std"], i), base["city_std"].title(), base["state"], base["zip5"]

            rec = {
                "first_name": fn,
                "last_name": ln,
                "address_1": addr_raw,
                "address_2": "",
                "city": city,
                "state": state,
                "zip": zip_val,
                "dob": dob,
                "partner_id_val": f"{partner_code[:3]}-{i:07d}",
                "last_mailed": last_mailed,
            }
            if p_idx == 0 and mod == 50 and len(cross_dup_seed_rows) < max(10, total_records // 200):
                cross_dup_seed_rows.append(rec)
            rows.append(rec)

        if p_idx == 1 and cross_dup_seed_rows:
            for d_rec in cross_dup_seed_rows:
                rows[random.randrange(len(rows))] = dict(d_rec)
                manifest["planted_defects"]["cross_file_duplicates"] += 1

        df = pl.DataFrame(rows)
        if partner_code == "FIRST_MIDWEST_BANK":
            out_df = df.select([
                pl.col("first_name").alias("FNAME"),
                pl.col("last_name").alias("LNAME"),
                pl.col("address_1").alias("ADDR_LINE1"),
                pl.col("address_2").alias("ADDR_LINE2"),
                pl.col("city").alias("CITY_NAME"),
                pl.col("state").alias("ST"),
                pl.col("zip").alias("POSTAL"),
                pl.col("dob").alias("BIRTH_DT"),
                pl.col("partner_id_val").alias("CUST_ID"),
                pl.col("last_mailed").alias("LAST_MAILED_DT"),
            ])
        elif partner_code == "HARBOR_CREDIT_UNION":
            out_df = df.select([
                pl.col("first_name"),
                pl.col("last_name"),
                pl.col("address_1").alias("street_address"),
                pl.col("address_2").alias("apt_unit"),
                pl.col("city"),
                pl.col("state").alias("state_code"),
                pl.col("zip").alias("zip_code"),
                pl.col("dob"),
                pl.col("partner_id_val").alias("member_no"),
                pl.col("last_mailed").alias("last_contacted"),
            ])
        elif partner_code == "PINNACLE_SAVINGS":
            out_df = df.select([
                (pl.col("first_name") + pl.lit(" ") + pl.col("last_name")).alias("FULL_NAME"),
                pl.col("address_1").alias("ADDRESS_1"),
                pl.col("city").alias("CITY"),
                pl.col("state").alias("STATE"),
                pl.col("zip").alias("ZIP"),
                pl.col("dob").alias("DOB"),
                pl.col("partner_id_val").alias("ACCOUNT_REF"),
            ])
        elif partner_code == "SUMMIT_COMMUNITY_CU":
            out_df = df.select([
                pl.col("first_name").alias("First"),
                pl.col("last_name").alias("Last"),
                pl.col("address_1").alias("Street"),
                pl.col("city").alias("City"),
                pl.col("state").alias("State"),
                pl.col("zip").alias("Zip"),
                pl.col("dob").alias("BirthDate"),
            ])
        else:
            out_df = df.select([
                pl.col("first_name").alias("GivenName"),
                pl.col("last_name").alias("Surname"),
                pl.col("address_1").alias("StreetLine1"),
                pl.col("city").alias("City"),
                pl.col("state").alias("State"),
                pl.col("zip").alias("ZipCode"),
                pl.col("dob").alias("DateOfBirth"),
                pl.col("partner_id_val").alias("PartnerKey"),
            ])

        file_path = out_dir / f"{partner_code.lower()}.{fmt}"
        if fmt == "csv":
            out_df.write_csv(file_path)
        else:
            wb = openpyxl.Workbook(write_only=True)
            ws = wb.create_sheet("Prospects")
            ws.append(out_df.columns)
            for row in out_df.iter_rows():
                ws.append(list(row))
            wb.save(file_path)

        manifest["partners"][partner_code] = {"file": str(file_path), "rows": out_df.height, "format": fmt}
        print(f"Generated {partner_code}: {out_df.height:,} rows -> {file_path}")

    with open(out_dir / "defect_manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Wrote defect manifest -> {out_dir / 'defect_manifest.json'}")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="MarketFlow Synthetic Data Generator")
    parser.add_argument("--total-records", type=int, default=10000, help="Total prospect records across 5 partners")
    parser.add_argument("--reference-only", action="store_true", help="Generate only CASS, NCOA, and Suppression reference tables")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducibility")
    parser.add_argument("--storage-dir", type=Path, default=Path("storage"), help="Base storage output directory")
    args = parser.parse_args()

    random.seed(args.seed)
    Faker.seed(args.seed)
    fake = Faker("en_US")

    print(f"Building Faker pools (seed={args.seed})...")
    pools = build_pools(fake)
    print("Generating synthetic CASS, NCOALink, and Suppression reference tables...")
    refs = generate_reference_tables(pools, args.storage_dir / "reference")
    if not args.reference_only:
        print(f"Generating {args.total_records:,} partner prospect records across 5 partners...")
        generate_partner_records(args.total_records, pools, refs, args.storage_dir / "synthetic_partners")
    print("Synthetic data generation complete.")


if __name__ == "__main__":
    main()

