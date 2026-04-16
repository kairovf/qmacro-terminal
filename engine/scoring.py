# engine/scoring.py - Sistema de Scoring e Tradução
# ============================================================================
# QMACRO Terminal v8.0 - Escala Institucional
# ============================================================================

from __future__ import annotations

import hashlib
import threading
import time
import logging
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger("qmacro.scoring")


# ============================================================================
# News Scorer
# ============================================================================

class NewsScorer:
    """
    Sistema de scoring de notícias.
    
    Componentes do score:
    - Source weight: peso por tipo de fonte
    - Theme factor: boost por keywords relevantes
    - Recency factor: decay exponencial por idade
    - Policy maker factor: boost para policy makers
    """
    
    def __init__(self, config: Dict[str, Any], db_manager: Any = None):
        self.config = config
        self.db = db_manager
        
        # Configurações
        self.halflife_min = float(config.get("score_halflife_minutes", 60))
        self.weights = config.get("score_weights", {
            "source": 35,
            "theme": 25,
            "recency": 30,
            "policy": 10,
        })
        self.source_weights = config.get("source_weights", {
            "TELEGRAM": 1.25,
            "NITTER": 1.20,
            "SCRAPER": 1.10,
            "RSS": 1.00,
            "OUTLOOK": 0.95,
        })
    
    def score(self, item: Dict[str, Any], config: Optional[Dict[str, Any]] = None) -> float:
        """Calcula score para um item."""
        config = config or self.config
        
        # Timestamp
        ts = item.get("timestamp")
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts)
            except Exception:
                ts = datetime.now(timezone.utc)
        if isinstance(ts, datetime) and ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if not isinstance(ts, datetime):
            ts = datetime.now(timezone.utc)
        
        title = str(item.get("title", ""))
        source = str(item.get("source", ""))
        
        # Calcular fatores
        rec = self._recency_factor(ts)
        srcf = self._source_factor(source)
        thm = self._theme_factor(title, config)
        pol = self._policy_factor(item)
        
        # Normalizar para 0-1
        source_part = min(1.0, max(0.0, (srcf - 0.7) / 0.8))
        theme_part = min(1.0, max(0.0, (thm - 0.9) / 0.4))
        policy_part = min(1.0, max(0.0, (pol - 0.9) / 0.4))
        recency_part = max(0.0, min(1.0, rec))
        
        # Calcular score ponderado
        w = self.weights
        raw = (
            float(w.get("source", 35)) * source_part +
            float(w.get("theme", 25)) * theme_part +
            float(w.get("policy", 10)) * policy_part +
            float(w.get("recency", 30)) * recency_part
        )
        
        return max(0.0, min(100.0, raw))
    
    def _recency_factor(self, ts: datetime) -> float:
        """Calcula fator de recência (decay exponencial)."""
        now = datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        
        age_min = max(0.0, (now - ts.astimezone(timezone.utc)).total_seconds() / 60.0)
        
        if self.halflife_min <= 0:
            return 1.0
        
        return 0.5 ** (age_min / self.halflife_min)
    
    def _source_factor(self, source: str) -> float:
        """Calcula fator de fonte."""
        src_upper = source.upper()
        
        for key, weight in (self.source_weights or {}).items():
            if key and key.upper() in src_upper:
                return float(weight)
        
        return 1.0
    
    def _theme_factor(self, title: str, config: Dict[str, Any]) -> float:
        """Calcula fator de tema."""
        title_lower = title.lower()
        
        # Verificar keywords de destaque
        highlight_kw = config.get("highlight_keywords", []) or []
        if any(str(k).lower() in title_lower for k in highlight_kw):
            return 1.25
        
        # Verificar categorias
        categories = config.get("categories", {}) or {}
        for cat_name, keywords in categories.items():
            if cat_name == "Geral":
                continue
            try:
                if any(str(k).lower() in title_lower for k in (keywords or [])):
                    return 1.10
            except Exception:
                continue
        
        return 1.0
    
    def _policy_factor(self, item: Dict[str, Any]) -> float:
        """Calcula fator de policy maker."""
        return 1.15 if item.get("policy_maker") else 1.0


# ============================================================================
# Translation Cache
# ============================================================================

class TranslationCache:
    """Cache de tradução com LRU em memória e persistência em DB."""
    
    def __init__(
        self, 
        db_manager: Any = None, 
        config: Dict[str, Any] = None,
        memory_size: int = 5000,
    ):
        self.db = db_manager
        self.config = config or {}
        self.enabled = True
        self.max_memory = memory_size
        
        self._lock = threading.Lock()
        self._lru: OrderedDict[str, str] = OrderedDict()
    
    def _hash(self, text: str, target: str = "pt") -> str:
        """Computa hash do texto."""
        h = hashlib.sha1()
        h.update(f"{target}::{text}".encode("utf-8", errors="ignore"))
        return h.hexdigest()
    
    def get(self, text: str, target: str = "pt") -> Optional[str]:
        """Obtém tradução do cache."""
        if not self.enabled or not text:
            return None
        
        key = self._hash(text, target)
        
        # Verificar memória
        with self._lock:
            if key in self._lru:
                # Move para final (mais recente)
                val = self._lru.pop(key)
                self._lru[key] = val
                return val
        
        # Verificar DB
        if self.db:
            try:
                val = self.db.get_translation(text, target)
                if val:
                    with self._lock:
                        self._lru[key] = val
                        self._evict_if_needed()
                    return val
            except Exception:
                pass
        
        return None
    
    def set(self, text: str, translated: str, target: str = "pt") -> None:
        """Salva tradução no cache."""
        if not self.enabled or not text or not translated:
            return
        
        key = self._hash(text, target)
        
        # Salvar em memória
        with self._lock:
            self._lru[key] = translated
            self._evict_if_needed()
        
        # Salvar em DB
        if self.db:
            try:
                self.db.set_translation(text, translated, target)
            except Exception:
                pass
    
    def _evict_if_needed(self) -> None:
        """Remove itens mais antigos se cache cheio."""
        while len(self._lru) > self.max_memory:
            self._lru.popitem(last=False)


# ============================================================================
# Translation Service
# ============================================================================

class TranslationService:
    """Serviço de tradução com cache."""
    
    def __init__(
        self, 
        db_manager: Any = None,
        config: Dict[str, Any] = None,
        metrics: Any = None,
        cache_enabled: bool = True,
        memory_size: int = 5000,
    ):
        config = config or {}
        self.db = db_manager
        self.metrics = metrics
        self.target = "pt"
        
        # Configurar cache
        if cache_enabled:
            self.cache = TranslationCache(db_manager, config, memory_size=memory_size)
        else:
            self.cache = None
        
        # Inicializar tradutor
        self._translator = None
        try:
            from deep_translator import GoogleTranslator
            self._translator = GoogleTranslator(source="auto", target=self.target)
            logger.info("TranslationService: GoogleTranslator inicializado")
        except ImportError:
            logger.warning("TranslationService: deep_translator não disponível")
        except Exception as e:
            logger.warning(f"TranslationService: Erro ao inicializar tradutor: {e}")
    
    def translate(self, text: str) -> str:
        """Traduz texto."""
        if not text:
            return ""
        
        # Verificar cache
        if self.cache:
            cached = self.cache.get(text, self.target)
            if cached:
                return cached
        
        # Sem tradutor disponível
        if not self._translator:
            return text
        
        try:
            translated = self._translator.translate(text)
            
            if translated and translated != text:
                if self.cache:
                    self.cache.set(text, translated, self.target)
                return translated
            
            return text
            
        except Exception as e:
            if self.metrics:
                self.metrics.inc("translation_errors")
            logger.warning(f"Translation error: {e}")
            return text
    
    def is_portuguese(self, text: str) -> bool:
        """Detecta se texto já está em português."""
        if not text:
            return True
        
        pt_indicators = [
            "de", "do", "da", "em", "no", "na", "para", "que", 
            "com", "não", "uma", "um", "os", "as", "pelo", "pela"
        ]
        
        words = text.lower().split()[:15]
        matches = sum(1 for w in words if w in pt_indicators)
        
        return matches >= 3


# ============================================================================
# Analyzer Service (DeepSeek)
# ============================================================================

class AnalyzerService:
    """Serviço de análise de sentimento via DeepSeek."""
    
    def __init__(
        self, 
        api_key: str = None,
        config: Dict[str, Any] = None, 
        metrics: Any = None,
        db_manager: Any = None,
        max_per_minute: int = 20,
        score_threshold: float = 70.0,
    ):
        self.config = config or {}
        self.metrics = metrics
        self.db = db_manager
        
        self.enabled = bool(api_key)
        self.max_per_minute = max_per_minute
        self.score_threshold = score_threshold
        
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, Dict[str, Any]] = OrderedDict()
        self._cache_max = 4000
        self._window: list = []
        
        # Inicializar analyzer
        self._analyzer = None
        if self.enabled:
            try:
                from qmacro_analyzer import SentimentAnalyzer
                analyzer_config = self.config.copy()
                analyzer_config['deepseek_api_key'] = api_key
                self._analyzer = SentimentAnalyzer(analyzer_config)
                logger.info("AnalyzerService: SentimentAnalyzer inicializado")
            except ImportError:
                self.enabled = False
                logger.warning("AnalyzerService: qmacro_analyzer não disponível")
            except Exception as e:
                self.enabled = False
                logger.warning(f"AnalyzerService: Erro ao inicializar: {e}")
    
    def _rate_ok(self) -> bool:
        """Verifica se está dentro do rate limit."""
        now = time.time()
        
        # Remover entradas antigas
        self._window = [ts for ts in self._window if now - ts < 60]
        
        return len(self._window) < self.max_per_minute
    
    def analyze_if_needed(self, title: str) -> Optional[Dict[str, Any]]:
        """Analisa título se necessário."""
        if not self.enabled or not self._analyzer:
            return None
        
        title = (title or "").strip()
        if not title:
            return None
        
        # Verificar cache
        with self._lock:
            if title in self._cache:
                val = self._cache.pop(title)
                self._cache[title] = val
                return val
        
        # Verificar rate limit
        if not self._rate_ok():
            return None
        
        try:
            self._window.append(time.time())
            
            # Verificar se é declaração de policy maker
            is_pm = self._analyzer.is_policy_maker_statement(title)
            
            if not is_pm:
                result = {"policy_maker": False}
            else:
                import json
                raw_json = self._analyzer.get_analysis(title)
                try:
                    parsed = json.loads(raw_json)
                except Exception:
                    parsed = {
                        "sentimento": "Erro",
                        "justificativa": raw_json,
                        "tipo_fonte": "N/A"
                    }
                result = {"policy_maker": True, "analysis": parsed}
            
            # Salvar no cache
            with self._lock:
                self._cache[title] = result
                while len(self._cache) > self._cache_max:
                    self._cache.popitem(last=False)
            
            return result
            
        except Exception as e:
            if self.metrics:
                self.metrics.inc("analyzer_errors")
            logger.warning(f"Analyzer error: {e}")
            return None
