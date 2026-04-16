#!/usr/bin/env python3
"""
QMACRO Terminal v8 - Database Vacuum Script
=============================================
Performs database maintenance operations.

Operations:
- Prune old records (beyond retention period)
- Run VACUUM to reclaim space
- Optimize tables and indices
- WAL checkpoint

Usage:
    python scripts/vacuum.py [--retention-days 90] [--force] [--dry-run]

Note: Close the terminal and engine before running VACUUM.
"""

import argparse
import os
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Any

# Add parent to path
sys.path.insert(0, str(Path(__file__).parent.parent))


def get_db_stats(db_path: str) -> Dict[str, Any]:
    """Get database statistics."""
    if not os.path.exists(db_path):
        return {'error': 'Database not found'}
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    stats = {}
    
    # Row count
    cursor.execute('SELECT COUNT(*) FROM news')
    stats['row_count'] = cursor.fetchone()[0]
    
    # File size
    stats['size_bytes'] = os.path.getsize(db_path)
    stats['size_mb'] = stats['size_bytes'] / (1024 * 1024)
    
    # WAL size
    wal_path = db_path + '-wal'
    if os.path.exists(wal_path):
        stats['wal_size_bytes'] = os.path.getsize(wal_path)
        stats['wal_size_mb'] = stats['wal_size_bytes'] / (1024 * 1024)
    
    # Oldest and newest entries
    cursor.execute('SELECT MIN(timestamp_epoch), MAX(timestamp_epoch) FROM news')
    oldest, newest = cursor.fetchone()
    if oldest:
        stats['oldest_entry'] = datetime.fromtimestamp(oldest).isoformat()
        stats['newest_entry'] = datetime.fromtimestamp(newest).isoformat()
        stats['data_span_days'] = (newest - oldest) / 86400
    
    # Entries by age
    now = time.time()
    age_buckets = [1, 7, 30, 90, 180, 365]
    for days in age_buckets:
        cutoff = now - (days * 86400)
        cursor.execute('SELECT COUNT(*) FROM news WHERE timestamp_epoch >= ?', (cutoff,))
        stats[f'entries_last_{days}d'] = cursor.fetchone()[0]
    
    conn.close()
    return stats


def prune_old_records(db_path: str, retention_days: int, dry_run: bool = False) -> Dict[str, Any]:
    """Delete records older than retention period."""
    cutoff = time.time() - (retention_days * 86400)
    cutoff_date = datetime.fromtimestamp(cutoff).isoformat()
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # Count records to delete
    cursor.execute('SELECT COUNT(*) FROM news WHERE timestamp_epoch < ?', (cutoff,))
    count_to_delete = cursor.fetchone()[0]
    
    result = {
        'cutoff_date': cutoff_date,
        'retention_days': retention_days,
        'records_to_delete': count_to_delete,
        'dry_run': dry_run,
    }
    
    if dry_run:
        conn.close()
        return result
    
    if count_to_delete > 0:
        cursor.execute('DELETE FROM news WHERE timestamp_epoch < ?', (cutoff,))
        conn.commit()
        result['deleted'] = cursor.rowcount
    else:
        result['deleted'] = 0
    
    conn.close()
    return result


def run_vacuum(db_path: str, dry_run: bool = False) -> Dict[str, Any]:
    """Run SQLite VACUUM."""
    if dry_run:
        return {'dry_run': True, 'operation': 'VACUUM'}
    
    size_before = os.path.getsize(db_path)
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    start_time = time.time()
    cursor.execute('VACUUM')
    duration = time.time() - start_time
    
    conn.close()
    
    size_after = os.path.getsize(db_path)
    space_freed = size_before - size_after
    
    return {
        'operation': 'VACUUM',
        'duration_seconds': round(duration, 2),
        'size_before_mb': round(size_before / (1024 * 1024), 2),
        'size_after_mb': round(size_after / (1024 * 1024), 2),
        'space_freed_mb': round(space_freed / (1024 * 1024), 2),
    }


def run_optimize(db_path: str, dry_run: bool = False) -> Dict[str, Any]:
    """Run ANALYZE and REINDEX."""
    if dry_run:
        return {'dry_run': True, 'operation': 'OPTIMIZE'}
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    results = {}
    
    # ANALYZE
    start = time.time()
    cursor.execute('ANALYZE')
    results['analyze_seconds'] = round(time.time() - start, 2)
    
    # REINDEX
    start = time.time()
    cursor.execute('REINDEX')
    results['reindex_seconds'] = round(time.time() - start, 2)
    
    conn.close()
    return results


def run_wal_checkpoint(db_path: str, dry_run: bool = False) -> Dict[str, Any]:
    """Force WAL checkpoint."""
    if dry_run:
        return {'dry_run': True, 'operation': 'CHECKPOINT'}
    
    wal_path = db_path + '-wal'
    wal_size_before = os.path.getsize(wal_path) if os.path.exists(wal_path) else 0
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    cursor.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    result = cursor.fetchone()
    
    conn.close()
    
    wal_size_after = os.path.getsize(wal_path) if os.path.exists(wal_path) else 0
    
    return {
        'operation': 'CHECKPOINT',
        'checkpoint_result': result,
        'wal_size_before_mb': round(wal_size_before / (1024 * 1024), 2),
        'wal_size_after_mb': round(wal_size_after / (1024 * 1024), 2),
    }


def clean_translation_cache(db_path: str, ttl_days: int = 30, dry_run: bool = False) -> Dict[str, Any]:
    """Clean old translation cache entries."""
    cutoff = time.time() - (ttl_days * 86400)
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # Check if table exists
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='translation_cache'")
    if not cursor.fetchone():
        conn.close()
        return {'skipped': True, 'reason': 'Table not found'}
    
    # Count entries to delete
    cursor.execute('SELECT COUNT(*) FROM translation_cache WHERE cached_at < ?', (cutoff,))
    count = cursor.fetchone()[0]
    
    result = {
        'ttl_days': ttl_days,
        'entries_to_delete': count,
        'dry_run': dry_run,
    }
    
    if not dry_run and count > 0:
        cursor.execute('DELETE FROM translation_cache WHERE cached_at < ?', (cutoff,))
        conn.commit()
        result['deleted'] = cursor.rowcount
    
    conn.close()
    return result


def main():
    parser = argparse.ArgumentParser(
        description='QMACRO Terminal v8 - Database Vacuum'
    )
    parser.add_argument(
        '--db',
        type=str,
        default='qmacro_news.db',
        help='Path to database file'
    )
    parser.add_argument(
        '--retention-days',
        type=int,
        default=90,
        help='Days of data to retain (default: 90)'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Show what would be done without executing'
    )
    parser.add_argument(
        '--force',
        action='store_true',
        help='Skip confirmation prompt'
    )
    parser.add_argument(
        '--prune-only',
        action='store_true',
        help='Only prune old records, skip VACUUM'
    )
    parser.add_argument(
        '--vacuum-only',
        action='store_true',
        help='Only run VACUUM, skip pruning'
    )
    
    args = parser.parse_args()
    
    if not os.path.exists(args.db):
        print(f"Error: Database not found: {args.db}")
        sys.exit(1)
    
    print("=" * 50)
    print("QMACRO Terminal v8 - Database Maintenance")
    print("=" * 50)
    
    # Show current stats
    print("\nCurrent database status:")
    stats = get_db_stats(args.db)
    for key, value in stats.items():
        if isinstance(value, float):
            print(f"  {key}: {value:.2f}")
        else:
            print(f"  {key}: {value}")
    
    if args.dry_run:
        print("\n[DRY RUN - No changes will be made]")
    
    # Confirmation
    if not args.force and not args.dry_run:
        print("\nThis will modify the database. Make sure engine/terminal are stopped.")
        response = input("Continue? [y/N]: ")
        if response.lower() != 'y':
            print("Aborted.")
            sys.exit(0)
    
    results = {}
    
    # Prune old records
    if not args.vacuum_only:
        print(f"\n1. Pruning records older than {args.retention_days} days...")
        result = prune_old_records(args.db, args.retention_days, args.dry_run)
        results['prune'] = result
        print(f"   Records to delete: {result['records_to_delete']}")
        if not args.dry_run:
            print(f"   Deleted: {result.get('deleted', 0)}")
    
    # Clean translation cache
    if not args.vacuum_only:
        print("\n2. Cleaning translation cache...")
        result = clean_translation_cache(args.db, ttl_days=30, dry_run=args.dry_run)
        results['translation_cache'] = result
        print(f"   Entries to delete: {result.get('entries_to_delete', 0)}")
    
    # Run VACUUM
    if not args.prune_only:
        print("\n3. Running VACUUM (this may take a while)...")
        result = run_vacuum(args.db, args.dry_run)
        results['vacuum'] = result
        if not args.dry_run:
            print(f"   Duration: {result['duration_seconds']}s")
            print(f"   Space freed: {result['space_freed_mb']}MB")
    
    # Run optimize
    if not args.prune_only:
        print("\n4. Running OPTIMIZE...")
        result = run_optimize(args.db, args.dry_run)
        results['optimize'] = result
        if not args.dry_run:
            print(f"   ANALYZE: {result.get('analyze_seconds', 0)}s")
            print(f"   REINDEX: {result.get('reindex_seconds', 0)}s")
    
    # WAL checkpoint
    if not args.prune_only:
        print("\n5. Running WAL checkpoint...")
        result = run_wal_checkpoint(args.db, args.dry_run)
        results['checkpoint'] = result
    
    # Final stats
    print("\n" + "=" * 50)
    print("After maintenance:")
    final_stats = get_db_stats(args.db)
    print(f"  Rows: {final_stats['row_count']:,}")
    print(f"  Size: {final_stats['size_mb']:.2f}MB")
    print("=" * 50)
    print("Done!")


if __name__ == '__main__':
    main()
