#!/usr/bin/env python3
"""
QMACRO Terminal v8 - Engine Service
=====================================
Standalone engine process that handles all heavy operations:
- Fetcher management (RSS, Telegram, Nitter, Scraper, Outlook)
- Pipeline orchestration (ingest -> dedupe -> enrich -> persist -> UI)
- Database persistence
- Full-text caching
- Metrics collection

Architecture:
- Runs as separate process from UI
- Communicates via DB (UI reads) and optional API
- Circuit breakers for external services
- Backpressure control under load
- Graceful shutdown handling

Usage:
    python qmacro_engine.py [--config path/to/config.json]
"""

import argparse
import asyncio
import logging
import logging.handlers
import os
import signal
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent))

from core.config import ConfigManager, ConfigSchema
from core.metrics import TerminalMetrics
from core.circuit_breaker import CircuitBreakerRegistry
from db.database import DatabaseManager
from engine.pipeline import PipelineOrchestrator
from engine.fetchers import (
    FetcherSupervisor,
    RSSFetcher,
    NitterFetcher,
    ScraperFetcher,
    TelegramFetcher,
    OutlookFetcher,
    FMPFetcher,
)
from engine.scoring import NewsScorer, TranslationService, AnalyzerService
from engine.fulltext import FullTextService

# Configure logging
logger = logging.getLogger(__name__)


class QMacroEngine:
    """
    Main engine orchestrator.
    
    Manages:
    - Configuration
    - Database
    - Metrics
    - Circuit breakers
    - Pipeline
    - Fetchers
    - Enrichment services
    """
    
    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path
        self.config: Dict[str, Any] = {}
        
        # Components (initialized in setup)
        self.db: Optional[DatabaseManager] = None
        self.metrics: Optional[TerminalMetrics] = None
        self.breakers: Optional[CircuitBreakerRegistry] = None
        self.pipeline: Optional[PipelineOrchestrator] = None
        self.supervisor: Optional[FetcherSupervisor] = None
        self.scorer: Optional[NewsScorer] = None
        self.translator: Optional[TranslationService] = None
        self.analyzer: Optional[AnalyzerService] = None
        self.fulltext: Optional[FullTextService] = None
        
        # State
        self._running = False
        self._shutdown_event = threading.Event()
        self._setup_complete = False
    
    def setup(self):
        """Initialize all components."""
        logger.info("=" * 60)
        logger.info("QMACRO Engine v8 - Initializing")
        logger.info("=" * 60)
        
        # Load configuration
        self._load_config()
        
        # Initialize components
        self._init_metrics()
        self._init_database()
        self._init_circuit_breakers()
        self._init_services()
        self._init_pipeline()
        self._init_fetchers()
        
        self._setup_complete = True
        logger.info("Engine setup complete")
    
    def _load_config(self):
        """Load and validate configuration."""
        logger.info("Loading configuration...")
        
        manager = ConfigManager(self.config_path)
        result = manager.validate()
        
        if result.errors:
            logger.error("Configuration errors:")
            for err in result.errors:
                logger.error(f"  - {err}")
            raise ValueError("Invalid configuration")
        
        if result.warnings:
            logger.warning("Configuration warnings:")
            for warn in result.warnings:
                logger.warning(f"  - {warn}")
        
        self.config = manager.config
        logger.info(f"Configuration loaded: {len(self.config)} keys")
    
    def _init_metrics(self):
        """Initialize metrics collector."""
        logger.info("Initializing metrics...")
        self.metrics = TerminalMetrics()
        
        # Add alert listener for critical events
        def on_alert(event):
            logger.warning(f"ALERT: {event.message}")
        
        self.metrics.add_alert_listener(on_alert)
    
    def _init_database(self):
        """Initialize database manager."""
        logger.info("Initializing database...")
        
        db_path = self.config.get('db_path') or 'qmacro_news.db'
        logger.info(f"  config db_path: {repr(self.config.get('db_path'))}")
        logger.info(f"  using db_path: {db_path}")
        
        self.db = DatabaseManager(
            db_path=db_path,
            enable_wal=self.config.get('db_enable_wal', True),
            busy_timeout_ms=self.config.get('db_busy_timeout_ms', 30000),
            retention_days=self.config.get('db_retention_days', 90),
        )
        
        # Set metrics reference
        self.db.set_metrics(self.metrics)
        
        # Start maintenance worker
        self.db.start_maintenance()
        
        logger.info(f"Database initialized: {self.db.db_path_absolute}")
    
    def _init_circuit_breakers(self):
        """Initialize circuit breaker registry."""
        logger.info("Initializing circuit breakers...")
        
        self.breakers = CircuitBreakerRegistry(
            failure_threshold=self.config.get('circuit_failure_threshold', 5),
            reset_timeout=self.config.get('circuit_reset_seconds', 300),
            half_open_max_calls=self.config.get('circuit_half_open_max', 3),
        )
        
        # Register breakers for external services
        external_services = ['rss', 'nitter', 'telegram', 'fmp', 'deepseek', 'translator']
        for service in external_services:
            self.breakers.get_or_create(service)
        
        logger.info(f"Circuit breakers initialized: {external_services}")
    
    def _init_services(self):
        """Initialize enrichment services."""
        logger.info("Initializing services...")
        
        # News scorer
        self.scorer = NewsScorer(
            config=self.config,
            db_manager=self.db,
        )
        
        # Translation service
        self.translator = TranslationService(
            db_manager=self.db,
            cache_enabled=self.config.get('translation_cache_enabled', True),
            memory_size=self.config.get('translation_memory_size', 5000),
        )
        
        # Analyzer service (DeepSeek)
        api_key = self.config.get('deepseek_api_key')
        if api_key:
            self.analyzer = AnalyzerService(
                api_key=api_key,
                db_manager=self.db,
                max_per_minute=self.config.get('analyzer_max_per_minute', 20),
                score_threshold=self.config.get('analyzer_score_threshold', 70),
            )
            logger.info("Analyzer service enabled")
        else:
            logger.warning("Analyzer service disabled (no API key)")
        
        # Full-text service
        self.fulltext = FullTextService(
            db_manager=self.db,
            circuit_breaker=self.breakers.get_or_create('fulltext'),
            memory_size=self.config.get('fulltext_memory_size', 1000),
            ttl_hours=self.config.get('fulltext_ttl_hours', 72),
        )
        
        logger.info("Services initialized")
    
    def _init_pipeline(self):
        """Initialize processing pipeline."""
        logger.info("Initializing pipeline...")
        
        self.pipeline = PipelineOrchestrator(
            config=self.config,
            db_manager=self.db,
            metrics=self.metrics,
            scorer=self.scorer,
            translator=self.translator,
            analyzer=self.analyzer,
        )
        
        logger.info("Pipeline initialized")
    
    def _init_fetchers(self):
        """Initialize fetcher supervisor and register fetchers."""
        logger.info("Initializing fetchers...")
        
        self.supervisor = FetcherSupervisor(
            config=self.config,
            metrics=self.metrics,
            pipeline_submit=self.pipeline.submit,
        )
        
        # Collect all RSS feeds from different config keys
        all_rss_feeds = []
        
        # Priority RSS feeds (central banks, etc.)
        priority_feeds = self.config.get('priority_rss_feeds', [])
        priority_interval = self.config.get('priority_rss_interval_seconds', 25)
        for feed in priority_feeds:
            all_rss_feeds.append({
                'url': feed,
                'name': f'Priority_RSS',
                'interval': priority_interval,
                'is_priority': True
            })
        
        # Economic data feeds
        economic_feeds = self.config.get('economic_data_feeds', [])
        economic_interval = self.config.get('economic_data_interval_seconds', 15)
        for feed in economic_feeds:
            all_rss_feeds.append({
                'url': feed,
                'name': f'Economic_RSS',
                'interval': economic_interval,
                'is_data': True
            })
        
        # General RSS feeds
        general_feeds = self.config.get('general_rss_feeds', [])
        general_interval = self.config.get('general_rss_interval_seconds', 20)
        for feed in general_feeds:
            all_rss_feeds.append({
                'url': feed,
                'name': f'General_RSS',
                'interval': general_interval
            })
        
        # Legacy format support
        legacy_feeds = self.config.get('rss_feeds', [])
        for feed in legacy_feeds:
            if isinstance(feed, dict):
                all_rss_feeds.append(feed)
            else:
                all_rss_feeds.append({'url': feed, 'interval': 300})
        
        # Register RSS fetchers
        logger.info(f"Found {len(all_rss_feeds)} RSS feeds to register")
        for i, feed in enumerate(all_rss_feeds):
            url = feed.get('url') if isinstance(feed, dict) else feed
            if not url:
                continue
            
            # Extract domain for naming
            try:
                from urllib.parse import urlparse
                domain = urlparse(url).netloc.replace('www.', '')[:30]
            except:
                domain = f'feed_{i}'
            
            interval = feed.get('interval', 300) if isinstance(feed, dict) else 300
            is_priority = feed.get('is_priority', False) if isinstance(feed, dict) else False
            is_data = feed.get('is_data', False) if isinstance(feed, dict) else False
            
            self.supervisor.register(
                name=f'RSS_{domain}_{i}',
                factory=lambda u=url, n=f'RSS_{domain}', iv=interval, pri=is_priority, dat=is_data: RSSFetcher(
                    name=n,
                    url=u,
                    interval=iv,
                    circuit_breaker=self.breakers.get_or_create('rss'),
                    metrics=self.metrics,
                    submit_callback=self.pipeline.submit,
                )
            )
        
        if all_rss_feeds:
            logger.info(f"RSS fetchers registered: {len(all_rss_feeds)} feeds")
        
        # Register Nitter fetchers (Twitter via Nitter instances)
        nitter_profiles = self.config.get('nitter_profiles', [])
        nitter_instances = self.config.get('nitter_instance_urls', []) or self.config.get('nitter_instances', [])
        nitter_interval = self.config.get('nitter_interval_seconds', 120)
        
        if nitter_profiles and nitter_instances:
            for profile in nitter_profiles:
                self.supervisor.register(
                    name=f'Nitter_{profile}',
                    factory=lambda p=profile, inst=nitter_instances, iv=nitter_interval: NitterFetcher(
                        name=f'Nitter_{p}',
                        profile=p,
                        instances=inst,
                        interval=iv,
                        circuit_breaker=self.breakers.get_or_create('nitter'),
                        metrics=self.metrics,
                        submit_callback=self.pipeline.submit,
                    )
                )
            logger.info(f"Nitter fetchers registered: {len(nitter_profiles)} profiles")
        else:
            if nitter_profiles:
                logger.warning("Nitter profiles configured but no instances available")
        
        # Register scrapers (scrape_targets)
        scrapers = self.config.get('scrape_targets', []) or self.config.get('scrapers', [])
        for scraper in scrapers:
            name = scraper.get('name')
            url = scraper.get('url')
            selector = scraper.get('selector', '')
            interval = scraper.get('interval_seconds', 600) or scraper.get('interval', 600)
            
            if name and url:
                self.supervisor.register(
                    name=f'Scraper_{name}',
                    factory=lambda s=scraper: ScraperFetcher(
                        name=f"Scraper_{s.get('name')}",
                        url=s.get('url'),
                        selectors={'main': s.get('selector', '')},
                        interval=s.get('interval_seconds', 600) or s.get('interval', 600),
                        circuit_breaker=self.breakers.get_or_create('scraper'),
                        metrics=self.metrics,
                        submit_callback=self.pipeline.submit,
                    )
                )
        
        if scrapers:
            logger.info(f"Scraper fetchers registered: {len(scrapers)} targets")
        
        # Register Telegram fetcher
        telegram_api_id = self.config.get('telegram_api_id') or self.config.get('api_id')
        telegram_api_hash = self.config.get('telegram_api_hash') or self.config.get('api_hash')
        telegram_channels = self.config.get('telegram_channels', [])
        telegram_session = (
            self.config.get('telegram_session_path') or 
            self.config.get('telegram_session_file') or 
            'qmacro_telegram'
        )
        
        if telegram_api_id and telegram_api_hash and telegram_channels:
            self.supervisor.register(
                name='Telegram',
                factory=lambda: TelegramFetcher(
                    name='Telegram',
                    api_id=telegram_api_id,
                    api_hash=telegram_api_hash,
                    session_path=telegram_session,
                    channels=telegram_channels,
                    circuit_breaker=self.breakers.get_or_create('telegram'),
                    metrics=self.metrics,
                    submit_callback=self.pipeline.submit,
                )
            )
            logger.info(f"Telegram fetcher registered: {len(telegram_channels)} channels")
        else:
            logger.warning("Telegram fetcher not configured")
        
        # Register Outlook fetcher (Windows only)
        outlook_config = self.config.get('outlook_integration', {})
        outlook_enabled = outlook_config.get('enabled', False) if isinstance(outlook_config, dict) else self.config.get('outlook_enabled', False)
        
        if sys.platform == 'win32' and outlook_enabled:
            outlook_folder = outlook_config.get('folder_to_scan', 'Inbox') if isinstance(outlook_config, dict) else self.config.get('outlook_folder', 'Inbox')
            outlook_interval = outlook_config.get('scan_interval_seconds', 300) if isinstance(outlook_config, dict) else self.config.get('outlook_interval', 300)
            
            self.supervisor.register(
                name='Outlook',
                factory=lambda: OutlookFetcher(
                    name='Outlook',
                    folder=outlook_folder,
                    interval=outlook_interval,
                    circuit_breaker=self.breakers.get_or_create('outlook'),
                    metrics=self.metrics,
                    submit_callback=self.pipeline.submit,
                )
            )
            logger.info(f"Outlook fetcher registered: folder={outlook_folder}")
        
        # Register FMP fetcher (Economic Calendar)
        fmp_api_key = self.config.get('fmp_api_key', '')
        if fmp_api_key:
            fmp_interval = self.config.get('fmp_interval_seconds', 300)
            self.supervisor.register(
                name='FMP',
                factory=lambda: FMPFetcher(
                    name='FMP',
                    api_key=fmp_api_key,
                    interval=fmp_interval,
                    circuit_breaker=self.breakers.get_or_create('fmp'),
                    metrics=self.metrics,
                    submit_callback=self.pipeline.submit,
                )
            )
            logger.info("FMP fetcher registered (Economic Calendar)")
        
        # Log all registered fetchers
        fetcher_count = self.supervisor.fetcher_count
        fetcher_names = self.supervisor.fetcher_names
        logger.info(f"Fetchers registered: {fetcher_count}")
        logger.info(f"  Active fetchers: {', '.join(fetcher_names[:10])}{'...' if len(fetcher_names) > 10 else ''}")
    
    def start(self):
        """Start the engine."""
        if not self._setup_complete:
            self.setup()
        
        logger.info("Starting engine...")
        self._running = True
        
        # Start pipeline
        self.pipeline.start()
        logger.info("Pipeline started")
        
        # Start fetchers
        self.supervisor.start_all()
        logger.info("Fetchers started")
        
        # Log initial status
        self._log_status()
        
        logger.info("=" * 60)
        logger.info("QMACRO Engine v8 - RUNNING")
        logger.info("=" * 60)
    
    def stop(self):
        """Stop the engine gracefully."""
        if not self._running:
            return
        
        logger.info("Stopping engine...")
        self._running = False
        self._shutdown_event.set()
        
        # Stop fetchers first
        if self.supervisor:
            logger.info("Stopping fetchers...")
            self.supervisor.stop_all()
        
        # Stop pipeline
        if self.pipeline:
            logger.info("Stopping pipeline...")
            self.pipeline.stop()
        
        # Stop database maintenance
        if self.db:
            logger.info("Stopping database...")
            self.db.stop_maintenance()
        
        logger.info("Engine stopped")
    
    def run_forever(self):
        """Run engine until interrupted."""
        self.start()
        
        try:
            while self._running and not self._shutdown_event.is_set():
                # Periodic status logging
                self._log_status()
                
                # Wait for shutdown or timeout
                self._shutdown_event.wait(timeout=60)
        except KeyboardInterrupt:
            logger.info("Received interrupt signal")
        finally:
            self.stop()
    
    def _log_status(self):
        """Log current engine status."""
        if not self.metrics:
            return
        
        snapshot = self.metrics.snapshot()
        
        # Fetcher status
        fetchers = snapshot.get('fetchers', {})
        ok_count = sum(1 for f in fetchers.values() if f.get('status') == 'OK')
        total_count = len(fetchers)
        
        # Queue status
        queues = snapshot.get('queues', {})
        total_pending = sum(q.get('current_size', 0) for q in queues.values())
        
        # DB status
        db_stats = snapshot.get('db', {})
        db_rows = db_stats.get('total_rows', 0)
        
        logger.info(
            f"Status: Fetchers {ok_count}/{total_count} OK | "
            f"Queue {total_pending} pending | "
            f"DB {db_rows:,} rows"
        )


def setup_logging(config: Dict[str, Any]):
    """Configure logging system."""
    log_level = config.get('log_level', 'INFO').upper()
    log_file = config.get('log_file', 'qmacro_engine.log')
    log_format = config.get(
        'log_format',
        '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s'
    )
    
    # Create handlers
    handlers = []
    
    # Console handler
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(log_level)
    console.setFormatter(logging.Formatter(log_format))
    handlers.append(console)
    
    # File handler with rotation
    if log_file:
        file_handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,  # 10MB
            backupCount=5,
            encoding='utf-8'
        )
        file_handler.setLevel(log_level)
        file_handler.setFormatter(logging.Formatter(log_format))
        handlers.append(file_handler)
    
    # Configure root logger
    root = logging.getLogger()
    root.setLevel(log_level)
    for handler in handlers:
        root.addHandler(handler)
    
    # Reduce noise from libraries
    logging.getLogger('urllib3').setLevel(logging.WARNING)
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('telethon').setLevel(logging.WARNING)


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description='QMACRO Terminal v8 - Engine Service'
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
    
    args = parser.parse_args()
    
    # Pre-configure basic logging
    logging.basicConfig(
        level=args.log_level,
        format='%(asctime)s | %(levelname)-8s | %(message)s'
    )
    
    # Create and run engine
    engine = QMacroEngine(config_path=args.config)
    
    # Setup signal handlers
    def signal_handler(signum, frame):
        logger.info(f"Received signal {signum}")
        engine.stop()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    try:
        engine.run_forever()
    except Exception as e:
        logger.exception(f"Engine crashed: {e}")
        engine.stop()
        sys.exit(1)


if __name__ == '__main__':
    main()
