"""
QMACRO Terminal v8 - News Service (Professional Grade)
=======================================================
Serviço de notícias em tempo real com:
- Atualização ultra-rápida (configurável, padrão 5s)
- Classificação automática por categoria
- Cache inteligente para evitar duplicatas
- Suporte a múltiplas fontes

Categorias:
- ALL: Todas as notícias
- RATES: Juros, Fed, BCE, política monetária
- FOREX: Câmbio, moedas, dólar
- COMMODITIES: Petróleo, ouro, agrícolas
- CORPORATE: Notícias corporativas (newsletters)
"""

import logging
import threading
import time
import re
import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Callable, Set
from enum import Enum
from collections import deque
import requests

logger = logging.getLogger(__name__)


class NewsCategory(Enum):
    """Categorias de notícias."""
    ALL = "all"
    RATES = "rates"           # Juros, Fed, BCE
    FOREX = "forex"           # Câmbio, moedas
    COMMODITIES = "commodities"  # Petróleo, ouro
    CORPORATE = "corporate"   # Newsletters corporativas
    STOCKS = "stocks"         # Ações específicas


@dataclass
class NewsItem:
    """Item de notícia."""
    id: str
    title: str
    text: str
    url: str
    source: str
    published: datetime
    symbol: str = ""
    image: str = ""
    categories: List[NewsCategory] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    is_corporate: bool = False
    priority: int = 0  # 0=normal, 1=importante, 2=urgente
    
    def __post_init__(self):
        if not self.id:
            # Gerar ID único baseado no título e fonte
            content = f"{self.title}{self.source}{self.published}"
            self.id = hashlib.md5(content.encode()).hexdigest()[:12]
        
        if not self.categories:
            self.categories = [NewsCategory.ALL]
    
    def matches_filter(self, filter_text: str) -> bool:
        """Verifica se a notícia corresponde ao filtro."""
        if not filter_text:
            return True
        
        filter_lower = filter_text.lower()
        
        # Busca no título, texto, símbolo e palavras-chave
        searchable = f"{self.title} {self.text} {self.symbol} {' '.join(self.keywords)}".lower()
        
        # Suporte a múltiplos termos (AND)
        terms = filter_lower.split()
        return all(term in searchable for term in terms)
    
    def has_category(self, category: NewsCategory) -> bool:
        """Verifica se tem a categoria."""
        if category == NewsCategory.ALL:
            return True
        return category in self.categories
    
    @property
    def age_seconds(self) -> float:
        """Idade da notícia em segundos."""
        return (datetime.now() - self.published).total_seconds()
    
    @property
    def age_formatted(self) -> str:
        """Idade formatada."""
        seconds = self.age_seconds
        if seconds < 60:
            return f"{int(seconds)}s"
        elif seconds < 3600:
            return f"{int(seconds/60)}m"
        elif seconds < 86400:
            return f"{int(seconds/3600)}h"
        else:
            return f"{int(seconds/86400)}d"
    
    @property
    def time_formatted(self) -> str:
        """Hora formatada."""
        return self.published.strftime("%H:%M:%S")


class NewsClassifier:
    """Classificador automático de notícias por categoria."""
    
    # Palavras-chave para cada categoria
    RATES_KEYWORDS = {
        # Instituições
        'fed', 'federal reserve', 'fomc', 'powell', 'jerome powell',
        'ecb', 'bce', 'lagarde', 'christine lagarde',
        'boj', 'bank of japan', 'ueda',
        'boe', 'bank of england',
        'copom', 'banco central', 'campos neto', 'galípolo',
        # Termos
        'interest rate', 'taxa de juros', 'juros',
        'rate hike', 'rate cut', 'corte de juros', 'alta de juros',
        'monetary policy', 'política monetária',
        'inflation', 'inflação', 'cpi', 'pce', 'ipca',
        'hawkish', 'dovish', 'pivot',
        'treasury', 'treasuries', 'yield', 'yields',
        'bond', 'bonds', 'títulos',
        'tightening', 'easing', 'quantitative',
        'selic', 'funds rate', 'discount rate',
    }
    
    FOREX_KEYWORDS = {
        # Moedas
        'dollar', 'dólar', 'usd', 'dxy',
        'euro', 'eur', 'eurusd',
        'yen', 'jpy', 'usdjpy',
        'pound', 'sterling', 'gbp', 'libra',
        'yuan', 'renminbi', 'cny', 'cnh',
        'real', 'brl', 'usdbrl',
        'peso', 'mxn',
        'franc', 'chf',
        # Termos
        'forex', 'fx', 'currency', 'currencies', 'moeda', 'moedas',
        'exchange rate', 'taxa de câmbio', 'câmbio',
        'depreciation', 'depreciação', 'appreciation', 'apreciação',
        'devaluation', 'desvalorização',
        'carry trade', 'intervention', 'intervenção',
        'parity', 'paridade',
    }
    
    COMMODITIES_KEYWORDS = {
        # Energia
        'oil', 'crude', 'petróleo', 'brent', 'wti',
        'natural gas', 'gás natural', 'lng',
        'opec', 'opep',
        # Metais
        'gold', 'ouro', 'silver', 'prata',
        'copper', 'cobre', 'aluminum', 'alumínio',
        'iron ore', 'minério de ferro',
        'platinum', 'platina', 'palladium', 'paládio',
        # Agrícolas
        'soybean', 'soja', 'corn', 'milho', 'wheat', 'trigo',
        'coffee', 'café', 'sugar', 'açúcar', 'cotton', 'algodão',
        'cattle', 'boi', 'beef',
        # Termos gerais
        'commodity', 'commodities',
        'futures', 'futuros',
        'spot price', 'preço spot',
    }
    
    @classmethod
    def classify(cls, news: NewsItem) -> List[NewsCategory]:
        """Classifica uma notícia em categorias."""
        categories = [NewsCategory.ALL]
        
        # Texto para análise (lowercase)
        text = f"{news.title} {news.text}".lower()
        
        # Verificar cada categoria
        if cls._matches_keywords(text, cls.RATES_KEYWORDS):
            categories.append(NewsCategory.RATES)
            news.priority = max(news.priority, 1)  # Notícias de juros são importantes
        
        if cls._matches_keywords(text, cls.FOREX_KEYWORDS):
            categories.append(NewsCategory.FOREX)
        
        if cls._matches_keywords(text, cls.COMMODITIES_KEYWORDS):
            categories.append(NewsCategory.COMMODITIES)
        
        # Se tem símbolo, adicionar categoria de ações
        if news.symbol and news.symbol not in ['', 'GERAL']:
            categories.append(NewsCategory.STOCKS)
        
        # Extrair palavras-chave encontradas
        news.keywords = cls._extract_keywords(text)
        
        return categories
    
    @classmethod
    def _matches_keywords(cls, text: str, keywords: Set[str]) -> bool:
        """Verifica se o texto contém alguma palavra-chave."""
        for keyword in keywords:
            # Usar word boundary para evitar falsos positivos
            pattern = r'\b' + re.escape(keyword) + r'\b'
            if re.search(pattern, text, re.IGNORECASE):
                return True
        return False
    
    @classmethod
    def _extract_keywords(cls, text: str) -> List[str]:
        """Extrai palavras-chave encontradas no texto."""
        found = []
        all_keywords = cls.RATES_KEYWORDS | cls.FOREX_KEYWORDS | cls.COMMODITIES_KEYWORDS
        
        for keyword in all_keywords:
            pattern = r'\b' + re.escape(keyword) + r'\b'
            if re.search(pattern, text, re.IGNORECASE):
                found.append(keyword)
        
        return found[:10]  # Limitar a 10 keywords


class NewsService:
    """
    Serviço principal de notícias.
    Atualização ultra-rápida para trading intraday.
    """
    
    FMP_BASE_URL = "https://financialmodelingprep.com/stable"
    
    def __init__(
        self,
        api_key: str,
        update_interval: float = 5.0,  # 5 segundos para intraday
        max_news: int = 200,           # Máximo de notícias em cache
        news_limit_per_fetch: int = 50,
    ):
        self.api_key = api_key
        self.update_interval = update_interval
        self.max_news = max_news
        self.news_limit = news_limit_per_fetch
        
        # Cache de notícias (deque para eficiência)
        self._news_cache: deque[NewsItem] = deque(maxlen=max_news)
        self._seen_ids: Set[str] = set()
        self._lock = threading.Lock()
        
        # Background thread
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        
        # Callbacks
        self._callbacks: List[Callable[[List[NewsItem]], None]] = []
        self._new_news_callbacks: List[Callable[[NewsItem], None]] = []
        
        # Stats
        self.fetch_count = 0
        self.new_news_count = 0
        self.last_fetch_time: Optional[datetime] = None
        self.api_calls = 0
    
    def start(self):
        """Inicia o serviço de notícias."""
        if self._worker_thread is None or not self._worker_thread.is_alive():
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._background_worker,
                daemon=True,
                name="NewsService"
            )
            self._worker_thread.start()
            logger.info(f"NewsService iniciado (intervalo: {self.update_interval}s)")
    
    def stop(self):
        """Para o serviço."""
        self._stop_event.set()
        if self._worker_thread:
            self._worker_thread.join(timeout=5.0)
            self._worker_thread = None
        logger.info("NewsService parado")
    
    def add_callback(self, callback: Callable[[List[NewsItem]], None]):
        """Adiciona callback para atualização geral."""
        self._callbacks.append(callback)
    
    def add_new_news_callback(self, callback: Callable[[NewsItem], None]):
        """Adiciona callback para notícias novas (alertas)."""
        self._new_news_callbacks.append(callback)
    
    def get_news(
        self,
        category: NewsCategory = NewsCategory.ALL,
        filter_text: str = "",
        limit: int = 100,
    ) -> List[NewsItem]:
        """Retorna notícias filtradas."""
        with self._lock:
            news = list(self._news_cache)
        
        # Filtrar por categoria
        if category != NewsCategory.ALL:
            news = [n for n in news if n.has_category(category)]
        
        # Filtrar por texto
        if filter_text:
            news = [n for n in news if n.matches_filter(filter_text)]
        
        # Ordenar por data (mais recente primeiro)
        news.sort(key=lambda x: x.published, reverse=True)
        
        return news[:limit]
    
    def add_corporate_news(self, news_items: List[NewsItem]):
        """Adiciona notícias corporativas (de newsletters)."""
        with self._lock:
            for news in news_items:
                news.is_corporate = True
                news.categories.append(NewsCategory.CORPORATE)
                
                if news.id not in self._seen_ids:
                    self._seen_ids.add(news.id)
                    self._news_cache.appendleft(news)
                    self._notify_new_news(news)
    
    def _background_worker(self):
        """Worker thread principal."""
        while not self._stop_event.is_set():
            try:
                new_count = self._fetch_news()
                if new_count > 0:
                    self._notify_callbacks()
            except Exception as e:
                logger.error(f"NewsService error: {e}")
            
            self._stop_event.wait(self.update_interval)
    
    def _fetch_news(self) -> int:
        """Busca notícias do FMP."""
        new_count = 0
        
        try:
            url = f"{self.FMP_BASE_URL}/news/stock-latest"
            params = {
                "limit": self.news_limit,
                "apikey": self.api_key
            }
            
            self.api_calls += 1
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            
            if isinstance(data, list):
                with self._lock:
                    for item in data:
                        news = self._parse_news_item(item)
                        if news and news.id not in self._seen_ids:
                            # Classificar
                            news.categories = NewsClassifier.classify(news)
                            
                            # Adicionar ao cache
                            self._seen_ids.add(news.id)
                            self._news_cache.appendleft(news)
                            new_count += 1
                            
                            # Notificar nova notícia
                            self._notify_new_news(news)
                    
                    # Limpar IDs antigos se necessário
                    if len(self._seen_ids) > self.max_news * 2:
                        current_ids = {n.id for n in self._news_cache}
                        self._seen_ids = current_ids
            
            self.fetch_count += 1
            self.new_news_count += new_count
            self.last_fetch_time = datetime.now()
            
        except Exception as e:
            logger.warning(f"Erro buscando notícias: {e}")
        
        return new_count
    
    def _parse_news_item(self, data: Dict) -> Optional[NewsItem]:
        """Parse de item de notícia do FMP."""
        try:
            # Parse da data
            pub_str = data.get("publishedDate", "")
            try:
                published = datetime.fromisoformat(pub_str.replace('Z', '+00:00').replace(' ', 'T'))
                # Converter para local
                published = published.replace(tzinfo=None)
            except:
                published = datetime.now()
            
            return NewsItem(
                id="",  # Será gerado automaticamente
                title=data.get("title", ""),
                text=data.get("text", ""),
                url=data.get("url", ""),
                source=data.get("publisher", data.get("site", "")),
                published=published,
                symbol=data.get("symbol", ""),
                image=data.get("image", ""),
            )
        except Exception as e:
            logger.debug(f"Erro parsing notícia: {e}")
            return None
    
    def _notify_callbacks(self):
        """Notifica callbacks gerais."""
        news = self.get_news()
        for callback in self._callbacks:
            try:
                callback(news)
            except Exception as e:
                logger.warning(f"Callback error: {e}")
    
    def _notify_new_news(self, news: NewsItem):
        """Notifica callbacks de nova notícia."""
        for callback in self._new_news_callbacks:
            try:
                callback(news)
            except Exception as e:
                logger.warning(f"New news callback error: {e}")
    
    def stats(self) -> Dict:
        """Retorna estatísticas."""
        return {
            "total_news": len(self._news_cache),
            "fetch_count": self.fetch_count,
            "new_news_count": self.new_news_count,
            "api_calls": self.api_calls,
            "last_fetch": self.last_fetch_time.isoformat() if self.last_fetch_time else None,
            "update_interval": self.update_interval,
        }
