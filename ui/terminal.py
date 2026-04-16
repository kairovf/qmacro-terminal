"""
QMACRO Terminal v8 - Terminal UI
==================================
Institutional-grade Tkinter terminal for financial news.

Key features:
- Thin UI: reads from DB, no network operations
- Debounced rendering (prevents freezing)
- Batch updates from UI queue
- 24h recency filter
- Click-to-popup with article fetch
- Status bar with system health
- Tab-based organization by category
- FMP News integration with auto-classification
- Real-time search filter
- Fast updates for intraday trading (5 seconds)
"""

import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import threading
import time
import logging
import webbrowser
import re
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Callable, Tuple
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Import será feito lazy para evitar circular imports
EconomicDataWindow = None
NewsService = None
OutlookNewsReader = None


@dataclass
class NewsDisplayItem:
    """Item ready for display in the terminal."""
    id: int
    title: str
    source: str
    timestamp: float
    score: float
    link: Optional[str] = None
    category: Optional[str] = None
    translated_title: Optional[str] = None
    policy_maker: bool = False
    is_highlight: bool = False
    is_fmp_news: bool = False  # Flag para notícias do FMP
    is_corporate: bool = False  # Flag para notícias corporativas
    
    @property
    def display_time(self) -> str:
        """Format timestamp for display."""
        dt = datetime.fromtimestamp(self.timestamp)
        now = datetime.now()
        if dt.date() == now.date():
            return dt.strftime("%H:%M")
        elif dt.date() == (now - timedelta(days=1)).date():
            return f"Ontem {dt.strftime('%H:%M')}"
        else:
            return dt.strftime("%d/%m %H:%M")
    
    @property
    def display_score(self) -> str:
        """Format score for display."""
        return f"[{self.score:.0f}]"
    
    @property
    def display_text(self) -> str:
        """Full display line."""
        title = self.translated_title or self.title
        flag = "⭐ " if self.policy_maker else ""
        fmp_flag = "📰 " if self.is_fmp_news else ""
        corp_flag = "🏢 " if self.is_corporate else ""
        return f"{self.display_time} {self.display_score} {fmp_flag}{corp_flag}{flag}{title}"
    
    def age_seconds(self) -> float:
        """Age of item in seconds."""
        return time.time() - self.timestamp
    
    def matches_filter(self, filter_text: str) -> bool:
        """Check if item matches search filter."""
        if not filter_text:
            return True
        
        filter_lower = filter_text.lower()
        title = (self.translated_title or self.title or '').lower()
        source = (self.source or '').lower()
        
        # Support multiple terms (AND logic)
        terms = filter_lower.split()
        searchable = f"{title} {source}"
        return all(term in searchable for term in terms)


class StatusBar(tk.Frame):
    """
    Status bar with system health indicators.
    
    Displays:
    - Fetcher health (OK/STALE/ERROR)
    - Queue sizes
    - DB stats
    - Discarded items outside 24h window
    - Last update time
    """
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self.configure(relief=tk.SUNKEN, borderwidth=1)
        
        # Status labels
        self.status_label = tk.Label(
            self, 
            text="Inicializando...",
            anchor=tk.W,
            padx=5
        )
        self.status_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        # Metrics labels
        self.metrics_frame = tk.Frame(self)
        self.metrics_frame.pack(side=tk.RIGHT)
        
        self.db_label = tk.Label(
            self.metrics_frame,
            text="DB: --",
            padx=5,
            fg='gray'
        )
        self.db_label.pack(side=tk.LEFT)
        
        # FMP News counter
        self.fmp_label = tk.Label(
            self.metrics_frame,
            text="FMP: --",
            padx=5,
            fg='blue'
        )
        self.fmp_label.pack(side=tk.LEFT)
        
        # FMP last update time
        self.fmp_time_label = tk.Label(
            self.metrics_frame,
            text="",
            padx=5,
            fg='green'
        )
        self.fmp_time_label.pack(side=tk.LEFT)
        
        # Discarded counter (items outside 24h window)
        self.discarded_label = tk.Label(
            self.metrics_frame,
            text="Fora 24h: --",
            padx=5,
            fg='gray'
        )
        self.discarded_label.pack(side=tk.LEFT)
        
        self.queue_label = tk.Label(
            self.metrics_frame,
            text="Fila: --",
            padx=5,
            fg='gray'
        )
        self.queue_label.pack(side=tk.LEFT)
        
        self.fetcher_label = tk.Label(
            self.metrics_frame,
            text="Fontes: --",
            padx=5,
            fg='gray'
        )
        self.fetcher_label.pack(side=tk.LEFT)
        
        self.update_label = tk.Label(
            self.metrics_frame,
            text="--:--",
            padx=5,
            fg='gray'
        )
        self.update_label.pack(side=tk.LEFT)
    
    def update_status(self, text: str, color: str = 'black'):
        """Update main status text."""
        self.status_label.configure(text=text, fg=color)
    
    def update_db_stats(self, rows: int, size_mb: float):
        """Update DB statistics."""
        self.db_label.configure(text=f"DB: {rows:,} ({size_mb:.1f}MB)")
    
    def update_fmp_stats(self, count: int):
        """Update FMP news count."""
        self.fmp_label.configure(text=f"FMP: {count}")
    
    def update_fmp_time(self):
        """Update FMP last update time."""
        now = datetime.now().strftime("%H:%M:%S")
        self.fmp_time_label.configure(text=f"📡 {now}")
    
    def update_discarded_stats(self, discarded: int):
        """Update discarded items counter (outside 24h window)."""
        color = 'orange' if discarded > 100 else 'gray'
        self.discarded_label.configure(text=f"Fora 24h: {discarded:,}", fg=color)
    
    def update_queue_stats(self, pending: int, dropped: int = 0):
        """Update queue statistics."""
        text = f"Fila: {pending}"
        if dropped > 0:
            text += f" (⚠ {dropped} dropped)"
        self.queue_label.configure(text=text)
    
    def update_fetcher_stats(self, ok: int, stale: int, error: int):
        """Update fetcher health."""
        total = ok + stale + error
        if error > 0:
            color = 'red'
            text = f"Fontes: {ok}/{total} (❌ {error})"
        elif stale > 0:
            color = 'orange'
            text = f"Fontes: {ok}/{total} (⚠ {stale})"
        else:
            color = 'green'
            text = f"Fontes: {ok}/{total} ✓"
        self.fetcher_label.configure(text=text, fg=color)
    
    def update_time(self):
        """Update current time."""
        now = datetime.now().strftime("%H:%M:%S")
        self.update_label.configure(text=now)


class PopupWindow(tk.Toplevel):
    """
    Popup window for news detail view.
    
    Features:
    - Full headline display
    - Source and timestamp
    - Article text (if fetched)
    - Load Article button
    - Open in Browser button
    """
    
    def __init__(
        self,
        parent,
        item: NewsDisplayItem,
        fetch_callback: Optional[Callable[[str], str]] = None,
        **kwargs
    ):
        super().__init__(parent, **kwargs)
        self.item = item
        self.fetch_callback = fetch_callback
        
        self.title(f"QMACRO - {item.source}")
        self.geometry("700x500")
        self.resizable(True, True)
        
        self._build_ui()
        
        # Center on parent
        self.transient(parent)
        self.grab_set()
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() // 2) - (700 // 2)
        y = parent.winfo_y() + (parent.winfo_height() // 2) - (500 // 2)
        self.geometry(f"+{x}+{y}")
        
        # Auto-load article content
        if self.item.link and self.fetch_callback:
            self.after(100, self._load_article)
    
    def _build_ui(self):
        """Build popup UI."""
        # Header frame
        header = tk.Frame(self, padx=10, pady=10)
        header.pack(fill=tk.X)
        
        # Title
        title_text = self.item.translated_title or self.item.title
        title_label = tk.Label(
            header,
            text=title_text,
            font=('Segoe UI', 12, 'bold'),
            wraplength=650,
            justify=tk.LEFT,
            anchor=tk.W
        )
        title_label.pack(fill=tk.X)
        
        # Metadata
        meta_frame = tk.Frame(header)
        meta_frame.pack(fill=tk.X, pady=(5, 0))
        
        source_label = tk.Label(
            meta_frame,
            text=f"Fonte: {self.item.source}",
            fg='gray'
        )
        source_label.pack(side=tk.LEFT)
        
        time_label = tk.Label(
            meta_frame,
            text=f" | {self.item.display_time}",
            fg='gray'
        )
        time_label.pack(side=tk.LEFT)
        
        score_label = tk.Label(
            meta_frame,
            text=f" | Score: {self.item.score:.0f}",
            fg='blue'
        )
        score_label.pack(side=tk.LEFT)
        
        if self.item.policy_maker:
            pm_label = tk.Label(
                meta_frame,
                text=" | ⭐ Policy Maker",
                fg='orange'
            )
            pm_label.pack(side=tk.LEFT)
        
        if self.item.is_fmp_news:
            fmp_label = tk.Label(
                meta_frame,
                text=" | 📰 FMP News",
                fg='blue'
            )
            fmp_label.pack(side=tk.LEFT)
        
        # Separator
        ttk.Separator(self, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=10)
        
        # Content area
        content_frame = tk.Frame(self, padx=10, pady=10)
        content_frame.pack(fill=tk.BOTH, expand=True)
        
        self.content_text = scrolledtext.ScrolledText(
            content_frame,
            wrap=tk.WORD,
            font=('Segoe UI', 10),
            state=tk.NORMAL
        )
        self.content_text.pack(fill=tk.BOTH, expand=True)
        self.content_text.insert(tk.END, "Clique em 'Carregar Artigo' para buscar o conteúdo completo.")
        self.content_text.configure(state=tk.DISABLED)
        
        # Button frame
        button_frame = tk.Frame(self, padx=10, pady=10)
        button_frame.pack(fill=tk.X)
        
        # Load article button
        self.load_btn = tk.Button(
            button_frame,
            text="📄 Carregar Artigo",
            command=self._load_article
        )
        self.load_btn.pack(side=tk.LEFT, padx=5)
        
        # Open in browser button
        if self.item.link:
            browser_btn = tk.Button(
                button_frame,
                text="🌐 Abrir no Navegador",
                command=self._open_browser
            )
            browser_btn.pack(side=tk.LEFT, padx=5)
        
        # Close button
        close_btn = tk.Button(
            button_frame,
            text="Fechar",
            command=self.destroy
        )
        close_btn.pack(side=tk.RIGHT, padx=5)
    
    def _widget_exists(self) -> bool:
        """Check if popup window still exists."""
        try:
            return self.winfo_exists()
        except tk.TclError:
            return False
    
    def _load_article(self):
        """Load full article text."""
        if not self.item.link:
            self._set_content("Nenhum link disponível para esta notícia.")
            return
        
        if not self.fetch_callback:
            self._set_content("Serviço de busca de artigos não disponível.")
            return
        
        try:
            self.load_btn.configure(state=tk.DISABLED, text="Carregando...")
            self.update()
        except tk.TclError:
            return
        
        def fetch_thread():
            try:
                content = self.fetch_callback(self.item.link)
                if self._widget_exists():
                    self.after(0, lambda c=content: self._set_content(c))
            except Exception as err:
                error_msg = str(err)
                if self._widget_exists():
                    self.after(0, lambda msg=error_msg: self._set_content(f"Erro ao carregar: {msg}"))
            finally:
                if self._widget_exists():
                    self.after(0, self._reset_load_button)
        
        threading.Thread(target=fetch_thread, daemon=True).start()
    
    def _reset_load_button(self):
        """Reset load button state safely."""
        try:
            if self._widget_exists() and self.load_btn.winfo_exists():
                self.load_btn.configure(state=tk.NORMAL, text="📄 Carregar Artigo")
        except tk.TclError:
            pass
    
    def _set_content(self, text: str):
        """Set content text."""
        try:
            if not self._widget_exists():
                return
            if not self.content_text.winfo_exists():
                return
            self.content_text.configure(state=tk.NORMAL)
            self.content_text.delete(1.0, tk.END)
            self.content_text.insert(tk.END, text)
            self.content_text.configure(state=tk.DISABLED)
        except tk.TclError:
            pass
    
    def _open_browser(self):
        """Open link in browser."""
        if self.item.link:
            webbrowser.open(self.item.link)


class NewsListView(tk.Frame):
    """
    News list view with click handling, scroll and search filter.
    
    Features:
    - Sortable by time or score
    - Color coding by score/category
    - Click to open popup
    - Virtual scrolling for performance
    - Real-time search filter
    """
    
    # Score color thresholds
    SCORE_COLORS = {
        90: '#ff4444',   # Very high - red
        80: '#ff8800',   # High - orange
        70: '#44aa44',   # Notable - green
        50: '#4488ff',   # Normal - blue
        0:  '#666666',   # Low - gray
    }
    
    def __init__(
        self,
        parent,
        on_click: Optional[Callable[[NewsDisplayItem], None]] = None,
        max_items: int = 2000,
        show_filter: bool = True,
        **kwargs
    ):
        super().__init__(parent, **kwargs)
        self.on_click = on_click
        self.max_items = max_items
        self.show_filter = show_filter
        self.items: List[NewsDisplayItem] = []
        self._all_items: List[NewsDisplayItem] = []  # Todos os items sem filtro
        self._item_map: Dict[int, NewsDisplayItem] = {}  # listbox index -> item
        self._filter_text = ""
        
        self._build_ui()
    
    def _build_ui(self):
        """Build list view UI."""
        # Filter frame
        if self.show_filter:
            filter_frame = tk.Frame(self)
            filter_frame.pack(fill=tk.X, padx=5, pady=5)
            
            tk.Label(filter_frame, text="🔍 Filtrar:").pack(side=tk.LEFT, padx=(0, 5))
            
            self._filter_var = tk.StringVar()
            self._filter_var.trace_add('write', self._on_filter_change)
            
            self._filter_entry = tk.Entry(filter_frame, textvariable=self._filter_var, width=40)
            self._filter_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
            
            tk.Button(filter_frame, text="✕", width=3, command=self._clear_filter).pack(side=tk.LEFT)
            
            self._count_label = tk.Label(filter_frame, text="0 notícias", fg='gray')
            self._count_label.pack(side=tk.RIGHT, padx=10)
        
        # List frame
        list_frame = tk.Frame(self)
        list_frame.pack(fill=tk.BOTH, expand=True)
        
        # Scrollbar
        scrollbar = tk.Scrollbar(list_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # Listbox
        self.listbox = tk.Listbox(
            list_frame,
            font=('Consolas', 10),
            selectmode=tk.SINGLE,
            yscrollcommand=scrollbar.set,
            activestyle='none',
            highlightthickness=0,
            borderwidth=0
        )
        self.listbox.pack(fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.listbox.yview)
        
        # Bind click
        self.listbox.bind('<Double-1>', self._on_double_click)
        self.listbox.bind('<Return>', self._on_double_click)
    
    def _on_filter_change(self, *args):
        """Handle filter text change."""
        self._filter_text = self._filter_var.get()
        self._apply_filter()
    
    def _clear_filter(self):
        """Clear filter."""
        self._filter_var.set("")
    
    def _apply_filter(self):
        """Apply filter to items."""
        if not self._filter_text:
            self.items = self._all_items[:self.max_items]
        else:
            self.items = [
                item for item in self._all_items 
                if item.matches_filter(self._filter_text)
            ][:self.max_items]
        
        self._render_items()
        
        # Update counter
        if self.show_filter:
            total = len(self._all_items)
            shown = len(self.items)
            if self._filter_text:
                self._count_label.configure(text=f"{shown}/{total} notícias")
            else:
                self._count_label.configure(text=f"{total} notícias")
    
    def _get_score_color(self, score: float) -> str:
        """Get color for score value."""
        for threshold, color in sorted(self.SCORE_COLORS.items(), reverse=True):
            if score >= threshold:
                return color
        return self.SCORE_COLORS[0]
    
    def _on_double_click(self, event):
        """Handle double-click on item."""
        selection = self.listbox.curselection()
        if not selection:
            return
        
        idx = selection[0]
        if idx in self._item_map and self.on_click:
            self.on_click(self._item_map[idx])
    
    def _render_items(self):
        """Render items to listbox."""
        self._item_map.clear()
        
        # Remember scroll position
        try:
            scroll_pos = self.listbox.yview()[0]
        except:
            scroll_pos = 0
        
        # Clear and repopulate
        self.listbox.delete(0, tk.END)
        
        for i, item in enumerate(self.items):
            self.listbox.insert(tk.END, item.display_text)
            self._item_map[i] = item
            
            # Apply color based on score
            color = self._get_score_color(item.score)
            self.listbox.itemconfig(i, fg=color)
            
            # Highlight policy makers
            if item.policy_maker:
                self.listbox.itemconfig(i, bg='#fffbe6')
            
            # Highlight FMP news
            if item.is_fmp_news:
                self.listbox.itemconfig(i, bg='#e3f2fd')
            
            # Highlight corporate news
            if item.is_corporate:
                self.listbox.itemconfig(i, bg='#e8f5e9')
        
        # Restore scroll position
        self.listbox.yview_moveto(scroll_pos)
    
    def update_items(self, items: List[NewsDisplayItem]):
        """Update displayed items."""
        self._all_items = items[:self.max_items * 2]  # Keep extra for filtering
        self._apply_filter()
    
    def get_item_count(self) -> int:
        """Get number of displayed items."""
        return len(self.items)
    
    def set_filter(self, text: str):
        """Set filter programmatically."""
        if self.show_filter:
            self._filter_var.set(text)


class QMacroTerminal(tk.Tk):
    """
    Main QMACRO Terminal window.
    
    Architecture:
    - Consumes UI queue from engine (via callback)
    - Reads from DB for initial load
    - Integrates FMP News with auto-classification
    - Debounced rendering
    - Tab-based organization
    - Status bar with health indicators
    - Real-time search filter
    """
    
    # Categorias atualizadas (sem CALENDAR, com CORPORATE)
    CATEGORIES = {
        'ALL': 'Todas',
        'MACRO': 'Macro',
        'RATES': 'Juros',
        'FX': 'Câmbio',
        'EQUITIES': 'Bolsa',
        'COMMODITIES': 'Commodities',
        'CORPORATE': 'Corporativas',
    }
    
    # Keywords para classificação de notícias FMP
    CATEGORY_KEYWORDS = {
        'RATES': [
            'fed', 'fomc', 'powell', 'jerome powell',
            'ecb', 'bce', 'lagarde', 'boj', 'boe',
            'copom', 'banco central', 'campos neto', 'galípolo', 'selic',
            'interest rate', 'taxa de juros', 'juros', 'rate hike', 'rate cut',
            'monetary policy', 'política monetária',
            'inflation', 'inflação', 'cpi', 'pce', 'ipca',
            'hawkish', 'dovish', 'treasury', 'yield', 'bond',
        ],
        'FX': [
            'dollar', 'dólar', 'usd', 'dxy',
            'euro', 'eur', 'eurusd', 'yen', 'jpy', 'usdjpy',
            'pound', 'sterling', 'gbp', 'libra',
            'yuan', 'renminbi', 'cny', 'real', 'brl', 'usdbrl',
            'forex', 'fx', 'currency', 'currencies', 'moeda', 'câmbio',
            'exchange rate', 'taxa de câmbio',
        ],
        'COMMODITIES': [
            'oil', 'crude', 'petróleo', 'brent', 'wti',
            'natural gas', 'gás natural', 'opec', 'opep',
            'gold', 'ouro', 'silver', 'prata', 'copper', 'cobre',
            'iron ore', 'minério de ferro', 'aluminum', 'alumínio',
            'soybean', 'soja', 'corn', 'milho', 'wheat', 'trigo',
            'coffee', 'café', 'sugar', 'açúcar', 'cotton', 'algodão',
            'commodity', 'commodities',
        ],
        'EQUITIES': [
            'ibovespa', 's&p', 'nasdaq', 'dow', 'stock', 'ação', 'equity', 'índice',
            'earnings', 'lucro', 'resultado', 'quarterly', 'trimestral',
            'ipo', 'merger', 'acquisition', 'fusão', 'aquisição',
        ],
        'MACRO': [
            'gdp', 'pib', 'employment', 'emprego', 'unemployment', 'desemprego',
            'pmi', 'retail sales', 'vendas', 'consumer', 'consumidor',
            'growth', 'crescimento', 'recession', 'recessão',
        ],
    }
    
    def __init__(
        self,
        config: Dict[str, Any],
        db_manager=None,
        fulltext_service=None,
        metrics=None,
        translation_service=None,
        fmp_service=None,
        news_service=None,
        outlook_reader=None,
    ):
        super().__init__()
        
        self.config = config
        self.db = db_manager
        self.fulltext = fulltext_service
        self.metrics = metrics
        self.translator = translation_service
        self.fmp_service = fmp_service
        self.news_service = news_service
        self.outlook_reader = outlook_reader
        self._economic_window = None
        
        # UI settings
        self.recency_hours = config.get('ui_only_last_hours', 24)
        self.render_debounce_ms = config.get('ui_render_debounce_ms', 500)
        self.max_lines = config.get('ui_max_lines_per_tab', 2000)
        self.news_update_interval = config.get('news_update_interval_ms', 5000)  # 5 segundos para intraday
        
        # State
        self._pending_updates: List[NewsDisplayItem] = []
        self._render_scheduled = False
        self._items_by_category: Dict[str, List[NewsDisplayItem]] = {
            cat: [] for cat in self.CATEGORIES
        }
        self._fmp_news_items: List[NewsDisplayItem] = []  # Cache de notícias FMP
        self._translation_cache: Dict[str, str] = {}  # Cache de traduções {title_original: title_traduzido}
        self._running = True
        
        # Window setup
        self.title("QMACRO Terminal v8")
        self.geometry("1200x800")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        
        self._build_ui()
        self._setup_news_integration()
        self._start_background_tasks()
        
        logger.info("Terminal UI initialized")
    
    def _build_ui(self):
        """Build main UI."""
        # Main container
        main_frame = tk.Frame(self)
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # Toolbar
        toolbar = tk.Frame(main_frame, padx=5, pady=5)
        toolbar.pack(fill=tk.X)
        
        # Title
        title_label = tk.Label(
            toolbar,
            text="📊 QMACRO Terminal",
            font=('Segoe UI', 14, 'bold')
        )
        title_label.pack(side=tk.LEFT)
        
        # Update interval indicator
        interval_label = tk.Label(
            toolbar,
            text=f"⚡ {self.news_update_interval//1000}s",
            font=('Segoe UI', 9),
            fg='green'
        )
        interval_label.pack(side=tk.LEFT, padx=10)
        
        # Buttons
        btn_frame = tk.Frame(toolbar)
        btn_frame.pack(side=tk.RIGHT)
        
        # Botão para dados econômicos
        econ_btn = tk.Button(
            btn_frame,
            text="💹 Dados Econômicos",
            command=self._open_economic_panel
        )
        econ_btn.pack(side=tk.LEFT, padx=2)
        
        refresh_btn = tk.Button(
            btn_frame,
            text="🔄 Atualizar",
            command=self._refresh_all
        )
        refresh_btn.pack(side=tk.LEFT, padx=2)
        
        report_btn = tk.Button(
            btn_frame,
            text="📑 Gerar PDF",
            command=self._generate_report
        )
        report_btn.pack(side=tk.LEFT, padx=2)
        
        # Notebook (tabs)
        self.notebook = ttk.Notebook(main_frame)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Create tabs
        self.tabs: Dict[str, NewsListView] = {}
        for cat_key, cat_name in self.CATEGORIES.items():
            frame = tk.Frame(self.notebook)
            self.notebook.add(frame, text=cat_name)
            
            list_view = NewsListView(
                frame,
                on_click=self._on_item_click,
                max_items=self.max_lines,
                show_filter=True  # Filtro em todas as abas
            )
            list_view.pack(fill=tk.BOTH, expand=True)
            self.tabs[cat_key] = list_view
        
        # Status bar
        self.status_bar = StatusBar(main_frame)
        self.status_bar.pack(fill=tk.X, side=tk.BOTTOM)
    
    def _setup_news_integration(self):
        """Setup FMP news service integration."""
        # Se o news_service não foi passado, tentar criar
        if not self.news_service and self.fmp_service:
            try:
                global NewsService
                if NewsService is None:
                    try:
                        from engine.news_service import NewsService as NS
                        NewsService = NS
                    except ImportError:
                        logger.debug("news_service module not available")
                        return
                
                api_key = self.config.get('fmp_api_key', '')
                if api_key:
                    self.news_service = NewsService(
                        api_key=api_key,
                        update_interval=self.news_update_interval / 1000.0,  # Convert to seconds
                        max_news=300,
                        news_limit_per_fetch=50,
                    )
                    logger.info(f"NewsService created (interval: {self.news_update_interval}ms)")
            except Exception as e:
                logger.warning(f"Could not create NewsService: {e}")
        
        # Se temos news_service, iniciar e configurar callback
        if self.news_service:
            self.news_service.add_callback(self._on_fmp_news_update)
            self.news_service.start()
            logger.info("FMP NewsService started")
    
    def _on_fmp_news_update(self, news_items: List):
        """Callback when FMP news updates - FAST: show immediately, translate later."""
        if not self._running:
            return
        
        # FASE 1: Mostrar IMEDIATAMENTE em inglês (sem delay)
        fmp_display_items = []
        items_to_translate = []
        
        for news in news_items:
            try:
                category = self._classify_fmp_news(news.title, news.text)
                
                # Verificar cache de tradução
                translated_title = self._translation_cache.get(news.title)
                
                item = NewsDisplayItem(
                    id=hash(news.id) % (10**9),
                    title=news.title,
                    source=news.source or "FMP",
                    timestamp=news.published.timestamp() if hasattr(news.published, 'timestamp') else time.time(),
                    score=70 + (news.priority * 10),
                    link=news.url,
                    category=category,
                    translated_title=translated_title,  # Pode ser None inicialmente
                    policy_maker=False,
                    is_highlight=news.priority >= 1,
                    is_fmp_news=True,
                    is_corporate=news.is_corporate if hasattr(news, 'is_corporate') else False,
                )
                fmp_display_items.append(item)
                
                # Se não tem tradução, adicionar à fila
                if not translated_title and news.title:
                    items_to_translate.append((news.title, item))
                    
            except Exception as e:
                logger.debug(f"Error converting FMP news: {e}")
        
        # Atualizar UI IMEDIATAMENTE
        self._fmp_news_items = fmp_display_items
        self.after(0, self._merge_and_update_news)
        
        # FASE 2: Traduzir em background (sem bloquear)
        if items_to_translate and self.translator:
            def translate_batch():
                for title, item in items_to_translate:
                    if not self._running:
                        break
                    try:
                        if title not in self._translation_cache:
                            translated = self.translator.translate(title)
                            if translated:
                                self._translation_cache[title] = translated
                                item.translated_title = translated
                    except Exception as e:
                        logger.debug(f"Translation error: {e}")
                
                # Atualizar UI com traduções
                if self._running:
                    self.after(0, self._merge_and_update_news)
            
            threading.Thread(target=translate_batch, daemon=True).start()
    
    def _classify_fmp_news(self, title: str, text: str) -> str:
        """Classify FMP news into category."""
        content = f"{title or ''} {text or ''}".lower()
        
        for category, keywords in self.CATEGORY_KEYWORDS.items():
            for keyword in keywords:
                if keyword.lower() in content:
                    return category
        
        return 'MACRO'  # Default
    
    def _merge_and_update_news(self):
        """Merge FMP news with DB news and update UI."""
        if not self._running:
            return
        
        try:
            # Get all items for each category
            for cat_key in self.CATEGORIES:
                cat_items = self._items_by_category.get(cat_key, [])[:]
                
                # Add FMP news to appropriate categories
                for fmp_item in self._fmp_news_items:
                    # Add to ALL
                    if cat_key == 'ALL':
                        # Check if not duplicate
                        if not any(x.title == fmp_item.title for x in cat_items[:100]):
                            cat_items.insert(0, fmp_item)
                    # Add to CORPORATE
                    elif cat_key == 'CORPORATE' and fmp_item.is_corporate:
                        if not any(x.title == fmp_item.title for x in cat_items[:100]):
                            cat_items.insert(0, fmp_item)
                    # Add to specific category
                    elif fmp_item.category == cat_key:
                        if not any(x.title == fmp_item.title for x in cat_items[:100]):
                            cat_items.insert(0, fmp_item)
                
                # Sort by timestamp
                cat_items.sort(key=lambda x: x.timestamp, reverse=True)
                
                # Limit
                cat_items = cat_items[:self.max_lines]
                
                # Update tab
                self.tabs[cat_key].update_items(cat_items)
            
            # Update FMP count in status bar
            self.status_bar.update_fmp_stats(len(self._fmp_news_items))
            self.status_bar.update_fmp_time()
            
        except Exception as e:
            logger.warning(f"Error merging news: {e}")
    
    def _on_item_click(self, item: NewsDisplayItem):
        """Handle item click - open popup."""
        fetch_callback = None
        if self.fulltext:
            def fetch_and_translate(url):
                content = self.fulltext.fetch_sync(url)
                text = content.text or "Não foi possível extrair o conteúdo do artigo."
                
                # Traduzir se houver serviço de tradução disponível
                if self.translator and text and len(text) > 50:
                    try:
                        # Traduzir em partes se o texto for muito longo
                        if len(text) > 4000:
                            paragraphs = text.split('\n\n')
                            translated_parts = []
                            for para in paragraphs:
                                if para.strip():
                                    translated = self.translator.translate(para[:4000])
                                    translated_parts.append(translated)
                            text = '\n\n'.join(translated_parts)
                        else:
                            text = self.translator.translate(text)
                    except Exception as e:
                        logger.warning(f"Erro ao traduzir conteúdo: {e}")
                
                return text
            
            fetch_callback = fetch_and_translate
        
        PopupWindow(self, item, fetch_callback)
    
    def _refresh_all(self):
        """Refresh all data from DB."""
        self.status_bar.update_status("Atualizando...", 'blue')
        
        def refresh_thread():
            try:
                items, discarded_count = self._load_from_db()
                self.after(0, lambda: self._process_items(items))
                self.after(0, lambda: self.status_bar.update_status("Atualizado", 'green'))
                self.after(0, lambda d=discarded_count: self.status_bar.update_discarded_stats(d))
                # Also merge FMP news
                self.after(100, self._merge_and_update_news)
            except Exception as err:
                logger.error(f"Refresh failed: {err}")
                error_msg = str(err)
                self.after(0, lambda msg=error_msg: self.status_bar.update_status(f"Erro: {msg}", 'red'))
        
        threading.Thread(target=refresh_thread, daemon=True).start()
    
    def _load_from_db(self) -> Tuple[List[NewsDisplayItem], int]:
        """Load items from database with 24h window filter.
        
        Returns:
            Tuple of (items_within_window, discarded_outside_window_count)
        """
        if not self.db:
            return [], 0
        
        cutoff = time.time() - (self.recency_hours * 3600)
        discarded_count = 0
        
        try:
            with self.db.connection() as conn:
                # Check if table exists
                cursor = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='news'"
                )
                if not cursor.fetchone():
                    logger.warning("News table doesn't exist yet. Run engine first.")
                    return [], 0
                
                # Count total items and items outside window
                cursor = conn.execute('SELECT COUNT(*) FROM news')
                total_count = cursor.fetchone()[0]
                
                cursor = conn.execute(
                    'SELECT COUNT(*) FROM news WHERE timestamp_epoch < ?',
                    (cutoff,)
                )
                discarded_count = cursor.fetchone()[0]
                
                logger.debug(f"DB stats: {total_count} total, {discarded_count} outside {self.recency_hours}h window")
                
                # Load items within window
                cursor = conn.execute('''
                    SELECT id, title, source, timestamp_epoch, score, link, 
                           COALESCE(category, 'MACRO') as category, 
                           translated_title, 
                           COALESCE(policy_maker, 0) as policy_maker, 
                           COALESCE(is_highlight, 0) as is_highlight
                    FROM news
                    WHERE timestamp_epoch >= ?
                    ORDER BY timestamp_epoch DESC
                    LIMIT ?
                ''', (cutoff, self.max_lines * 2))
                
                items = []
                for row in cursor.fetchall():
                    items.append(NewsDisplayItem(
                        id=row[0],
                        title=row[1] or "",
                        source=row[2] or "",
                        timestamp=row[3] or 0,
                        score=row[4] or 50,
                        link=row[5] or "",
                        category=row[6] or "MACRO",
                        translated_title=row[7],
                        policy_maker=bool(row[8]),
                        is_highlight=bool(row[9])
                    ))
                
                return items, discarded_count
        except Exception as e:
            logger.error(f"Failed to load from DB: {e}")
            return [], 0
    
    def _process_items(self, items: List[NewsDisplayItem]):
        """Process and categorize items."""
        # Clear categories
        for cat in self._items_by_category:
            self._items_by_category[cat] = []
        
        # Categorize items
        for item in items:
            # Add to ALL
            self._items_by_category['ALL'].append(item)
            
            # Add to specific category
            if item.category and item.category.upper() in self._items_by_category:
                self._items_by_category[item.category.upper()].append(item)
            else:
                # Try to infer category from source/title
                cat = self._infer_category(item)
                if cat:
                    self._items_by_category[cat].append(item)
        
        # Update tabs
        for cat_key, list_view in self.tabs.items():
            cat_items = self._items_by_category.get(cat_key, [])
            list_view.update_items(cat_items)
    
    def _infer_category(self, item: NewsDisplayItem) -> Optional[str]:
        """Infer category from item content."""
        title_lower = (item.title or '').lower()
        source_lower = (item.source or '').lower()
        
        text = f"{title_lower} {source_lower}"
        for cat, keywords in self.CATEGORY_KEYWORDS.items():
            if any(kw in text for kw in keywords):
                return cat
        
        return None
    
    def _generate_report(self):
        """Generate PDF report."""
        self.status_bar.update_status("Gerando PDF...", 'blue')
        messagebox.showinfo(
            "PDF",
            "Funcionalidade de relatório será ativada via engine.\n"
            "Use: python -m qmacro_v8.reports --daily"
        )
        self.status_bar.update_status("", 'black')
    
    def _open_economic_panel(self):
        """Abre painel de dados econômicos."""
        global EconomicDataWindow
        
        # Import lazy para evitar circular imports
        if EconomicDataWindow is None:
            try:
                from ui.economic_panel import EconomicDataWindow as EDW
                EconomicDataWindow = EDW
            except ImportError:
                try:
                    from .economic_panel import EconomicDataWindow as EDW
                    EconomicDataWindow = EDW
                except ImportError:
                    messagebox.showerror(
                        "Erro",
                        "Módulo economic_panel não encontrado.\n"
                        "Verifique se o arquivo ui/economic_panel.py existe."
                    )
                    return
        
        # Verificar se janela já está aberta
        if self._economic_window is not None and self._economic_window.winfo_exists():
            self._economic_window.lift()
            self._economic_window.focus_force()
            return
        
        # Verificar se FMP service está disponível
        if not self.fmp_service:
            messagebox.showwarning(
                "FMP Service",
                "Serviço FMP não configurado.\n"
                "Configure a API key do FMP no config.json."
            )
            return
        
        # Criar nova janela
        self._economic_window = EconomicDataWindow(self, fmp_service=self.fmp_service)
    
    def _start_background_tasks(self):
        """Start background update tasks."""
        # Status bar time update
        def update_time():
            if self._running:
                self.status_bar.update_time()
                self.after(1000, update_time)
        update_time()
        
        # Initial load
        self.after(100, self._refresh_all)
        
        # Periodic refresh from DB (every 10 seconds for intraday)
        def periodic_refresh():
            if self._running:
                self._refresh_all()
                self.after(10000, periodic_refresh)  # 10 segundos
        self.after(10000, periodic_refresh)
    
    def receive_item(self, item: Dict[str, Any]):
        """
        Receive item from engine's UI queue.
        Called by engine when new items are available.
        """
        display_item = NewsDisplayItem(
            id=item.get('id', 0),
            title=item.get('title', ''),
            source=item.get('source', ''),
            timestamp=item.get('timestamp_epoch', time.time()),
            score=item.get('score', 50),
            link=item.get('link'),
            category=item.get('category'),
            translated_title=item.get('translated_title'),
            policy_maker=item.get('policy_maker', False),
            is_highlight=item.get('is_highlight', False),
        )
        
        self._pending_updates.append(display_item)
        self._schedule_render()
    
    def _schedule_render(self):
        """Schedule debounced render."""
        if not self._render_scheduled:
            self._render_scheduled = True
            self.after(self.render_debounce_ms, self._do_render)
    
    def _do_render(self):
        """Execute debounced render."""
        self._render_scheduled = False
        
        if not self._pending_updates:
            return
        
        # Process pending updates
        for item in self._pending_updates:
            self._items_by_category['ALL'].insert(0, item)
            
            # Limit size
            if len(self._items_by_category['ALL']) > self.max_lines:
                self._items_by_category['ALL'] = self._items_by_category['ALL'][:self.max_lines]
            
            # Categorize
            cat = item.category.upper() if item.category else self._infer_category(item)
            if cat and cat in self._items_by_category:
                self._items_by_category[cat].insert(0, item)
                if len(self._items_by_category[cat]) > self.max_lines:
                    self._items_by_category[cat] = self._items_by_category[cat][:self.max_lines]
        
        self._pending_updates.clear()
        
        # Update current tab only (performance)
        current_tab = self.notebook.index(self.notebook.select())
        cat_key = list(self.CATEGORIES.keys())[current_tab]
        self.tabs[cat_key].update_items(self._items_by_category[cat_key])
    
    def update_metrics(self, metrics_snapshot: Dict[str, Any]):
        """Update status bar from metrics snapshot."""
        try:
            # DB stats
            db = metrics_snapshot.get('db', {})
            self.status_bar.update_db_stats(
                rows=db.get('total_rows', 0),
                size_mb=db.get('size_bytes', 0) / (1024 * 1024)
            )
            
            # Queue stats
            queues = metrics_snapshot.get('queues', {})
            pending = sum(q.get('current_size', 0) for q in queues.values())
            dropped = sum(q.get('dropped', 0) for q in queues.values())
            self.status_bar.update_queue_stats(pending, dropped)
            
            # Fetcher stats
            fetchers = metrics_snapshot.get('fetchers', {})
            ok = sum(1 for f in fetchers.values() if f.get('status') == 'OK')
            stale = sum(1 for f in fetchers.values() if f.get('status') == 'STALE')
            error = sum(1 for f in fetchers.values() if f.get('status') in ('ERROR', 'UNKNOWN'))
            self.status_bar.update_fetcher_stats(ok, stale, error)
            
        except Exception as e:
            logger.warning(f"Failed to update metrics: {e}")
    
    def _on_close(self):
        """Handle window close."""
        self._running = False
        
        # Stop news service
        if self.news_service:
            try:
                self.news_service.stop()
            except:
                pass
        
        logger.info("Terminal closing")
        self.destroy()
    
    def run(self):
        """Run the terminal main loop."""
        logger.info("Starting terminal main loop")
        self.mainloop()


def create_terminal(
    config: Dict[str, Any],
    db_manager=None,
    fulltext_service=None,
    metrics=None,
    translation_service=None,
    fmp_service=None,
    news_service=None,
    outlook_reader=None,
) -> QMacroTerminal:
    """
    Factory function to create terminal instance.
    
    Args:
        config: Configuration dictionary
        db_manager: Database manager instance
        fulltext_service: Full-text fetching service
        metrics: Metrics collector instance
        translation_service: Translation service instance
        fmp_service: FMP data service instance
        news_service: FMP news service instance
        outlook_reader: Outlook newsletter reader instance
    
    Returns:
        QMacroTerminal instance
    """
    return QMacroTerminal(
        config=config,
        db_manager=db_manager,
        fulltext_service=fulltext_service,
        metrics=metrics,
        translation_service=translation_service,
        fmp_service=fmp_service,
        news_service=news_service,
        outlook_reader=outlook_reader,
    )
