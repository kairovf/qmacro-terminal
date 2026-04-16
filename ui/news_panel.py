"""
QMACRO Terminal v8 - News Panel (Professional Grade)
=====================================================
Painel de notícias profissional com:
- Abas por categoria (Todas, Juros, Câmbio, Commodities, Corporativas)
- Filtro de busca em tempo real
- Atualização ultra-rápida
- Indicadores visuais de notícias novas
- Duplo-clique para abrir URL
"""

import tkinter as tk
from tkinter import ttk
import logging
import webbrowser
from typing import Dict, List, Optional, Callable
from datetime import datetime
import threading

logger = logging.getLogger(__name__)


def safe_widget_check(widget) -> bool:
    """Verifica se um widget existe."""
    try:
        return widget is not None and widget.winfo_exists()
    except tk.TclError:
        return False


def safe_configure(widget, **kwargs):
    """Configura widget de forma segura."""
    try:
        if safe_widget_check(widget):
            widget.configure(**kwargs)
            return True
    except tk.TclError:
        pass
    return False


class NewsTreeView(ttk.Frame):
    """TreeView customizado para notícias."""
    
    def __init__(self, parent, on_double_click: Callable = None, **kwargs):
        super().__init__(parent, **kwargs)
        
        self.on_double_click = on_double_click
        self._news_items = []
        self._build_ui()
    
    def _build_ui(self):
        # Colunas
        columns = ("time", "age", "source", "symbol", "title")
        self.tree = ttk.Treeview(self, columns=columns, show='headings', selectmode='browse')
        
        # Configurar colunas
        self.tree.heading("time", text="Hora", anchor='center')
        self.tree.heading("age", text="Idade", anchor='center')
        self.tree.heading("source", text="Fonte", anchor='w')
        self.tree.heading("symbol", text="Ativo", anchor='center')
        self.tree.heading("title", text="Headline", anchor='w')
        
        self.tree.column("time", width=70, anchor='center', minwidth=60)
        self.tree.column("age", width=50, anchor='center', minwidth=40)
        self.tree.column("source", width=100, anchor='w', minwidth=80)
        self.tree.column("symbol", width=60, anchor='center', minwidth=50)
        self.tree.column("title", width=500, anchor='w', minwidth=200)
        
        # Scrollbars
        vsb = ttk.Scrollbar(self, orient='vertical', command=self.tree.yview)
        hsb = ttk.Scrollbar(self, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        
        # Layout
        self.tree.grid(row=0, column=0, sticky='nsew')
        vsb.grid(row=0, column=1, sticky='ns')
        hsb.grid(row=1, column=0, sticky='ew')
        
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        
        # Eventos
        self.tree.bind('<Double-1>', self._on_double_click)
        self.tree.bind('<Return>', self._on_double_click)
        
        # Tags para cores
        self.tree.tag_configure('new', background='#e3f2fd')  # Azul claro
        self.tree.tag_configure('important', background='#fff3e0')  # Laranja claro
        self.tree.tag_configure('urgent', background='#ffebee')  # Vermelho claro
        self.tree.tag_configure('corporate', background='#e8f5e9')  # Verde claro
    
    def _on_double_click(self, event):
        """Handler de duplo-clique."""
        if not safe_widget_check(self.tree):
            return
        
        try:
            selection = self.tree.selection()
            if selection:
                idx = self.tree.index(selection[0])
                if idx < len(self._news_items) and self.on_double_click:
                    self.on_double_click(self._news_items[idx])
        except (tk.TclError, IndexError):
            pass
    
    def update_news(self, news_items: List):
        """Atualiza lista de notícias."""
        if not safe_widget_check(self.tree):
            return
        
        self._news_items = news_items
        
        try:
            # Salvar seleção atual
            selection = self.tree.selection()
            selected_id = None
            if selection:
                try:
                    idx = self.tree.index(selection[0])
                    if idx < len(self._news_items):
                        selected_id = self._news_items[idx].id
                except:
                    pass
            
            # Limpar
            for item in self.tree.get_children():
                self.tree.delete(item)
            
            # Adicionar notícias
            for i, news in enumerate(news_items):
                values = (
                    news.time_formatted,
                    news.age_formatted,
                    news.source[:15] if news.source else "--",
                    news.symbol or "--",
                    news.title[:80] + "..." if len(news.title) > 80 else news.title,
                )
                
                # Tags baseadas em prioridade e tipo
                tags = []
                if news.age_seconds < 60:  # Menos de 1 minuto
                    tags.append('new')
                if news.priority == 2:
                    tags.append('urgent')
                elif news.priority == 1:
                    tags.append('important')
                if news.is_corporate:
                    tags.append('corporate')
                
                item_id = self.tree.insert('', 'end', values=values, tags=tuple(tags))
                
                # Restaurar seleção
                if selected_id and news.id == selected_id:
                    self.tree.selection_set(item_id)
                    self.tree.see(item_id)
                    
        except tk.TclError:
            pass
    
    def clear(self):
        """Limpa a lista."""
        if safe_widget_check(self.tree):
            try:
                for item in self.tree.get_children():
                    self.tree.delete(item)
                self._news_items = []
            except tk.TclError:
                pass


class NewsCategoryTab(ttk.Frame):
    """Aba de categoria de notícias."""
    
    def __init__(self, parent, category_name: str, on_news_click: Callable = None, **kwargs):
        super().__init__(parent, **kwargs)
        
        self.category_name = category_name
        self.on_news_click = on_news_click
        self._all_news = []
        self._filter_text = ""
        
        self._build_ui()
    
    def _build_ui(self):
        # Frame do filtro
        filter_frame = ttk.Frame(self)
        filter_frame.pack(fill='x', padx=5, pady=5)
        
        ttk.Label(filter_frame, text="🔍 Filtrar:").pack(side='left', padx=(0, 5))
        
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add('write', self._on_filter_change)
        
        self.filter_entry = ttk.Entry(filter_frame, textvariable=self.filter_var, width=40)
        self.filter_entry.pack(side='left', fill='x', expand=True, padx=(0, 5))
        
        ttk.Button(filter_frame, text="✕", width=3, command=self._clear_filter).pack(side='left')
        
        # Contador
        self.count_label = ttk.Label(filter_frame, text="0 notícias")
        self.count_label.pack(side='right', padx=10)
        
        # TreeView de notícias
        self.news_tree = NewsTreeView(self, on_double_click=self._on_news_double_click)
        self.news_tree.pack(fill='both', expand=True, padx=5, pady=(0, 5))
        
        # Dica
        hint = ttk.Label(self, text="💡 Duplo-clique ou Enter para abrir notícia | Filtro suporta múltiplas palavras", 
                        font=('Segoe UI', 8))
        hint.pack(side='bottom', pady=2)
    
    def _on_filter_change(self, *args):
        """Handler de mudança no filtro."""
        self._filter_text = self.filter_var.get()
        self._apply_filter()
    
    def _clear_filter(self):
        """Limpa o filtro."""
        self.filter_var.set("")
    
    def _apply_filter(self):
        """Aplica filtro às notícias."""
        if not self._filter_text:
            filtered = self._all_news
        else:
            filtered = [n for n in self._all_news if n.matches_filter(self._filter_text)]
        
        self.news_tree.update_news(filtered)
        
        # Atualizar contador
        total = len(self._all_news)
        shown = len(filtered)
        if self._filter_text:
            safe_configure(self.count_label, text=f"{shown}/{total} notícias")
        else:
            safe_configure(self.count_label, text=f"{total} notícias")
    
    def _on_news_double_click(self, news_item):
        """Handler de duplo-clique em notícia."""
        if self.on_news_click:
            self.on_news_click(news_item)
        elif news_item.url:
            webbrowser.open(news_item.url)
    
    def update_news(self, news_items: List):
        """Atualiza notícias da aba."""
        self._all_news = news_items
        self._apply_filter()
    
    def set_filter(self, text: str):
        """Define filtro programaticamente."""
        self.filter_var.set(text)


class NewsPanel(ttk.Frame):
    """
    Painel principal de notícias.
    Contém abas para cada categoria.
    """
    
    def __init__(
        self, 
        parent, 
        news_service=None, 
        outlook_reader=None,
        **kwargs
    ):
        super().__init__(parent, **kwargs)
        
        self.news_service = news_service
        self.outlook_reader = outlook_reader
        self._destroyed = False
        
        # Categorias e suas abas
        self._tabs: Dict[str, NewsCategoryTab] = {}
        
        self._build_ui()
        self._setup_callbacks()
        
        self.bind("<Destroy>", self._on_destroy)
    
    def _on_destroy(self, event):
        if event.widget == self:
            self._destroyed = True
    
    def _build_ui(self):
        # Header com status
        header = ttk.Frame(self)
        header.pack(fill='x', padx=5, pady=5)
        
        ttk.Label(header, text="📰 NOTÍCIAS EM TEMPO REAL", font=('Segoe UI', 11, 'bold')).pack(side='left')
        
        self.status_label = ttk.Label(header, text="Aguardando...", font=('Segoe UI', 9))
        self.status_label.pack(side='right')
        
        self.update_label = ttk.Label(header, text="", font=('Segoe UI', 9), foreground='green')
        self.update_label.pack(side='right', padx=20)
        
        # Notebook com abas
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill='both', expand=True, padx=5, pady=5)
        
        # Criar abas
        categories = [
            ("all", "📰 Todas"),
            ("rates", "🏛️ Juros"),
            ("forex", "💱 Câmbio"),
            ("commodities", "🛢️ Commodities"),
            ("corporate", "🏢 Corporativas"),
        ]
        
        for cat_key, cat_name in categories:
            tab = NewsCategoryTab(self.notebook, cat_name, on_news_click=self._on_news_click)
            self.notebook.add(tab, text=cat_name)
            self._tabs[cat_key] = tab
        
        # Status bar inferior
        status_bar = ttk.Frame(self)
        status_bar.pack(fill='x', padx=5, pady=2)
        
        self.api_label = ttk.Label(status_bar, text="API: --", font=('Segoe UI', 8))
        self.api_label.pack(side='left')
        
        self.interval_label = ttk.Label(status_bar, text="", font=('Segoe UI', 8))
        self.interval_label.pack(side='left', padx=20)
        
        self.outlook_label = ttk.Label(status_bar, text="", font=('Segoe UI', 8))
        self.outlook_label.pack(side='right')
    
    def _setup_callbacks(self):
        """Configura callbacks dos serviços."""
        if self.news_service:
            self.news_service.add_callback(self._on_news_update)
            
            # Mostrar intervalo
            interval = self.news_service.update_interval
            safe_configure(self.interval_label, text=f"Atualização: {interval}s")
        
        if self.outlook_reader:
            self.outlook_reader.add_callback(self._on_outlook_news)
    
    def _on_news_update(self, news_items: List):
        """Callback de atualização de notícias."""
        if self._destroyed:
            return
        
        try:
            self.after(0, lambda: self._update_tabs(news_items))
        except:
            pass
    
    def _update_tabs(self, news_items: List):
        """Atualiza todas as abas."""
        if self._destroyed or not safe_widget_check(self):
            return
        
        try:
            # Importar categoria
            from engine.news_service import NewsCategory
            
            # Todas
            self._tabs["all"].update_news(news_items)
            
            # Por categoria
            rates_news = [n for n in news_items if n.has_category(NewsCategory.RATES)]
            self._tabs["rates"].update_news(rates_news)
            
            forex_news = [n for n in news_items if n.has_category(NewsCategory.FOREX)]
            self._tabs["forex"].update_news(forex_news)
            
            commodities_news = [n for n in news_items if n.has_category(NewsCategory.COMMODITIES)]
            self._tabs["commodities"].update_news(commodities_news)
            
            corporate_news = [n for n in news_items if n.has_category(NewsCategory.CORPORATE)]
            self._tabs["corporate"].update_news(corporate_news)
            
            # Status
            now = datetime.now().strftime("%H:%M:%S")
            safe_configure(self.update_label, text=f"Última atualização: {now}")
            safe_configure(self.status_label, text=f"{len(news_items)} notícias")
            
            if self.news_service:
                stats = self.news_service.stats()
                safe_configure(self.api_label, text=f"API calls: {stats['api_calls']}")
                
        except Exception as e:
            logger.error(f"Erro atualizando tabs: {e}")
    
    def _on_outlook_news(self, emails: List):
        """Callback de notícias do Outlook."""
        if self._destroyed or not self.news_service:
            return
        
        try:
            # Converter emails para NewsItem
            from engine.news_service import NewsItem, NewsCategory
            
            news_items = []
            for email in emails:
                news = NewsItem(
                    id=email.id,
                    title=email.subject,
                    text=email.body,
                    url="",
                    source=email.source,
                    published=email.received,
                    is_corporate=True,
                    categories=[NewsCategory.ALL, NewsCategory.CORPORATE],
                )
                news_items.append(news)
            
            # Adicionar ao serviço
            self.news_service.add_corporate_news(news_items)
            
            # Atualizar status
            if self.outlook_reader:
                stats = self.outlook_reader.stats()
                safe_configure(self.outlook_label, text=f"Outlook: {stats['email_count']} emails")
                
        except Exception as e:
            logger.error(f"Erro processando emails: {e}")
    
    def _on_news_click(self, news_item):
        """Handler de clique em notícia."""
        if news_item.url:
            webbrowser.open(news_item.url)
    
    def set_filter(self, text: str, category: str = "all"):
        """Define filtro em uma aba."""
        if category in self._tabs:
            self._tabs[category].set_filter(text)
            # Mudar para a aba
            idx = list(self._tabs.keys()).index(category)
            self.notebook.select(idx)


class NewsWindow(tk.Toplevel):
    """Janela standalone de notícias."""
    
    def __init__(self, parent, news_service=None, outlook_reader=None, **kwargs):
        super().__init__(parent, **kwargs)
        
        self.title("QMACRO - Notícias em Tempo Real")
        self.geometry("1000x700")
        self.resizable(True, True)
        
        self.panel = NewsPanel(self, news_service=news_service, outlook_reader=outlook_reader)
        self.panel.pack(fill='both', expand=True)
        
        # Centralizar
        self.update_idletasks()
        x = (self.winfo_screenwidth() // 2) - (self.winfo_width() // 2)
        y = (self.winfo_screenheight() // 2) - (self.winfo_height() // 2)
        self.geometry(f"+{x}+{y}")
