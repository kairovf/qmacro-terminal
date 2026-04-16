#!/usr/bin/env python3
"""
QMACRO Terminal v8 - Healthcheck Script
=========================================
Checks system health and reports status.

Usage:
    python scripts/healthcheck.py [--json] [--verbose]

Exit codes:
    0 - All healthy
    1 - Warnings present
    2 - Errors/Critical issues
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Any, List, Tuple

# Add parent to path
sys.path.insert(0, str(Path(__file__).parent.parent))


def check_database(db_path: str) -> Tuple[str, str, Dict]:
    """Check database health."""
    import sqlite3
    
    if not os.path.exists(db_path):
        return 'ERROR', 'Database file not found', {'path': db_path}
    
    try:
        conn = sqlite3.connect(db_path, timeout=5)
        cursor = conn.cursor()
        
        # Check row count
        cursor.execute('SELECT COUNT(*) FROM news')
        row_count = cursor.fetchone()[0]
        
        # Check latest entry
        cursor.execute('SELECT MAX(timestamp_epoch) FROM news')
        latest = cursor.fetchone()[0]
        
        # Check file size
        size_bytes = os.path.getsize(db_path)
        size_mb = size_bytes / (1024 * 1024)
        
        # Check WAL mode
        cursor.execute('PRAGMA journal_mode')
        journal_mode = cursor.fetchone()[0]
        
        conn.close()
        
        # Evaluate health
        details = {
            'path': db_path,
            'rows': row_count,
            'size_mb': round(size_mb, 2),
            'journal_mode': journal_mode,
            'latest_timestamp': latest,
        }
        
        if latest:
            age_hours = (time.time() - latest) / 3600
            details['latest_age_hours'] = round(age_hours, 1)
            
            if age_hours > 24:
                return 'WARN', f'Latest entry is {age_hours:.1f}h old', details
        
        if journal_mode != 'wal':
            return 'WARN', 'WAL mode not enabled', details
        
        return 'OK', f'{row_count:,} rows, {size_mb:.1f}MB', details
        
    except Exception as e:
        return 'ERROR', str(e), {'path': db_path, 'error': str(e)}


def check_session_file(session_path: str) -> Tuple[str, str, Dict]:
    """Check Telegram session file."""
    if not os.path.exists(session_path):
        return 'WARN', 'Session file not found', {'path': session_path}
    
    # Check for lock files
    lock_files = []
    for ext in ['-wal', '-shm', '-journal']:
        lock_path = session_path + ext
        if os.path.exists(lock_path):
            lock_files.append(lock_path)
    
    details = {
        'path': session_path,
        'size_bytes': os.path.getsize(session_path),
        'lock_files': lock_files,
    }
    
    if lock_files:
        return 'WARN', f'Lock files present: {lock_files}', details
    
    return 'OK', 'Session file exists', details


def check_config(config_path: str) -> Tuple[str, str, Dict]:
    """Check configuration file."""
    if not os.path.exists(config_path):
        return 'ERROR', 'Config file not found', {'path': config_path}
    
    try:
        import json
        with open(config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
        
        details = {
            'path': config_path,
            'keys': len(config),
        }
        
        # Check required sections
        warnings = []
        
        if not config.get('telegram_api_id') and not config.get('api_id'):
            warnings.append('Telegram API ID not configured')
        
        if not config.get('rss_feeds'):
            warnings.append('No RSS feeds configured')
        
        if warnings:
            details['warnings'] = warnings
            return 'WARN', '; '.join(warnings), details
        
        return 'OK', f'{len(config)} settings', details
        
    except json.JSONDecodeError as e:
        return 'ERROR', f'Invalid JSON: {e}', {'path': config_path}
    except Exception as e:
        return 'ERROR', str(e), {'path': config_path}


def check_logs(log_path: str) -> Tuple[str, str, Dict]:
    """Check log file for recent errors."""
    if not os.path.exists(log_path):
        return 'OK', 'No log file (fresh start)', {'path': log_path}
    
    try:
        error_count = 0
        warning_count = 0
        last_lines = []
        
        with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
            # Read last 1000 lines
            lines = f.readlines()[-1000:]
            
            for line in lines:
                if '| ERROR' in line or '| CRITICAL' in line:
                    error_count += 1
                elif '| WARNING' in line:
                    warning_count += 1
            
            last_lines = lines[-5:]
        
        details = {
            'path': log_path,
            'recent_errors': error_count,
            'recent_warnings': warning_count,
            'last_lines': [l.strip() for l in last_lines],
        }
        
        if error_count > 10:
            return 'WARN', f'{error_count} errors in recent logs', details
        
        return 'OK', f'{warning_count} warnings, {error_count} errors', details
        
    except Exception as e:
        return 'ERROR', str(e), {'path': log_path}


def check_disk_space(path: str = '.') -> Tuple[str, str, Dict]:
    """Check available disk space."""
    import shutil
    
    try:
        total, used, free = shutil.disk_usage(path)
        
        free_gb = free / (1024 ** 3)
        used_pct = (used / total) * 100
        
        details = {
            'total_gb': round(total / (1024 ** 3), 1),
            'used_gb': round(used / (1024 ** 3), 1),
            'free_gb': round(free_gb, 1),
            'used_percent': round(used_pct, 1),
        }
        
        if free_gb < 1:
            return 'ERROR', f'Low disk space: {free_gb:.1f}GB free', details
        elif free_gb < 5:
            return 'WARN', f'Disk space warning: {free_gb:.1f}GB free', details
        
        return 'OK', f'{free_gb:.1f}GB free', details
        
    except Exception as e:
        return 'ERROR', str(e), {}


def run_healthcheck(verbose: bool = False) -> Dict[str, Any]:
    """Run all health checks."""
    results = {}
    overall_status = 'OK'
    
    # Find config path
    config_paths = ['config.json', '../config.json', '../../config.json']
    config_path = None
    for cp in config_paths:
        if os.path.exists(cp):
            config_path = cp
            break
    
    if not config_path:
        config_path = 'config.json'
    
    # Run checks
    checks = [
        ('database', lambda: check_database('qmacro_news.db')),
        ('config', lambda: check_config(config_path)),
        ('telegram_session', lambda: check_session_file('telegram.session')),
        ('engine_log', lambda: check_logs('qmacro_engine.log')),
        ('terminal_log', lambda: check_logs('qmacro_terminal.log')),
        ('disk_space', lambda: check_disk_space()),
    ]
    
    for name, check_fn in checks:
        try:
            status, message, details = check_fn()
            results[name] = {
                'status': status,
                'message': message,
            }
            if verbose:
                results[name]['details'] = details
            
            # Update overall status
            if status == 'ERROR' and overall_status != 'ERROR':
                overall_status = 'ERROR'
            elif status == 'WARN' and overall_status == 'OK':
                overall_status = 'WARN'
                
        except Exception as e:
            results[name] = {
                'status': 'ERROR',
                'message': f'Check failed: {e}',
            }
            overall_status = 'ERROR'
    
    return {
        'timestamp': datetime.now().isoformat(),
        'overall_status': overall_status,
        'checks': results,
    }


def main():
    parser = argparse.ArgumentParser(
        description='QMACRO Terminal v8 - Healthcheck'
    )
    parser.add_argument(
        '--json',
        action='store_true',
        help='Output as JSON'
    )
    parser.add_argument(
        '--verbose', '-v',
        action='store_true',
        help='Include detailed information'
    )
    
    args = parser.parse_args()
    
    # Run healthcheck
    result = run_healthcheck(verbose=args.verbose)
    
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        # Pretty print
        status_colors = {
            'OK': '\033[92m',      # Green
            'WARN': '\033[93m',    # Yellow
            'ERROR': '\033[91m',   # Red
        }
        reset = '\033[0m'
        
        print("=" * 50)
        print("QMACRO Terminal v8 - Healthcheck")
        print(f"Time: {result['timestamp']}")
        print("=" * 50)
        
        for name, check in result['checks'].items():
            status = check['status']
            color = status_colors.get(status, '')
            print(f"\n{name}:")
            print(f"  Status: {color}{status}{reset}")
            print(f"  {check['message']}")
            
            if args.verbose and 'details' in check:
                for k, v in check['details'].items():
                    print(f"    {k}: {v}")
        
        print("\n" + "=" * 50)
        overall = result['overall_status']
        color = status_colors.get(overall, '')
        print(f"Overall: {color}{overall}{reset}")
        print("=" * 50)
    
    # Exit code
    if result['overall_status'] == 'ERROR':
        sys.exit(2)
    elif result['overall_status'] == 'WARN':
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == '__main__':
    main()
