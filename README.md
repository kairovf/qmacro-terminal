# QMACRO Terminal v8

Terminal de notícias institucional para trading intraday.

## Visão Geral

O QMACRO Terminal é um agregador de notícias financeiras projetado para operações intraday, com foco em:

- **Recência**: Apenas notícias das últimas 24h
- **Relevância**: Scoring quantitativo por fonte, tema e policy makers
- **Resiliência**: Circuit breakers, backpressure, graceful degradation
- **Governança**: DB com WAL, retenção automática, manutenção agendada

## Arquitetura v8

```
┌─────────────────────────────────────────────────────────────┐
│                         FONTES                               │
│   RSS │ Telegram │ Nitter │ Scraper │ Outlook │ FMP         │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│                    ENGINE (processo separado)                │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐    │
│  │  Ingest  │→ │  Dedupe  │→ │  Enrich  │→ │ Persist  │    │
│  │  Queue   │  │  Service │  │  Queue   │  │  Queue   │    │
│  └──────────┘  └──────────┘  └──────────┘  └──────────┘    │
│                                                              │
│  Circuit Breakers │ Backpressure │ Metrics │ Observability  │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│                    DATABASE (SQLite WAL)                     │
│   news │ translation_cache │ fulltext_cache │ indices       │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│                    TERMINAL UI (Tkinter)                     │
│   Tabs │ Popup │ Status Bar │ PDF Reports                   │
└─────────────────────────────────────────────────────────────┘
```

## Instalação

### Requisitos

- Python 3.10+
- SQLite 3.35+ (com suporte a WAL)
- Tkinter (incluído no Python)

### Dependências

```bash
pip install feedparser requests beautifulsoup4 lxml deep-translator telethon reportlab Pillow
```

Ou usando o pyproject.toml:

```bash
pip install -e .
```

### Windows (opcional)

Para suporte ao Outlook:

```bash
pip install pywin32
```

## Configuração

Crie um arquivo `config.json`:

```json
{
  "telegram_api_id": 12345678,
  "telegram_api_hash": "abc123...",
  "telegram_channels": [
    "bloombergmarkets",
    "Reuters",
    "BCB"
  ],
  
  "rss_feeds": [
    {"url": "https://www.federalreserve.gov/feeds/press_all.xml", "name": "FED"},
    {"url": "https://www.ecb.europa.eu/rss/press.html", "name": "ECB"}
  ],
  
  "nitter_profiles": ["zaborsky", "NickTimiraos"],
  "nitter_instances": ["nitter.net", "nitter.privacydev.net"],
  
  "db_path": "qmacro_news.db",
  "db_retention_days": 90,
  "db_enable_wal": true,
  
  "ui_only_last_hours": 24,
  "ui_max_lines_per_tab": 2000,
  "ui_render_debounce_ms": 500,
  
  "highlight_keywords": ["FOMC", "CPI", "NFP", "GDP", "Powell", "Lagarde"],
  "analyzer_score_threshold": 70
}
```

## Uso

### 1. Login no Telegram (uma vez)

```bash
python scripts/telegram_login.py
```

### 2. Iniciar Engine

```bash
python qmacro_engine.py
```

O engine roda em background, coletando e processando notícias.

### 3. Iniciar Terminal

```bash
python qmacro_terminal.py
```

A UI lê do banco de dados e exibe as notícias.

### Comandos Úteis

```bash
# Verificar saúde do sistema
python scripts/healthcheck.py

# Manutenção do banco
python scripts/vacuum.py --retention-days 90

# Modo dry-run (simula sem executar)
python scripts/vacuum.py --dry-run
```

## Estrutura de Diretórios

```
qmacro_v8/
├── core/
│   ├── config.py        # Configuração e validação
│   ├── metrics.py       # Métricas e observabilidade
│   └── circuit_breaker.py # Pattern de circuit breaker
├── db/
│   └── database.py      # Gerenciador de banco SQLite
├── engine/
│   ├── pipeline.py      # Orquestrador de pipeline
│   ├── fetchers.py      # Coletores (RSS, Telegram, etc)
│   ├── scoring.py       # Scoring e tradução
│   └── fulltext.py      # Cache de texto completo
├── ui/
│   └── terminal.py      # Interface Tkinter
├── reports/
│   └── __init__.py      # Geração de PDFs
├── scripts/
│   ├── telegram_login.py
│   ├── healthcheck.py
│   └── vacuum.py
├── qmacro_engine.py     # Entry point do engine
├── qmacro_terminal.py   # Entry point da UI
└── config.json          # Configuração
```

## Funcionalidades

### Pipeline de 5 Estágios

1. **INGEST**: Coleta bruta das fontes
2. **DEDUPE**: Deduplicação por hash (source + link + title)
3. **ENRICH**: Tradução, scoring, análise de sentiment
4. **PERSIST**: Gravação no banco
5. **UI**: Fila de diffs para renderização

### Backpressure Control

| Threshold | Ação |
|-----------|------|
| 70% | Warning no log |
| 90% | Skip enrichment |
| 95% | Drop duplicates, headlines only |

### Scoring Quantitativo

```
score = base * source_weight * theme_factor * recency_factor * policy_factor
```

- **source_weight**: Telegram > Nitter > Scraper > RSS > Outlook
- **theme_factor**: +25% para keywords destacados
- **recency_factor**: Decay exponencial (halflife 60min)
- **policy_factor**: +15% para policy makers

### Circuit Breakers

Proteção contra falhas em cascata para:
- RSS feeds
- Nitter instances
- Telegram API
- APIs externas (FMP, DeepSeek)

Estados: CLOSED → OPEN (após 5 falhas) → HALF_OPEN → CLOSED

## Troubleshooting

### "database is locked"

1. Feche todas as instâncias do terminal/engine
2. Delete arquivos `.session-wal` e `.session-shm`
3. Execute um processo por vez

### "Telegram: Server resent older message"

Isso é normal - indica reconexão. O sistema já faz dedupe por message ID.

### Notícias antigas aparecendo

Verifique:
- `ui_only_last_hours` está configurado (default: 24)
- Timestamp da fonte está correto (UTC vs local)

### Alta latência

```bash
python scripts/healthcheck.py --verbose
```

Verifique:
- Fetchers em estado STALE
- Filas com alto fill ratio
- Circuit breakers OPEN

## Manutenção

### Diária

```bash
python scripts/healthcheck.py
```

### Semanal

```bash
python scripts/vacuum.py --retention-days 90
```

### Logs

```
qmacro_engine.log   # Log do engine
qmacro_terminal.log # Log da UI
```

## Roadmap

- [x] Sprint 1: Estabilidade e governança
- [x] Sprint 2: Engine separado da UI
- [ ] Sprint 3: Full-text + cache
- [ ] Sprint 4: Relatórios e playbooks

## Licença

MIT License

## Suporte

Para bugs e features, abra uma issue no repositório.
