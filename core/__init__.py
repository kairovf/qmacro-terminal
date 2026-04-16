"""
QMACRO Terminal v8 - Core Module
================================
Central configuration, metrics, and resilience patterns.
"""

from .config import (
    ConfigManager,
    ConfigSchema,
    ConfigValidator,
    ValidationResult,
    DEFAULTS,
    CONFIG_ALIASES,
    load_config,
    save_config,
)

from .metrics import (
    TerminalMetrics,
    FetcherMetrics,
    QueueMetrics,
    DBMetrics,
    EventLogEntry,
    HealthStatus,
)

from .circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerRegistry,
    CircuitState,
    CircuitOpenError,
    with_circuit_breaker,
    retry_with_breaker,
)

__all__ = [
    # Config
    'ConfigManager',
    'ConfigSchema',
    'ConfigValidator',
    'ValidationResult',
    'DEFAULTS',
    'CONFIG_ALIASES',
    'load_config',
    'save_config',
    # Metrics
    'TerminalMetrics',
    'FetcherMetrics',
    'QueueMetrics',
    'DBMetrics',
    'EventLogEntry',
    'HealthStatus',
    # Circuit Breaker
    'CircuitBreaker',
    'CircuitBreakerRegistry',
    'CircuitState',
    'CircuitOpenError',
    'with_circuit_breaker',
    'retry_with_breaker',
]

__version__ = '8.0.0'
