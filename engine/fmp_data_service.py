"""
QMACRO Terminal v8 - FMP Economic Data Service (STABLE API - Starter Plan)
===========================================================================
Usa a nova API /stable/ do FMP (2025).

IMPORTANTE: No Starter Plan, quote só aceita 1 símbolo por vez!
Então fazemos chamadas individuais para cada ativo.

Endpoints disponíveis no Starter:
- /stable/quote?symbol=X (individual)
- /stable/treasury-rates
- /stable/news/stock-latest
- /stable/profile?symbol=X

Para Forex e Crypto, usamos APIs gratuitas como fallback.
"""

import logging
import threading
import time
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, date, timedelta
from typing import Dict, Any, List, Optional, Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

logger = logging.getLogger(__name__)


# =============================================================================
# DATA CLASSES
# =============================================================================

@dataclass
class MarketIndex:
    """Índice de mercado (via ETF proxy)."""
    symbol: str
    name: str
    price: float
    change: float
    change_pct: float
    previous_close: float = 0
    day_high: float = 0
    day_low: float = 0
    
    @property
    def trend(self) -> str:
        if self.change > 0:
            return "🟢"
        elif self.change < 0:
            return "🔴"
        return "⚪"
    
    @property
    def formatted_change(self) -> str:
        sign = "+" if self.change >= 0 else ""
        return f"{sign}{self.change:,.2f} ({sign}{self.change_pct:.2f}%)"


@dataclass
class ForexRate:
    """Taxa de câmbio."""
    pair: str
    bid: float
    ask: float
    change: float
    change_pct: float
    high: float = 0
    low: float = 0
    
    @property
    def trend(self) -> str:
        if self.change > 0:
            return "🔼"
        elif self.change < 0:
            return "🔽"
        return "➖"
    
    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2


@dataclass
class CryptoQuote:
    """Cotação de criptomoeda."""
    symbol: str
    name: str
    price: float
    change: float
    change_pct: float
    market_cap: float = 0
    volume: float = 0
    
    @property
    def trend(self) -> str:
        if self.change > 0:
            return "🟢"
        elif self.change < 0:
            return "🔴"
        return "⚪"


@dataclass
class CommodityQuote:
    """Cotação de commodity."""
    symbol: str
    name: str
    price: float
    change: float
    change_pct: float
    unit: str = ""
    
    @property
    def trend(self) -> str:
        if self.change > 0:
            return "🟢"
        elif self.change < 0:
            return "🔴"
        return "⚪"


@dataclass  
class TreasuryRate:
    """Taxa do tesouro."""
    maturity: str
    rate: float
    previous: Optional[float] = None
    date: str = ""
    
    @property
    def change(self) -> Optional[float]:
        if self.previous is not None:
            return self.rate - self.previous
        return None
    
    @property
    def trend(self) -> str:
        if self.change is None:
            return "➖"
        if self.change > 0:
            return "🔼"
        elif self.change < 0:
            return "🔽"
        return "➖"


@dataclass
class StockQuote:
    """Cotação de ação."""
    symbol: str
    name: str
    price: float
    change: float
    change_pct: float
    volume: int = 0
    market_cap: float = 0
    pe: float = 0
    eps: float = 0
    day_high: float = 0
    day_low: float = 0
    year_high: float = 0
    year_low: float = 0
    
    @property
    def trend(self) -> str:
        if self.change > 0:
            return "🟢"
        elif self.change < 0:
            return "🔴"
        return "⚪"


@dataclass
class SectorPerformance:
    """Performance de setor."""
    sector: str
    change_pct: float
    
    @property
    def trend(self) -> str:
        if self.change_pct > 0:
            return "🟢"
        elif self.change_pct < 0:
            return "🔴"
        return "⚪"


@dataclass
class MarketNews:
    """Notícia de mercado."""
    title: str
    text: str
    url: str
    source: str
    published: str
    symbol: str = ""
    image: str = ""


@dataclass
class EconomicData:
    """Container para todos os dados econômicos."""
    indices: List[MarketIndex] = field(default_factory=list)
    stocks: List[StockQuote] = field(default_factory=list)
    forex: List[ForexRate] = field(default_factory=list)
    crypto: List[CryptoQuote] = field(default_factory=list)
    commodities: List[CommodityQuote] = field(default_factory=list)
    treasury: List[TreasuryRate] = field(default_factory=list)
    sectors: List[SectorPerformance] = field(default_factory=list)
    market_news: List[MarketNews] = field(default_factory=list)
    last_update: float = 0
    
    @property
    def age_seconds(self) -> float:
        return time.time() - self.last_update if self.last_update else float('inf')


# =============================================================================
# FMP DATA SERVICE - STABLE API
# =============================================================================

class FMPDataService:
    """
    Serviço de dados FMP usando a nova API /stable/ (2025).
    No Starter, quote só aceita 1 símbolo por vez.
    """
    
    BASE_URL = "https://financialmodelingprep.com/stable"
    
    # ETFs como proxy para índices
    INDEX_ETFS = {
        "SPY": "S&P 500",
        "QQQ": "NASDAQ 100", 
        "DIA": "Dow Jones",
        "IWM": "Russell 2000",
        "EWZ": "Brazil (EWZ)",
        "VEA": "EAFE",
    }
    
    # Ações para monitorar
    DEFAULT_STOCKS = ["AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA", "JPM", "V", "WMT"]
    
    # ETFs de setor
    SECTOR_ETFS = {
        "XLK": "Technology",
        "XLF": "Financial",
        "XLV": "Healthcare",
        "XLE": "Energy",
        "XLY": "Consumer Disc.",
        "XLP": "Consumer Staples",
        "XLI": "Industrial",
        "XLB": "Materials",
        "XLU": "Utilities",
        "XLRE": "Real Estate",
    }
    
    def __init__(
        self,
        api_key: str = None,
        config_path: str = None,
        update_interval: int = 60,
        stocks_to_watch: List[str] = None,
        max_workers: int = 5,
    ):
        # Carregar API key
        self.api_key = api_key
        if not self.api_key and config_path:
            self.api_key = self._load_api_key(config_path)
        
        if not self.api_key:
            raise ValueError("API key não fornecida. Use api_key ou config_path.")
        
        self.update_interval = update_interval
        self.stocks_to_watch = stocks_to_watch or self.DEFAULT_STOCKS
        self.max_workers = max_workers
        
        # Data storage
        self._data = EconomicData()
        self._lock = threading.Lock()
        
        # Background thread
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        
        # Callbacks
        self._update_callbacks: List[Callable[[EconomicData], None]] = []
        
        # Stats
        self.fetch_count = 0
        self.error_count = 0
        self.api_calls = 0
    
    def _load_api_key(self, config_path: str) -> Optional[str]:
        """Carrega API key do config.json."""
        try:
            if os.path.exists(config_path):
                with open(config_path, 'r') as f:
                    config = json.load(f)
                    return (config.get("fmp_api_key") or 
                            config.get("FMP_API_KEY") or 
                            config.get("api_key"))
        except Exception as e:
            logger.warning(f"Erro carregando config: {e}")
        return None
    
    def _api_get(self, endpoint: str, params: Dict = None) -> Any:
        """Requisição à API stable."""
        url = f"{self.BASE_URL}/{endpoint}"
        params = params or {}
        params["apikey"] = self.api_key
        
        self.api_calls += 1
        
        try:
            resp = requests.get(url, params=params, timeout=15)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as e:
            if resp.status_code == 402:
                logger.debug(f"Endpoint requer plano superior: {endpoint}")
            else:
                logger.warning(f"HTTP error {resp.status_code}: {endpoint}")
            return None
        except Exception as e:
            logger.warning(f"API error: {e}")
            return None
    
    def _fetch_single_quote(self, symbol: str) -> Optional[Dict]:
        """Busca quote de um único símbolo."""
        data = self._api_get("quote", {"symbol": symbol})
        if data and isinstance(data, list) and len(data) > 0:
            return data[0]
        return None
    
    def _fetch_quotes_parallel(self, symbols: List[str]) -> List[Dict]:
        """Busca quotes em paralelo (1 chamada por símbolo)."""
        results = []
        
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = {executor.submit(self._fetch_single_quote, sym): sym for sym in symbols}
            
            for future in as_completed(futures):
                try:
                    result = future.result()
                    if result:
                        results.append(result)
                except Exception as e:
                    logger.debug(f"Quote error: {e}")
        
        return results
    
    def start(self):
        """Inicia serviço."""
        if self._worker_thread is None or not self._worker_thread.is_alive():
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._background_worker,
                daemon=True,
                name="FMPDataService-Stable"
            )
            self._worker_thread.start()
            logger.info("FMPDataService iniciado (Stable API - Starter)")
    
    def stop(self):
        """Para o serviço."""
        self._stop_event.set()
        if self._worker_thread:
            self._worker_thread.join(timeout=5.0)
            self._worker_thread = None
        logger.info("FMPDataService parado")
    
    def add_callback(self, callback: Callable[[EconomicData], None]):
        """Adiciona callback para notificação de dados."""
        self._update_callbacks.append(callback)
    
    def get_data(self) -> EconomicData:
        """Retorna dados atuais."""
        with self._lock:
            return self._data
    
    def _background_worker(self):
        """Worker thread principal."""
        while not self._stop_event.is_set():
            try:
                self._fetch_all_data()
                self._notify_callbacks()
            except Exception as e:
                logger.error(f"FMPDataService error: {e}")
                self.error_count += 1
            
            self._stop_event.wait(self.update_interval)
    
    def _notify_callbacks(self):
        """Notifica todos os callbacks."""
        data = self.get_data()
        for callback in self._update_callbacks:
            try:
                callback(data)
            except Exception as e:
                logger.warning(f"Callback error: {e}")
    
    def _fetch_all_data(self):
        """Busca todos os dados."""
        logger.debug("FMPDataService: Buscando dados...")
        
        # Dados do FMP (individual quotes)
        indices = self._fetch_indices()
        stocks = self._fetch_stocks()
        sectors = self._fetch_sectors()
        treasury = self._fetch_treasury()
        news = self._fetch_news()
        
        # Dados de APIs gratuitas (Forex, Crypto, Commodities)
        forex = self._fetch_forex_free()
        crypto = self._fetch_crypto_free()
        commodities = self._fetch_commodities_static()
        
        with self._lock:
            self._data = EconomicData(
                indices=indices,
                stocks=stocks,
                forex=forex,
                crypto=crypto,
                commodities=commodities,
                treasury=treasury,
                sectors=sectors,
                market_news=news,
                last_update=time.time()
            )
        
        self.fetch_count += 1
        logger.info(f"FMPDataService: Dados atualizados (API calls: {self.api_calls})")
    
    # =========================================================================
    # FMP DATA FETCHERS
    # =========================================================================
    
    def _fetch_indices(self) -> List[MarketIndex]:
        """Busca índices via ETFs (chamadas individuais)."""
        indices = []
        quotes = self._fetch_quotes_parallel(list(self.INDEX_ETFS.keys()))
        
        for q in quotes:
            symbol = q.get("symbol", "")
            if symbol in self.INDEX_ETFS:
                indices.append(MarketIndex(
                    symbol=symbol,
                    name=self.INDEX_ETFS[symbol],
                    price=q.get("price", 0) or 0,
                    change=q.get("change", 0) or 0,
                    change_pct=q.get("changePercentage", 0) or 0,
                    previous_close=q.get("previousClose", 0) or 0,
                    day_high=q.get("dayHigh", 0) or 0,
                    day_low=q.get("dayLow", 0) or 0,
                ))
        
        return indices
    
    def _fetch_stocks(self) -> List[StockQuote]:
        """Busca ações (chamadas individuais)."""
        stocks = []
        quotes = self._fetch_quotes_parallel(self.stocks_to_watch)
        
        for q in quotes:
            stocks.append(StockQuote(
                symbol=q.get("symbol", ""),
                name=q.get("name", ""),
                price=q.get("price", 0) or 0,
                change=q.get("change", 0) or 0,
                change_pct=q.get("changePercentage", 0) or 0,
                volume=q.get("volume", 0) or 0,
                market_cap=q.get("marketCap", 0) or 0,
                pe=q.get("pe", 0) or 0,
                eps=q.get("eps", 0) or 0,
                day_high=q.get("dayHigh", 0) or 0,
                day_low=q.get("dayLow", 0) or 0,
                year_high=q.get("yearHigh", 0) or 0,
                year_low=q.get("yearLow", 0) or 0,
            ))
        
        return stocks
    
    def _fetch_sectors(self) -> List[SectorPerformance]:
        """Busca setores via ETFs (chamadas individuais)."""
        sectors = []
        quotes = self._fetch_quotes_parallel(list(self.SECTOR_ETFS.keys()))
        
        for q in quotes:
            symbol = q.get("symbol", "")
            if symbol in self.SECTOR_ETFS:
                sectors.append(SectorPerformance(
                    sector=self.SECTOR_ETFS[symbol],
                    change_pct=q.get("changePercentage", 0) or 0,
                ))
        
        return sectors
    
    def _fetch_treasury(self) -> List[TreasuryRate]:
        """Busca treasury rates (funciona no Starter!)."""
        rates = []
        
        data = self._api_get("treasury-rates")
        if data and isinstance(data, list) and len(data) > 0:
            latest = data[0]
            previous = data[1] if len(data) > 1 else {}
            
            maturities = [
                ("1M", "month1"),
                ("3M", "month3"),
                ("6M", "month6"),
                ("1Y", "year1"),
                ("2Y", "year2"),
                ("5Y", "year5"),
                ("10Y", "year10"),
                ("30Y", "year30"),
            ]
            
            for label, key in maturities:
                if key in latest and latest[key] is not None:
                    rates.append(TreasuryRate(
                        maturity=label,
                        rate=float(latest[key]),
                        previous=float(previous[key]) if previous.get(key) is not None else None,
                        date=latest.get("date", ""),
                    ))
        
        return rates
    
    def _fetch_news(self) -> List[MarketNews]:
        """Busca notícias (funciona no Starter!)."""
        news = []
        
        data = self._api_get("news/stock-latest", {"limit": 30})
        if data and isinstance(data, list):
            for item in data:
                news.append(MarketNews(
                    title=item.get("title", ""),
                    text=item.get("text", ""),
                    url=item.get("url", ""),
                    source=item.get("publisher", item.get("site", "")),
                    published=item.get("publishedDate", ""),
                    symbol=item.get("symbol", ""),
                    image=item.get("image", ""),
                ))
        
        return news
    
    # =========================================================================
    # FREE API FETCHERS (Forex, Crypto)
    # =========================================================================
    
    def _fetch_forex_free(self) -> List[ForexRate]:
        """Busca forex usando API gratuita."""
        rates = []
        
        try:
            url = "https://open.er-api.com/v6/latest/USD"
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            
            if data.get("result") == "success":
                usd_rates = data.get("rates", {})
                
                # Pares que queremos
                pair_config = {
                    "EURUSD": ("EUR", True),   # Inverter para EUR/USD
                    "GBPUSD": ("GBP", True),   # Inverter para GBP/USD
                    "USDJPY": ("JPY", False),
                    "USDCHF": ("CHF", False),
                    "AUDUSD": ("AUD", True),   # Inverter para AUD/USD
                    "USDCAD": ("CAD", False),
                    "USDBRL": ("BRL", False),
                }
                
                for pair, (currency, invert) in pair_config.items():
                    if currency in usd_rates:
                        rate = usd_rates[currency]
                        if invert and rate > 0:
                            rate = 1 / rate
                        
                        if rate > 0:
                            rates.append(ForexRate(
                                pair=pair,
                                bid=rate * 0.9999,
                                ask=rate * 1.0001,
                                change=0,  # API gratuita não tem change
                                change_pct=0,
                            ))
        except Exception as e:
            logger.warning(f"Forex free API error: {e}")
        
        return rates
    
    def _fetch_crypto_free(self) -> List[CryptoQuote]:
        """Busca crypto usando CoinGecko (gratuito)."""
        crypto = []
        
        try:
            url = "https://api.coingecko.com/api/v3/simple/price"
            params = {
                "ids": "bitcoin,ethereum,binancecoin,ripple,solana",
                "vs_currencies": "usd",
                "include_24hr_change": "true",
                "include_market_cap": "true",
                "include_24hr_vol": "true",
            }
            
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            
            coin_map = {
                "bitcoin": ("BTCUSD", "Bitcoin"),
                "ethereum": ("ETHUSD", "Ethereum"),
                "binancecoin": ("BNBUSD", "BNB"),
                "ripple": ("XRPUSD", "XRP"),
                "solana": ("SOLUSD", "Solana"),
            }
            
            for coin_id, (symbol, name) in coin_map.items():
                if coin_id in data:
                    coin = data[coin_id]
                    price = coin.get("usd", 0) or 0
                    change_pct = coin.get("usd_24h_change", 0) or 0
                    market_cap = coin.get("usd_market_cap", 0) or 0
                    volume = coin.get("usd_24h_vol", 0) or 0
                    
                    if price > 0:
                        crypto.append(CryptoQuote(
                            symbol=symbol,
                            name=name,
                            price=price,
                            change=price * change_pct / 100,
                            change_pct=change_pct,
                            market_cap=market_cap,
                            volume=volume,
                        ))
        except Exception as e:
            logger.warning(f"Crypto free API error: {e}")
        
        return crypto
    
    def _fetch_commodities_static(self) -> List[CommodityQuote]:
        """Commodities com valores aproximados (APIs gratuitas limitadas)."""
        # Valores aproximados - atualizar manualmente ou usar premium
        return [
            CommodityQuote("GCUSD", "Ouro", 2650.0, 0, 0),
            CommodityQuote("SIUSD", "Prata", 31.5, 0, 0),
            CommodityQuote("CLUSD", "Petróleo WTI", 75.0, 0, 0),
            CommodityQuote("NGUSD", "Gás Natural", 3.2, 0, 0),
        ]
    
    # =========================================================================
    # PUBLIC API
    # =========================================================================
    
    def fetch_now(self) -> EconomicData:
        """Força busca imediata."""
        self._fetch_all_data()
        return self.get_data()
    
    def stats(self) -> Dict[str, Any]:
        """Retorna estatísticas."""
        return {
            "fetch_count": self.fetch_count,
            "error_count": self.error_count,
            "api_calls": self.api_calls,
            "last_update": self._data.last_update,
            "data_age_seconds": self._data.age_seconds,
        }
