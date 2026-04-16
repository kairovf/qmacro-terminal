"""
QMACRO Terminal v8 - Reports Module
=====================================
Institutional-grade PDF report generation.

Report types:
- Daily Briefing (AM/PM)
- Weekly Wrap (Friday)
- Event Playbook (heavy calendar days)

Structure:
1. Regime (Thermometer + proxies)
2. Agenda (Today/Week)
3. Top Headlines (by score)
4. Drivers by theme (rates, FX, equities, commodities)
5. Watchlist (assets)
"""

import io
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Tuple
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class ThermometerReading:
    """Market regime thermometer reading."""
    regime: str  # RISK_ON, RISK_OFF, NEUTRAL
    confidence: float  # 0-100
    risk_on_score: float
    risk_off_score: float
    proxies: Dict[str, float] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    
    @property
    def signal(self) -> str:
        """Human-readable signal."""
        if self.regime == 'RISK_ON':
            return f"🟢 Risk-On ({self.confidence:.0f}%)"
        elif self.regime == 'RISK_OFF':
            return f"🔴 Risk-Off ({self.confidence:.0f}%)"
        else:
            return f"🟡 Neutral ({self.confidence:.0f}%)"


@dataclass
class NewsItem:
    """News item for reports."""
    title: str
    source: str
    timestamp: float
    score: float
    link: Optional[str] = None
    category: Optional[str] = None
    summary: Optional[str] = None
    policy_maker: bool = False


@dataclass
class CalendarEvent:
    """Economic calendar event."""
    name: str
    time: str
    importance: str  # HIGH, MEDIUM, LOW
    country: str
    actual: Optional[str] = None
    forecast: Optional[str] = None
    previous: Optional[str] = None


@dataclass
class AssetWatch:
    """Asset in watchlist."""
    symbol: str
    name: str
    price: float
    change_pct: float
    direction: str  # UP, DOWN, FLAT


class ReportBuilder:
    """
    Base class for building reports.
    Uses reportlab for PDF generation.
    """
    
    # Color scheme (institutional)
    COLORS = {
        'primary': (0.1, 0.2, 0.4),      # Dark blue
        'secondary': (0.3, 0.4, 0.5),    # Gray blue
        'accent': (0.0, 0.5, 0.7),       # Teal
        'success': (0.2, 0.6, 0.3),      # Green
        'danger': (0.8, 0.2, 0.2),       # Red
        'warning': (0.9, 0.6, 0.1),      # Orange
        'text': (0.1, 0.1, 0.1),         # Near black
        'muted': (0.5, 0.5, 0.5),        # Gray
        'background': (0.97, 0.97, 0.98), # Light gray
    }
    
    def __init__(self, title: str, subtitle: str = ""):
        self.title = title
        self.subtitle = subtitle
        self.created_at = datetime.now()
        
        self._buffer: Optional[io.BytesIO] = None
        self._doc = None
        self._elements: List[Any] = []
    
    def _init_pdf(self):
        """Initialize PDF document."""
        try:
            from reportlab.lib.pagesizes import A4, letter
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import inch, cm
            from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
            from reportlab.platypus import (
                SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
                PageBreak, Image, HRFlowable
            )
            from reportlab.lib import colors
            
            self._buffer = io.BytesIO()
            self._doc = SimpleDocTemplate(
                self._buffer,
                pagesize=A4,
                rightMargin=1.5*cm,
                leftMargin=1.5*cm,
                topMargin=2*cm,
                bottomMargin=2*cm,
            )
            
            # Custom styles
            styles = getSampleStyleSheet()
            
            self._styles = {
                'title': ParagraphStyle(
                    'ReportTitle',
                    parent=styles['Heading1'],
                    fontSize=24,
                    spaceAfter=6,
                    textColor=colors.Color(*self.COLORS['primary']),
                ),
                'subtitle': ParagraphStyle(
                    'ReportSubtitle',
                    parent=styles['Normal'],
                    fontSize=12,
                    textColor=colors.Color(*self.COLORS['muted']),
                    spaceAfter=20,
                ),
                'section': ParagraphStyle(
                    'SectionHeader',
                    parent=styles['Heading2'],
                    fontSize=14,
                    spaceBefore=16,
                    spaceAfter=8,
                    textColor=colors.Color(*self.COLORS['primary']),
                    borderWidth=1,
                    borderColor=colors.Color(*self.COLORS['accent']),
                    borderPadding=4,
                ),
                'body': ParagraphStyle(
                    'Body',
                    parent=styles['Normal'],
                    fontSize=10,
                    spaceAfter=8,
                    textColor=colors.Color(*self.COLORS['text']),
                ),
                'small': ParagraphStyle(
                    'Small',
                    parent=styles['Normal'],
                    fontSize=8,
                    textColor=colors.Color(*self.COLORS['muted']),
                ),
                'highlight': ParagraphStyle(
                    'Highlight',
                    parent=styles['Normal'],
                    fontSize=10,
                    spaceAfter=4,
                    textColor=colors.Color(*self.COLORS['accent']),
                    fontName='Helvetica-Bold',
                ),
            }
            
            return True
        except ImportError:
            logger.error("reportlab not installed. Install with: pip install reportlab")
            return False
    
    def add_header(self):
        """Add report header with title and timestamp."""
        from reportlab.platypus import Paragraph, Spacer, HRFlowable
        from reportlab.lib import colors
        
        self._elements.append(Paragraph(self.title, self._styles['title']))
        
        if self.subtitle:
            self._elements.append(Paragraph(self.subtitle, self._styles['subtitle']))
        
        timestamp = self.created_at.strftime("%d/%m/%Y %H:%M")
        self._elements.append(
            Paragraph(f"Gerado em: {timestamp}", self._styles['small'])
        )
        
        self._elements.append(Spacer(1, 10))
        self._elements.append(
            HRFlowable(
                width="100%",
                thickness=1,
                color=colors.Color(*self.COLORS['accent']),
            )
        )
        self._elements.append(Spacer(1, 10))
    
    def add_section(self, title: str):
        """Add section header."""
        from reportlab.platypus import Paragraph, Spacer
        
        self._elements.append(Spacer(1, 10))
        self._elements.append(Paragraph(title, self._styles['section']))
    
    def add_thermometer(self, reading: ThermometerReading):
        """Add market regime thermometer."""
        from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
        from reportlab.lib import colors
        from reportlab.lib.units import cm
        
        self.add_section("📊 Regime de Mercado")
        
        # Signal display
        self._elements.append(
            Paragraph(reading.signal, self._styles['highlight'])
        )
        
        # Scores table
        data = [
            ['Indicador', 'Valor'],
            ['Risk-On Score', f"{reading.risk_on_score:.1f}"],
            ['Risk-Off Score', f"{reading.risk_off_score:.1f}"],
            ['Confiança', f"{reading.confidence:.1f}%"],
        ]
        
        # Add proxy values
        for proxy, value in reading.proxies.items():
            data.append([proxy, f"{value:+.2f}%"])
        
        table = Table(data, colWidths=[6*cm, 4*cm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.Color(*self.COLORS['primary'])),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
            ('TOPPADDING', (0, 0), (-1, 0), 8),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.Color(*self.COLORS['muted'])),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.Color(*self.COLORS['background'])]),
        ]))
        
        self._elements.append(table)
        self._elements.append(Spacer(1, 10))
    
    def add_calendar(self, events: List[CalendarEvent]):
        """Add economic calendar section."""
        from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
        from reportlab.lib import colors
        from reportlab.lib.units import cm
        
        if not events:
            return
        
        self.add_section("📅 Agenda Econômica")
        
        data = [['Horário', 'País', 'Evento', 'Imp.']]
        
        for event in events[:15]:  # Limit to 15 events
            imp_color = {
                'HIGH': '🔴',
                'MEDIUM': '🟡',
                'LOW': '🟢',
            }.get(event.importance, '⚪')
            
            data.append([
                event.time,
                event.country,
                event.name[:40] + ('...' if len(event.name) > 40 else ''),
                imp_color,
            ])
        
        table = Table(data, colWidths=[2*cm, 1.5*cm, 10*cm, 1.5*cm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.Color(*self.COLORS['primary'])),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('ALIGN', (3, 0), (3, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
            ('TOPPADDING', (0, 0), (-1, 0), 6),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.Color(*self.COLORS['muted'])),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.Color(*self.COLORS['background'])]),
        ]))
        
        self._elements.append(table)
        self._elements.append(Spacer(1, 10))
    
    def add_top_news(self, items: List[NewsItem], title: str = "📰 Top Headlines"):
        """Add top news section."""
        from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
        from reportlab.lib import colors
        from reportlab.lib.units import cm
        
        if not items:
            return
        
        self.add_section(title)
        
        data = [['Score', 'Fonte', 'Headline']]
        
        for item in items[:20]:  # Limit to 20 items
            score_color = '🔴' if item.score >= 80 else '🟡' if item.score >= 60 else '🟢'
            
            data.append([
                f"{score_color} {item.score:.0f}",
                item.source[:10],
                item.title[:60] + ('...' if len(item.title) > 60 else ''),
            ])
        
        table = Table(data, colWidths=[2*cm, 2.5*cm, 10.5*cm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.Color(*self.COLORS['primary'])),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('ALIGN', (0, 0), (0, -1), 'CENTER'),
            ('ALIGN', (1, 0), (-1, -1), 'LEFT'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
            ('TOPPADDING', (0, 0), (-1, 0), 6),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.Color(*self.COLORS['muted'])),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.Color(*self.COLORS['background'])]),
        ]))
        
        self._elements.append(table)
        self._elements.append(Spacer(1, 10))
    
    def add_drivers_by_theme(self, themes: Dict[str, List[NewsItem]]):
        """Add drivers organized by theme."""
        from reportlab.platypus import Paragraph, Spacer
        
        theme_icons = {
            'rates': '💹',
            'fx': '💱',
            'equities': '📈',
            'commodities': '🛢️',
            'credit': '💳',
            'macro': '🌐',
            'central_banks': '🏦',
            'politics': '🏛️',
        }
        
        for theme, items in themes.items():
            if not items:
                continue
            
            icon = theme_icons.get(theme.lower(), '📌')
            self.add_section(f"{icon} {theme.title()}")
            
            for item in items[:5]:  # Top 5 per theme
                pm_tag = " [POLICY MAKER]" if item.policy_maker else ""
                self._elements.append(
                    Paragraph(
                        f"• <b>{item.source}</b>: {item.title}{pm_tag}",
                        self._styles['body']
                    )
                )
            
            self._elements.append(Spacer(1, 6))
    
    def add_watchlist(self, assets: List[AssetWatch]):
        """Add watchlist section."""
        from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
        from reportlab.lib import colors
        from reportlab.lib.units import cm
        
        if not assets:
            return
        
        self.add_section("👁️ Watchlist")
        
        data = [['Ativo', 'Nome', 'Preço', 'Variação']]
        
        for asset in assets:
            direction = '🔼' if asset.direction == 'UP' else '🔽' if asset.direction == 'DOWN' else '➡️'
            change_str = f"{direction} {asset.change_pct:+.2f}%"
            
            data.append([
                asset.symbol,
                asset.name[:20],
                f"{asset.price:,.2f}",
                change_str,
            ])
        
        table = Table(data, colWidths=[2.5*cm, 5*cm, 3.5*cm, 4*cm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.Color(*self.COLORS['primary'])),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('ALIGN', (2, 0), (3, -1), 'RIGHT'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
            ('TOPPADDING', (0, 0), (-1, 0), 6),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.Color(*self.COLORS['muted'])),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.Color(*self.COLORS['background'])]),
        ]))
        
        self._elements.append(table)
    
    def add_footer(self):
        """Add report footer."""
        from reportlab.platypus import Paragraph, Spacer, HRFlowable
        from reportlab.lib import colors
        
        self._elements.append(Spacer(1, 20))
        self._elements.append(
            HRFlowable(
                width="100%",
                thickness=0.5,
                color=colors.Color(*self.COLORS['muted']),
            )
        )
        self._elements.append(Spacer(1, 5))
        self._elements.append(
            Paragraph(
                "QMACRO Terminal v8 | Uso interno | Informações de mercado podem mudar rapidamente",
                self._styles['small']
            )
        )
    
    def build(self) -> bytes:
        """Build PDF and return bytes."""
        self._doc.build(self._elements)
        return self._buffer.getvalue()
    
    def save(self, filepath: str):
        """Build and save PDF to file."""
        pdf_bytes = self.build()
        with open(filepath, 'wb') as f:
            f.write(pdf_bytes)
        logger.info(f"Report saved to {filepath}")


class DailyBriefingReport(ReportBuilder):
    """Daily Briefing report (AM/PM editions)."""
    
    def __init__(
        self,
        edition: str = "AM",  # AM or PM
        thermometer: Optional[ThermometerReading] = None,
        calendar: Optional[List[CalendarEvent]] = None,
        top_news: Optional[List[NewsItem]] = None,
        themes: Optional[Dict[str, List[NewsItem]]] = None,
        watchlist: Optional[List[AssetWatch]] = None,
    ):
        date_str = datetime.now().strftime("%d/%m/%Y")
        super().__init__(
            title=f"Daily Briefing - {edition}",
            subtitle=f"QMACRO Terminal | {date_str}",
        )
        
        self.edition = edition
        self.thermometer = thermometer
        self.calendar = calendar or []
        self.top_news = top_news or []
        self.themes = themes or {}
        self.watchlist = watchlist or []
    
    def generate(self) -> bytes:
        """Generate the report."""
        if not self._init_pdf():
            raise RuntimeError("Failed to initialize PDF")
        
        self.add_header()
        
        if self.thermometer:
            self.add_thermometer(self.thermometer)
        
        if self.calendar:
            self.add_calendar(self.calendar)
        
        if self.top_news:
            self.add_top_news(self.top_news)
        
        if self.themes:
            self.add_drivers_by_theme(self.themes)
        
        if self.watchlist:
            self.add_watchlist(self.watchlist)
        
        self.add_footer()
        
        return self.build()


class WeeklyWrapReport(ReportBuilder):
    """Weekly Wrap report (Friday edition)."""
    
    def __init__(
        self,
        thermometer: Optional[ThermometerReading] = None,
        week_highlights: Optional[List[NewsItem]] = None,
        themes: Optional[Dict[str, List[NewsItem]]] = None,
        watchlist: Optional[List[AssetWatch]] = None,
        week_stats: Optional[Dict[str, Any]] = None,
    ):
        now = datetime.now()
        week_start = now - timedelta(days=now.weekday())
        date_range = f"{week_start.strftime('%d/%m')} - {now.strftime('%d/%m/%Y')}"
        
        super().__init__(
            title="Weekly Wrap",
            subtitle=f"QMACRO Terminal | Semana: {date_range}",
        )
        
        self.thermometer = thermometer
        self.week_highlights = week_highlights or []
        self.themes = themes or {}
        self.watchlist = watchlist or []
        self.week_stats = week_stats or {}
    
    def add_week_stats(self):
        """Add weekly statistics section."""
        from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
        from reportlab.lib import colors
        from reportlab.lib.units import cm
        
        if not self.week_stats:
            return
        
        self.add_section("📊 Estatísticas da Semana")
        
        data = [['Métrica', 'Valor']]
        
        stat_labels = {
            'total_news': 'Total de Notícias',
            'high_score_news': 'Notícias High Score (>70)',
            'sources_active': 'Fontes Ativas',
            'avg_score': 'Score Médio',
            'policy_maker_mentions': 'Menções Policy Makers',
        }
        
        for key, value in self.week_stats.items():
            label = stat_labels.get(key, key.replace('_', ' ').title())
            if isinstance(value, float):
                value_str = f"{value:.1f}"
            else:
                value_str = str(value)
            data.append([label, value_str])
        
        table = Table(data, colWidths=[8*cm, 4*cm])
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.Color(*self.COLORS['primary'])),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.Color(*self.COLORS['muted'])),
        ]))
        
        self._elements.append(table)
        self._elements.append(Spacer(1, 10))
    
    def generate(self) -> bytes:
        """Generate the report."""
        if not self._init_pdf():
            raise RuntimeError("Failed to initialize PDF")
        
        self.add_header()
        
        if self.thermometer:
            self.add_thermometer(self.thermometer)
        
        self.add_week_stats()
        
        if self.week_highlights:
            self.add_top_news(self.week_highlights, "⭐ Destaques da Semana")
        
        if self.themes:
            self.add_drivers_by_theme(self.themes)
        
        if self.watchlist:
            self.add_watchlist(self.watchlist)
        
        self.add_footer()
        
        return self.build()


class EventPlaybookReport(ReportBuilder):
    """Event Playbook for heavy calendar days (FOMC, NFP, etc.)."""
    
    def __init__(
        self,
        event_name: str,
        event_time: str,
        thermometer: Optional[ThermometerReading] = None,
        related_news: Optional[List[NewsItem]] = None,
        historical_context: Optional[str] = None,
        scenarios: Optional[List[Dict[str, str]]] = None,
        watchlist: Optional[List[AssetWatch]] = None,
    ):
        super().__init__(
            title=f"Event Playbook: {event_name}",
            subtitle=f"QMACRO Terminal | {event_time}",
        )
        
        self.event_name = event_name
        self.event_time = event_time
        self.thermometer = thermometer
        self.related_news = related_news or []
        self.historical_context = historical_context
        self.scenarios = scenarios or []
        self.watchlist = watchlist or []
    
    def add_scenarios(self):
        """Add scenario analysis section."""
        from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
        from reportlab.lib import colors
        from reportlab.lib.units import cm
        
        if not self.scenarios:
            return
        
        self.add_section("🎯 Cenários")
        
        for i, scenario in enumerate(self.scenarios, 1):
            outcome = scenario.get('outcome', f'Cenário {i}')
            probability = scenario.get('probability', 'N/A')
            impact = scenario.get('impact', '')
            trades = scenario.get('trades', '')
            
            self._elements.append(
                Paragraph(
                    f"<b>{outcome}</b> (Prob: {probability})",
                    self._styles['highlight']
                )
            )
            
            if impact:
                self._elements.append(
                    Paragraph(f"Impacto: {impact}", self._styles['body'])
                )
            
            if trades:
                self._elements.append(
                    Paragraph(f"Trades: {trades}", self._styles['body'])
                )
            
            self._elements.append(Spacer(1, 8))
    
    def add_historical_context(self):
        """Add historical context section."""
        from reportlab.platypus import Paragraph, Spacer
        
        if not self.historical_context:
            return
        
        self.add_section("📚 Contexto Histórico")
        self._elements.append(
            Paragraph(self.historical_context, self._styles['body'])
        )
        self._elements.append(Spacer(1, 10))
    
    def generate(self) -> bytes:
        """Generate the report."""
        if not self._init_pdf():
            raise RuntimeError("Failed to initialize PDF")
        
        self.add_header()
        
        if self.thermometer:
            self.add_thermometer(self.thermometer)
        
        self.add_historical_context()
        self.add_scenarios()
        
        if self.related_news:
            self.add_top_news(self.related_news, "📰 Notícias Relacionadas")
        
        if self.watchlist:
            self.add_watchlist(self.watchlist)
        
        self.add_footer()
        
        return self.build()


class ReportService:
    """
    High-level service for report generation.
    Integrates with database and metrics for data retrieval.
    """
    
    def __init__(
        self,
        db_manager=None,
        metrics=None,
        output_dir: str = "./reports",
    ):
        self.db = db_manager
        self.metrics = metrics
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
    
    def _fetch_top_news(
        self,
        hours: int = 24,
        limit: int = 20,
        min_score: float = 0.0,
    ) -> List[NewsItem]:
        """Fetch top news from database."""
        if not self.db:
            return []
        
        cutoff = time.time() - (hours * 3600)
        
        try:
            with self.db.connection() as conn:
                cursor = conn.execute(
                    """
                    SELECT title, source, timestamp_epoch, score, link, category
                    FROM news
                    WHERE timestamp_epoch > ? AND score >= ?
                    ORDER BY score DESC, timestamp_epoch DESC
                    LIMIT ?
                    """,
                    (cutoff, min_score, limit)
                )
                
                return [
                    NewsItem(
                        title=row[0],
                        source=row[1],
                        timestamp=row[2],
                        score=row[3] or 0.0,
                        link=row[4],
                        category=row[5],
                    )
                    for row in cursor.fetchall()
                ]
        except Exception as e:
            logger.error(f"Failed to fetch news: {e}")
            return []
    
    def _fetch_news_by_theme(
        self,
        hours: int = 24,
        limit_per_theme: int = 5,
    ) -> Dict[str, List[NewsItem]]:
        """Fetch news organized by theme/category."""
        if not self.db:
            return {}
        
        cutoff = time.time() - (hours * 3600)
        themes: Dict[str, List[NewsItem]] = {}
        
        try:
            with self.db.connection() as conn:
                cursor = conn.execute(
                    """
                    SELECT title, source, timestamp_epoch, score, link, category
                    FROM news
                    WHERE timestamp_epoch > ? AND category IS NOT NULL
                    ORDER BY score DESC, timestamp_epoch DESC
                    """,
                    (cutoff,)
                )
                
                for row in cursor.fetchall():
                    category = row[5] or 'other'
                    if category not in themes:
                        themes[category] = []
                    
                    if len(themes[category]) < limit_per_theme:
                        themes[category].append(
                            NewsItem(
                                title=row[0],
                                source=row[1],
                                timestamp=row[2],
                                score=row[3] or 0.0,
                                link=row[4],
                                category=category,
                            )
                        )
        except Exception as e:
            logger.error(f"Failed to fetch themed news: {e}")
        
        return themes
    
    def generate_daily_briefing(
        self,
        edition: str = "AM",
        thermometer: Optional[ThermometerReading] = None,
        calendar: Optional[List[CalendarEvent]] = None,
        watchlist: Optional[List[AssetWatch]] = None,
    ) -> str:
        """
        Generate Daily Briefing report.
        
        Returns:
            Path to generated PDF
        """
        top_news = self._fetch_top_news(hours=24, limit=20, min_score=50)
        themes = self._fetch_news_by_theme(hours=24)
        
        report = DailyBriefingReport(
            edition=edition,
            thermometer=thermometer,
            calendar=calendar,
            top_news=top_news,
            themes=themes,
            watchlist=watchlist,
        )
        
        filename = f"daily_briefing_{edition}_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf"
        filepath = self.output_dir / filename
        
        pdf_bytes = report.generate()
        with open(filepath, 'wb') as f:
            f.write(pdf_bytes)
        
        logger.info(f"Daily Briefing ({edition}) saved to {filepath}")
        return str(filepath)
    
    def generate_weekly_wrap(
        self,
        thermometer: Optional[ThermometerReading] = None,
        watchlist: Optional[List[AssetWatch]] = None,
    ) -> str:
        """
        Generate Weekly Wrap report.
        
        Returns:
            Path to generated PDF
        """
        week_highlights = self._fetch_top_news(hours=168, limit=30, min_score=60)  # 7 days
        themes = self._fetch_news_by_theme(hours=168)
        
        # Calculate week stats
        week_stats = {}
        if self.db:
            try:
                cutoff = time.time() - (168 * 3600)
                with self.db.connection() as conn:
                    cursor = conn.execute(
                        "SELECT COUNT(*) FROM news WHERE timestamp_epoch > ?",
                        (cutoff,)
                    )
                    week_stats['total_news'] = cursor.fetchone()[0]
                    
                    cursor = conn.execute(
                        "SELECT COUNT(*) FROM news WHERE timestamp_epoch > ? AND score >= 70",
                        (cutoff,)
                    )
                    week_stats['high_score_news'] = cursor.fetchone()[0]
                    
                    cursor = conn.execute(
                        "SELECT AVG(score) FROM news WHERE timestamp_epoch > ? AND score IS NOT NULL",
                        (cutoff,)
                    )
                    avg = cursor.fetchone()[0]
                    week_stats['avg_score'] = avg if avg else 0.0
                    
                    cursor = conn.execute(
                        "SELECT COUNT(DISTINCT source) FROM news WHERE timestamp_epoch > ?",
                        (cutoff,)
                    )
                    week_stats['sources_active'] = cursor.fetchone()[0]
            except Exception as e:
                logger.error(f"Failed to calculate week stats: {e}")
        
        report = WeeklyWrapReport(
            thermometer=thermometer,
            week_highlights=week_highlights,
            themes=themes,
            watchlist=watchlist,
            week_stats=week_stats,
        )
        
        filename = f"weekly_wrap_{datetime.now().strftime('%Y%m%d')}.pdf"
        filepath = self.output_dir / filename
        
        pdf_bytes = report.generate()
        with open(filepath, 'wb') as f:
            f.write(pdf_bytes)
        
        logger.info(f"Weekly Wrap saved to {filepath}")
        return str(filepath)
    
    def generate_event_playbook(
        self,
        event_name: str,
        event_time: str,
        thermometer: Optional[ThermometerReading] = None,
        historical_context: Optional[str] = None,
        scenarios: Optional[List[Dict[str, str]]] = None,
        watchlist: Optional[List[AssetWatch]] = None,
    ) -> str:
        """
        Generate Event Playbook report.
        
        Returns:
            Path to generated PDF
        """
        # Search for related news
        related_news = []
        if self.db:
            try:
                cutoff = time.time() - (72 * 3600)  # Last 3 days
                keywords = event_name.lower().split()
                
                with self.db.connection() as conn:
                    # Simple keyword search in title
                    for keyword in keywords[:3]:  # Top 3 keywords
                        cursor = conn.execute(
                            """
                            SELECT title, source, timestamp_epoch, score, link, category
                            FROM news
                            WHERE timestamp_epoch > ? AND LOWER(title) LIKE ?
                            ORDER BY score DESC, timestamp_epoch DESC
                            LIMIT 10
                            """,
                            (cutoff, f'%{keyword}%')
                        )
                        
                        for row in cursor.fetchall():
                            item = NewsItem(
                                title=row[0],
                                source=row[1],
                                timestamp=row[2],
                                score=row[3] or 0.0,
                                link=row[4],
                                category=row[5],
                            )
                            if item not in related_news:
                                related_news.append(item)
            except Exception as e:
                logger.error(f"Failed to fetch related news: {e}")
        
        report = EventPlaybookReport(
            event_name=event_name,
            event_time=event_time,
            thermometer=thermometer,
            related_news=related_news[:15],
            historical_context=historical_context,
            scenarios=scenarios,
            watchlist=watchlist,
        )
        
        safe_name = "".join(c if c.isalnum() else "_" for c in event_name)
        filename = f"playbook_{safe_name}_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf"
        filepath = self.output_dir / filename
        
        pdf_bytes = report.generate()
        with open(filepath, 'wb') as f:
            f.write(pdf_bytes)
        
        logger.info(f"Event Playbook saved to {filepath}")
        return str(filepath)
