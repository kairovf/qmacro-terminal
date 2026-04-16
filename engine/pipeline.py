# engine/pipeline.py - Pipeline de Ingestão com Backpressure
# ============================================================================
# QMACRO Terminal v8.0 - Escala Institucional
# ============================================================================

from __future__ import annotations

import queue
import threading
import time
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, List, Optional, Set
from enum import Enum

logger = logging.getLogger("qmacro.pipeline")


# ============================================================================
# Pipeline Stages
# ============================================================================

class PipelineStage(Enum):
    """Estágios do pipeline."""
    INGEST = "ingest"      # Coleta bruta
    DEDUPE = "dedupe"      # Deduplicação
    ENRICH = "enrich"      # Tradução, scoring, análise
    PERSIST = "persist"    # Escrita no DB
    UI = "ui"              # Notificação para UI


# ============================================================================
# Backpressure Controller
# ============================================================================

@dataclass
class BackpressureConfig:
    """Configuração de backpressure."""
    warn_threshold: float = 0.7
    critical_threshold: float = 0.9
    drop_threshold: float = 0.95


class BackpressureController:
    """
    Controlador de backpressure para o pipeline.
    
    Quando filas enchem:
    - warn_threshold: loga warning
    - critical_threshold: reduz velocidade de enrich
    - drop_threshold: dropa duplicados e mantém apenas headlines
    """
    
    def __init__(self, config: BackpressureConfig):
        self.config = config
        self._lock = threading.Lock()
        self._queue_fills: Dict[str, float] = {}
        self._mode = "normal"
    
    def update_fill(self, queue_name: str, fill_ratio: float) -> None:
        """Atualiza nível de preenchimento de uma fila."""
        with self._lock:
            self._queue_fills[queue_name] = fill_ratio
            self._update_mode()
    
    def _update_mode(self) -> None:
        """Atualiza modo de operação baseado nos fills."""
        max_fill = max(self._queue_fills.values()) if self._queue_fills else 0
        
        if max_fill >= self.config.drop_threshold:
            new_mode = "drop"
        elif max_fill >= self.config.critical_threshold:
            new_mode = "critical"
        elif max_fill >= self.config.warn_threshold:
            new_mode = "warn"
        else:
            new_mode = "normal"
        
        if new_mode != self._mode:
            logger.info(f"Backpressure mode: {self._mode} -> {new_mode} (max_fill={max_fill:.2%})")
            self._mode = new_mode
    
    @property
    def mode(self) -> str:
        return self._mode
    
    @property
    def should_drop_duplicates(self) -> bool:
        return self._mode in ("critical", "drop")
    
    @property
    def should_skip_enrich(self) -> bool:
        return self._mode == "drop"
    
    @property
    def should_throttle(self) -> bool:
        return self._mode in ("warn", "critical", "drop")


# ============================================================================
# Deduplication Service
# ============================================================================

class DeduplicationService:
    """
    Serviço de deduplicação com TTL e hash robusto.
    
    Usa:
    - Hash baseado em (source + normalized_link + title_prefix)
    - TTL para evitar crescimento infinito
    - Bucket por hora para cleanup eficiente
    """
    
    def __init__(self, ttl_hours: int = 24, max_size: int = 100000):
        self.ttl_hours = ttl_hours
        self.max_size = max_size
        self._lock = threading.Lock()
        self._seen: Dict[str, float] = {}  # hash -> timestamp
        self._cleanup_counter = 0
    
    def _compute_hash(self, item: Dict[str, Any]) -> str:
        """Computa hash para deduplicação."""
        import hashlib
        from db.database import normalize_link
        
        parts = [
            str(item.get("source", "")).strip().lower()[:50],
            normalize_link(str(item.get("link", ""))).lower(),
            str(item.get("title", "")).strip().lower()[:80],
        ]
        h = hashlib.sha256("|".join(parts).encode("utf-8", errors="ignore"))
        return h.hexdigest()[:24]
    
    def is_duplicate(self, item: Dict[str, Any]) -> bool:
        """Verifica se item é duplicado."""
        h = self._compute_hash(item)
        now = time.time()
        
        with self._lock:
            if h in self._seen:
                return True
            
            self._seen[h] = now
            
            # Cleanup periódico
            self._cleanup_counter += 1
            if self._cleanup_counter >= 1000:
                self._cleanup()
                self._cleanup_counter = 0
            
            return False
    
    def _cleanup(self) -> None:
        """Remove entradas expiradas."""
        now = time.time()
        cutoff = now - (self.ttl_hours * 3600)
        
        # Remover expirados
        expired = [k for k, v in self._seen.items() if v < cutoff]
        for k in expired:
            del self._seen[k]
        
        # Se ainda acima do limite, remover mais antigos
        if len(self._seen) > self.max_size:
            items = sorted(self._seen.items(), key=lambda x: x[1])
            to_remove = len(self._seen) - int(self.max_size * 0.8)
            for k, _ in items[:to_remove]:
                del self._seen[k]
        
        logger.debug(f"Dedupe cleanup: removidos {len(expired)}, total: {len(self._seen)}")
    
    @property
    def size(self) -> int:
        return len(self._seen)


# ============================================================================
# Pipeline Item
# ============================================================================

@dataclass
class PipelineItem:
    """Item no pipeline de processamento."""
    data: Dict[str, Any]
    stage: PipelineStage = PipelineStage.INGEST
    created_at: float = field(default_factory=time.time)
    attempts: int = 0
    error: Optional[str] = None
    
    @property
    def age_ms(self) -> float:
        return (time.time() - self.created_at) * 1000


# ============================================================================
# Pipeline Queue
# ============================================================================

class PipelineQueue:
    """
    Fila do pipeline com métricas e backpressure.
    """
    
    def __init__(
        self, 
        name: str, 
        maxsize: int = 10000,
        backpressure: Optional[BackpressureController] = None
    ):
        self.name = name
        self.maxsize = maxsize
        self._queue: queue.Queue = queue.Queue(maxsize=maxsize)
        self._backpressure = backpressure
        
        # Métricas
        self._enqueued = 0
        self._dequeued = 0
        self._dropped = 0
    
    def put(self, item: PipelineItem, timeout: float = 5.0) -> bool:
        """Coloca item na fila."""
        try:
            self._queue.put(item, timeout=timeout)
            self._enqueued += 1
            self._update_backpressure()
            return True
        except queue.Full:
            self._dropped += 1
            return False
    
    def get(self, timeout: float = 1.0) -> Optional[PipelineItem]:
        """Obtém item da fila."""
        try:
            item = self._queue.get(timeout=timeout)
            self._dequeued += 1
            self._update_backpressure()
            return item
        except queue.Empty:
            return None
    
    def get_nowait(self) -> Optional[PipelineItem]:
        """Obtém item sem esperar."""
        try:
            item = self._queue.get_nowait()
            self._dequeued += 1
            return item
        except queue.Empty:
            return None
    
    def _update_backpressure(self) -> None:
        """Atualiza controller de backpressure."""
        if self._backpressure:
            self._backpressure.update_fill(self.name, self.fill_ratio)
    
    @property
    def size(self) -> int:
        return self._queue.qsize()
    
    @property
    def fill_ratio(self) -> float:
        return self.size / max(1, self.maxsize)
    
    @property
    def is_full(self) -> bool:
        return self._queue.full()
    
    @property
    def is_empty(self) -> bool:
        return self._queue.empty()
    
    def stats(self) -> Dict[str, Any]:
        """Retorna estatísticas."""
        return {
            "name": self.name,
            "size": self.size,
            "maxsize": self.maxsize,
            "fill_pct": round(self.fill_ratio * 100, 1),
            "enqueued": self._enqueued,
            "dequeued": self._dequeued,
            "dropped": self._dropped,
        }


# ============================================================================
# Pipeline Processor Base
# ============================================================================

class PipelineProcessor(threading.Thread):
    """Base class para processadores do pipeline."""
    
    def __init__(
        self,
        name: str,
        input_queue: PipelineQueue,
        output_queue: Optional[PipelineQueue] = None,
        batch_size: int = 50,
        poll_timeout: float = 1.0,
    ):
        super().__init__(daemon=True, name=name)
        self.processor_name = name
        self.input_queue = input_queue
        self.output_queue = output_queue
        self.batch_size = batch_size
        self.poll_timeout = poll_timeout
        
        self._stop_event = threading.Event()
        self._processed = 0
        self._errors = 0
    
    def stop(self) -> None:
        """Solicita parada do processador."""
        self._stop_event.set()
    
    def process_item(self, item: PipelineItem) -> Optional[PipelineItem]:
        """Processa um item. Implementar nas subclasses."""
        raise NotImplementedError
    
    def run(self) -> None:
        """Loop principal do processador."""
        logger.info(f"Pipeline processor iniciado: {self.processor_name}")
        
        while not self._stop_event.is_set():
            try:
                item = self.input_queue.get(timeout=self.poll_timeout)
                if item is None:
                    continue
                
                try:
                    result = self.process_item(item)
                    self._processed += 1
                    
                    if result and self.output_queue:
                        if not self.output_queue.put(result):
                            logger.warning(f"{self.processor_name}: output queue full, item dropped")
                
                except Exception as e:
                    self._errors += 1
                    logger.error(f"{self.processor_name} error: {e}")
            
            except Exception as e:
                logger.error(f"{self.processor_name} loop error: {e}")
                time.sleep(1)
        
        logger.info(f"Pipeline processor finalizado: {self.processor_name}")
    
    def stats(self) -> Dict[str, Any]:
        """Retorna estatísticas."""
        return {
            "name": self.processor_name,
            "processed": self._processed,
            "errors": self._errors,
            "input_queue": self.input_queue.size,
            "output_queue": self.output_queue.size if self.output_queue else 0,
        }


# ============================================================================
# Ingest Processor
# ============================================================================

class IngestProcessor(PipelineProcessor):
    """
    Processador de ingestão.
    - Normaliza timestamps
    - Extrai URLs de texto
    - Limpa markdown básico
    """
    
    def __init__(
        self,
        input_queue: PipelineQueue,
        output_queue: PipelineQueue,
        config: Dict[str, Any],
    ):
        super().__init__("IngestProcessor", input_queue, output_queue)
        self.config = config
    
    def process_item(self, item: PipelineItem) -> Optional[PipelineItem]:
        """Processa item de ingestão."""
        data = item.data
        
        # Normalizar timestamp
        ts = data.get("timestamp")
        if isinstance(ts, datetime):
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            data["timestamp"] = ts.astimezone(timezone.utc)
            data["timestamp_epoch"] = int(ts.timestamp())
        elif isinstance(ts, str):
            try:
                dt = datetime.fromisoformat(ts)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                data["timestamp"] = dt.astimezone(timezone.utc)
                data["timestamp_epoch"] = int(dt.timestamp())
            except Exception:
                now = datetime.now(timezone.utc)
                data["timestamp"] = now
                data["timestamp_epoch"] = int(now.timestamp())
        else:
            now = datetime.now(timezone.utc)
            data["timestamp"] = now
            data["timestamp_epoch"] = int(now.timestamp())
        
        # Normalizar link
        from db.database import normalize_link
        data["normalized_link"] = normalize_link(str(data.get("link", "")))
        
        # Extrair título limpo
        title = str(data.get("title", "")).strip()
        title = self._strip_markdown(title)
        data["title"] = title[:500]  # Limitar tamanho
        
        item.stage = PipelineStage.DEDUPE
        return item
    
    def _strip_markdown(self, text: str) -> str:
        """Remove markdown básico."""
        import re
        if not text:
            return ""
        # Remove markdown links
        text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
        # Remove bold/italic
        text = text.replace("**", "").replace("__", "").replace("*", "").replace("`", "")
        return " ".join(text.split()).strip()


# ============================================================================
# Dedupe Processor
# ============================================================================

class DedupeProcessor(PipelineProcessor):
    """Processador de deduplicação."""
    
    def __init__(
        self,
        input_queue: PipelineQueue,
        output_queue: PipelineQueue,
        dedupe_service: DeduplicationService,
        metrics: Any,
    ):
        super().__init__("DedupeProcessor", input_queue, output_queue)
        self.dedupe = dedupe_service
        self.metrics = metrics
    
    def process_item(self, item: PipelineItem) -> Optional[PipelineItem]:
        """Verifica duplicação."""
        if self.dedupe.is_duplicate(item.data):
            if self.metrics:
                self.metrics.inc("duplicates")
            return None
        
        item.stage = PipelineStage.ENRICH
        return item


# ============================================================================
# Enrich Processor
# ============================================================================

class EnrichProcessor(PipelineProcessor):
    """
    Processador de enriquecimento.
    - Tradução
    - Scoring
    - Análise de sentiment (opcional)
    """
    
    def __init__(
        self,
        input_queue: PipelineQueue,
        output_queue: PipelineQueue,
        config: Dict[str, Any],
        translation_service: Any,
        scorer: Any,
        analyzer: Any = None,
        backpressure: Optional[BackpressureController] = None,
    ):
        super().__init__("EnrichProcessor", input_queue, output_queue)
        self.config = config
        self.translator = translation_service
        self.scorer = scorer
        self.analyzer = analyzer
        self.backpressure = backpressure
    
    def process_item(self, item: PipelineItem) -> Optional[PipelineItem]:
        """Enriquece item."""
        data = item.data
        
        # Skip enrich em modo drop
        if self.backpressure and self.backpressure.should_skip_enrich:
            item.stage = PipelineStage.PERSIST
            return item
        
        # Traduzir título se necessário
        if self.translator:
            title = data.get("title", "")
            # Detectar se é inglês (heurística simples)
            if title and not self._is_portuguese(title):
                try:
                    translated = self.translator.translate(title)
                    if translated and translated != title:
                        data["title_original"] = title
                        data["title"] = translated
                except Exception:
                    pass
        
        # Calcular score
        if self.scorer:
            try:
                data["score"] = self.scorer.score(data, self.config)
            except Exception:
                data["score"] = 0.0
        
        # Análise de sentiment (se habilitado e score alto)
        if self.analyzer and data.get("score", 0) >= self.config.get("analyzer_score_threshold", 70):
            try:
                analysis = self.analyzer.analyze_if_needed(data.get("title", ""))
                if analysis:
                    data["analysis"] = analysis
                    if analysis.get("policy_maker"):
                        data["policy_maker"] = True
            except Exception:
                pass
        
        item.stage = PipelineStage.PERSIST
        return item
    
    def _is_portuguese(self, text: str) -> bool:
        """Heurística simples para detectar português."""
        pt_indicators = ["de", "do", "da", "em", "no", "na", "para", "que", "com", "não"]
        words = text.lower().split()[:10]
        matches = sum(1 for w in words if w in pt_indicators)
        return matches >= 2


# ============================================================================
# Persist Processor
# ============================================================================

class PersistProcessor(PipelineProcessor):
    """Processador de persistência no DB."""
    
    def __init__(
        self,
        input_queue: PipelineQueue,
        output_queue: PipelineQueue,
        db_manager: Any,
        metrics: Any,
    ):
        super().__init__("PersistProcessor", input_queue, output_queue, batch_size=100)
        self.db = db_manager
        self.metrics = metrics
        self._persist_count = 0
        self._duplicate_count = 0
        self._error_count = 0
        self._last_log_time = time.time()
    
    def process_item(self, item: PipelineItem) -> Optional[PipelineItem]:
        """Persiste item no DB."""
        try:
            row_id = self.db.add_news(item.data)
            
            if row_id:
                self._persist_count += 1
                if self.metrics:
                    self.metrics.inc("stored")
                    self.metrics.db_write()
                
                # Log progress every 50 items or 30 seconds
                if self._persist_count % 50 == 0 or (time.time() - self._last_log_time) > 30:
                    logger.info(f"PERSIST: {self._persist_count} stored, {self._duplicate_count} dupes, {self._error_count} errors")
                    self._last_log_time = time.time()
                
                item.stage = PipelineStage.UI
                return item
            else:
                # Duplicado no DB
                self._duplicate_count += 1
                if self.metrics:
                    self.metrics.inc("duplicates")
                return None
        
        except Exception as e:
            self._error_count += 1
            error_msg = str(e)
            
            # If table doesn't exist, try to create it
            if "no such table" in error_msg.lower():
                logger.warning(f"PERSIST: Table missing, attempting to create...")
                try:
                    # Retry once after ensuring schema
                    if hasattr(self.db, '_create_news_table'):
                        with self.db.write_connection() as conn:
                            self.db._create_news_table(conn.cursor())
                        # Retry the insert
                        row_id = self.db.add_news(item.data)
                        if row_id:
                            self._persist_count += 1
                            logger.info(f"PERSIST: Retry successful after schema fix")
                            item.stage = PipelineStage.UI
                            return item
                except Exception as retry_err:
                    logger.error(f"PERSIST: Retry failed: {retry_err}")
            
            if self.metrics:
                self.metrics.db_error()
            logger.error(f"Persist error: {e}")
            return None


# ============================================================================
# Pipeline Orchestrator
# ============================================================================

class PipelineOrchestrator:
    """
    Orquestrador do pipeline de processamento.
    
    Gerencia:
    - Filas entre estágios
    - Processadores
    - Backpressure
    - Métricas
    """
    
    def __init__(
        self, 
        config: Dict[str, Any], 
        metrics: Any = None,
        db_manager: Any = None,
        scorer: Any = None,
        translator: Any = None,
        analyzer: Any = None,
    ):
        self.config = config
        self.metrics = metrics
        self.db_manager = db_manager
        self.scorer = scorer
        self.translator = translator
        self.analyzer = analyzer
        
        # Backpressure
        self.backpressure = BackpressureController(BackpressureConfig(
            warn_threshold=config.get("backpressure_warn_threshold", 0.7),
            critical_threshold=config.get("backpressure_critical_threshold", 0.9),
            drop_threshold=config.get("backpressure_drop_duplicates_at", 0.95),
        ))
        
        # Deduplicação
        self.dedupe_service = DeduplicationService(
            ttl_hours=int(config.get("ui_only_last_hours", 24)),
            max_size=100000
        )
        
        # Filas
        self.ingest_queue = PipelineQueue(
            "ingest", 
            maxsize=config.get("ingest_queue_max", 10000),
            backpressure=self.backpressure
        )
        self.dedupe_queue = PipelineQueue(
            "dedupe",
            maxsize=config.get("ingest_queue_max", 10000),
            backpressure=self.backpressure
        )
        self.enrich_queue = PipelineQueue(
            "enrich",
            maxsize=config.get("enrich_queue_max", 5000),
            backpressure=self.backpressure
        )
        self.persist_queue = PipelineQueue(
            "persist",
            maxsize=config.get("persist_queue_max", 8000),
            backpressure=self.backpressure
        )
        self.ui_queue = PipelineQueue(
            "ui",
            maxsize=config.get("ui_queue_max", 8000),
            backpressure=self.backpressure
        )
        
        # Processadores (inicializados depois)
        self._processors: List[PipelineProcessor] = []
        self._started = False
        
        # Auto-setup if db_manager provided
        if db_manager:
            self.setup_processors(
                db_manager=db_manager,
                translation_service=translator,
                scorer=scorer,
                analyzer=analyzer,
            )
    
    def setup_processors(
        self,
        db_manager: Any,
        translation_service: Any = None,
        scorer: Any = None,
        analyzer: Any = None,
    ) -> None:
        """Configura processadores do pipeline."""
        self._processors = [
            IngestProcessor(self.ingest_queue, self.dedupe_queue, self.config),
            DedupeProcessor(self.dedupe_queue, self.enrich_queue, self.dedupe_service, self.metrics),
            EnrichProcessor(
                self.enrich_queue, self.persist_queue, self.config,
                translation_service, scorer, analyzer, self.backpressure
            ),
            PersistProcessor(self.persist_queue, self.ui_queue, db_manager, self.metrics),
        ]
    
    def start(self) -> None:
        """Inicia todos os processadores."""
        if self._started:
            return
        
        for proc in self._processors:
            proc.start()
        
        self._started = True
        logger.info("Pipeline iniciado")
    
    def stop(self) -> None:
        """Para todos os processadores."""
        for proc in self._processors:
            proc.stop()
        
        for proc in self._processors:
            proc.join(timeout=5)
        
        self._started = False
        logger.info("Pipeline finalizado")
    
    def submit(self, item: Dict[str, Any]) -> bool:
        """Submete item para processamento."""
        if self.metrics:
            self.metrics.inc("ingested")
        
        pipeline_item = PipelineItem(data=item, stage=PipelineStage.INGEST)
        return self.ingest_queue.put(pipeline_item)
    
    def get_ui_item(self, timeout: float = 0.1) -> Optional[Dict[str, Any]]:
        """Obtém item processado para UI."""
        item = self.ui_queue.get(timeout=timeout)
        if item:
            if self.metrics:
                self.metrics.inc("displayed")
            return item.data
        return None
    
    def get_ui_items_batch(self, max_items: int = 50, timeout: float = 0.1) -> List[Dict[str, Any]]:
        """Obtém batch de itens para UI."""
        items = []
        deadline = time.time() + timeout
        
        while len(items) < max_items and time.time() < deadline:
            item = self.ui_queue.get_nowait()
            if item:
                items.append(item.data)
                if self.metrics:
                    self.metrics.inc("displayed")
            else:
                break
        
        return items
    
    def stats(self) -> Dict[str, Any]:
        """Retorna estatísticas do pipeline."""
        return {
            "backpressure_mode": self.backpressure.mode,
            "dedupe_size": self.dedupe_service.size,
            "queues": {
                "ingest": self.ingest_queue.stats(),
                "dedupe": self.dedupe_queue.stats(),
                "enrich": self.enrich_queue.stats(),
                "persist": self.persist_queue.stats(),
                "ui": self.ui_queue.stats(),
            },
            "processors": [p.stats() for p in self._processors],
        }
