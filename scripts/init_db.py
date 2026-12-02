"""
StockScope Database Initialization Script
Executes database creation and table setup using SQLAlchemy.
Safe to run repeatedly without data loss.
"""

import sys
from pathlib import Path

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import DB_HOST, DB_PORT, DB_NAME, DB_USER, setup_logging
from src.database import init_database, test_connection

logger = setup_logging("stockscope.init_db")


def main():
    print("=" * 60)
    print("StockScope — Database Setup Utility")
    print("=" * 60)
    print(f"Target Database : {DB_NAME}")
    print(f"Host:Port       : {DB_HOST}:{DB_PORT}")
    print(f"User            : {DB_USER}")
    print("-" * 60)

    print("Attempting to connect to MySQL...")
    try:
        success = init_database()
        if success:
            print("\n[SUCCESS] Database and all tables initialized successfully!")
            print("Tables verified:")
            print("  - capture_sessions")
            print("  - capture_jobs")
            print("  - orderbook_snapshots")
            print("  - broker_summary_snapshots")
            print("  - ocr_audit_logs")
        else:
            print("\n[FAILED] Could not initialize database.")
            print("Please ensure MySQL is running (e.g. start MySQL via Laragon)")
            print(f"and verify host '{DB_HOST}' and port '{DB_PORT}' in your .env file.")
            sys.exit(1)
    except Exception as e:
        print(f"\n[ERROR] An exception occurred during setup: {e}")
        print("Tip: Check if Laragon / MySQL service is running.")
        sys.exit(1)


if __name__ == "__main__":
    main()
