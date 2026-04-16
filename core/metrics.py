# core/metrics.py - Sistema de Métricas e Observabilidade Institucional
# ============================================================================
# QMACRO Terminal v8.0 - Escala Institucional
# ============================================================================

from __future__ import annotations

import json
import threading
import time
import logging
from collections import deque
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

logger = logging.getLogger("qmacro.metrics")


# ============================================================================
# Enums
# ============================================================================

class HealthStatus(Enum):
    """Status de saúde de um componente."""
    OK = "OK"
    WARN = "WARN"
    STALE = "STALE"
    ERROR = "ERROR"
    UNKNOWN = "UNKNOWN"


class EventLevel(Enum):
    """Nível de evento."""
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARN = "WARN"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


# ============================================================================
# Event Log Entry
# ============================================================================

@dataclass
class EventLogEntry:
    """Entrada de log de evento."""
    timestamp: float
    level: str
    area: str
    message: str
    extra: Optional[Dict[str, Any]] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "ts": self.timestamp,
            "time": datetime.fromtimestamp(self.timestamp).strftime("%Y-%m-%d %H:%M:%S"),
            "level": self.level,
            "area": self.area,
            "msg": self.message,
            "extra": self.extra,
        }


# ============================================================================
# Fetcher Metrics
# ============================================================================

@dataclass
class FetcherMetrics:
    """Métricas de um fetcher individual."""
    fetcher_id: str
    last_heartbeat: float = 0.0
    last_success: float = 0.0
    last_error_ts: float = 0.0
    last_error_msg: str = ""
    total_items: int = 0
    total_errors: int = 0
    consecutive_errors: int = 0
    restarts: int = 0
    latency_avg_ms: float = 0.0
    latency_samples: int = 0
    status: HealthStatus = HealthStatus.UNKNOWN
    
    def record_heartbeat(self) -> None:
        self.last_heartbeat = time.time()
    
    def record_success(self, items: int = 1, latency_ms: float = 0.0) -> None:
        self.last_heartbeat = time.time()
        self.last_success = time.time()
        self.total_items += items
        self.consecutive_errors = 0
        
        if latency_ms > 0:
            # Exponential moving average
            alpha = 2.0 / (min(100, self.latency_samples + 1) + 1)
            self.latency_avg_ms = alpha * latency_ms + (1 - alpha) * self.latency_avg_ms
            self.latency_samples += 1
    
    def record_error(self, error: Exception) -> None:
        self.last_heartbeat = time.time()
        self.last_error_ts = time.time()
        self.last_error_msg = f"{type(error).__name__}: {str(error)[:200]}"
        self.total_errors += 1
        self.consecutive_errors += 1
    
    def record_restart(self) -> None:
        self.restarts += 1
        self.consecutive_errors = 0
    
    def update_status(self, stale_threshold_seconds: float = 600.0) -> HealthStatus:
        now = time.time()
        age = now - self.last_heartbeat if self.last_heartbeat > 0 else float("inf")
        
        if age > stale_threshold_seconds:
            self.status = HealthStatus.STALE
        elif self.consecutive_errors >= 5:
            self.status = HealthStatus.ERROR
        elif self.consecutive_errors >= 2:
            self.status = HealthStatus.WARN
        elif self.last_heartbeat > 0:
            self.status = HealthStatus.OK
        else:
            self.status = HealthStatus.UNKNOWN
        
        return self.status
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.fetcher_id,
            "status": self.status.value,
            "last_hb_age_s": int(time.time() - self.last_heartbeat) if self.last_heartbeat else -1,
            "last_success_age_s": int(time.time() - self.last_success) if self.last_success else -1,
            "items": self.total_items,
            "errors": self.total_errors,
            "consecutive_errors": self.consecutive_errors,
            "restarts": self.restarts,
            "latency_avg_ms": round(self.latency_avg_ms, 1),
            "last_error": self.last_error_msg[:100] if self.last_error_msg else "",
        }


# ============================================================================
# Queue Metrics
# ============================================================================

@dataclass
class QueueMetrics:
    """Métricas de uma fila."""
    queue_name: str
    max_size: int = 10000
    current_size: int = 0
    peak_size: int = 0
    total_enqueued: int = 0
    total_dequeued: int = 0
    total_dropped: int = 0
    backpressure_events: int = 0
    
    def record_enqueue(self, count: int = 1) -> None:
        self.current_size += count
        self.total_enqueued += count
        if self.current_size > self.peak_size:
            self.peak_size = self.current_size
    
    def record_dequeue(self, count: int = 1) -> None:
        self.current_size = max(0, self.current_size - count)
        self.total_dequeued += count
    
    def record_drop(self, count: int = 1) -> None:
        self.total_dropped += count
    
    def record_backpressure(self) -> None:
        self.backpressure_events += 1
    
    def update_size(self, size: int) -> None:
        self.current_size = size
        if size > self.peak_size:
            self.peak_size = size
    
    @property
    def fill_ratio(self) -> float:
        return self.current_size / max(1, self.max_size)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.queue_name,
            "size": self.current_size,
            "max": self.max_size,
            "peak": self.peak_size,
            "fill_pct": round(self.fill_ratio * 100, 1),
            "enqueued": self.total_enqueued,
            "dequeued": self.total_dequeued,
            "dropped": self.total_dropped,
            "backpressure": self.backpressure_events,
        }


# ============================================================================
# DB Metrics
# ============================================================================

@dataclass
class DBMetrics:
    """Métricas do banco de dados."""
    total_rows: int = 0
    writes_total: int = 0
    writes_per_min: float = 0.0
    reads_total: int = 0
    errors_total: int = 0
    last_maintenance_ts: float = 0.0
    last_vacuum_ts: float = 0.0
    db_size_bytes: int = 0
    
    _write_window: Deque[float] = field(default_factory=lambda: deque(maxlen=1000))
    
    def record_write(self, count: int = 1) -> None:
        now = time.time()
        self.writes_total += count
        for _ in range(count):
            self._write_window.append(now)
        self._update_rate()
    
    def record_read(self, count: int = 1) -> None:
        self.reads_total += count
    
    def record_error(self) -> None:
        self.errors_total += 1
    
    def _update_rate(self) -> None:
        now = time.time()
        cutoff = now - 60
        recent = sum(1 for ts in self._write_window if ts > cutoff)
        self.writes_per_min = recent
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "rows": self.total_rows,
            "writes": self.writes_total,
            "writes_per_min": round(self.writes_per_min, 1),
            "reads": self.reads_total,
            "errors": self.errors_total,
            "size_mb": round(self.db_size_bytes / 1024 / 1024, 2),
            "last_maintenance_age_s": int(time.time() - self.last_maintenance_ts) if self.last_maintenance_ts else -1,
        }


# ============================================================================
# Terminal Metrics - Agregador Principal
# ============================================================================

class TerminalMetrics:
    """Sistema central de métricas do terminal."""
    
    def __init__(self, history_size: int = 500):
        self._lock = threading.RLock()
        self.start_ts = time.time()
        self.history_size = history_size
        
        # Contadores globais
        self.counters: Dict[str, int] = {
            "ingested": 0,
            "processed": 0,
            "enriched": 0,
            "stored": 0,
            "displayed": 0,
            "duplicates": 0,
            "window_dropped": 0,
            "db_errors": 0,
            "translation_errors": 0,
            "fetch_errors": 0,
            "analyzer_errors": 0,
            "circuit_breaker_trips": 0,
            "watchdog_restarts": 0,
        }
        
        # Métricas por fetcher
        self.fetchers: Dict[str, FetcherMetrics] = {}
        
        # Métricas por fila
        self.queues: Dict[str, QueueMetrics] = {}
        
        # Métricas do DB
        self.db = DBMetrics()
        
        # Log de eventos
        self.events: Deque[EventLogEntry] = deque(maxlen=history_size)
        
        # Listeners para alertas
        self._alert_listeners: List[Callable[[str, str, str], None]] = []
    
    # -------------------------------------------------------------------------
    # Contadores
    # -------------------------------------------------------------------------
    
    def inc(self, key: str, amount: int = 1) -> None:
        """Incrementa um contador."""
        with self._lock:
            self.counters[key] = self.counters.get(key, 0) + amount
    
    def get(self, key: str) -> int:
        """Obtém valor de um contador."""
        with self._lock:
            return self.counters.get(key, 0)
    
    def set_counter(self, key: str, value: int) -> None:
        """Define valor de um contador."""
        with self._lock:
            self.counters[key] = value
    
    # -------------------------------------------------------------------------
    # Fetchers
    # -------------------------------------------------------------------------
    
    def get_fetcher(self, fetcher_id: str) -> FetcherMetrics:
        """Obtém ou cria métricas de um fetcher."""
        with self._lock:
            if fetcher_id not in self.fetchers:
                self.fetchers[fetcher_id] = FetcherMetrics(fetcher_id=fetcher_id)
            return self.fetchers[fetcher_id]
    
    def heartbeat(self, fetcher_id: str) -> None:
        """Registra heartbeat de um fetcher."""
        self.get_fetcher(fetcher_id).record_heartbeat()
    
    def fetcher_success(self, fetcher_id: str, items: int = 1, latency_ms: float = 0.0) -> None:
        """Registra sucesso de um fetcher."""
        self.get_fetcher(fetcher_id).record_success(items, latency_ms)
    
    def fetcher_error(self, fetcher_id: str, error: Exception) -> None:
        """Registra erro de um fetcher."""
        with self._lock:
            fm = self.get_fetcher(fetcher_id)
            fm.record_error(error)
            self.counters["fetch_errors"] = self.counters.get("fetch_errors", 0) + 1
            self.log(EventLevel.ERROR, "FETCHER", f"{fetcher_id}: {error}")
    
    def fetcher_restart(self, fetcher_id: str) -> None:
        """Registra restart de um fetcher."""
        with self._lock:
            fm = self.get_fetcher(fetcher_id)
            fm.record_restart()
            self.counters["watchdog_restarts"] = self.counters.get("watchdog_restarts", 0) + 1
            self.log(EventLevel.WARN, "WATCHDOG", f"Fetcher reiniciado: {fetcher_id}")
    
    # -------------------------------------------------------------------------
    # Queues
    # -------------------------------------------------------------------------
    
    def get_queue(self, queue_name: str, max_size: int = 10000) -> QueueMetrics:
        """Obtém ou cria métricas de uma fila."""
        with self._lock:
            if queue_name not in self.queues:
                self.queues[queue_name] = QueueMetrics(queue_name=queue_name, max_size=max_size)
            return self.queues[queue_name]
    
    def queue_enqueue(self, queue_name: str, count: int = 1) -> None:
        """Registra enqueue em uma fila."""
        self.get_queue(queue_name).record_enqueue(count)
    
    def queue_dequeue(self, queue_name: str, count: int = 1) -> None:
        """Registra dequeue de uma fila."""
        self.get_queue(queue_name).record_dequeue(count)
    
    def queue_update_size(self, queue_name: str, size: int, max_size: int = 10000) -> None:
        """Atualiza tamanho de uma fila."""
        qm = self.get_queue(queue_name, max_size)
        qm.update_size(size)
    
    # -------------------------------------------------------------------------
    # DB
    # -------------------------------------------------------------------------
    
    def db_write(self, count: int = 1) -> None:
        """Registra escrita no DB."""
        self.db.record_write(count)
    
    def db_read(self, count: int = 1) -> None:
        """Registra leitura do DB."""
        self.db.record_read(count)
    
    def db_error(self) -> None:
        """Registra erro no DB."""
        self.db.record_error()
        self.inc("db_errors")
    
    def db_set_rows(self, rows: int) -> None:
        """Define contagem de rows do DB."""
        self.db.total_rows = rows
    
    def db_set_size(self, size_bytes: int) -> None:
        """Define tamanho do DB."""
        self.db.db_size_bytes = size_bytes
    
    def update_db(self, total_rows: int = None, size_bytes: int = None) -> None:
        """Update database metrics."""
        if total_rows is not None:
            self.db_set_rows(total_rows)
        if size_bytes is not None:
            self.db_set_size(size_bytes)
    
    # -------------------------------------------------------------------------
    # Events / Logging
    # -------------------------------------------------------------------------
    
    def log(self, level: EventLevel, area: str, message: str, extra: Optional[Dict[str, Any]] = None) -> None:
        """Registra um evento."""
        entry = EventLogEntry(
            timestamp=time.time(),
            level=level.value if isinstance(level, EventLevel) else str(level),
            area=area,
            message=message,
            extra=extra,
        )
        
        with self._lock:
            self.events.appendleft(entry)
        
        # Log para o logger padrão também
        log_msg = f"[{area}] {message}"
        if level == EventLevel.ERROR or level == EventLevel.CRITICAL:
            logger.error(log_msg)
        elif level == EventLevel.WARN:
            logger.warning(log_msg)
        elif level == EventLevel.INFO:
            logger.info(log_msg)
        else:
            logger.debug(log_msg)
        
        # Notificar listeners de alerta para erros
        if level in (EventLevel.ERROR, EventLevel.CRITICAL):
            self._notify_alert(level.value, area, message)
    
    def _notify_alert(self, level: str, area: str, message: str) -> None:
        """Notifica listeners de alerta."""
        for listener in self._alert_listeners:
            try:
                listener(level, area, message)
            except Exception:
                pass
    
    def add_alert_listener(self, listener: Callable[[str, str, str], None]) -> None:
        """Adiciona listener de alerta."""
        self._alert_listeners.append(listener)
    
    # -------------------------------------------------------------------------
    # Snapshot
    # -------------------------------------------------------------------------
    
    def snapshot(self) -> Dict[str, Any]:
        """Gera snapshot completo das métricas."""
        with self._lock:
            # Atualizar status dos fetchers
            for fm in self.fetchers.values():
                fm.update_status()
            
            return {
                "timestamp": time.time(),
                "uptime_s": int(time.time() - self.start_ts),
                "counters": dict(self.counters),
                "fetchers": {fid: fm.to_dict() for fid, fm in self.fetchers.items()},
                "queues": {qn: qm.to_dict() for qn, qm in self.queues.items()},
                "db": self.db.to_dict(),
                "events": [e.to_dict() for e in list(self.events)[:50]],
            }
    
    def snapshot_json(self) -> str:
        """Gera snapshot em JSON."""
        return json.dumps(self.snapshot(), indent=2, ensure_ascii=False)
    
    # -------------------------------------------------------------------------
    # Health Summary
    # -------------------------------------------------------------------------
    
    def health_summary(self) -> Dict[str, Any]:
        """Gera resumo de saúde do sistema."""
        with self._lock:
            fetcher_status = {}
            for fid, fm in self.fetchers.items():
                fm.update_status()
                fetcher_status[fid] = fm.status.value
            
            queue_fill = {}
            for qn, qm in self.queues.items():
                queue_fill[qn] = qm.fill_ratio
            
            # Determinar status geral
            overall = HealthStatus.OK
            if any(s == HealthStatus.ERROR.value for s in fetcher_status.values()):
                overall = HealthStatus.ERROR
            elif any(s == HealthStatus.STALE.value for s in fetcher_status.values()):
                overall = HealthStatus.STALE
            elif any(s == HealthStatus.WARN.value for s in fetcher_status.values()):
                overall = HealthStatus.WARN
            elif any(f > 0.9 for f in queue_fill.values()):
                overall = HealthStatus.WARN
            
            return {
                "overall": overall.value,
                "fetchers": fetcher_status,
                "queues": queue_fill,
                "db_rows": self.db.total_rows,
                "errors_total": sum(
                    self.counters.get(k, 0) 
                    for k in ["db_errors", "fetch_errors", "translation_errors", "analyzer_errors"]
                ),
            }
    
    # -------------------------------------------------------------------------
    # Status Line (para UI)
    # -------------------------------------------------------------------------
    
    def status_line(self) -> str:
        """Gera linha de status para UI."""
        with self._lock:
            parts = []
            
            # DB
            parts.append(f"DB:{self.db.total_rows}")
            
            # Queues
            for qn, qm in sorted(self.queues.items()):
                parts.append(f"{qn}:{qm.current_size}")
            
            # Contadores principais
            parts.append(f"In:{self.counters.get('ingested', 0)}")
            parts.append(f"St:{self.counters.get('stored', 0)}")
            parts.append(f"Dup:{self.counters.get('duplicates', 0)}")
            parts.append(f"Win:{self.counters.get('window_dropped', 0)}")
            
            # Fetchers com status
            for fid, fm in sorted(self.fetchers.items()):
                fm.update_status()
                age = int(time.time() - fm.last_heartbeat) if fm.last_heartbeat else -1
                parts.append(f"{fid}:{fm.status.value}({age}s)")
            
            return " | ".join(parts[:12])  # Limitar para não estourar UI


# ============================================================================
# Singleton Global
# ============================================================================

_global_metrics: Optional[TerminalMetrics] = None


def get_metrics() -> TerminalMetrics:
    """Obtém instância global de métricas."""
    global _global_metrics
    if _global_metrics is None:
        _global_metrics = TerminalMetrics()
    return _global_metrics


def set_metrics(metrics: TerminalMetrics) -> None:
    """Define instância global de métricas."""
    global _global_metrics
    _global_metrics = metrics
