# core/config.py - Sistema de Configuração com Validação de Schema
# ============================================================================
# QMACRO Terminal v8.0 - Escala Institucional
# ============================================================================

from __future__ import annotations

import json
import os
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set
from pathlib import Path

logger = logging.getLogger("qmacro.config")


# ============================================================================
# DEFAULTS - Valores padrão de referência institucional
# ============================================================================

DEFAULTS: Dict[str, Any] = {
    # Versão
    "version": "8.0.0",
    
    # DB
    "db_path": "",
    "db_retention_days": 90,
    "db_maintenance_interval_seconds": 3600,
    "db_enable_wal": True,
    "db_incremental_vacuum_pages": 2000,
    "db_optimize_each_maintenance": True,
    "db_busy_timeout_ms": 30000,
    
    # Pipeline / performance
    "ingest_queue_max": 10000,
    "enrich_queue_max": 5000,
    "persist_queue_max": 8000,
    "ui_queue_max": 8000,
    
    # Backpressure thresholds (% of max)
    "backpressure_warn_threshold": 0.7,
    "backpressure_critical_threshold": 0.9,
    "backpressure_drop_duplicates_at": 0.95,
    
    # Translation
    "translation_workers": 2,
    "translation_cache_enabled": True,
    "translation_cache_memory_size": 5000,
    "translation_cache_db_max": 50000,
    
    # Watchdog / Circuit Breaker
    "watchdog_interval_seconds": 10,
    "fetcher_stale_seconds_default": 600,
    "circuit_breaker_failure_threshold": 5,
    "circuit_breaker_reset_seconds": 300,
    "circuit_breaker_half_open_requests": 3,
    
    # Telegram (Telethon)
    "telegram_api_id": "",
    "telegram_api_hash": "",
    "telegram_session_file": "qmacro_telegram",
    "telegram_session_path": "qmacro_telegram",
    "telegram_channels": [],
    "telegram_heartbeat_seconds": 30,
    "telegram_stale_seconds": 3600,
    "telegram_reconnect_backoff_seconds": 15,
    "telegram_max_reconnect_attempts": 10,
    
    # Nitter
    "nitter_instance_urls": [],
    "nitter_profiles": [],
    "nitter_interval_seconds": 180,
    "nitter_timeout_seconds": 20,
    "nitter_max_entries_per_profile": 50,
    
    # RSS
    "priority_rss_feeds": [],
    "general_rss_feeds": [],
    "economic_data_feeds": [],
    "priority_rss_interval_seconds": 30,
    "general_rss_interval_seconds": 45,
    "economic_data_interval_seconds": 60,
    "rss_timeout_seconds": 20,
    
    # Scraper
    "scrape_targets": [],
    
    # Outlook
    "outlook_integration": {
        "enabled": False,
        "folder_to_scan": "Caixa de Entrada",
        "scan_interval_seconds": 300
    },
    
    # UI performance (anti-freeze)
    "ui_queue_poll_ms": 200,
    "ui_queue_batch_size": 200,
    "ui_render_debounce_ms": 500,
    "ui_news_memory_limit": 5000,
    "ui_max_lines_per_tab": 2000,
    "ui_max_lines_highlight": 1000,
    "ui_only_last_hours": 24,
    "ui_show_score": True,
    "ui_status_refresh_ms": 1000,
    "ui_popup_autofetch_full_article": True,
    
    # Scoring
    "score_highlight_threshold": 70.0,
    "score_halflife_minutes": 60,
    "score_weights": {
        "source": 35,
        "theme": 25,
        "recency": 30,
        "policy": 10,
    },
    "source_weights": {
        "TELEGRAM": 1.25,
        "NITTER": 1.20,
        "SCRAPER": 1.10,
        "RSS": 1.00,
        "OUTLOOK": 0.95,
    },
    
    # Analyzer (DeepSeek)
    "deepseek_api_key": "",
    "enable_sentiment_analysis": True,
    "analyzer_max_per_minute": 20,
    "analyzer_score_threshold": 70.0,
    "analyzer_timeout_seconds": 30,
    
    # Market (FMP)
    "fmp_api_key": "",
    "market_refresh_seconds": 60,
    "market_tickers": ["SPY", "TLT", "UUP", "GLD", "USO", "VXX", "HYG", "EEM", "FXE"],
    "thermometer_risk_on": ["SPY", "HYG", "EEM"],
    "thermometer_risk_off": ["TLT", "GLD", "UUP"],
    
    # Calendário econômico
    "econ_calendar_default_horizon": "Semana",
    "econ_calendar_currencies": ["USD", "EUR", "GBP", "JPY", "CNY", "BRL"],
    
    # Keywords
    "highlight_keywords": [],
    "policy_maker_keywords": {},
    "categories": {
        "Geral": []
    },
    
    # Full-text fetching
    "fulltext_fetch_on_click": True,
    "fulltext_fetch_on_high_score": True,
    "fulltext_score_threshold": 75.0,
    "fulltext_cache_ttl_hours": 168,  # 7 days
    "fulltext_max_length": 15000,
    "fulltext_timeout_seconds": 15,
    
    # Observability
    "metrics_export_enabled": True,
    "metrics_export_interval_seconds": 60,
    "metrics_history_size": 1000,
    "log_level": "INFO",
    "log_format": "json",
    "log_rotation_max_bytes": 10485760,  # 10MB
    "log_rotation_backup_count": 5,
    
    # Reports
    "reports_output_dir": "reports",
    "reports_daily_enabled": False,
    "reports_weekly_enabled": False,
}


# ============================================================================
# REQUIRED KEYS - Chaves obrigatórias para funcionamento
# ============================================================================

REQUIRED_KEYS: Set[str] = set()  # Nenhuma chave é estritamente obrigatória

RECOMMENDED_KEYS: Set[str] = {
    "telegram_api_id",
    "telegram_api_hash",
    "fmp_api_key",
}


# ============================================================================
# CONFIG ALIASES - Compatibilidade retroativa
# ============================================================================

CONFIG_ALIASES: Dict[str, str] = {
    "api_id": "telegram_api_id",
    "api_hash": "telegram_api_hash",
}


# ============================================================================
# ConfigValidator - Validação de configuração
# ============================================================================

@dataclass
class ValidationResult:
    """Resultado da validação de configuração."""
    valid: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    applied_defaults: List[str] = field(default_factory=list)
    applied_aliases: List[str] = field(default_factory=list)


class ConfigValidator:
    """Validador de configuração com suporte a schema e defaults."""
    
    def __init__(self):
        self.defaults = DEFAULTS.copy()
        self.required = REQUIRED_KEYS.copy()
        self.recommended = RECOMMENDED_KEYS.copy()
        self.aliases = CONFIG_ALIASES.copy()
    
    def validate(self, config: Dict[str, Any]) -> ValidationResult:
        """Valida configuração e aplica defaults/aliases."""
        result = ValidationResult()
        
        # Aplicar aliases
        for alias, canonical in self.aliases.items():
            if alias in config and canonical not in config:
                config[canonical] = config[alias]
                result.applied_aliases.append(f"{alias} -> {canonical}")
        
        # Verificar chaves obrigatórias
        for key in self.required:
            if key not in config or not config[key]:
                result.valid = False
                result.errors.append(f"Chave obrigatória ausente: {key}")
        
        # Verificar chaves recomendadas
        for key in self.recommended:
            if key not in config or not config[key]:
                result.warnings.append(f"Chave recomendada ausente: {key}")
        
        # Aplicar defaults
        for key, default in self.defaults.items():
            if key not in config:
                config[key] = default
                result.applied_defaults.append(key)
            elif isinstance(default, dict) and isinstance(config.get(key), dict):
                # Merge dicts preservando valores do usuário
                for dk, dv in default.items():
                    if dk not in config[key]:
                        config[key][dk] = dv
        
        # Validações de tipo/range
        self._validate_types(config, result)
        self._validate_ranges(config, result)
        
        return result
    
    def _validate_types(self, config: Dict[str, Any], result: ValidationResult) -> None:
        """Valida tipos de configuração."""
        type_checks = {
            "db_retention_days": int,
            "ui_only_last_hours": (int, float),
            "score_highlight_threshold": (int, float),
            "telegram_channels": list,
            "nitter_instance_urls": list,
            "priority_rss_feeds": list,
        }
        
        for key, expected_type in type_checks.items():
            if key in config and config[key] is not None:
                if not isinstance(config[key], expected_type):
                    try:
                        if expected_type == int:
                            config[key] = int(config[key])
                        elif expected_type == float:
                            config[key] = float(config[key])
                        elif expected_type == list and isinstance(config[key], str):
                            config[key] = [config[key]]
                    except (ValueError, TypeError):
                        result.warnings.append(
                            f"Tipo inválido para {key}: esperado {expected_type}, "
                            f"recebido {type(config[key])}"
                        )
    
    def _validate_ranges(self, config: Dict[str, Any], result: ValidationResult) -> None:
        """Valida ranges de valores."""
        range_checks = {
            "db_retention_days": (1, 3650),
            "ui_only_last_hours": (1, 720),
            "score_highlight_threshold": (0, 100),
            "backpressure_warn_threshold": (0.1, 1.0),
            "backpressure_critical_threshold": (0.1, 1.0),
        }
        
        for key, (min_val, max_val) in range_checks.items():
            if key in config and config[key] is not None:
                try:
                    val = float(config[key])
                    if val < min_val or val > max_val:
                        result.warnings.append(
                            f"Valor fora do range para {key}: {val} "
                            f"(esperado {min_val}-{max_val})"
                        )
                        # Clamp value
                        config[key] = max(min_val, min(max_val, val))
                except (ValueError, TypeError):
                    pass


# ============================================================================
# Config Loader - Carregamento de configuração
# ============================================================================

def find_config_file() -> Optional[Path]:
    """Encontra arquivo de configuração."""
    candidates = [
        Path.cwd() / "config.json",
        Path(__file__).parent.parent / "config.json",
        Path.home() / ".qmacro" / "config.json",
    ]
    
    for path in candidates:
        if path.exists():
            return path
    
    return None


def load_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Carrega e valida configuração."""
    
    # Encontrar arquivo de config
    if config_path:
        path = Path(config_path)
    else:
        path = find_config_file()
    
    config: Dict[str, Any] = {}
    
    if path and path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                config = json.load(f)
            logger.info(f"Configuração carregada de: {path}")
        except json.JSONDecodeError as e:
            logger.error(f"Erro ao parsear config.json: {e}")
            raise
        except Exception as e:
            logger.error(f"Erro ao carregar config: {e}")
            raise
    else:
        logger.warning("Arquivo de configuração não encontrado. Usando defaults.")
    
    # Validar e aplicar defaults
    validator = ConfigValidator()
    result = validator.validate(config)
    
    # Log do resultado
    if result.errors:
        for err in result.errors:
            logger.error(f"Config Error: {err}")
    
    if result.warnings:
        for warn in result.warnings:
            logger.warning(f"Config Warning: {warn}")
    
    if result.applied_aliases:
        logger.info(f"Aliases aplicados: {result.applied_aliases}")
    
    if result.applied_defaults:
        logger.debug(f"Defaults aplicados para {len(result.applied_defaults)} chaves")
    
    if not result.valid:
        raise ValueError(f"Configuração inválida: {result.errors}")
    
    return config


def save_config(config: Dict[str, Any], config_path: Optional[str] = None) -> None:
    """Salva configuração em arquivo."""
    if config_path:
        path = Path(config_path)
    else:
        path = find_config_file() or (Path.cwd() / "config.json")
    
    path.parent.mkdir(parents=True, exist_ok=True)
    
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    
    logger.info(f"Configuração salva em: {path}")


# ============================================================================
# ConfigSchema - Schema de configuração
# ============================================================================

@dataclass
class ConfigSchema:
    """Schema de configuração com defaults e validação."""
    defaults: Dict[str, Any] = field(default_factory=lambda: DEFAULTS.copy())
    required: Set[str] = field(default_factory=lambda: REQUIRED_KEYS.copy())
    recommended: Set[str] = field(default_factory=lambda: RECOMMENDED_KEYS.copy())
    aliases: Dict[str, str] = field(default_factory=lambda: CONFIG_ALIASES.copy())


# ============================================================================
# ConfigManager - Gerenciador principal de configuração
# ============================================================================

class ConfigManager:
    """
    Gerenciador de configuração com validação e persistência.
    
    Usage:
        manager = ConfigManager("config.json")
        result = manager.validate()
        if result.valid:
            config = manager.config
    """
    
    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path
        self._config: Dict[str, Any] = {}
        self._validator = ConfigValidator()
        self._loaded = False
    
    @property
    def config(self) -> Dict[str, Any]:
        """Retorna configuração carregada."""
        if not self._loaded:
            self._load()
        return self._config
    
    def _load(self) -> None:
        """Carrega configuração do arquivo."""
        if self.config_path:
            path = Path(self.config_path)
        else:
            path = find_config_file()
        
        if path and path.exists():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    self._config = json.load(f)
                logger.info(f"Configuração carregada de: {path}")
            except json.JSONDecodeError as e:
                logger.error(f"Erro ao parsear config.json: {e}")
                self._config = {}
            except Exception as e:
                logger.error(f"Erro ao carregar config: {e}")
                self._config = {}
        else:
            logger.warning("Arquivo de configuração não encontrado. Usando defaults.")
            self._config = {}
        
        self._loaded = True
    
    def validate(self) -> ValidationResult:
        """Valida e prepara configuração."""
        if not self._loaded:
            self._load()
        return self._validator.validate(self._config)
    
    def get(self, key: str, default: Any = None) -> Any:
        """Obtém valor de configuração."""
        return self.config.get(key, default)
    
    def set(self, key: str, value: Any) -> None:
        """Define valor de configuração."""
        self.config[key] = value
    
    def save(self, path: Optional[str] = None) -> None:
        """Salva configuração em arquivo."""
        save_config(self._config, path or self.config_path)
    
    def reload(self) -> ValidationResult:
        """Recarrega configuração do arquivo."""
        self._loaded = False
        self._config = {}
        return self.validate()


# ============================================================================
# Config Access Helpers
# ============================================================================

def get_nested(config: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Acessa valor nested em configuração."""
    current = config
    for key in keys:
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return default
    return current


def set_nested(config: Dict[str, Any], *keys: str, value: Any) -> None:
    """Define valor nested em configuração."""
    current = config
    for key in keys[:-1]:
        if key not in current:
            current[key] = {}
        current = current[key]
    current[keys[-1]] = value
