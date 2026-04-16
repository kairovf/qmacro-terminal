# QMACRO Terminal v8 - Sistema de Notícias Profissional

## 📰 Visão Geral

Sistema de notícias em tempo real com:
- **Atualização ultra-rápida** (5 segundos) para trading intraday
- **Classificação automática** por categoria (Juros, Câmbio, Commodities)
- **Filtro de busca** por palavras-chave em tempo real
- **Integração com Outlook** para newsletters corporativas
- **Interface organizada** com abas por categoria

## 📁 Estrutura dos Arquivos

```
qmacro_v8/
├── engine/
│   ├── __init__.py
│   ├── fmp_data_service.py     # Dados econômicos (FMP Stable API)
│   ├── news_service.py         # Serviço de notícias em tempo real
│   └── outlook_integration.py  # Integração com Outlook
├── ui/
│   ├── __init__.py
│   ├── economic_panel.py       # Painel de dados econômicos
│   └── news_panel.py           # Painel de notícias com filtros
├── test_service.py             # Teste do FMP Data Service
├── test_news_system.py         # Teste completo do sistema de notícias
├── test_fmp_stable.py          # Teste dos endpoints FMP
├── news_integration_example.py # Exemplo de integração
└── config.json                 # Sua configuração (não incluído)
```

## 🚀 Instalação

1. **Extraia o ZIP** na pasta `C:\Users\kairo\QMACRO\qmacro_v8\`
2. Os arquivos devem substituir/adicionar aos existentes

## ⚙️ Configuração

### config.json Mínimo (só FMP):
```json
{
    "fmp_api_key": "SUA_API_KEY_DO_FMP"
}
```

### config.json Completo (com Outlook):
```json
{
    "fmp_api_key": "SUA_API_KEY_DO_FMP",
    
    "outlook": {
        "email": "seu.email@outlook.com",
        "password": "senha_de_app_microsoft",
        "imap_server": "outlook.office365.com",
        "imap_port": 993,
        "folder": "INBOX",
        "check_interval": 60,
        "max_emails": 50,
        "days_back": 7
    }
}
```

### ⚠️ IMPORTANTE: Senha de App do Outlook

Para usar newsletters do Outlook, você precisa criar uma "Senha de App":

1. Acesse https://account.microsoft.com
2. Segurança → Opções de segurança avançadas
3. Senhas de app → Criar nova senha de app
4. Use essa senha no config.json (NÃO a senha normal do email)

Se você não configurar o Outlook, o sistema funcionará apenas com notícias do FMP.

## 🧪 Testes

### Testar serviços:
```cmd
cd C:\Users\kairo\QMACRO\qmacro_v8
python test_news_system.py
```

### Testar endpoints FMP:
```cmd
python test_fmp_stable.py
```

### Testar dados econômicos:
```cmd
python test_service.py
```

## 📊 Sistema de Notícias

### Categorias Automáticas:
- **Juros (RATES)**: Fed, BCE, Powell, taxa de juros, inflação, treasury
- **Câmbio (FOREX)**: Dólar, euro, yen, câmbio, forex
- **Commodities**: Petróleo, ouro, soja, commodities
- **Corporativas**: Newsletters do seu email

### Palavras-chave Detectadas:

**Juros:**
- fed, fomc, powell, jerome powell
- ecb, lagarde, boj, boe
- copom, banco central, campos neto, galípolo
- interest rate, taxa de juros, rate hike, rate cut
- inflation, inflação, cpi, pce, ipca
- treasury, yield, bonds

**Câmbio:**
- dollar, dólar, usd, dxy
- euro, yen, pound, yuan, real
- forex, currency, exchange rate
- câmbio, depreciation, appreciation

**Commodities:**
- oil, crude, petróleo, brent, wti
- gold, ouro, silver, prata
- soybean, soja, corn, milho
- opec, commodity, futures

## 🔍 Filtros de Busca

O filtro suporta:
- **Palavra única**: `powell` → todas com "powell"
- **Múltiplas palavras (AND)**: `fed rate` → contém "fed" E "rate"
- **Case insensitive**: `POWELL` = `Powell` = `powell`

## ⚡ Performance

- **Atualização**: 5 segundos (configurável)
- **Cache**: 300 notícias máximo
- **API calls**: ~720/hora (dentro do limite Starter de 300/min)

## 🔧 Integração no seu Terminal

Adicione ao seu `main.py`:

```python
from engine.news_service import NewsService
from engine.outlook_integration import OutlookNewsReader, load_outlook_config
from ui.news_panel import NewsWindow

# Na inicialização:
self.news_service = NewsService(api_key="...", update_interval=5.0)
self.news_service.start()

# Para abrir janela de notícias:
NewsWindow(self.root, news_service=self.news_service)

# Ao fechar:
self.news_service.stop()
```

Veja `news_integration_example.py` para exemplo completo.

## 📝 Notas

- **Calendário removido**: Economic Calendar e Earnings Calendar precisam de plano Premium do FMP
- **Forex/Crypto**: Usam APIs gratuitas (open.er-api.com e CoinGecko)
- **Outlook opcional**: Se não configurado, apenas notícias FMP são exibidas

## 🐛 Troubleshooting

### Erro "invalid command name" no Tkinter:
- Isso acontecia quando a janela era fechada durante atualização
- Já corrigido com verificações de widget

### Erro 403 "Legacy Endpoint":
- FMP migrou para API `/stable/`
- Já corrigido no código

### Erro 402 "Payment Required":
- Endpoint não disponível no Starter
- Calendários removidos por isso

### Outlook não conecta:
- Verifique se está usando Senha de App
- Verifique se IMAP está habilitado na conta

---

**Desenvolvido com maestria para QMACRO Terminal v8** 🚀
