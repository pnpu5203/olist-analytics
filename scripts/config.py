from pathlib import Path
import sys

# dataset Olist on Kaggle
DATASET_NAME = "olistbr/brazilian-ecommerce"
DATASET_ID = "raw"

# generating the absolute path from Path(__file__)
BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"

# declare the exact list of 9 core Olist CSV files
EXPECTED_FILES = {
    "olist_customers_dataset.csv",
    "olist_geolocation_dataset.csv",
    "olist_order_items_dataset.csv",
    "olist_order_payments_dataset.csv",
    "olist_order_reviews_dataset.csv",
    "olist_orders_dataset.csv",
    "olist_products_dataset.csv",
    "olist_sellers_dataset.csv",
    "product_category_name_translation.csv"
}

def validate_raw_files() -> None:
    """
    Validate the existence and completeness of raw CSV files in the data directory.
    Exits the program if any required file is missing.
    """

    if not RAW_DIR.exists():
        print(f"[ERROR] Data folder not found: {RAW_DIR}", file=sys.stderr)
        print("Please run the following command to download the data first: `python scripts/download_data.py`.", file=sys.stderr)
        sys.exit(1)

    csv_files = list(sorted(RAW_DIR.glob("*.csv")))

    if not csv_files:
        print(f"[ERROR] No CSV files were found in the folder: {RAW_DIR}.", file=sys.stderr)
        print("Please run the following command to download the data first: `python scripts/download_data.py`.", file=sys.stderr)
        sys.exit(1)
    else:
        # Check the integrity of the number of files
        found_file_names = {f.name for f in csv_files}
        missing_files = [f for f in EXPECTED_FILES if f not in found_file_names]
        if missing_files:
            print(f"[ERROR] Missing required data files: {missing_files}", file=sys.stderr)
            print("Please run the following command: `python scripts/download_data.py` to download the complete dataset.", file=sys.stderr)
            sys.exit(1)