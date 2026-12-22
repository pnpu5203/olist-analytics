from pathlib import Path
import csv
import sys
from google.cloud import bigquery
from config import RAW_DIR, DATASET_ID, validate_raw_files
from load_raw import get_bigquery_client


def csv_row_counts(file_path: Path) -> int:
    """
    Count the number of records in the CSV file, excluding the header.
    """

    with open(file_path, "r", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader, None) # skip the header row

        record_count = 0
        if header is not None:
            # iterate through the remaining rows to count the number of records
            for row in reader:
                record_count += 1

    return record_count

def bigquery_row_counts(client: bigquery.Client, table: bigquery.Table) -> int:
    """
    Count the number of records using SELECT COUNT(*) on each table in the BigQuery dataset.
    """

    table_id = table.table_id
    # build dynamic SQL statements for each table
    query = (
        f"SELECT COUNT(*) AS total_rows FROM"
        f" `{table.project}.{table.dataset_id}.{table_id}`"
    )

    try:
        # sending queries to BigQuery
        query_job = client.query(query)
        # wait for the query to finish running
        results = query_job.result()
        row = next(results)

    except Exception as e:
        print(f"Error when querying the table {table_id}: {e}", file=sys.stderr)
        sys.exit(1)

    return row.total_rows

def reconcile_counts(csv_counts: dict[str, int], bq_counts: dict[str, int]) -> None:
    """
    Compare the number of records between the CSV file and the BigQuery table.
    Print the reconciliation table and exit the program with exit code 1 if there is a discrepancy.
    """

    print("\n" + "=" * 70)
    print(f"{'DATA RECONCILIATION REPORT':^70}")
    print("=" * 70)
    print(f"{'Table / File Name':<35} | {'CSV Rows':<12} | {'BigQuery Rows':<12} | {'Match'}")
    print("-" * 70)

    has_mismatch = False

    all_keys = sorted(set(list(csv_counts.keys()) + list(bq_counts.keys())))

    for key in all_keys:
        csv_val = csv_counts.get(key, "N/A")
        bq_val = bq_counts.get(key, "N/A")

        # Check for data matching (both must be numbers and absolutely equal)
        is_match = False
        if isinstance(csv_val, int) and isinstance(bq_val, int):
            is_match = csv_val == bq_val

        if is_match:
            match_str = "✅ MATCH"
        else:
            match_str = "❌ MISMATCH"
            has_mismatch = True

        # format numbers to include commas as thousands separators
        csv_str = f"{csv_val:,}" if isinstance(csv_val, int) else str(csv_val)
        bq_str = f"{bq_val:,}" if isinstance(bq_val, int) else str(bq_val)

        print(f"{key:<35} | {csv_str:<12} | {bq_str:<12} | {match_str}")

    print("=" * 70)

    # if any tables are misaligned, display an error message and exit the program
    if has_mismatch:
        print(
            "[ERROR] Reconciliation failed! Discrepancy found between CSV files and BigQuery tables.",
            file=sys.stderr
        )
        sys.exit(1)
    else:
        print("\nReconciliation passed successfully! All records match perfectly.")


def main():
    """
    Main coordinating function:
    1. Collect the number of records by iterates through the CSV files.
    2. Collect the number of records using query SELECT COUNT(*) from BigQuery.
    3. Perform the reconciliation and print the comparison table.
    """

    validate_raw_files()

    # 1. Row count: CSV side
    print(f"Iterating through CSV files in {RAW_DIR} and counting the corresponding records.")

    csv_files = list(sorted(RAW_DIR.glob("*.csv")))
    csv_counts = {}
    for file_path in csv_files:
        record_count = csv_row_counts(file_path)
        table_key = file_path.stem
        csv_counts[table_key] = record_count

    # 2. Row count: BigQuery side
    client, project_id = get_bigquery_client()
    dataset_ref = f"{project_id}.{DATASET_ID}"
    tables = list(client.list_tables(dataset_ref))

    print(f"\nExecuting SQL statement to count the number of rows for the tables in {dataset_ref}.")

    bq_counts = {}
    for table in tables:
        record_count = bigquery_row_counts(client, table)
        bq_counts[table.table_id] = record_count

    # 3. Perform the reconciliation and print the comparison table
    reconcile_counts(csv_counts, bq_counts)

if __name__ == "__main__":
    main()