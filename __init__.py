"""
QMACRO Terminal v8
===================
Institutional-grade financial news terminal for intraday trading.

Architecture:
- Engine: Separate process handling fetching, processing, enrichment
- Terminal: Thin UI reading from database
- Pipeline: 5-stage async processing with backpressure
- Observability: Metrics, healthchecks, circuit breakers

Quick Start:
    # 1. Configure
    Edit config.json with your credentials
    
    # 2. Login to Telegram (once)
    python scripts/telegram_login.py
    
    # 3. Start Engine
    python qmacro_engine.py
    
    # 4. Start Terminal
    python qmacro_terminal.py

Components:
    core/           - Configuration, metrics, circuit breakers
    db/             - Database manager with governance
    engine/         - Pipeline, fetchers, scoring, enrichment
    ui/             - Tkinter terminal interface
    reports/        - PDF report generation
    scripts/        - Utilities (login, healthcheck, vacuum)
"""

__version__ = "8.0.0"
__author__ = "QMACRO Team"

from .core.config import ConfigManager, ConfigSchema, ValidationResult
from .core.metrics import TerminalMetrics, FetcherMetrics, QueueMetrics, HealthStatus
from .core.circuit_breaker import CircuitBreaker, CircuitBreakerRegistry, CircuitOpenError

from .db.database import DatabaseManager

from .engine.pipeline import (
    PipelineOrchestrator,
    PipelineStage,
    PipelineItem,
    BackpressureController,
    DeduplicationService,
)

from .engine.fetchers import (
    BaseFetcher,
    RSSFetcher,
    NitterFetcher,
    ScraperFetcher,
    TelegramFetcher,
    FetcherSupervisor,
)

from .engine.scoring import (
    NewsScorer,
    TranslationService,
    TranslationCache,
    AnalyzerService,
)

__all__ = [
    # Version
    '__version__',
    '__author__',
    
    # Core
    'ConfigManager',
    'ConfigSchema',
    'ValidationResult',
    'TerminalMetrics',
    'FetcherMetrics',
    'QueueMetrics',
    'HealthStatus',
    'CircuitBreaker',
    'CircuitBreakerRegistry',
    'CircuitOpenError',
    
    # Database
    'DatabaseManager',
    
    # Pipeline
    'PipelineOrchestrator',
    'PipelineStage',
    'PipelineItem',
    'BackpressureController',
    'DeduplicationService',
    
    # Fetchers
    'BaseFetcher',
    'RSSFetcher',
    'NitterFetcher',
    'ScraperFetcher',
    'TelegramFetcher',
    'FetcherSupervisor',
    
    # Scoring
    'NewsScorer',
    'TranslationService',
    'TranslationCache',
    'AnalyzerService',
]
