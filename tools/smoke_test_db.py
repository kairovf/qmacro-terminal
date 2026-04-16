#!/usr/bin/env python3
"""
QMACRO Database Smoke Test
==========================
Validates database connectivity, schema, and basic operations.

Usage:
    python tools/smoke_test_db.py [--config path/to/config.json]

Exit codes:
    0 - All tests passed
    1 - Test failure
"""

import sys
import os
import json
import argparse
import time
from datetime import datetime, timezone

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db.database import DatabaseManager
from core.config import load_config


def log(msg: str, level: str = "INFO"):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"{ts} | {level:8} | {msg}")


def run_smoke_test(config_path: str = "config.json") -> int:
    """Run database smoke tests."""
    log("=" * 60)
    log("QMACRO Database Smoke Test")
    log("=" * 60)
    
    # Load config
    log(f"Loading config from: {config_path}")
    try:
        config = load_config(config_path)
        log(f"Config loaded: {len(config)} keys")
    except Exception as e:
        log(f"Failed to load config: {e}", "ERROR")
        return 1
    
    # Get db_path
    db_path = config.get('db_path', 'qmacro_news.db')
    db_path_abs = os.path.abspath(db_path)
    log(f"Database path: {db_path}")
    log(f"Absolute path: {db_path_abs}")
    
    # Initialize DatabaseManager
    log("Initializing DatabaseManager...")
    try:
        db = DatabaseManager(
            db_path=db_path,
            enable_wal=config.get('db_enable_wal', True),
            busy_timeout_ms=config.get('db_busy_timeout_ms', 30000),
            retention_days=config.get('db_retention_days', 90),
        )
        log("DatabaseManager initialized OK")
    except Exception as e:
        log(f"DatabaseManager init failed: {e}", "ERROR")
        return 1
    
    # Run health check
    log("Running health_check()...")
    try:
        if not db.health_check():
            log("health_check() returned False", "ERROR")
            return 1
        log("health_check() passed")
    except Exception as e:
        log(f"health_check() failed: {e}", "ERROR")
        return 1
    
    # Test insert
    log("Testing INSERT operation...")
    try:
        test_item = {
            "timestamp": datetime.now(timezone.utc),
            "source": "SMOKE_TEST",
            "title": f"Smoke test item {time.time()}",
            "summary": "This is a smoke test item that should be deleted.",
            "link": f"http://smoke-test/{time.time()}",
            "is_priority": False,
            "is_data": False,
            "is_corporate": False,
        }
        row_id = db.add_news(test_item)
        if row_id:
            log(f"INSERT successful: row_id={row_id}")
        else:
            log("INSERT returned None (possibly duplicate)", "WARNING")
    except Exception as e:
        log(f"INSERT failed: {e}", "ERROR")
        return 1
    
    # Test SELECT
    log("Testing SELECT operation...")
    try:
        news = db.get_news(limit=10, window_hours=24)
        log(f"SELECT returned {len(news)} rows")
    except Exception as e:
        log(f"SELECT failed: {e}", "ERROR")
        return 1
    
    # Verify file exists
    log("Verifying database file...")
    if os.path.exists(db_path_abs):
        size = os.path.getsize(db_path_abs)
        log(f"Database file exists: {size} bytes")
    else:
        log(f"Database file NOT found: {db_path_abs}", "ERROR")
        return 1
    
    # Check tables
    log("Checking tables...")
    try:
        with db.connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [row[0] for row in cur.fetchall()]
            log(f"Tables: {tables}")
            
            if 'news' not in tables:
                log("CRITICAL: 'news' table not found!", "ERROR")
                return 1
    except Exception as e:
        log(f"Table check failed: {e}", "ERROR")
        return 1
    
    # Clean up test item
    log("Cleaning up test items...")
    try:
        with db.write_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM news WHERE source = 'SMOKE_TEST'")
            deleted = cur.rowcount
            log(f"Deleted {deleted} test items")
    except Exception as e:
        log(f"Cleanup warning: {e}", "WARNING")
    
    log("=" * 60)
    log("ALL TESTS PASSED", "SUCCESS")
    log("=" * 60)
    return 0


def main():
    parser = argparse.ArgumentParser(description="QMACRO Database Smoke Test")
    parser.add_argument("--config", default="config.json", help="Path to config.json")
    args = parser.parse_args()
    
    exit_code = run_smoke_test(args.config)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
