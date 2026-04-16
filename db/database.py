# db/database.py - Camada de Banco de Dados com Governança Institucional
# ============================================================================
# QMACRO Terminal v8.0 - Escala Institucional
# ============================================================================

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
import logging
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

logger = logging.getLogger("qmacro.db")


# ============================================================================
# Constants
# ============================================================================

TRACKING_QUERY_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "utm_id", "utm_name", "utm_referrer", "fbclid", "gclid", "igshid",
    "mc_cid", "mc_eid", "ref", "source", "s", "ref_src"
}

DB_SCHEMA_VERSION = 3


# ============================================================================
# URL Normalization
# ============================================================================

def normalize_link(url: str) -> str:
    """Normaliza URL removendo parâmetros de tracking."""
    if not url:
        return ""
    try:
        p = urlparse(url.strip())
        q = [(k, v) for (k, v) in parse_qsl(p.query, keep_blank_values=True)
             if k.lower() not in TRACKING_QUERY_PARAMS]
        new_query = urlencode(q, doseq=True)
        p2 = p._replace(query=new_query, fragment="")
        return urlunparse(p2)
    except Exception:
        return url.strip()


def compute_item_hash(item: Dict[str, Any]) -> str:
    """Computa hash único para um item de notícia."""
    parts = [
        str(item.get("source", "")).strip().lower(),
        normalize_link(str(item.get("link", ""))),
        str(item.get("title", "")).strip()[:100].lower(),
    ]
    h = hashlib.sha256("|".join(parts).encode("utf-8", errors="ignore"))
    return h.hexdigest()[:32]


# ============================================================================
# Database Connection Manager
# ============================================================================

class DatabaseManager:
    """
    Gerenciador de banco de dados com governança institucional.
    
    Features:
    - WAL mode para melhor concorrência
    - Busy timeout para evitar locks
    - Pool de conexões thread-local
    - Migrations versionadas
    - Manutenção automática (vacuum, optimize, retention)
    """
    
    def __init__(
        self, 
        db_path: str = "qmacro_news.db",
        enable_wal: bool = True,
        busy_timeout_ms: int = 30000,
        retention_days: int = 90,
        config: Optional[Dict[str, Any]] = None,
    ):
        # Validate and normalize db_path
        if not db_path or db_path.strip() == "":
            db_path = "qmacro_news.db"
        self.db_path = db_path
        self.db_path_absolute = os.path.abspath(db_path)
        
        self.config = config or {}
        self._local = threading.local()
        self._write_lock = threading.Lock()
        
        # Configurações
        self.enable_wal = enable_wal
        self.busy_timeout_ms = busy_timeout_ms
        self.retention_days = retention_days
        
        # Metrics reference
        self._metrics = None
        
        # Maintenance worker
        self._maintenance_thread: Optional[threading.Thread] = None
        self._maintenance_stop = threading.Event()
        self._maintenance_interval = self.config.get("db_maintenance_interval_seconds", 3600)
        
        # Inicializar DB
        self._init_db()
    
    def set_metrics(self, metrics) -> None:
        """Set metrics collector reference."""
        self._metrics = metrics
    
    def start_maintenance(self) -> None:
        """Start background maintenance worker."""
        if self._maintenance_thread and self._maintenance_thread.is_alive():
            return
        
        self._maintenance_stop.clear()
        self._maintenance_thread = threading.Thread(
            target=self._maintenance_loop,
            name="db-maintenance",
            daemon=True
        )
        self._maintenance_thread.start()
        logger.info("Database maintenance worker started")
    
    def stop_maintenance(self) -> None:
        """Stop background maintenance worker."""
        self._maintenance_stop.set()
        if self._maintenance_thread:
            self._maintenance_thread.join(timeout=5)
            logger.info("Database maintenance worker stopped")
    
    def _maintenance_loop(self) -> None:
        """Background maintenance loop."""
        while not self._maintenance_stop.wait(timeout=self._maintenance_interval):
            try:
                self._run_maintenance()
            except Exception as e:
                logger.error(f"Maintenance error: {e}")
    
    def _run_maintenance(self) -> None:
        """Run maintenance tasks."""
        # Verify schema exists before running maintenance
        try:
            with self.connection() as conn:
                cursor = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='news'"
                )
                if not cursor.fetchone():
                    logger.warning("Maintenance skipped: 'news' table not found")
                    return
        except Exception as e:
            logger.warning(f"Maintenance skipped: schema check failed: {e}")
            return
        
        logger.debug("Running database maintenance...")
        
        # Prune old records
        cutoff = int(time.time()) - (self.retention_days * 86400)
        with self.write_connection() as conn:
            cursor = conn.execute(
                "DELETE FROM news WHERE timestamp_epoch < ?",
                (cutoff,)
            )
            deleted = cursor.rowcount
            if deleted > 0:
                logger.info(f"Pruned {deleted} old records")
        
        # Incremental vacuum
        try:
            with self.connection() as conn:
                conn.execute("PRAGMA incremental_vacuum(2000);")
        except Exception:
            pass
        
        # Update metrics
        if self._metrics:
            self._update_metrics()
    
    def _update_metrics(self) -> None:
        """Update database metrics."""
        if not self._metrics:
            return
        
        try:
            with self.connection() as conn:
                cursor = conn.execute("SELECT COUNT(*) FROM news")
                row_count = cursor.fetchone()[0]
                
            size_bytes = os.path.getsize(self.db_path) if os.path.exists(self.db_path) else 0
            
            if hasattr(self._metrics, 'update_db'):
                self._metrics.update_db(
                    total_rows=row_count,
                    size_bytes=size_bytes,
                )
        except Exception as e:
            logger.warning(f"Failed to update metrics: {e}")
    
    def _get_connection(self) -> sqlite3.Connection:
        """Obtém conexão thread-local."""
        if not hasattr(self._local, "conn") or self._local.conn is None:
            self._local.conn = self._create_connection()
        return self._local.conn
    
    def _create_connection(self) -> sqlite3.Connection:
        """Cria nova conexão com configurações otimizadas."""
        conn = sqlite3.connect(self.db_path, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        
        # Pragmas de performance
        conn.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms};")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        conn.execute("PRAGMA cache_size = -64000;")  # 64MB cache
        
        if self.enable_wal:
            try:
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("PRAGMA synchronous = NORMAL;")
                conn.execute("PRAGMA wal_autocheckpoint = 1000;")
            except Exception as e:
                logger.warning(f"Falha ao habilitar WAL: {e}")
        
        try:
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL;")
        except Exception:
            pass
        
        return conn
    
    @contextmanager
    def connection(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager para conexão."""
        conn = self._get_connection()
        try:
            yield conn
        except Exception:
            conn.rollback()
            raise
    
    @contextmanager
    def write_connection(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager para conexão de escrita (com lock)."""
        with self._write_lock:
            conn = self._get_connection()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
    
    def _init_db(self) -> None:
        """Inicializa schema do banco de dados."""
        logger.info(f"Initializing database:")
        logger.info(f"  db_path: {self.db_path}")
        logger.info(f"  absolute: {self.db_path_absolute}")
        
        self.ensure_schema()
        
        # Verify with health check
        if not self.health_check():
            raise RuntimeError(f"Database health check failed: {self.db_path_absolute}")
        
        logger.info(f"Database ready: {self.db_path_absolute}")
    
    def ensure_schema(self) -> bool:
        """Ensure all required tables and indexes exist."""
        try:
            with self.write_connection() as conn:
                cur = conn.cursor()
                
                # Check existing tables
                cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
                existing_tables = {row[0] for row in cur.fetchall()}
                logger.info(f"  existing tables: {existing_tables}")
                
                # Create news table if missing
                if 'news' not in existing_tables:
                    logger.info("  creating 'news' table...")
                    self._create_news_table(cur)
                
                # Create other tables
                self._create_support_tables(cur)
                
                # Verify news table exists now
                cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='news'")
                if not cur.fetchone():
                    logger.error("FATAL: Failed to create 'news' table!")
                    return False
                
                # Update schema version
                self._set_meta(cur, "schema_version", str(DB_SCHEMA_VERSION))
                self._run_migrations(cur)
                
                return True
                
        except Exception as e:
            logger.error(f"ensure_schema failed: {e}")
            return False
    
    def health_check(self) -> bool:
        """Validate database is operational."""
        try:
            with self.connection() as conn:
                cur = conn.cursor()
                
                # Check file exists
                if not os.path.exists(self.db_path_absolute):
                    logger.error(f"DB file not found: {self.db_path_absolute}")
                    return False
                
                # Check news table exists
                cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='news'")
                if not cur.fetchone():
                    logger.error("health_check: 'news' table missing")
                    return False
                
                # Check we can query the table
                cur.execute("SELECT COUNT(*) FROM news")
                count = cur.fetchone()[0]
                
                # Check file size
                size_bytes = os.path.getsize(self.db_path_absolute)
                
                logger.info(f"  health_check OK: {count} rows, {size_bytes} bytes")
                return True
                
        except Exception as e:
            logger.error(f"health_check failed: {e}")
            return False
    
    def _create_support_tables(self, cur: sqlite3.Cursor) -> None:
        """Create support tables (translation cache, fulltext cache, meta)."""
        # Translation cache
        cur.execute("""
            CREATE TABLE IF NOT EXISTS translation_cache (
                hash TEXT PRIMARY KEY,
                translated TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_trans_created ON translation_cache (created_at);")
        
        # Fulltext cache
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fulltext_cache (
                url_hash TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                content TEXT,
                fetched_at INTEGER NOT NULL,
                status TEXT DEFAULT 'ok'
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_fulltext_fetched ON fulltext_cache (fetched_at);")
        
        # Meta table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at INTEGER DEFAULT (strftime('%s', 'now'))
            )
        """)
    
    def _run_migrations(self, cur: sqlite3.Cursor) -> None:
        """Executa migrations pendentes."""
        current = int(self._get_meta(cur, "schema_version") or "1")
        
        if current < 2:
            # Migration v2: adicionar colunas de fulltext
            try:
                cur.execute("ALTER TABLE news ADD COLUMN fulltext TEXT;")
            except Exception:
                pass
            try:
                cur.execute("ALTER TABLE news ADD COLUMN fulltext_fetched_at INTEGER;")
            except Exception:
                pass
        
        if current < 3:
            # Migration v3: adicionar item_hash
            try:
                cur.execute("ALTER TABLE news ADD COLUMN item_hash TEXT;")
                cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_news_hash ON news (item_hash);")
            except Exception:
                pass
        
        self._set_meta(cur, "schema_version", str(DB_SCHEMA_VERSION))
    
    def _get_meta(self, cur: sqlite3.Cursor, key: str) -> Optional[str]:
        """Obtém valor de metadado."""
        try:
            cur.execute("SELECT value FROM meta WHERE key = ?", (key,))
            row = cur.fetchone()
            return row["value"] if row else None
        except Exception:
            return None
    
    def _set_meta(self, cur: sqlite3.Cursor, key: str, value: str) -> None:
        """Define valor de metadado."""
        cur.execute("""
            INSERT INTO meta (key, value, updated_at) 
            VALUES (?, ?, strftime('%s', 'now'))
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (key, value))
    
    # -------------------------------------------------------------------------
    # News Operations
    # -------------------------------------------------------------------------
    
    def is_duplicate(self, item: Dict[str, Any]) -> bool:
        """Verifica se item é duplicado."""
        item_hash = compute_item_hash(item)
        
        with self.connection() as conn:
            cur = conn.cursor()
            
            # Verificar por hash
            cur.execute("SELECT 1 FROM news WHERE item_hash = ? LIMIT 1", (item_hash,))
            if cur.fetchone():
                return True
            
            # Fallback: verificar por link normalizado
            norm_link = normalize_link(str(item.get("link", "")))
            if norm_link:
                cur.execute("SELECT 1 FROM news WHERE normalized_link = ? LIMIT 1", (norm_link,))
                if cur.fetchone():
                    return True
        
        return False
    
    def add_news(self, item: Dict[str, Any]) -> Optional[int]:
        """Adiciona notícia ao banco."""
        # Preparar timestamp
        ts = item.get("timestamp")
        if isinstance(ts, datetime):
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            ts_dt = ts.astimezone(timezone.utc)
        elif isinstance(ts, str):
            try:
                ts_dt = datetime.fromisoformat(ts)
                if ts_dt.tzinfo is None:
                    ts_dt = ts_dt.replace(tzinfo=timezone.utc)
            except Exception:
                ts_dt = datetime.now(timezone.utc)
        else:
            ts_dt = datetime.now(timezone.utc)
        
        timestamp_epoch = int(ts_dt.timestamp())
        timestamp_str = ts_dt.isoformat()
        
        # Preparar dados
        item_hash = compute_item_hash(item)
        norm_link = normalize_link(str(item.get("link", "")))
        raw_data = json.dumps(item, ensure_ascii=False, default=str)
        analysis_json = ""
        if item.get("analysis"):
            analysis_json = json.dumps(item["analysis"], ensure_ascii=False)
        
        with self.write_connection() as conn:
            cur = conn.cursor()
            
            # Ensure table exists
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='news'")
            if not cur.fetchone():
                logger.warning("Table 'news' not found, creating...")
                self._create_news_table(cur)
            
            try:
                cur.execute("""
                    INSERT INTO news (
                        item_hash, title, timestamp, timestamp_epoch, source,
                        summary, link, normalized_link, region,
                        is_priority, is_data, is_corporate, score,
                        analysis_json, raw_data
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    item_hash,
                    str(item.get("title", "")),
                    timestamp_str,
                    timestamp_epoch,
                    str(item.get("source", "N/A")),
                    str(item.get("summary", "")),
                    str(item.get("link", "")),
                    norm_link,
                    str(item.get("region", "Global")),
                    bool(item.get("is_priority", False)),
                    bool(item.get("is_data", False)),
                    bool(item.get("is_corporate", False)),
                    float(item.get("score", 0.0)),
                    analysis_json,
                    raw_data,
                ))
                return cur.lastrowid
            except sqlite3.IntegrityError:
                # Duplicado
                return None
    
    def _create_news_table(self, cur: sqlite3.Cursor) -> None:
        """Create the news table with all indexes."""
        cur.execute("""
            CREATE TABLE IF NOT EXISTS news (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_hash TEXT UNIQUE,
                title TEXT NOT NULL,
                translated_title TEXT,
                timestamp TEXT NOT NULL,
                timestamp_epoch INTEGER NOT NULL,
                source TEXT,
                summary TEXT,
                link TEXT NOT NULL,
                normalized_link TEXT,
                region TEXT DEFAULT 'Global',
                category TEXT DEFAULT 'MACRO',
                is_priority BOOLEAN DEFAULT 0,
                is_data BOOLEAN DEFAULT 0,
                is_corporate BOOLEAN DEFAULT 0,
                is_highlight BOOLEAN DEFAULT 0,
                policy_maker BOOLEAN DEFAULT 0,
                score REAL DEFAULT 0.0,
                analysis_json TEXT,
                fulltext TEXT,
                fulltext_fetched_at INTEGER,
                raw_data TEXT,
                created_at INTEGER DEFAULT (strftime('%s', 'now'))
            )
        """)
        # Create all indexes
        cur.execute("CREATE INDEX IF NOT EXISTS idx_news_ts_epoch ON news (timestamp_epoch DESC);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_news_source_ts ON news (source, timestamp_epoch DESC);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_news_norm_link ON news (normalized_link);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_news_hash ON news (item_hash);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_news_score ON news (score DESC);")
        logger.info("Created news table with indexes")
    
    def get_news(
        self,
        limit: int = 500,
        window_hours: Optional[float] = 24.0,
        source_filter: Optional[str] = None,
        min_score: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Obtém notícias do banco."""
        with self.connection() as conn:
            cur = conn.cursor()
            
            conditions = []
            params = []
            
            if window_hours and window_hours > 0:
                threshold = int(time.time()) - int(window_hours * 3600)
                conditions.append("timestamp_epoch >= ?")
                params.append(threshold)
            
            if source_filter:
                conditions.append("source LIKE ?")
                params.append(f"%{source_filter}%")
            
            if min_score is not None:
                conditions.append("score >= ?")
                params.append(min_score)
            
            where_clause = " AND ".join(conditions) if conditions else "1=1"
            
            cur.execute(f"""
                SELECT raw_data, score, fulltext 
                FROM news 
                WHERE {where_clause}
                ORDER BY timestamp_epoch DESC 
                LIMIT ?
            """, (*params, limit))
            
            results = []
            for row in cur.fetchall():
                try:
                    item = json.loads(row["raw_data"])
                    # Converter timestamp string para datetime
                    if isinstance(item.get("timestamp"), str):
                        try:
                            dt = datetime.fromisoformat(item["timestamp"])
                            if dt.tzinfo is None:
                                dt = dt.replace(tzinfo=timezone.utc)
                            item["timestamp"] = dt.astimezone(timezone.utc)
                        except Exception:
                            item["timestamp"] = datetime.now(timezone.utc)
                    
                    item["score"] = row["score"] or 0.0
                    if row["fulltext"]:
                        item["fulltext"] = row["fulltext"]
                    
                    results.append(item)
                except Exception:
                    continue
            
            return results
    
    def update_summary(self, link: str, summary: str) -> bool:
        """Atualiza summary de uma notícia."""
        norm_link = normalize_link(link)
        if not norm_link or not summary:
            return False
        
        with self.write_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                UPDATE news 
                SET summary = ?, fulltext = ?, fulltext_fetched_at = ?
                WHERE normalized_link = ?
            """, (summary, summary, int(time.time()), norm_link))
            return cur.rowcount > 0
    
    def count_rows(self) -> int:
        """Conta total de registros."""
        with self.connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(1) FROM news")
            return int(cur.fetchone()[0])
    
    def get_db_size(self) -> int:
        """Obtém tamanho do banco em bytes."""
        try:
            return os.path.getsize(self.db_path)
        except Exception:
            return 0
    
    # -------------------------------------------------------------------------
    # Translation Cache
    # -------------------------------------------------------------------------
    
    def get_translation(self, text: str, target: str = "pt") -> Optional[str]:
        """Obtém tradução do cache."""
        h = hashlib.sha1()
        h.update(f"{target}::{text}".encode("utf-8", errors="ignore"))
        key = h.hexdigest()
        
        with self.connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT translated FROM translation_cache WHERE hash = ?", (key,))
            row = cur.fetchone()
            return row["translated"] if row else None
    
    def set_translation(self, text: str, translated: str, target: str = "pt") -> None:
        """Salva tradução no cache."""
        h = hashlib.sha1()
        h.update(f"{target}::{text}".encode("utf-8", errors="ignore"))
        key = h.hexdigest()
        
        with self.write_connection() as conn:
            conn.execute("""
                INSERT INTO translation_cache (hash, translated, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(hash) DO UPDATE SET translated = excluded.translated
            """, (key, translated, int(time.time())))
    
    # -------------------------------------------------------------------------
    # Fulltext Cache
    # -------------------------------------------------------------------------
    
    def get_fulltext(self, url: str) -> Optional[str]:
        """Obtém fulltext do cache."""
        h = hashlib.sha256(url.encode("utf-8", errors="ignore")).hexdigest()[:32]
        
        with self.connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT content FROM fulltext_cache WHERE url_hash = ?", (h,))
            row = cur.fetchone()
            return row["content"] if row else None
    
    def set_fulltext(self, url: str, content: str, status: str = "ok") -> None:
        """Salva fulltext no cache."""
        h = hashlib.sha256(url.encode("utf-8", errors="ignore")).hexdigest()[:32]
        
        with self.write_connection() as conn:
            conn.execute("""
                INSERT INTO fulltext_cache (url_hash, url, content, fetched_at, status)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(url_hash) DO UPDATE SET 
                    content = excluded.content, 
                    fetched_at = excluded.fetched_at,
                    status = excluded.status
            """, (h, url, content, int(time.time()), status))
    
    # -------------------------------------------------------------------------
    # Maintenance
    # -------------------------------------------------------------------------
    
    def prune_old_news(self, retention_days: Optional[int] = None) -> int:
        """Remove notícias antigas."""
        days = retention_days or self.retention_days
        threshold = int(time.time()) - (days * 86400)
        
        with self.write_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM news WHERE timestamp_epoch < ?", (threshold,))
            deleted = cur.rowcount or 0
            
            if deleted > 0:
                logger.info(f"Retention: {deleted} registros removidos (> {days} dias)")
            
            return deleted
    
    def prune_translation_cache(self, max_age_days: int = 30) -> int:
        """Remove traduções antigas do cache."""
        threshold = int(time.time()) - (max_age_days * 86400)
        
        with self.write_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM translation_cache WHERE created_at < ?", (threshold,))
            return cur.rowcount or 0
    
    def prune_fulltext_cache(self, max_age_days: int = 7) -> int:
        """Remove fulltext antigos do cache."""
        threshold = int(time.time()) - (max_age_days * 86400)
        
        with self.write_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM fulltext_cache WHERE fetched_at < ?", (threshold,))
            return cur.rowcount or 0
    
    def incremental_vacuum(self, pages: int = 2000) -> None:
        """Executa vacuum incremental."""
        try:
            with self.connection() as conn:
                conn.execute(f"PRAGMA incremental_vacuum({pages});")
        except Exception as e:
            logger.warning(f"Falha no incremental_vacuum: {e}")
    
    def optimize(self) -> None:
        """Executa PRAGMA optimize."""
        try:
            with self.connection() as conn:
                conn.execute("PRAGMA optimize;")
        except Exception as e:
            logger.warning(f"Falha no optimize: {e}")
    
    def checkpoint(self) -> None:
        """Executa WAL checkpoint."""
        try:
            with self.connection() as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except Exception as e:
            logger.warning(f"Falha no checkpoint: {e}")
    
    def run_maintenance(self) -> Dict[str, Any]:
        """Executa manutenção completa."""
        results = {
            "news_pruned": 0,
            "trans_pruned": 0,
            "fulltext_pruned": 0,
            "vacuum_done": False,
            "optimize_done": False,
        }
        
        try:
            results["news_pruned"] = self.prune_old_news()
            results["trans_pruned"] = self.prune_translation_cache()
            results["fulltext_pruned"] = self.prune_fulltext_cache()
            
            self.incremental_vacuum()
            results["vacuum_done"] = True
            
            self.optimize()
            results["optimize_done"] = True
            
            self.checkpoint()
            
            # Atualizar meta
            with self.write_connection() as conn:
                cur = conn.cursor()
                self._set_meta(cur, "last_maintenance", str(int(time.time())))
            
            logger.info(f"Manutenção concluída: {results}")
        except Exception as e:
            logger.error(f"Erro na manutenção: {e}")
        
        return results
    
    def close(self) -> None:
        """Fecha conexões."""
        if hasattr(self._local, "conn") and self._local.conn:
            try:
                self._local.conn.close()
            except Exception:
                pass
            self._local.conn = None


# ============================================================================
# Maintenance Worker Thread
# ============================================================================

class MaintenanceWorker(threading.Thread):
    """Worker thread para manutenção periódica do banco."""
    
    def __init__(self, db_manager: DatabaseManager, interval_seconds: int = 3600):
        super().__init__(daemon=True, name="DBMaintenanceWorker")
        self.db = db_manager
        self.interval = interval_seconds
        self._stop_event = threading.Event()
    
    def stop(self) -> None:
        self._stop_event.set()
    
    def run(self) -> None:
        logger.info(f"MaintenanceWorker iniciado (intervalo: {self.interval}s)")
        
        while not self._stop_event.wait(self.interval):
            try:
                self.db.run_maintenance()
            except Exception as e:
                logger.error(f"Erro no MaintenanceWorker: {e}")


# ============================================================================
# Factory Function
# ============================================================================

def get_db_path(config: Dict[str, Any]) -> str:
    """Determina caminho do banco de dados."""
    if config.get("db_path"):
        return str(config["db_path"])
    
    # Candidatos em ordem de preferência
    candidates = [
        Path.cwd() / "qmacro_news.db",
        Path(__file__).parent.parent / "qmacro_news.db",
        Path.home() / ".qmacro" / "qmacro_news.db",
    ]
    
    for path in candidates:
        if path.exists():
            return str(path)
    
    # Default: diretório atual
    return str(candidates[0])
