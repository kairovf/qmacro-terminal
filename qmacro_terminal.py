#!/usr/bin/env python3
"""
QMACRO Terminal v8 - Terminal UI
==================================
Standalone UI that reads from DB and displays news.

Architecture:
- Thin UI: no network operations
- Reads from DB populated by engine
- Optional: connects to engine for real-time updates
- Debounced rendering for performance
- Tab-based organization

Usage:
    python qmacro_terminal.py [--config path/to/config.json]

Note: Run qmacro_engine.py first to populate the database.
"""

import argparse
import logging
import logging.handlers
import os
import sys
import time
from pathlib import Path
from typing import Optional, Dict, Any

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent))

from core.config import ConfigManager
from core.metrics import TerminalMetrics
from db.database import DatabaseManager
from engine.fulltext import FullTextService
from engine.scoring import TranslationService
from engine.fmp_data_service import FMPDataService
from ui.terminal import QMacroTerminal

# Configure logging
logger = logging.getLogger(__name__)


def setup_logging(log_level: str = 'INFO'):
    """Configure logging for terminal."""
    log_format = '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s'
    
    logging.basicConfig(
        level=log_level,
        format=log_format,
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.handlers.RotatingFileHandler(
                'qmacro_terminal.log',
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding='utf-8'
            )
        ]
    )
    
    # Reduce tkinter noise
    logging.getLogger('PIL').setLevel(logging.WARNING)


def load_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Load configuration."""
    manager = ConfigManager(config_path)
    result = manager.validate()
    
    if result.errors:
        logger.error("Configuration errors:")
        for err in result.errors:
            logger.error(f"  - {err}")
        raise ValueError("Invalid configuration")
    
    return manager.config


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description='QMACRO Terminal v8 - News Terminal'
    )
    parser.add_argument(
        '--config', '-c',
        type=str,
        default=None,
        help='Path to config.json file'
    )
    parser.add_argument(
        '--log-level',
        type=str,
        default='INFO',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
        help='Logging level'
    )
    parser.add_argument(
        '--standalone',
        action='store_true',
        help='Run in standalone mode (no engine connection)'
    )
    
    args = parser.parse_args()
    
    # Setup logging
    setup_logging(args.log_level)
    
    logger.info("=" * 60)
    logger.info("QMACRO Terminal v8 - Starting")
    logger.info("=" * 60)
    
    try:
        # Load config
        config = load_config(args.config)
        logger.info("Configuration loaded")
        
        # Initialize database (read-only mode for UI)
        db_path = config.get('db_path') or 'qmacro_news.db'
        
        if not os.path.exists(db_path):
            logger.warning(f"Database not found: {db_path}")
            logger.warning("Run qmacro_engine.py first to create database")
            # Create empty DB for UI to work
            db = DatabaseManager(db_path=db_path)
        else:
            db = DatabaseManager(db_path=db_path)
        
        logger.info(f"Database connected: {db_path}")
        
        # Log 24h window statistics
        recency_hours = config.get('ui_only_last_hours', 24)
        try:
            with db.connection() as conn:
                cursor = conn.execute("SELECT COUNT(*) FROM news")
                total = cursor.fetchone()[0]
                cutoff = int(time.time()) - (recency_hours * 3600)
                cursor = conn.execute("SELECT COUNT(*) FROM news WHERE timestamp_epoch >= ?", (cutoff,))
                within_window = cursor.fetchone()[0]
                discarded = total - within_window
                logger.info(f"News stats: {total} total, {within_window} within {recency_hours}h, {discarded} discarded_outside_window")
        except Exception as e:
            logger.debug(f"Could not get news stats: {e}")
        
        # Initialize metrics (for status display)
        metrics = TerminalMetrics()
        
        # Initialize fulltext service (for popups)
        fulltext = FullTextService(
            db_manager=db,
            memory_size=config.get('fulltext_memory_size', 500),
        )
        
        # Initialize translation service (for popup content)
        translator = TranslationService(
            db_manager=db,
            config=config,
            cache_enabled=True,
        )
        logger.info("Translation service initialized")
        
        # Initialize FMP data service (for economic panel)
        fmp_service = None
        fmp_api_key = config.get('fmp_api_key', '')
        if fmp_api_key:
            fmp_service = FMPDataService(
                api_key=fmp_api_key,
                update_interval=config.get('fmp_update_interval', 60),
            )
            fmp_service.start()
            logger.info("FMP data service initialized and started")
        else:
            logger.warning("FMP API key not configured - economic panel disabled")
        
        # Create and run terminal
        terminal = QMacroTerminal(
            config=config,
            db_manager=db,
            fulltext_service=fulltext,
            metrics=metrics,
            translation_service=translator,
            fmp_service=fmp_service,
        )
        
        logger.info("Terminal initialized")
        logger.info("=" * 60)
        
        # Run main loop
        terminal.run()
        
        # Cleanup
        if fmp_service:
            fmp_service.stop()
        
    except Exception as e:
        logger.exception(f"Terminal error: {e}")
        sys.exit(1)
    finally:
        logger.info("Terminal closed")


if __name__ == '__main__':
    main()
