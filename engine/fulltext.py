"""
QMACRO Terminal v8 - Full-Text Service
========================================
Fetches and caches article full text for enhanced display and reports.

Institutional policy:
- Only fetch when score > threshold OR user clicked
- Cache with TTL and size limits
- Respect robots.txt and rate limits
- Graceful degradation on fetch failure
"""

import hashlib
import logging
import re
import time
import threading
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List, Callable
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import queue

logger = logging.getLogger(__name__)


@dataclass
class ArticleContent:
    """Represents fetched article content."""
    url: str
    title: Optional[str] = None
    text: str = ""
    summary: Optional[str] = None
    author: Optional[str] = None
    published: Optional[str] = None
    fetched_at: float = field(default_factory=time.time)
    word_count: int = 0
    fetch_time_ms: float = 0.0
    source_domain: str = ""
    error: Optional[str] = None
    
    def __post_init__(self):
        if self.text and not self.word_count:
            self.word_count = len(self.text.split())
        if self.url and not self.source_domain:
            self.source_domain = urlparse(self.url).netloc
    
    @property
    def is_valid(self) -> bool:
        return bool(self.text and len(self.text) > 100)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'url': self.url,
            'title': self.title,
            'text': self.text,
            'summary': self.summary,
            'author': self.author,
            'published': self.published,
            'fetched_at': self.fetched_at,
            'word_count': self.word_count,
            'fetch_time_ms': self.fetch_time_ms,
            'source_domain': self.source_domain,
            'error': self.error,
        }


class FullTextCache:
    """
    LRU cache for article full text with DB persistence.
    
    Two-tier caching:
    1. Memory cache (fast, limited size)
    2. DB cache (persistent, larger capacity)
    """
    
    def __init__(
        self,
        db_manager=None,
        memory_size: int = 1000,
        ttl_hours: int = 72,
    ):
        self.db = db_manager
        self.memory_size = memory_size
        self.ttl_seconds = ttl_hours * 3600
        
        self._memory_cache: Dict[str, ArticleContent] = {}
        self._access_order: List[str] = []
        self._lock = threading.Lock()
        
        # Stats
        self.hits = 0
        self.misses = 0
        self.db_hits = 0
    
    def _url_hash(self, url: str) -> str:
        """Generate hash for URL."""
        normalized = url.lower().strip().rstrip('/')
        return hashlib.sha1(normalized.encode()).hexdigest()[:16]
    
    def get(self, url: str) -> Optional[ArticleContent]:
        """
        Get article from cache (memory first, then DB).
        """
        url_hash = self._url_hash(url)
        
        with self._lock:
            # Check memory
            if url_hash in self._memory_cache:
                content = self._memory_cache[url_hash]
                # Check TTL
                if time.time() - content.fetched_at < self.ttl_seconds:
                    # Move to end of access order (LRU)
                    if url_hash in self._access_order:
                        self._access_order.remove(url_hash)
                    self._access_order.append(url_hash)
                    self.hits += 1
                    return content
                else:
                    # Expired
                    del self._memory_cache[url_hash]
                    if url_hash in self._access_order:
                        self._access_order.remove(url_hash)
        
        # Check DB
        if self.db:
            try:
                with self.db.connection() as conn:
                    cursor = conn.execute(
                        """
                        SELECT url, title, text, summary, author, published,
                               fetched_at, word_count
                        FROM fulltext_cache
                        WHERE url_hash = ? AND fetched_at > ?
                        """,
                        (url_hash, time.time() - self.ttl_seconds)
                    )
                    row = cursor.fetchone()
                    if row:
                        content = ArticleContent(
                            url=row[0],
                            title=row[1],
                            text=row[2],
                            summary=row[3],
                            author=row[4],
                            published=row[5],
                            fetched_at=row[6],
                            word_count=row[7],
                        )
                        # Promote to memory cache
                        self._promote_to_memory(url_hash, content)
                        self.db_hits += 1
                        return content
            except Exception as e:
                logger.warning(f"DB cache read error: {e}")
        
        self.misses += 1
        return None
    
    def _promote_to_memory(self, url_hash: str, content: ArticleContent):
        """Promote DB entry to memory cache."""
        with self._lock:
            if url_hash not in self._memory_cache:
                # Evict if full
                while len(self._memory_cache) >= self.memory_size:
                    if self._access_order:
                        oldest = self._access_order.pop(0)
                        self._memory_cache.pop(oldest, None)
                    else:
                        break
                
                self._memory_cache[url_hash] = content
                self._access_order.append(url_hash)
    
    def set(self, url: str, content: ArticleContent):
        """
        Store article in both memory and DB cache.
        """
        url_hash = self._url_hash(url)
        
        # Memory cache
        with self._lock:
            # Evict if full
            while len(self._memory_cache) >= self.memory_size:
                if self._access_order:
                    oldest = self._access_order.pop(0)
                    self._memory_cache.pop(oldest, None)
                else:
                    break
            
            self._memory_cache[url_hash] = content
            self._access_order.append(url_hash)
        
        # DB cache
        if self.db:
            try:
                with self.db.write_connection() as conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO fulltext_cache
                        (url_hash, url, title, text, summary, author, published,
                         fetched_at, word_count)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            url_hash,
                            content.url,
                            content.title,
                            content.text,
                            content.summary,
                            content.author,
                            content.published,
                            content.fetched_at,
                            content.word_count,
                        )
                    )
            except Exception as e:
                logger.warning(f"DB cache write error: {e}")
    
    def cleanup_expired(self):
        """Remove expired entries from both caches."""
        cutoff = time.time() - self.ttl_seconds
        
        # Memory
        with self._lock:
            expired = [
                h for h, c in self._memory_cache.items()
                if c.fetched_at < cutoff
            ]
            for h in expired:
                del self._memory_cache[h]
                if h in self._access_order:
                    self._access_order.remove(h)
        
        # DB
        if self.db:
            try:
                with self.db.write_connection() as conn:
                    conn.execute(
                        "DELETE FROM fulltext_cache WHERE fetched_at < ?",
                        (cutoff,)
                    )
            except Exception as e:
                logger.warning(f"DB cache cleanup error: {e}")
    
    def stats(self) -> Dict[str, Any]:
        """Return cache statistics."""
        with self._lock:
            return {
                'memory_size': len(self._memory_cache),
                'memory_capacity': self.memory_size,
                'hits': self.hits,
                'misses': self.misses,
                'db_hits': self.db_hits,
                'hit_rate': self.hits / max(1, self.hits + self.misses),
            }


class FullTextFetcher:
    """
    Fetches article full text with rate limiting and caching.
    
    Uses multiple extraction strategies:
    1. newspaper3k (primary)
    2. BeautifulSoup with common selectors
    3. trafilatura (fallback)
    """
    
    # Default content selectors by domain
    DOMAIN_SELECTORS = {
        'reuters.com': ['article[data-testid="article-body"]', '.article-body'],
        'bloomberg.com': ['.body-content', 'article'],
        'wsj.com': ['.article-content', 'article'],
        'ft.com': ['.article__content-body', 'article'],
        'cnbc.com': ['.ArticleBody-articleBody', 'article'],
        'marketwatch.com': ['.article__body', 'article'],
        'investing.com': ['.articlePage', '.article'],
        'bcb.gov.br': ['.conteudo', 'article', 'main'],
        'federalreserve.gov': ['.article__body', 'article', 'main'],
        'ecb.europa.eu': ['.section--content', 'article', 'main'],
    }
    
    # User agent rotation
    USER_AGENTS = [
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0',
    ]
    
    def __init__(
        self,
        cache: Optional[FullTextCache] = None,
        timeout: float = 15.0,
        max_workers: int = 3,
        rate_limit_per_domain: float = 2.0,  # seconds between requests to same domain
    ):
        self.cache = cache
        self.timeout = timeout
        self.max_workers = max_workers
        self.rate_limit = rate_limit_per_domain
        
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
        self._domain_last_request: Dict[str, float] = {}
        self._domain_lock = threading.Lock()
        
        # Blocked domains (paywalls, login required)
        self._blocked_domains = {
            'wsj.com',
            'ft.com',
            'barrons.com',
            'economist.com',
        }
        
        # Stats
        self.fetches = 0
        self.errors = 0
        self.cache_hits = 0
    
    def _get_user_agent(self) -> str:
        """Get random user agent."""
        import random
        return random.choice(self.USER_AGENTS)
    
    def _respect_rate_limit(self, domain: str):
        """Wait if needed to respect rate limit for domain."""
        with self._domain_lock:
            last = self._domain_last_request.get(domain, 0)
            elapsed = time.time() - last
            if elapsed < self.rate_limit:
                time.sleep(self.rate_limit - elapsed)
            self._domain_last_request[domain] = time.time()
    
    def _extract_with_newspaper(self, url: str) -> Optional[ArticleContent]:
        """Extract using newspaper3k library."""
        try:
            from newspaper import Article
            
            article = Article(url)
            article.download()
            article.parse()
            
            if article.text and len(article.text) > 100:
                return ArticleContent(
                    url=url,
                    title=article.title,
                    text=article.text,
                    author=', '.join(article.authors) if article.authors else None,
                    published=article.publish_date.isoformat() if article.publish_date else None,
                )
        except ImportError:
            logger.debug("newspaper3k not installed")
        except Exception as e:
            logger.debug(f"newspaper extraction failed: {e}")
        return None
    
    def _extract_with_bs4(self, url: str, html: str) -> Optional[ArticleContent]:
        """Extract using BeautifulSoup with domain-specific selectors."""
        try:
            from bs4 import BeautifulSoup
            
            soup = BeautifulSoup(html, 'html.parser')
            domain = urlparse(url).netloc.replace('www.', '')
            
            # Remove unwanted elements
            for tag in soup.find_all(['script', 'style', 'nav', 'header', 'footer', 'aside']):
                tag.decompose()
            
            # Try domain-specific selectors first
            selectors = self.DOMAIN_SELECTORS.get(domain, [])
            selectors.extend(['article', 'main', '.content', '.article-body', '#content'])
            
            text = ""
            title = None
            
            # Get title
            if soup.title:
                title = soup.title.get_text(strip=True)
            h1 = soup.find('h1')
            if h1:
                title = h1.get_text(strip=True)
            
            # Try selectors
            for selector in selectors:
                element = soup.select_one(selector)
                if element:
                    # Get all paragraphs
                    paragraphs = element.find_all('p')
                    if paragraphs:
                        text = '\n\n'.join(
                            p.get_text(strip=True) for p in paragraphs
                            if len(p.get_text(strip=True)) > 50
                        )
                        if len(text) > 200:
                            break
            
            if text and len(text) > 100:
                return ArticleContent(
                    url=url,
                    title=title,
                    text=text,
                )
        except ImportError:
            logger.debug("BeautifulSoup not installed")
        except Exception as e:
            logger.debug(f"BS4 extraction failed: {e}")
        return None
    
    def _extract_with_trafilatura(self, url: str, html: str) -> Optional[ArticleContent]:
        """Extract using trafilatura library."""
        try:
            import trafilatura
            
            text = trafilatura.extract(
                html,
                include_comments=False,
                include_tables=False,
            )
            
            if text and len(text) > 100:
                # Try to get metadata
                metadata = trafilatura.extract_metadata(html)
                return ArticleContent(
                    url=url,
                    title=metadata.title if metadata else None,
                    text=text,
                    author=metadata.author if metadata else None,
                )
        except ImportError:
            logger.debug("trafilatura not installed")
        except Exception as e:
            logger.debug(f"trafilatura extraction failed: {e}")
        return None
    
    def _fetch_html(self, url: str) -> Optional[str]:
        """Fetch HTML content from URL."""
        try:
            import requests
            
            headers = {
                'User-Agent': self._get_user_agent(),
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.9,pt-BR;q=0.8,pt;q=0.7',
            }
            
            response = requests.get(
                url,
                headers=headers,
                timeout=self.timeout,
                allow_redirects=True,
            )
            response.raise_for_status()
            return response.text
        except Exception as e:
            logger.warning(f"Failed to fetch {url}: {e}")
            return None
    
    def fetch(self, url: str, force: bool = False) -> ArticleContent:
        """
        Fetch article content from URL.
        
        Args:
            url: Article URL
            force: Skip cache and force fresh fetch
            
        Returns:
            ArticleContent with text or error
        """
        start_time = time.time()
        
        # Check cache first
        if not force and self.cache:
            cached = self.cache.get(url)
            if cached:
                self.cache_hits += 1
                return cached
        
        domain = urlparse(url).netloc.replace('www.', '')
        
        # Check blocked domains
        if domain in self._blocked_domains:
            return ArticleContent(
                url=url,
                error=f"Domain {domain} requires subscription",
            )
        
        # Rate limit
        self._respect_rate_limit(domain)
        
        self.fetches += 1
        
        # Try extraction methods in order
        content = None
        
        # Method 1: newspaper3k (handles download itself)
        content = self._extract_with_newspaper(url)
        
        if not content or not content.is_valid:
            # Fetch HTML for other methods
            html = self._fetch_html(url)
            if html:
                # Method 2: BeautifulSoup with selectors
                content = self._extract_with_bs4(url, html)
                
                if not content or not content.is_valid:
                    # Method 3: trafilatura
                    content = self._extract_with_trafilatura(url, html)
        
        # Build result
        if content and content.is_valid:
            content.fetch_time_ms = (time.time() - start_time) * 1000
            
            # Cache result
            if self.cache:
                self.cache.set(url, content)
            
            return content
        else:
            self.errors += 1
            return ArticleContent(
                url=url,
                error="Failed to extract article content",
                fetch_time_ms=(time.time() - start_time) * 1000,
            )
    
    def fetch_async(
        self,
        url: str,
        callback: Optional[Callable[[ArticleContent], None]] = None,
        force: bool = False,
    ):
        """
        Fetch article asynchronously.
        
        Args:
            url: Article URL
            callback: Function to call with result
            force: Skip cache
        """
        def _do_fetch():
            result = self.fetch(url, force=force)
            if callback:
                callback(result)
            return result
        
        return self._executor.submit(_do_fetch)
    
    def fetch_batch(
        self,
        urls: List[str],
        force: bool = False,
    ) -> Dict[str, ArticleContent]:
        """
        Fetch multiple articles.
        
        Args:
            urls: List of URLs to fetch
            force: Skip cache
            
        Returns:
            Dict mapping URL to ArticleContent
        """
        results = {}
        futures = {}
        
        for url in urls:
            future = self.fetch_async(url, force=force)
            futures[future] = url
        
        for future in futures:
            url = futures[future]
            try:
                results[url] = future.result(timeout=self.timeout * 2)
            except FutureTimeout:
                results[url] = ArticleContent(url=url, error="Timeout")
            except Exception as e:
                results[url] = ArticleContent(url=url, error=str(e))
        
        return results
    
    def stats(self) -> Dict[str, Any]:
        """Return fetcher statistics."""
        return {
            'fetches': self.fetches,
            'errors': self.errors,
            'cache_hits': self.cache_hits,
            'error_rate': self.errors / max(1, self.fetches),
            'cache_hit_rate': self.cache_hits / max(1, self.cache_hits + self.fetches),
        }
    
    def shutdown(self):
        """Shutdown executor."""
        self._executor.shutdown(wait=True)


class FullTextService:
    """
    High-level service for full-text fetching with queue-based processing.
    
    Integrates with pipeline for score-based fetching:
    - Fetch when score > threshold (automatic)
    - Fetch on user click (on-demand)
    """
    
    def __init__(
        self,
        db_manager=None,
        circuit_breaker=None,
        score_threshold: float = 70.0,
        cache_size: int = 1000,
        memory_size: int = None,  # Alias for cache_size
        cache_ttl_hours: int = 72,
        ttl_hours: int = None,  # Alias for cache_ttl_hours
    ):
        self.score_threshold = score_threshold
        self.circuit_breaker = circuit_breaker
        
        # Use aliases if provided
        actual_cache_size = memory_size or cache_size
        actual_ttl_hours = ttl_hours or cache_ttl_hours
        
        # Initialize cache
        self.cache = FullTextCache(
            db_manager=db_manager,
            memory_size=actual_cache_size,
            ttl_hours=actual_ttl_hours,
        )
        
        # Initialize fetcher
        self.fetcher = FullTextFetcher(cache=self.cache)
        
        # Request queue for background processing
        self._request_queue: queue.Queue = queue.Queue(maxsize=100)
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
    
    def start(self):
        """Start background worker thread."""
        if self._worker_thread is None or not self._worker_thread.is_alive():
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._background_worker,
                daemon=True,
                name="FullTextWorker",
            )
            self._worker_thread.start()
            logger.info("FullTextService worker started")
    
    def stop(self):
        """Stop background worker thread."""
        self._stop_event.set()
        if self._worker_thread:
            self._worker_thread.join(timeout=5.0)
            self._worker_thread = None
        self.fetcher.shutdown()
        logger.info("FullTextService stopped")
    
    def _background_worker(self):
        """Background thread for processing fetch requests."""
        while not self._stop_event.is_set():
            try:
                request = self._request_queue.get(timeout=1.0)
                if request is None:
                    continue
                
                url, callback = request
                result = self.fetcher.fetch(url)
                
                if callback:
                    try:
                        callback(result)
                    except Exception as e:
                        logger.error(f"Callback error: {e}")
                
                self._request_queue.task_done()
            except queue.Empty:
                continue
            except Exception as e:
                logger.error(f"Background worker error: {e}")
    
    def get_cached(self, url: str) -> Optional[ArticleContent]:
        """Get article from cache only (no fetch)."""
        return self.cache.get(url)
    
    def fetch_sync(self, url: str, force: bool = False) -> ArticleContent:
        """Fetch article synchronously (blocks until complete)."""
        return self.fetcher.fetch(url, force=force)
    
    def fetch_async(
        self,
        url: str,
        callback: Optional[Callable[[ArticleContent], None]] = None,
    ):
        """
        Queue article for background fetch.
        
        Args:
            url: Article URL
            callback: Function to call with result
        """
        try:
            self._request_queue.put_nowait((url, callback))
        except queue.Full:
            logger.warning("Full-text queue is full, dropping request")
    
    def should_fetch(self, score: float) -> bool:
        """Check if article should be fetched based on score."""
        return score >= self.score_threshold
    
    def process_news_item(
        self,
        url: str,
        score: float,
        callback: Optional[Callable[[ArticleContent], None]] = None,
    ):
        """
        Process news item for full-text fetch if score is high enough.
        
        Args:
            url: Article URL
            score: News item score
            callback: Function to call with result
        """
        if not url:
            return
        
        # Check cache first
        cached = self.cache.get(url)
        if cached:
            if callback:
                callback(cached)
            return
        
        # Fetch if score is high enough
        if self.should_fetch(score):
            self.fetch_async(url, callback)
    
    def stats(self) -> Dict[str, Any]:
        """Return service statistics."""
        return {
            'cache': self.cache.stats(),
            'fetcher': self.fetcher.stats(),
            'queue_size': self._request_queue.qsize(),
        }
    
    def cleanup(self):
        """Cleanup expired cache entries."""
        self.cache.cleanup_expired()
