"""
QMACRO Terminal v8 - Economic Data Panel (Atualizado)
=====================================================
Painel de dados econômicos simplificado:
- Mercado (Índices, Ações, Setores, Treasury)
- Forex & Crypto
- Fear & Greed Index
- Sem calendário (não disponível no Starter)
"""

import tkinter as tk
from tkinter import ttk
import logging
import threading
import math
import requests
from typing import Dict, List, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


def safe_widget_check(widget) -> bool:
    try:
        return widget is not None and widget.winfo_exists()
    except tk.TclError:
        return False


def safe_configure(widget, **kwargs):
    try:
        if safe_widget_check(widget):
            widget.configure(**kwargs)
            return True
    except tk.TclError:
        pass
    return False


# =============================================================================
# FEAR & GREED INDEX
# =============================================================================

class FearGreedGauge(tk.LabelFrame):
    """
    Fear & Greed Index gauge widget.
    Busca dados de https://api.alternative.me/fng/
    """
    
    API_URL = "https://api.alternative.me/fng/?limit=10"
    
    # Cores para cada nível
    COLORS = {
        'extreme_fear': '#ff4444',   # 0-25
        'fear': '#ff8844',           # 25-45
        'neutral': '#ffcc00',        # 45-55
        'greed': '#88cc44',          # 55-75
        'extreme_greed': '#44aa44',  # 75-100
    }
    
    def __init__(self, parent, update_interval: int = 300, **kwargs):
        super().__init__(parent, text="😱 Fear & Greed Index", **kwargs)
        
        self.update_interval = update_interval  # segundos
        self.current_value = 50
        self.classification = "Neutral"
        self.previous_close = None
        self.week_ago = None
        self.month_ago = None
        self.year_ago = None
        self._destroyed = False
        
        self._build_ui()
        self._start_updates()
        
        self.bind("<Destroy>", self._on_destroy)
    
    def _on_destroy(self, event):
        if event.widget == self:
            self._destroyed = True
    
    def _build_ui(self):
        # Canvas para o gauge
        self.canvas = tk.Canvas(self, width=280, height=180, bg='white', highlightthickness=0)
        self.canvas.pack(pady=5)
        
        # Frame para histórico
        history_frame = tk.Frame(self)
        history_frame.pack(fill='x', padx=10, pady=5)
        
        # Labels de histórico
        self.prev_label = tk.Label(history_frame, text="Anterior: --", font=('Segoe UI', 8), fg='gray')
        self.prev_label.grid(row=0, column=0, sticky='w', padx=5)
        
        self.week_label = tk.Label(history_frame, text="1 semana: --", font=('Segoe UI', 8), fg='gray')
        self.week_label.grid(row=0, column=1, sticky='w', padx=5)
        
        self.month_label = tk.Label(history_frame, text="1 mês: --", font=('Segoe UI', 8), fg='gray')
        self.month_label.grid(row=1, column=0, sticky='w', padx=5)
        
        self.year_label = tk.Label(history_frame, text="1 ano: --", font=('Segoe UI', 8), fg='gray')
        self.year_label.grid(row=1, column=1, sticky='w', padx=5)
        
        # Status
        self.status_label = tk.Label(self, text="Carregando...", font=('Segoe UI', 7), fg='gray')
        self.status_label.pack()
        
        # Desenhar gauge inicial
        self._draw_gauge()
    
    def _get_color(self, value: int) -> str:
        """Retorna cor baseada no valor."""
        if value <= 25:
            return self.COLORS['extreme_fear']
        elif value <= 45:
            return self.COLORS['fear']
        elif value <= 55:
            return self.COLORS['neutral']
        elif value <= 75:
            return self.COLORS['greed']
        else:
            return self.COLORS['extreme_greed']
    
    def _get_classification_pt(self, classification: str) -> str:
        """Traduz classificação."""
        translations = {
            'Extreme Fear': 'Medo Extremo',
            'Fear': 'Medo',
            'Neutral': 'Neutro',
            'Greed': 'Ganância',
            'Extreme Greed': 'Ganância Extrema',
        }
        return translations.get(classification, classification)
    
    def _draw_gauge(self):
        """Desenha o gauge no canvas."""
        if not safe_widget_check(self.canvas):
            return
        
        self.canvas.delete("all")
        
        # Dimensões
        cx, cy = 140, 130  # Centro do arco
        radius = 100
        
        # Desenhar arco de fundo (semi-círculo)
        # Dividido em 5 seções coloridas
        sections = [
            (180, 144, self.COLORS['extreme_fear']),   # 0-25
            (144, 108, self.COLORS['fear']),           # 25-45
            (108, 72, self.COLORS['neutral']),         # 45-55
            (72, 36, self.COLORS['greed']),            # 55-75
            (36, 0, self.COLORS['extreme_greed']),     # 75-100
        ]
        
        for start, end, color in sections:
            self.canvas.create_arc(
                cx - radius, cy - radius,
                cx + radius, cy + radius,
                start=start, extent=-(start - end),
                fill=color, outline=color,
                style='pieslice'
            )
        
        # Círculo branco no centro para fazer o gauge parecer um arco
        inner_radius = 60
        self.canvas.create_oval(
            cx - inner_radius, cy - inner_radius,
            cx + inner_radius, cy + inner_radius,
            fill='white', outline='white'
        )
        
        # Desenhar ponteiro
        angle = 180 - (self.current_value * 1.8)  # 0=180°, 100=0°
        angle_rad = math.radians(angle)
        
        needle_length = 70
        needle_x = cx + needle_length * math.cos(angle_rad)
        needle_y = cy - needle_length * math.sin(angle_rad)
        
        # Ponteiro (linha grossa)
        self.canvas.create_line(
            cx, cy, needle_x, needle_y,
            width=4, fill='black', arrow='last'
        )
        
        # Círculo central
        self.canvas.create_oval(
            cx - 8, cy - 8, cx + 8, cy + 8,
            fill='black', outline='black'
        )
        
        # Valor numérico
        self.canvas.create_text(
            cx, cy + 30,
            text=str(self.current_value),
            font=('Segoe UI', 28, 'bold'),
            fill='black'
        )
        
        # Classificação
        color = self._get_color(self.current_value)
        self.canvas.create_text(
            cx, cy + 55,
            text=self._get_classification_pt(self.classification),
            font=('Segoe UI', 11, 'bold'),
            fill=color
        )
        
        # Labels nas extremidades
        self.canvas.create_text(40, cy + 10, text="0", font=('Segoe UI', 9), fill='gray')
        self.canvas.create_text(240, cy + 10, text="100", font=('Segoe UI', 9), fill='gray')
        self.canvas.create_text(cx, 25, text="50", font=('Segoe UI', 9), fill='gray')
    
    def _start_updates(self):
        """Inicia atualizações periódicas."""
        self._fetch_data()
        self._schedule_update()
    
    def _schedule_update(self):
        """Agenda próxima atualização."""
        if not self._destroyed and safe_widget_check(self):
            self.after(self.update_interval * 1000, self._update_cycle)
    
    def _update_cycle(self):
        """Ciclo de atualização."""
        if self._destroyed:
            return
        self._fetch_data()
        self._schedule_update()
    
    def _fetch_data(self):
        """Busca dados da API em background."""
        def fetch():
            try:
                resp = requests.get(self.API_URL, timeout=10)
                resp.raise_for_status()
                data = resp.json()
                
                if 'data' in data and len(data['data']) > 0:
                    # Valor atual
                    current = data['data'][0]
                    value = int(current.get('value', 50))
                    classification = current.get('value_classification', 'Neutral')
                    
                    # Histórico (se disponível)
                    prev = int(data['data'][1]['value']) if len(data['data']) > 1 else None
                    week = int(data['data'][7]['value']) if len(data['data']) > 7 else None
                    
                    if not self._destroyed and safe_widget_check(self):
                        self.after(0, lambda: self._update_ui(value, classification, prev, week))
                        
            except Exception as e:
                logger.debug(f"Fear & Greed API error: {e}")
                if not self._destroyed and safe_widget_check(self):
                    self.after(0, lambda: safe_configure(self.status_label, text=f"Erro ao carregar"))
        
        threading.Thread(target=fetch, daemon=True).start()
    
    def _update_ui(self, value: int, classification: str, prev: Optional[int], week: Optional[int]):
        """Atualiza a UI com novos dados."""
        if self._destroyed or not safe_widget_check(self):
            return
        
        self.current_value = value
        self.classification = classification
        self.previous_close = prev
        self.week_ago = week
        
        # Redesenhar gauge
        self._draw_gauge()
        
        # Atualizar histórico
        if prev is not None:
            color = self._get_color(prev)
            safe_configure(self.prev_label, text=f"Anterior: {prev}", fg=color)
        
        if week is not None:
            color = self._get_color(week)
            safe_configure(self.week_label, text=f"1 semana: {week}", fg=color)
        
        # Status
        now = datetime.now().strftime("%H:%M")
        safe_configure(self.status_label, text=f"Atualizado: {now}")


# =============================================================================
# MARKET DATA PANELS
# =============================================================================

class MarketIndicesPanel(tk.LabelFrame):
    """Painel de índices via ETFs."""
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, text="📊 Índices (ETFs)", **kwargs)
        self._labels: Dict[str, Dict[str, tk.Label]] = {}
        self._build_ui()
    
    def _build_ui(self):
        headers = ["ETF", "Valor", "Variação"]
        for col, header in enumerate(headers):
            tk.Label(self, text=header, font=('Segoe UI', 9, 'bold'), anchor='w').grid(
                row=0, column=col, padx=5, pady=2, sticky='w')
        
        ttk.Separator(self, orient='horizontal').grid(row=1, column=0, columnspan=3, sticky='ew', pady=2)
        
        indices = ["S&P 500", "NASDAQ 100", "Dow Jones", "Russell 2000", "Brazil (EWZ)", "EAFE"]
        for i, name in enumerate(indices):
            row = i + 2
            self._labels[name] = {
                'name': tk.Label(self, text=name, font=('Segoe UI', 9), anchor='w'),
                'value': tk.Label(self, text="--", font=('Segoe UI', 9), anchor='e'),
                'change': tk.Label(self, text="--", font=('Segoe UI', 9), anchor='e'),
            }
            self._labels[name]['name'].grid(row=row, column=0, padx=5, pady=1, sticky='w')
            self._labels[name]['value'].grid(row=row, column=1, padx=5, pady=1, sticky='e')
            self._labels[name]['change'].grid(row=row, column=2, padx=5, pady=1, sticky='e')
        
        for i in range(3):
            self.columnconfigure(i, weight=1)
    
    def update_data(self, indices: List):
        if not safe_widget_check(self):
            return
        for idx in indices:
            if idx.name in self._labels:
                safe_configure(self._labels[idx.name]['value'], text=f"${idx.price:,.2f}")
                change_text = f"{idx.trend} {idx.formatted_change}"
                color = 'green' if idx.change >= 0 else 'red'
                safe_configure(self._labels[idx.name]['change'], text=change_text, fg=color)


class StocksPanel(tk.LabelFrame):
    """Painel de ações."""
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, text="📈 Ações", **kwargs)
        self._build_ui()
    
    def _build_ui(self):
        columns = ("symbol", "price", "change", "volume")
        self.tree = ttk.Treeview(self, columns=columns, show='headings', height=8)
        
        self.tree.heading("symbol", text="Símbolo")
        self.tree.heading("price", text="Preço")
        self.tree.heading("change", text="Variação")
        self.tree.heading("volume", text="Volume")
        
        self.tree.column("symbol", width=70, anchor='w')
        self.tree.column("price", width=80, anchor='e')
        self.tree.column("change", width=110, anchor='e')
        self.tree.column("volume", width=80, anchor='e')
        
        vsb = ttk.Scrollbar(self, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        
        self.tree.pack(side='left', fill='both', expand=True)
        vsb.pack(side='right', fill='y')
    
    def update_data(self, stocks: List):
        if not safe_widget_check(self.tree):
            return
        try:
            for item in self.tree.get_children():
                self.tree.delete(item)
            
            for stock in stocks:
                sign = "+" if stock.change >= 0 else ""
                change_text = f"{sign}{stock.change:.2f} ({sign}{stock.change_pct:.2f}%)"
                volume = f"{stock.volume/1e6:.1f}M" if stock.volume >= 1e6 else f"{stock.volume/1e3:.0f}K"
                
                values = (stock.symbol, f"${stock.price:.2f}", change_text, volume)
                tags = ('up',) if stock.change >= 0 else ('down',)
                self.tree.insert('', 'end', values=values, tags=tags)
            
            self.tree.tag_configure('up', foreground='green')
            self.tree.tag_configure('down', foreground='red')
        except tk.TclError:
            pass


class TreasuryPanel(tk.LabelFrame):
    """Painel de Treasury."""
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, text="🏛️ Treasury Yields", **kwargs)
        self._labels: Dict[str, tk.Label] = {}
        self._build_ui()
    
    def _build_ui(self):
        maturities = ["1M", "3M", "6M", "1Y", "2Y", "5Y", "10Y", "30Y"]
        
        for i, mat in enumerate(maturities):
            row = i // 4
            col = (i % 4) * 2
            
            tk.Label(self, text=f"{mat}:", font=('Segoe UI', 9, 'bold'), anchor='e').grid(
                row=row, column=col, padx=(5, 2), pady=3, sticky='e')
            
            lbl = tk.Label(self, text="--", font=('Segoe UI', 9), anchor='w')
            lbl.grid(row=row, column=col+1, padx=(2, 10), pady=3, sticky='w')
            self._labels[mat] = lbl
        
        for i in range(8):
            self.columnconfigure(i, weight=1)
    
    def update_data(self, treasury: List):
        if not safe_widget_check(self):
            return
        for rate in treasury:
            if rate.maturity in self._labels:
                text = f"{rate.rate:.3f}% {rate.trend}"
                safe_configure(self._labels[rate.maturity], text=text)


class SectorsPanel(tk.LabelFrame):
    """Painel de setores."""
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, text="📊 Setores", **kwargs)
        self._build_ui()
    
    def _build_ui(self):
        columns = ("sector", "change")
        self.tree = ttk.Treeview(self, columns=columns, show='headings', height=5)
        
        self.tree.heading("sector", text="Setor")
        self.tree.heading("change", text="Variação")
        
        self.tree.column("sector", width=140, anchor='w')
        self.tree.column("change", width=90, anchor='e')
        
        self.tree.pack(fill='both', expand=True)
    
    def update_data(self, sectors: List):
        if not safe_widget_check(self.tree):
            return
        try:
            for item in self.tree.get_children():
                self.tree.delete(item)
            
            for sector in sorted(sectors, key=lambda x: x.change_pct, reverse=True):
                change_text = f"{sector.trend} {sector.change_pct:+.2f}%"
                values = (sector.sector, change_text)
                tags = ('up',) if sector.change_pct >= 0 else ('down',)
                self.tree.insert('', 'end', values=values, tags=tags)
            
            self.tree.tag_configure('up', foreground='green')
            self.tree.tag_configure('down', foreground='red')
        except tk.TclError:
            pass


class ForexPanel(tk.LabelFrame):
    """Painel de Forex."""
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, text="💱 Forex", **kwargs)
        self._labels: Dict[str, Dict[str, tk.Label]] = {}
        self._build_ui()
    
    def _build_ui(self):
        pairs = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "USDBRL"]
        
        headers = ["Par", "Bid", "Ask"]
        for col, header in enumerate(headers):
            tk.Label(self, text=header, font=('Segoe UI', 9, 'bold'), anchor='w').grid(
                row=0, column=col, padx=5, pady=2, sticky='w')
        
        ttk.Separator(self, orient='horizontal').grid(row=1, column=0, columnspan=3, sticky='ew', pady=2)
        
        for i, pair in enumerate(pairs):
            row = i + 2
            formatted = f"{pair[:3]}/{pair[3:]}"
            
            self._labels[pair] = {
                'pair': tk.Label(self, text=formatted, font=('Segoe UI', 9), anchor='w'),
                'bid': tk.Label(self, text="--", font=('Segoe UI', 9), anchor='e'),
                'ask': tk.Label(self, text="--", font=('Segoe UI', 9), anchor='e'),
            }
            
            self._labels[pair]['pair'].grid(row=row, column=0, padx=5, pady=1, sticky='w')
            self._labels[pair]['bid'].grid(row=row, column=1, padx=5, pady=1, sticky='e')
            self._labels[pair]['ask'].grid(row=row, column=2, padx=5, pady=1, sticky='e')
        
        tk.Label(self, text="Fonte: open.er-api.com", font=('Segoe UI', 7), fg='gray').grid(
            row=len(pairs)+2, column=0, columnspan=3, pady=2)
    
    def update_data(self, forex: List):
        if not safe_widget_check(self):
            return
        for rate in forex:
            if rate.pair in self._labels:
                fmt = ".3f" if "JPY" in rate.pair else (".4f" if "BRL" in rate.pair else ".5f")
                safe_configure(self._labels[rate.pair]['bid'], text=f"{rate.bid:{fmt}}")
                safe_configure(self._labels[rate.pair]['ask'], text=f"{rate.ask:{fmt}}")


class CryptoPanel(tk.LabelFrame):
    """Painel de Crypto."""
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, text="₿ Crypto", **kwargs)
        self._labels: Dict[str, Dict[str, tk.Label]] = {}
        self._build_ui()
    
    def _build_ui(self):
        cryptos = ["BTCUSD", "ETHUSD", "BNBUSD", "XRPUSD", "SOLUSD"]
        names = {"BTCUSD": "Bitcoin", "ETHUSD": "Ethereum", "BNBUSD": "BNB", 
                 "XRPUSD": "XRP", "SOLUSD": "Solana"}
        
        headers = ["Crypto", "Preço", "Var 24h"]
        for col, header in enumerate(headers):
            tk.Label(self, text=header, font=('Segoe UI', 9, 'bold'), anchor='w').grid(
                row=0, column=col, padx=5, pady=2, sticky='w')
        
        ttk.Separator(self, orient='horizontal').grid(row=1, column=0, columnspan=3, sticky='ew', pady=2)
        
        for i, symbol in enumerate(cryptos):
            row = i + 2
            name = names.get(symbol, symbol.replace("USD", ""))
            
            self._labels[symbol] = {
                'name': tk.Label(self, text=name, font=('Segoe UI', 9), anchor='w'),
                'price': tk.Label(self, text="--", font=('Segoe UI', 9), anchor='e'),
                'change': tk.Label(self, text="--", font=('Segoe UI', 9), anchor='e'),
            }
            
            self._labels[symbol]['name'].grid(row=row, column=0, padx=5, pady=1, sticky='w')
            self._labels[symbol]['price'].grid(row=row, column=1, padx=5, pady=1, sticky='e')
            self._labels[symbol]['change'].grid(row=row, column=2, padx=5, pady=1, sticky='e')
        
        tk.Label(self, text="Fonte: CoinGecko", font=('Segoe UI', 7), fg='gray').grid(
            row=len(cryptos)+2, column=0, columnspan=3, pady=2)
    
    def update_data(self, crypto: List):
        if not safe_widget_check(self):
            return
        for c in crypto:
            if c.symbol in self._labels:
                price = f"${c.price:,.0f}" if c.price >= 1000 else (f"${c.price:.2f}" if c.price >= 1 else f"${c.price:.4f}")
                safe_configure(self._labels[c.symbol]['price'], text=price)
                
                change_text = f"{c.trend} {c.change_pct:+.2f}%"
                color = 'green' if c.change >= 0 else 'red'
                safe_configure(self._labels[c.symbol]['change'], text=change_text, fg=color)


class CommoditiesPanel(tk.LabelFrame):
    """Painel de Commodities."""
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, text="🛢️ Commodities", **kwargs)
        self._labels: Dict[str, Dict[str, tk.Label]] = {}
        self._build_ui()
    
    def _build_ui(self):
        commodities = {"GCUSD": "Ouro", "SIUSD": "Prata", "CLUSD": "Petróleo WTI", "NGUSD": "Gás Natural"}
        
        for col, header in enumerate(["Commodity", "Preço"]):
            tk.Label(self, text=header, font=('Segoe UI', 9, 'bold'), anchor='w').grid(
                row=0, column=col, padx=5, pady=2, sticky='w')
        
        ttk.Separator(self, orient='horizontal').grid(row=1, column=0, columnspan=2, sticky='ew', pady=2)
        
        for i, (symbol, name) in enumerate(commodities.items()):
            row = i + 2
            self._labels[symbol] = {
                'name': tk.Label(self, text=name, font=('Segoe UI', 9), anchor='w'),
                'price': tk.Label(self, text="--", font=('Segoe UI', 9), anchor='e'),
            }
            self._labels[symbol]['name'].grid(row=row, column=0, padx=5, pady=1, sticky='w')
            self._labels[symbol]['price'].grid(row=row, column=1, padx=5, pady=1, sticky='e')
        
        tk.Label(self, text="Valores aproximados", font=('Segoe UI', 7), fg='gray').grid(
            row=len(commodities)+2, column=0, columnspan=2, pady=2)
    
    def update_data(self, commodities: List):
        if not safe_widget_check(self):
            return
        for c in commodities:
            if c.symbol in self._labels:
                safe_configure(self._labels[c.symbol]['price'], text=f"${c.price:,.2f}")


# =============================================================================
# MAIN PANEL
# =============================================================================

class EconomicDataPanel(tk.Frame):
    """Painel principal de dados econômicos."""
    
    def __init__(self, parent, fmp_service=None, **kwargs):
        super().__init__(parent, **kwargs)
        
        self.fmp_service = fmp_service
        self._destroyed = False
        self._build_ui()
        
        if self.fmp_service:
            self.fmp_service.add_callback(self._on_data_update)
        
        self.bind("<Destroy>", self._on_destroy)
    
    def _on_destroy(self, event):
        if event.widget == self:
            self._destroyed = True
    
    def _build_ui(self):
        # Notebook com abas
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill='both', expand=True, padx=5, pady=5)
        
        # ===== ABA 1: MERCADO =====
        market_frame = tk.Frame(self.notebook)
        self.notebook.add(market_frame, text="📊 Mercado")
        
        row1 = tk.Frame(market_frame)
        row1.pack(fill='x', padx=5, pady=5)
        
        self.indices_panel = MarketIndicesPanel(row1)
        self.indices_panel.pack(side='left', fill='both', expand=True, padx=(0, 5))
        
        self.treasury_panel = TreasuryPanel(row1)
        self.treasury_panel.pack(side='left', fill='both', expand=True, padx=(5, 0))
        
        row2 = tk.Frame(market_frame)
        row2.pack(fill='both', expand=True, padx=5, pady=5)
        
        self.stocks_panel = StocksPanel(row2)
        self.stocks_panel.pack(side='left', fill='both', expand=True, padx=(0, 5))
        
        self.sectors_panel = SectorsPanel(row2)
        self.sectors_panel.pack(side='left', fill='both', expand=True, padx=(5, 0))
        
        # ===== ABA 2: FOREX & CRYPTO =====
        fx_frame = tk.Frame(self.notebook)
        self.notebook.add(fx_frame, text="💱 Forex & Crypto")
        
        fx_row = tk.Frame(fx_frame)
        fx_row.pack(fill='both', expand=True, padx=5, pady=5)
        
        self.forex_panel = ForexPanel(fx_row)
        self.forex_panel.pack(side='left', fill='both', expand=True, padx=(0, 5))
        
        right_col = tk.Frame(fx_row)
        right_col.pack(side='left', fill='both', expand=True, padx=(5, 0))
        
        self.crypto_panel = CryptoPanel(right_col)
        self.crypto_panel.pack(fill='x', pady=(0, 5))
        
        self.commodities_panel = CommoditiesPanel(right_col)
        self.commodities_panel.pack(fill='x', pady=(5, 0))
        
        # ===== ABA 3: SENTIMENTO =====
        sentiment_frame = tk.Frame(self.notebook)
        self.notebook.add(sentiment_frame, text="😱 Sentimento")
        
        sentiment_content = tk.Frame(sentiment_frame)
        sentiment_content.pack(fill='both', expand=True, padx=5, pady=5)
        
        # Fear & Greed Index
        self.fear_greed = FearGreedGauge(sentiment_content, update_interval=300)
        self.fear_greed.pack(side='left', fill='y', padx=(0, 10))
        
        # Info panel
        info_frame = tk.LabelFrame(sentiment_content, text="📖 Interpretação")
        info_frame.pack(side='left', fill='both', expand=True)
        
        info_text = """
O Fear & Greed Index mede o sentimento do mercado de criptomoedas (Bitcoin).

📊 COMO INTERPRETAR:

0-25: MEDO EXTREMO
• Investidores muito pessimistas
• Pode ser oportunidade de compra

25-45: MEDO
• Cautela no mercado
• Tendência de queda

45-55: NEUTRO
• Mercado indeciso
• Aguardar sinais

55-75: GANÂNCIA
• Otimismo crescente
• Tendência de alta

75-100: GANÂNCIA EXTREMA
• Euforia no mercado
• Pode ser hora de realizar lucros

⚠️ Use junto com análise técnica!
        """
        
        info_label = tk.Label(
            info_frame, 
            text=info_text.strip(),
            font=('Segoe UI', 9),
            justify='left',
            anchor='nw'
        )
        info_label.pack(padx=10, pady=10, fill='both', expand=True)
        
        # ===== STATUS BAR =====
        status_frame = tk.Frame(self)
        status_frame.pack(fill='x', padx=5, pady=2)
        
        self.status_label = tk.Label(status_frame, text="Aguardando...", font=('Segoe UI', 8), fg='gray')
        self.status_label.pack(side='left')
        
        self.api_label = tk.Label(status_frame, text="API: --", font=('Segoe UI', 8), fg='gray')
        self.api_label.pack(side='left', padx=20)
        
        tk.Label(status_frame, text="FMP Starter", font=('Segoe UI', 8), fg='blue').pack(side='left', padx=20)
        
        tk.Button(status_frame, text="🔄 Atualizar", command=self._refresh, font=('Segoe UI', 8)).pack(side='right')
    
    def _on_data_update(self, data):
        if self._destroyed:
            return
        try:
            self.after(0, lambda: self._update_ui(data))
        except:
            pass
    
    def _update_ui(self, data):
        if self._destroyed or not safe_widget_check(self):
            return
        
        try:
            self.indices_panel.update_data(data.indices)
            self.treasury_panel.update_data(data.treasury)
            self.stocks_panel.update_data(data.stocks)
            self.sectors_panel.update_data(data.sectors)
            self.forex_panel.update_data(data.forex)
            self.crypto_panel.update_data(data.crypto)
            self.commodities_panel.update_data(data.commodities)
            
            now = datetime.now().strftime("%H:%M:%S")
            safe_configure(self.status_label, text=f"Atualizado: {now}", fg='green')
            
            if self.fmp_service:
                stats = self.fmp_service.stats()
                safe_configure(self.api_label, text=f"API calls: {stats['api_calls']}")
        except Exception as e:
            logger.error(f"Erro atualizando UI: {e}")
    
    def _refresh(self):
        if self._destroyed or not self.fmp_service:
            return
        
        safe_configure(self.status_label, text="Atualizando...", fg='blue')
        
        def do_refresh():
            try:
                data = self.fmp_service.fetch_now()
                if not self._destroyed:
                    self.after(0, lambda: self._update_ui(data))
            except Exception as e:
                if not self._destroyed:
                    self.after(0, lambda: safe_configure(self.status_label, text=f"Erro: {e}", fg='red'))
        
        import threading
        threading.Thread(target=do_refresh, daemon=True).start()


class EconomicDataWindow(tk.Toplevel):
    """Janela standalone."""
    
    def __init__(self, parent, fmp_service=None, **kwargs):
        super().__init__(parent, **kwargs)
        
        self.title("QMACRO - Dados Econômicos")
        self.geometry("850x550")
        self.resizable(True, True)
        
        self.panel = EconomicDataPanel(self, fmp_service=fmp_service)
        self.panel.pack(fill='both', expand=True)
        
        self.update_idletasks()
        x = (self.winfo_screenwidth() // 2) - (self.winfo_width() // 2)
        y = (self.winfo_screenheight() // 2) - (self.winfo_height() // 2)
        self.geometry(f"+{x}+{y}")
