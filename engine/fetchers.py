# engine/fetchers.py - Fetchers com Circuit Breaker e Supervisão
# ============================================================================
# QMACRO Terminal v8.0 - Escala Institucional
# ============================================================================

from __future__ import annotations

import asyncio
import calendar
import os
import threading
import time
import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

import requests
import feedparser
from bs4 import BeautifulSoup

from core.circuit_breaker import CircuitBreaker, CircuitOpenError, get_breaker
from core.metrics import TerminalMetrics, EventLevel

logger = logging.getLogger("qmacro.fetchers")


# ============================================================================
# Base Fetcher
# ============================================================================

class BaseFetcher(threading.Thread):
    """
    Base class para todos os fetchers.
    
    Features:
    - Circuit breaker integrado
    - Heartbeat automático
    - Métricas
    - Shutdown gracioso
    """
    
    def __init__(
        self,
        fetcher_id: str,
        config: Dict[str, Any] = None,
        metrics: Any = None,
        publish_callback: Callable[[Dict[str, Any]], bool] = None,
    ):
        super().__init__(daemon=True, name=f"Fetcher-{fetcher_id}")
        self.fetcher_id = fetcher_id
        self.config = config or {}
        self.metrics = metrics
        self.publish = publish_callback or (lambda x: True)
        
        self._stop_event = threading.Event()
        self._circuit_breaker = get_breaker(
            fetcher_id,
            failure_threshold=int(self.config.get("circuit_breaker_failure_threshold", 5)),
            reset_timeout_seconds=float(self.config.get("circuit_breaker_reset_seconds", 300)),
        )
        
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
        }
    
    def stop(self) -> None:
        """Solicita parada do fetcher."""
        self._stop_event.set()
    
    def heartbeat(self) -> None:
        """Registra heartbeat."""
        if self.metrics:
            self.metrics.heartbeat(self.fetcher_id)
    
    def record_success(self, items: int = 1, latency_ms: float = 0.0) -> None:
        """Registra sucesso."""
        self._circuit_breaker.record_success()
        if self.metrics:
            self.metrics.fetcher_success(self.fetcher_id, items, latency_ms)
    
    def record_error(self, error: Exception) -> None:
        """Registra erro."""
        self._circuit_breaker.record_failure(error)
        if self.metrics:
            self.metrics.fetcher_error(self.fetcher_id, error)
    
    def is_circuit_open(self) -> bool:
        """Verifica se circuit breaker está aberto."""
        return not self._circuit_breaker.allow_request()
    
    def publish_item(self, item: Dict[str, Any]) -> bool:
        """Publica item no pipeline."""
        try:
            return self.publish(item)
        except Exception as e:
            logger.error(f"{self.fetcher_id}: Falha ao publicar: {e}")
            return False
    
    @abstractmethod
    def fetch(self) -> None:
        """Executa um ciclo de fetch. Implementar nas subclasses."""
        pass
    
    def run(self) -> None:
        """Loop principal do fetcher."""
        logger.info(f"Fetcher iniciado: {self.fetcher_id}")
        if self.metrics:
            self.metrics.log(EventLevel.INFO, "FETCHER", f"{self.fetcher_id} iniciado")
        
        while not self._stop_event.is_set():
            try:
                if self.is_circuit_open():
                    logger.warning(f"{self.fetcher_id}: Circuit breaker aberto, aguardando...")
                    self._stop_event.wait(30)
                    continue
                
                self.heartbeat()
                start = time.time()
                
                self.fetch()
                
                latency = (time.time() - start) * 1000
                self.record_success(latency_ms=latency)
                
            except CircuitOpenError:
                self._stop_event.wait(30)
            except Exception as e:
                self.record_error(e)
                # Backoff em caso de erro
                self._stop_event.wait(min(60, 10))
        
        logger.info(f"Fetcher finalizado: {self.fetcher_id}")


# ============================================================================
# RSS Fetcher
# ============================================================================

class RSSFetcher(BaseFetcher):
    """Fetcher de feeds RSS."""
    
    def __init__(
        self,
        name: str = None,
        url: str = None,
        interval: int = 300,
        circuit_breaker: Any = None,
        metrics: Any = None,
        submit_callback: Callable[[Dict[str, Any]], bool] = None,
        is_priority: bool = False,
        is_data: bool = False,
        # Legacy params
        fetcher_id: str = None,
        config: Dict[str, Any] = None,
        publish_callback: Callable[[Dict[str, Any]], bool] = None,
        feed_list_key: str = None,
        interval_key: str = None,
    ):
        fid = name or fetcher_id or "RSS"
        callback = submit_callback or publish_callback or (lambda x: True)
        config = config or {}
        
        super().__init__(fid, config, metrics, callback)
        
        # Direct params
        self.url = url
        self.interval = interval
        self.is_priority = is_priority
        self.is_data = is_data
        
        # Legacy params
        self.feed_list_key = feed_list_key
        self.interval_key = interval_key
        
        # Override circuit breaker if provided
        if circuit_breaker:
            self._circuit_breaker = circuit_breaker
    
    def fetch(self) -> None:
        """Busca feeds RSS."""
        timeout = int(self.config.get("rss_timeout_seconds", 20))
        
        # Handle single URL or legacy feed list
        if self.url:
            feeds = [self.url]
        elif self.feed_list_key:
            feeds = self.config.get(self.feed_list_key, []) or []
        else:
            feeds = []
        
        for url in feeds:
            if self._stop_event.is_set():
                break
            
            self.heartbeat()
            
            try:
                response = requests.get(url, headers=self.headers, timeout=timeout)
                response.raise_for_status()
                
                feed = feedparser.parse(response.content)
                source_link = feed.feed.get("link", url)
                source_name = urlparse(source_link).netloc.replace("www.", "")
                
                items_published = 0
                for entry in feed.entries[:50]:  # Limitar por feed
                    ts = datetime.now(timezone.utc)
                    if getattr(entry, "published_parsed", None):
                        try:
                            ts = datetime.fromtimestamp(
                                calendar.timegm(entry.published_parsed), 
                                tz=timezone.utc
                            )
                        except Exception:
                            pass
                    
                    summary = ""
                    if hasattr(entry, "summary"):
                        try:
                            summary = BeautifulSoup(
                                entry.summary, "html.parser"
                            ).get_text(separator=" ", strip=True)[:500]
                        except Exception:
                            pass
                    
                    item = {
                        "timestamp": ts,
                        "source": f"RSS ({source_name})",
                        "title": getattr(entry, "title", "") or "",
                        "summary": summary,
                        "link": getattr(entry, "link", "") or "",
                        "is_priority": self.is_priority,
                        "is_data": self.is_data,
                        "is_corporate": False,
                    }
                    
                    if self.publish_item(item):
                        items_published += 1
                
                logger.debug(f"{self.fetcher_id}: {items_published} items de {source_name}")
                
            except Exception as e:
                logger.warning(f"{self.fetcher_id}: Erro em {url}: {e}")
        
        # Aguardar intervalo
        self._stop_event.wait(self.interval)


# ============================================================================
# Nitter Fetcher
# ============================================================================

class NitterFetcher(BaseFetcher):
    """Fetcher de perfis via Nitter (Twitter alternativo)."""
    
    def __init__(
        self,
        name: str = None,
        profile: str = None,
        instances: List[str] = None,
        interval: int = 300,
        circuit_breaker: Any = None,
        metrics: Any = None,
        submit_callback: Callable[[Dict[str, Any]], bool] = None,
        # Legacy params
        config: Dict[str, Any] = None,
        publish_callback: Callable[[Dict[str, Any]], bool] = None,
    ):
        fid = name or "NITTER"
        callback = submit_callback or publish_callback or (lambda x: True)
        config = config or {}
        
        super().__init__(fid, config, metrics, callback)
        
        self.profile = profile
        self.instances = instances or config.get("nitter_instance_urls", []) or []
        self.interval = interval
        
        # Override circuit breaker if provided
        if circuit_breaker:
            self._circuit_breaker = circuit_breaker
    
    def fetch(self) -> None:
        """Busca perfis via Nitter."""
        import random
        
        instances = list(self.instances)
        profiles = [self.profile] if self.profile else list(self.config.get("nitter_profiles", []) or [])
        timeout = int(self.config.get("nitter_timeout_seconds", 20))
        max_entries = int(self.config.get("nitter_max_entries_per_profile", 50))
        
        if not instances:
            logger.warning("NITTER: Nenhuma instância configurada")
            self._stop_event.wait(3600)
            return
        
        random.shuffle(instances)
        
        for profile in profiles:
            if self._stop_event.is_set():
                break
            
            self.heartbeat()
            success = False
            
            for instance_url in instances:
                if self._stop_event.is_set():
                    break
                
                instance_url = str(instance_url).rstrip("/")
                feed_url = f"{instance_url}/{profile}/rss"
                
                try:
                    response = requests.get(feed_url, headers=self.headers, timeout=timeout)
                    response.raise_for_status()
                    
                    feed = feedparser.parse(response.content)
                    items_published = 0
                    
                    for entry in feed.entries[:max_entries]:
                        ts = datetime.now(timezone.utc)
                        if getattr(entry, "published_parsed", None):
                            try:
                                ts = datetime.fromtimestamp(
                                    calendar.timegm(entry.published_parsed),
                                    tz=timezone.utc
                                )
                            except Exception:
                                pass
                        
                        title = ""
                        try:
                            title = BeautifulSoup(
                                getattr(entry, "title", "") or "",
                                "html.parser"
                            ).get_text(separator=" ", strip=True)[:500]
                        except Exception:
                            pass
                        
                        item = {
                            "timestamp": ts,
                            "source": f"NITTER (@{profile})",
                            "title": title,
                            "summary": "",
                            "link": getattr(entry, "link", "") or "",
                            "is_priority": True,
                            "is_data": False,
                            "is_corporate": False,
                        }
                        
                        if self.publish_item(item):
                            items_published += 1
                    
                    logger.debug(f"NITTER: {items_published} items de @{profile} via {instance_url}")
                    success = True
                    break
                    
                except Exception as e:
                    logger.warning(f"NITTER: Falha @{profile} via {instance_url}: {e}")
                    time.sleep(1)
            
            if not success:
                logger.error(f"NITTER: Todas instâncias falharam para @{profile}")
        
        self._stop_event.wait(self.interval)


# ============================================================================
# Scraper Fetcher
# ============================================================================

class ScraperFetcher(BaseFetcher):
    """Fetcher de scraping de sites."""
    
    def __init__(
        self,
        name: str = None,
        url: str = None,
        selectors: Dict[str, str] = None,
        interval: int = 600,
        circuit_breaker: Any = None,
        metrics: Any = None,
        submit_callback: Callable[[Dict[str, Any]], bool] = None,
        # Legacy params
        config: Dict[str, Any] = None,
        publish_callback: Callable[[Dict[str, Any]], bool] = None,
    ):
        fid = name or "SCRAPER"
        callback = submit_callback or publish_callback or (lambda x: True)
        config = config or {}
        
        super().__init__(fid, config, metrics, callback)
        
        self.url = url
        self.selectors = selectors or {}
        self.interval = interval
        
        # Override circuit breaker if provided
        if circuit_breaker:
            self._circuit_breaker = circuit_breaker
    
    def fetch(self) -> None:
        """Executa scraping de targets configurados."""
        # Handle single URL or legacy config
        if self.url:
            targets = [{
                "url": self.url,
                "selector": self.selectors.get("item") or self.selectors.get("title"),
                "name": self.fetcher_id,
                "interval_seconds": self.interval,
            }]
        else:
            targets = self.config.get("scrape_targets", []) or []
        
        for target in targets:
            if self._stop_event.is_set():
                break
            
            self.heartbeat()
            
            try:
                url = target.get("url")
                selector = target.get("selector")
                name = target.get("name", "scraper")
                interval = int(target.get("interval_seconds", 120))
                
                if not url or not selector:
                    continue
                
                response = requests.get(url, headers=self.headers, timeout=15)
                response.raise_for_status()
                
                soup = BeautifulSoup(response.text, "html.parser")
                element = soup.select_one(selector)
                
                if element:
                    title = element.get_text(strip=True)[:500]
                    link = element.get("href", url)
                    
                    if link and not str(link).startswith("http"):
                        parsed = urlparse(url)
                        link = f"{parsed.scheme}://{parsed.netloc}{link}"
                    
                    item = {
                        "timestamp": datetime.now(timezone.utc),
                        "source": f"SCRAPER ({name})",
                        "title": title,
                        "summary": title,
                        "link": link,
                        "is_priority": True,
                        "is_data": False,
                        "is_corporate": False,
                    }
                    
                    self.publish_item(item)
                
                self._stop_event.wait(self.interval)
                
            except Exception as e:
                logger.warning(f"SCRAPER: Erro em {target.get('name', 'target')}: {e}")
                self._stop_event.wait(30)


# ============================================================================
# Telegram Fetcher
# ============================================================================

class TelegramFetcher(BaseFetcher):
    """
    Fetcher de Telegram via Telethon.
    
    Features:
    - Heartbeat periódico
    - Reconnect com backoff
    - Allowlist de canais
    - Shutdown gracioso
    """
    
    def __init__(
        self,
        name: str = "TELEGRAM",
        api_id: str = None,
        api_hash: str = None,
        session_path: str = "qmacro_session",
        channels: List[str] = None,
        circuit_breaker: Any = None,
        metrics: Any = None,
        submit_callback: Callable[[Dict[str, Any]], bool] = None,
        config: Dict[str, Any] = None,
        publish_callback: Callable[[Dict[str, Any]], bool] = None,
    ):
        # Build config dict if not provided
        config = config or {}
        
        # Use submit_callback or publish_callback
        callback = submit_callback or publish_callback or (lambda x: True)
        
        super().__init__(name, config, metrics, callback)
        
        self.api_id = api_id or config.get("telegram_api_id") or config.get("api_id")
        self.api_hash = api_hash or config.get("telegram_api_hash") or config.get("api_hash")
        self.channels = channels or config.get("telegram_channels", []) or []
        self.session_file = (
            session_path or 
            config.get("telegram_session_path") or 
            config.get("telegram_session_file") or 
            "qmacro_telegram"
        )
        
        # Override circuit breaker if provided
        if circuit_breaker:
            self._circuit_breaker = circuit_breaker
        
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._client = None
    
    def fetch(self) -> None:
        """Executa loop de Telegram."""
        # Importar aqui para evitar erro se Telethon não estiver instalado
        try:
            from telethon import TelegramClient, events
            # Reduce Telethon log noise - only show warnings and above
            import logging as telethon_logging
            telethon_logging.getLogger('telethon').setLevel(telethon_logging.WARNING)
        except ImportError:
            logger.warning("TELEGRAM: Telethon não instalado")
            self._stop_event.wait(3600)
            return
        
        if not self.api_id or not self.api_hash:
            logger.warning("TELEGRAM: API ID/HASH não configurados")
            self._stop_event.wait(3600)
            return
        
        logger.info(f"TELEGRAM: Iniciando com {len(self.channels)} canais, sessão: {self.session_file}")
        
        hb_interval = int(self.config.get("telegram_heartbeat_seconds", 30))
        backoff = int(self.config.get("telegram_reconnect_backoff_seconds", 15))
        
        # Use absolute path for session file to avoid OneDrive conflicts
        session_path = os.path.abspath(self.session_file)
        lock_file = f"{session_path}.lock"
        
        logger.info(f"TELEGRAM: Session path: {session_path}")
        
        # Check for lock file to prevent multiple processes
        if os.path.exists(lock_file):
            try:
                with open(lock_file, 'r') as f:
                    lock_info = f.read().strip()
                logger.error(f"TELEGRAM: Session locked by another process!")
                logger.error(f"  Lock file: {lock_file}")
                logger.error(f"  Lock info: {lock_info}")
                logger.error("  If this is stale, delete the .lock file manually.")
                logger.warning("  TIP: Avoid running from OneDrive-synced folders to prevent lock issues.")
                self._stop_event.wait(60)  # Wait 1 min before retry
                return
            except Exception as e:
                logger.warning(f"Could not read lock file: {e}")
        
        # Create lock file
        try:
            with open(lock_file, 'w') as f:
                f.write(f"PID: {os.getpid()}\nStarted: {datetime.now().isoformat()}")
            self._lock_file = lock_file
        except Exception as e:
            logger.warning(f"Could not create lock file: {e}")
            self._lock_file = None
        
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        
        try:
            # Configure connection with retry settings
            client = TelegramClient(
                session_path, 
                self.api_id, 
                self.api_hash,
                connection_retries=5,
                retry_delay=1,
                timeout=30,
            )
            self._client = client
            
            async def run_telegram():
                try:
                    await client.connect()
                    
                    if not await client.is_user_authorized():
                        logger.warning("TELEGRAM: Sessão não autenticada. Execute telegram_login.py")
                        return
                    
                    logger.info("TELEGRAM: Conectado e autenticado!")
                    
                    # Heartbeat task
                    async def heartbeat_loop():
                        while not self._stop_event.is_set():
                            self.heartbeat()
                            await asyncio.sleep(hb_interval)
                    
                    hb_task = asyncio.create_task(heartbeat_loop())
                    
                    # Fetch histórico inicial
                    total_msgs = 0
                    for channel in self.channels:
                        try:
                            logger.info(f"TELEGRAM: Buscando histórico de {channel}...")
                            entity = await client.get_entity(channel)
                            source_name = getattr(entity, "title", None) or channel
                            logger.info(f"TELEGRAM: Canal encontrado: {source_name}")
                            
                            msg_count = 0
                            async for msg in client.iter_messages(entity, limit=50):
                                if msg.text:
                                    await self._process_message(msg, source_name)
                                    msg_count += 1
                            
                            total_msgs += msg_count
                            logger.info(f"TELEGRAM: {msg_count} mensagens de {source_name}")
                            self.heartbeat()
                        except Exception as e:
                            logger.warning(f"TELEGRAM: Erro em {channel}: {e}")
                    
                    logger.info(f"TELEGRAM: Total {total_msgs} mensagens do histórico")
                    
                    # Handler de novas mensagens
                    @client.on(events.NewMessage(chats=self.channels))
                    async def handler(event):
                        try:
                            self.heartbeat()
                            chat = await event.get_chat()
                            source_name = getattr(chat, "title", None) or "Telegram"
                            logger.info(f"TELEGRAM: Nova mensagem de {source_name}")
                            await self._process_message(event.message, source_name)
                        except Exception as e:
                            logger.warning(f"TELEGRAM handler error: {e}")
                    
                    logger.info("TELEGRAM: Aguardando novas mensagens...")
                    
                    # Aguardar stop ou desconexão
                    while not self._stop_event.is_set() and client.is_connected():
                        await asyncio.sleep(1)
                    
                    hb_task.cancel()
                    
                except Exception as e:
                    error_msg = str(e).lower()
                    if "database is locked" in error_msg:
                        logger.error("TELEGRAM: Session database locked!")
                        logger.error("  This often happens when running from OneDrive.")
                        logger.error("  Solution: Move qmacro_v8 folder outside OneDrive:")
                        logger.error("    xcopy /E /I \"%CD%\" \"C:\\qmacro_v8\"")
                        logger.error("    cd C:\\qmacro_v8")
                        logger.error("    python qmacro_engine.py")
                    else:
                        logger.error(f"TELEGRAM run error: {e}")
                finally:
                    try:
                        await client.disconnect()
                    except Exception:
                        pass
            
            loop.run_until_complete(run_telegram())
            
        except Exception as e:
            logger.error(f"TELEGRAM error: {e}")
        finally:
            try:
                loop.close()
            except Exception:
                pass
            # Clean up lock file
            if hasattr(self, '_lock_file') and self._lock_file and os.path.exists(self._lock_file):
                try:
                    os.remove(self._lock_file)
                    logger.debug(f"TELEGRAM: Lock file removed: {self._lock_file}")
                except Exception as e:
                    logger.warning(f"Could not remove lock file: {e}")
        
        # Backoff antes de reconectar
        if not self._stop_event.is_set():
            self._stop_event.wait(backoff)
    
    async def _process_message(self, message, source_name: str) -> None:
        """Processa mensagem do Telegram."""
        if not message.text:
            return
        
        ts = message.date
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        
        text = message.text or ""
        title = text.split("\n")[0][:200]
        
        # Build link to Telegram message
        # Try to get username for link
        link = ""
        try:
            chat = await message.get_chat()
            username = getattr(chat, 'username', None)
            if username:
                link = f"https://t.me/{username}/{message.id}"
            else:
                # Private chat - use chat_id
                chat_id = str(chat.id).replace('-100', '')
                link = f"https://t.me/c/{chat_id}/{message.id}"
        except:
            pass
        
        item = {
            "timestamp": ts.astimezone(timezone.utc),
            "source": f"TELEGRAM ({source_name})",
            "title": title,
            "summary": text[:500],
            "link": link,
            "is_priority": True,
            "is_data": False,
            "is_corporate": False,
        }
        
        result = self.publish_item(item)
        logger.debug(f"TELEGRAM: Publicado '{title[:50]}...' -> {result}")


# ============================================================================
# Outlook Fetcher (Windows only)
# ============================================================================

class OutlookFetcher(BaseFetcher):
    """Fetcher de emails do Outlook (Windows)."""
    
    def __init__(
        self,
        name: str = None,
        folder: str = "Inbox",
        interval: int = 300,
        circuit_breaker: Any = None,
        metrics: Any = None,
        submit_callback: Callable[[Dict[str, Any]], bool] = None,
        # Legacy params
        config: Dict[str, Any] = None,
        publish_callback: Callable[[Dict[str, Any]], bool] = None,
    ):
        fid = name or "OUTLOOK"
        callback = submit_callback or publish_callback or (lambda x: True)
        config = config or {}
        
        super().__init__(fid, config, metrics, callback)
        
        self.folder = folder
        self.interval = interval
        self.outlook_config = config.get("outlook_integration", {}) or {}
        self.enabled = True
        
        # Override circuit breaker if provided
        if circuit_breaker:
            self._circuit_breaker = circuit_breaker
    
    def fetch(self) -> None:
        """Busca emails do Outlook."""
        if not self.enabled:
            self._stop_event.wait(3600)
            return
        
        # Importar dependências Windows
        try:
            import pythoncom
            import win32com.client
        except ImportError:
            logger.warning("OUTLOOK: win32com não disponível")
            self._stop_event.wait(3600)
            return
        
        try:
            pythoncom.CoInitialize()
        except Exception:
            pass
        
        folder_name = self.folder or str(self.outlook_config.get("folder_to_scan", "Caixa de Entrada"))
        interval = self.interval or int(self.outlook_config.get("scan_interval_seconds", 300))
        
        try:
            outlook = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
            inbox = outlook.GetDefaultFolder(6)
            
            target_folder = None
            try:
                target_folder = inbox.Folders[folder_name]
            except Exception:
                try:
                    target_folder = outlook.Folders.Item(1).Folders[folder_name]
                except Exception as e:
                    logger.error(f"OUTLOOK: Pasta '{folder_name}' não encontrada: {e}")
            
            if target_folder:
                messages = target_folder.Items
                messages.Sort("[ReceivedTime]", True)
                
                for i, msg in enumerate(messages):
                    if i >= 50 or self._stop_event.is_set():
                        break
                    
                    try:
                        subject = getattr(msg, "Subject", "") or ""
                        sender = getattr(msg, "SenderName", "Unknown") or "Unknown"
                        body = getattr(msg, "Body", "") or ""
                        received = getattr(msg, "ReceivedTime", None)
                        
                        if received:
                            ts = datetime.fromtimestamp(received.timestamp(), tz=timezone.utc)
                        else:
                            ts = datetime.now(timezone.utc)
                        
                        item = {
                            "timestamp": ts,
                            "source": f"OUTLOOK ({sender})",
                            "title": subject[:500],
                            "summary": body[:1000],
                            "link": f"outlook_message://{i}",
                            "is_priority": False,
                            "is_data": False,
                            "is_corporate": True,
                        }
                        
                        self.publish_item(item)
                        
                    except Exception as e:
                        logger.warning(f"OUTLOOK: Erro ao processar email: {e}")
        
        except Exception as e:
            logger.error(f"OUTLOOK: Erro: {e}")
        
        self._stop_event.wait(self.interval)


# ============================================================================
# FMP (Financial Modeling Prep) Fetcher - Economic Calendar
# ============================================================================

class FMPFetcher(BaseFetcher):
    """
    Fetcher para Financial Modeling Prep API.
    
    Funcionalidades:
    - Calendário econômico (economic calendar)
    - Earnings calendar
    - IPO calendar
    - Dividend calendar
    """
    
    BASE_URL = "https://financialmodelingprep.com/api/v3"
    
    def __init__(
        self,
        name: str = None,
        api_key: str = "",
        interval: int = 300,
        circuit_breaker: Any = None,
        metrics: Any = None,
        submit_callback: Callable[[Dict[str, Any]], bool] = None,
        config: Dict[str, Any] = None,
    ):
        fid = name or "FMP"
        callback = submit_callback or (lambda x: True)
        config = config or {}
        
        super().__init__(fid, config, metrics, callback)
        
        self.api_key = api_key
        self.interval = interval
        
        if circuit_breaker:
            self._circuit_breaker = circuit_breaker
    
    def fetch(self) -> None:
        """Busca dados do FMP."""
        if not self.api_key:
            logger.warning("FMP: API key não configurada")
            self._stop_event.wait(3600)
            return
        
        interval = self.interval
        
        try:
            # Fetch economic calendar
            self._fetch_economic_calendar()
            self.heartbeat()
            
            # Fetch earnings (optional)
            # self._fetch_earnings_calendar()
            
        except Exception as e:
            logger.error(f"FMP: Erro: {e}")
        
        self._stop_event.wait(self.interval)
    
    def _fetch_economic_calendar(self):
        """Busca calendário econômico."""
        from datetime import date, timedelta
        
        today = date.today()
        from_date = today.strftime("%Y-%m-%d")
        to_date = (today + timedelta(days=7)).strftime("%Y-%m-%d")
        
        url = f"{self.BASE_URL}/economic_calendar"
        params = {
            "from": from_date,
            "to": to_date,
            "apikey": self.api_key
        }
        
        try:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            
            if not data:
                logger.debug("FMP: Nenhum evento no calendário")
                return
            
            count = 0
            for event in data[:50]:  # Limit to 50 events
                try:
                    event_date = event.get("date", "")
                    event_time = event.get("time", "")
                    country = event.get("country", "")
                    event_name = event.get("event", "")
                    impact = event.get("impact", "")
                    actual = event.get("actual")
                    previous = event.get("previous")
                    estimate = event.get("estimate")
                    
                    # Build title
                    title = f"[{country}] {event_name}"
                    if impact:
                        title = f"{'🔴' if impact == 'High' else '🟡' if impact == 'Medium' else '🟢'} {title}"
                    
                    # Build summary
                    summary_parts = [f"Data: {event_date} {event_time}"]
                    if actual is not None:
                        summary_parts.append(f"Atual: {actual}")
                    if estimate is not None:
                        summary_parts.append(f"Estimado: {estimate}")
                    if previous is not None:
                        summary_parts.append(f"Anterior: {previous}")
                    summary = " | ".join(summary_parts)
                    
                    # Parse timestamp
                    try:
                        if event_time:
                            ts_str = f"{event_date} {event_time}"
                            ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
                        else:
                            ts = datetime.strptime(event_date, "%Y-%m-%d")
                        ts = ts.replace(tzinfo=timezone.utc)
                    except:
                        ts = datetime.now(timezone.utc)
                    
                    item = {
                        "timestamp": ts,
                        "source": f"FMP ({country})",
                        "title": title,
                        "summary": summary,
                        "link": f"https://financialmodelingprep.com/economic-calendar",
                        "is_priority": impact == "High",
                        "is_data": True,
                        "is_corporate": False,
                        "category": "ECON",
                    }
                    
                    self.publish_item(item)
                    count += 1
                    
                except Exception as e:
                    logger.debug(f"FMP: Erro ao processar evento: {e}")
            
            if count > 0:
                logger.info(f"FMP: {count} eventos do calendário econômico")
            
        except requests.RequestException as e:
            logger.warning(f"FMP: Erro na requisição: {e}")
        except Exception as e:
            logger.error(f"FMP: Erro: {e}")


# ============================================================================
# Fetcher Supervisor
# ============================================================================

class FetcherSupervisor(threading.Thread):
    """
    Supervisor de fetchers.
    
    Monitora:
    - Heartbeats
    - Circuit breakers
    - Reinicia fetchers que travaram
    """
    
    def __init__(
        self,
        config: Dict[str, Any] = None,
        metrics: Any = None,
        pipeline_submit: Callable = None,
        check_interval: int = None,
        stale_threshold: int = None,
    ):
        super().__init__(daemon=True, name="FetcherSupervisor")
        self.config = config or {}
        self.metrics = metrics
        self.pipeline_submit = pipeline_submit
        
        # Get intervals from config or use defaults
        self.check_interval = check_interval or self.config.get("watchdog_interval_seconds", 10)
        self.stale_threshold = stale_threshold or self.config.get("watchdog_stale_threshold_seconds", 600)
        
        self._stop_event = threading.Event()
        self._fetchers: Dict[str, BaseFetcher] = {}
        self._factory: Dict[str, Callable[[], BaseFetcher]] = {}
    
    @property
    def fetcher_count(self) -> int:
        """Returns number of registered fetchers."""
        return len(self._factory)
    
    @property
    def fetcher_names(self) -> List[str]:
        """Returns names of registered fetchers."""
        return list(self._factory.keys())
    
    def register(self, name: str, factory: Callable[[], BaseFetcher]) -> None:
        """Registra factory de fetcher."""
        self._factory[name] = factory
        logger.debug(f"Supervisor: Registrado fetcher '{name}'")
    
    def start_fetcher(self, fetcher_id: str) -> None:
        """Inicia um fetcher."""
        if fetcher_id in self._factory:
            fetcher = self._factory[fetcher_id]()
            self._fetchers[fetcher_id] = fetcher
            fetcher.start()
            logger.info(f"Supervisor: Fetcher {fetcher_id} iniciado")
    
    def start_all(self) -> None:
        """Inicia todos os fetchers registrados."""
        for fetcher_id in self._factory:
            self.start_fetcher(fetcher_id)
    
    def stop_all(self) -> None:
        """Para todos os fetchers."""
        for fetcher in self._fetchers.values():
            fetcher.stop()
        
        for fetcher in self._fetchers.values():
            fetcher.join(timeout=5)
        
        self._fetchers.clear()
    
    def stop(self) -> None:
        """Para o supervisor."""
        self._stop_event.set()
        self.stop_all()
    
    def run(self) -> None:
        """Loop de supervisão."""
        logger.info("FetcherSupervisor iniciado")
        
        while not self._stop_event.wait(self.check_interval):
            try:
                self._check_fetchers()
            except Exception as e:
                logger.error(f"Supervisor error: {e}")
        
        logger.info("FetcherSupervisor finalizado")
    
    def _check_fetchers(self) -> None:
        """Verifica saúde dos fetchers."""
        now = time.time()
        
        for fetcher_id, fetcher in list(self._fetchers.items()):
            # Verificar se thread ainda está viva
            if not fetcher.is_alive():
                logger.warning(f"Supervisor: Fetcher {fetcher_id} morreu, reiniciando...")
                self.metrics.fetcher_restart(fetcher_id)
                self.start_fetcher(fetcher_id)
                continue
            
            # Verificar heartbeat
            fm = self.metrics.get_fetcher(fetcher_id)
            if fm.last_heartbeat > 0:
                age = now - fm.last_heartbeat
                if age > self.stale_threshold:
                    logger.warning(f"Supervisor: Fetcher {fetcher_id} stale ({age:.0f}s), reiniciando...")
                    fetcher.stop()
                    fetcher.join(timeout=5)
                    self.metrics.fetcher_restart(fetcher_id)
                    self.start_fetcher(fetcher_id)
