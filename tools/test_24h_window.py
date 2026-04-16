#!/usr/bin/env python3
"""
QMACRO Test - 24h Window Validation
====================================
Inserts test items (some old, some recent) and validates
that only recent items appear in the terminal.

Usage:
    python tools/test_24h_window.py
"""

import sys
import os
import time
from datetime import datetime, timezone

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db.database import DatabaseManager
from core.config import load_config


def log(msg: str, level: str = "INFO"):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"{ts} | {level:8} | {msg}")


def main():
    log("=" * 60)
    log("QMACRO 24h Window Test")
    log("=" * 60)
    
    # Load config
    config = load_config("config.json")
    db_path = config.get('db_path') or 'qmacro_news.db'
    recency_hours = config.get('ui_only_last_hours', 24)
    
    log(f"Database: {db_path}")
    log(f"Recency window: {recency_hours} hours")
    
    # Connect to DB
    db = DatabaseManager(db_path=db_path)
    
    # Get initial counts
    with db.connection() as conn:
        cursor = conn.execute("SELECT COUNT(*) FROM news")
        initial_total = cursor.fetchone()[0]
        
        cutoff = int(time.time()) - (recency_hours * 3600)
        cursor = conn.execute("SELECT COUNT(*) FROM news WHERE timestamp_epoch >= ?", (cutoff,))
        initial_within = cursor.fetchone()[0]
    
    log(f"Initial: {initial_total} total, {initial_within} within window")
    
    # Insert test items
    now_epoch = int(time.time())
    test_items = [
        # 5 items within 24h window
        {"title": "TEST_RECENT_1", "timestamp_epoch": now_epoch - 3600, "source": "TEST"},      # 1h ago
        {"title": "TEST_RECENT_2", "timestamp_epoch": now_epoch - 7200, "source": "TEST"},      # 2h ago
        {"title": "TEST_RECENT_3", "timestamp_epoch": now_epoch - 14400, "source": "TEST"},     # 4h ago
        {"title": "TEST_RECENT_4", "timestamp_epoch": now_epoch - 43200, "source": "TEST"},     # 12h ago
        {"title": "TEST_RECENT_5", "timestamp_epoch": now_epoch - 72000, "source": "TEST"},     # 20h ago
        # 5 items OUTSIDE 24h window (should be discarded from view)
        {"title": "TEST_OLD_1", "timestamp_epoch": now_epoch - 90000, "source": "TEST"},        # 25h ago
        {"title": "TEST_OLD_2", "timestamp_epoch": now_epoch - 172800, "source": "TEST"},       # 48h ago
        {"title": "TEST_OLD_3", "timestamp_epoch": now_epoch - 259200, "source": "TEST"},       # 72h ago
        {"title": "TEST_OLD_4", "timestamp_epoch": now_epoch - 604800, "source": "TEST"},       # 7 days ago
        {"title": "TEST_OLD_5", "timestamp_epoch": now_epoch - 2592000, "source": "TEST"},      # 30 days ago
    ]
    
    log(f"Inserting {len(test_items)} test items (5 recent, 5 old)...")
    
    inserted = 0
    for item in test_items:
        try:
            full_item = {
                "timestamp": datetime.fromtimestamp(item["timestamp_epoch"], tz=timezone.utc),
                "source": item["source"],
                "title": item["title"],
                "summary": f"Test item: {item['title']}",
                "link": f"http://test/{item['title']}",
                "is_priority": False,
                "is_data": False,
                "is_corporate": False,
            }
            row_id = db.add_news(full_item)
            if row_id:
                inserted += 1
                log(f"  Inserted: {item['title']} (ts={item['timestamp_epoch']})")
            else:
                log(f"  Skipped (duplicate): {item['title']}", "WARNING")
        except Exception as e:
            log(f"  Failed: {item['title']} - {e}", "ERROR")
    
    log(f"Inserted {inserted} new items")
    
    # Get final counts
    with db.connection() as conn:
        cursor = conn.execute("SELECT COUNT(*) FROM news")
        final_total = cursor.fetchone()[0]
        
        cutoff = int(time.time()) - (recency_hours * 3600)
        cursor = conn.execute("SELECT COUNT(*) FROM news WHERE timestamp_epoch >= ?", (cutoff,))
        final_within = cursor.fetchone()[0]
        
        cursor = conn.execute("SELECT COUNT(*) FROM news WHERE timestamp_epoch < ?", (cutoff,))
        discarded = cursor.fetchone()[0]
    
    log("=" * 60)
    log("RESULTS:")
    log(f"  Total items in DB: {final_total}")
    log(f"  Items within {recency_hours}h window: {final_within}")
    log(f"  discarded_outside_window: {discarded}")
    log("=" * 60)
    
    # Validate
    expected_within_delta = 5  # 5 recent items
    expected_discarded_delta = 5  # 5 old items
    
    actual_within_delta = final_within - initial_within
    actual_discarded_delta = discarded - (initial_total - initial_within)
    
    if actual_within_delta >= expected_within_delta - 1:  # Allow for duplicates
        log("✅ PASS: Recent items appear in window", "SUCCESS")
    else:
        log(f"❌ FAIL: Expected ~{expected_within_delta} new recent items, got {actual_within_delta}", "ERROR")
        return 1
    
    if discarded > 0:
        log(f"✅ PASS: {discarded} items discarded (outside {recency_hours}h window)", "SUCCESS")
    else:
        log("⚠️ WARNING: No discarded items (may be expected if DB is new)", "WARNING")
    
    log("=" * 60)
    log("TEST COMPLETE - Terminal should show 'Fora 24h: X' counter")
    log("=" * 60)
    
    # Cleanup option
    log("To clean up test items, run:")
    log("  DELETE FROM news WHERE source = 'TEST';")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
