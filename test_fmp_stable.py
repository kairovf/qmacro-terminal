"""
Script de teste para API STABLE do FMP (2025)
==============================================
A API v3 foi descontinuada! Nova API usa /stable/
"""

import requests
import json
import os

# Tentar ler do config.json
CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")
API_KEY = None

if os.path.exists(CONFIG_PATH):
    try:
        with open(CONFIG_PATH, 'r') as f:
            config = json.load(f)
            API_KEY = config.get("fmp_api_key") or config.get("FMP_API_KEY") or config.get("api_key")
            print(f"✅ API Key carregada do config.json")
    except Exception as e:
        print(f"⚠️ Erro lendo config.json: {e}")

if not API_KEY:
    API_KEY = input("Digite sua API Key do FMP: ").strip()

BASE_URL = "https://financialmodelingprep.com/stable"


def test_endpoint(name: str, endpoint: str, params: dict = None):
    """Testa um endpoint e mostra resultado."""
    url = f"{BASE_URL}/{endpoint}"
    params = params or {}
    params["apikey"] = API_KEY
    
    print(f"\n{'='*60}")
    print(f"Testando: {name}")
    print(f"URL: {url}")
    print(f"Params: {params}")
    
    try:
        resp = requests.get(url, params=params, timeout=15)
        print(f"Status: {resp.status_code}")
        
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list):
                print(f"✅ OK - Retornou {len(data)} items")
                if data:
                    print(f"   Primeiro item: {json.dumps(data[0], indent=2)[:300]}...")
            elif isinstance(data, dict):
                print(f"✅ OK - Retornou dict")
                print(f"   Conteúdo: {json.dumps(data, indent=2)[:300]}...")
            else:
                print(f"✅ OK - Retornou: {type(data)}")
        else:
            print(f"❌ ERRO: {resp.status_code}")
            print(f"   Resposta: {resp.text[:200]}")
            
    except Exception as e:
        print(f"❌ ERRO: {e}")


def main():
    print("="*60)
    print("TESTE DE ENDPOINTS FMP - STABLE API (2025)")
    print("="*60)
    print(f"API Key: {API_KEY[:8]}...{API_KEY[-4:]}")
    
    # 1. Quote simples
    test_endpoint(
        "Quote AAPL",
        "quote",
        {"symbol": "AAPL"}
    )
    
    # 2. Quote múltiplo (stocks)
    test_endpoint(
        "Quote Múltiplo (Stocks)",
        "quote",
        {"symbol": "AAPL,MSFT,GOOGL"}
    )
    
    # 3. Quote ETFs
    test_endpoint(
        "Quote ETFs (Índices proxy)",
        "quote",
        {"symbol": "SPY,QQQ,DIA,IWM,EWZ"}
    )
    
    # 4. Quote Forex
    test_endpoint(
        "Quote Forex",
        "quote",
        {"symbol": "EURUSD,GBPUSD,USDJPY,USDBRL"}
    )
    
    # 5. Quote Crypto
    test_endpoint(
        "Quote Crypto",
        "quote",
        {"symbol": "BTCUSD,ETHUSD"}
    )
    
    # 6. Quote Commodities
    test_endpoint(
        "Quote Commodities",
        "quote",
        {"symbol": "GCUSD,CLUSD"}
    )
    
    # 7. Treasury Rates
    test_endpoint(
        "Treasury Rates",
        "treasury-rates",
        {}
    )
    
    # 8. Economic Calendar
    test_endpoint(
        "Economic Calendar",
        "economic-calendar",
        {"from": "2025-01-10", "to": "2025-01-20"}
    )
    
    # 9. Earnings Calendar
    test_endpoint(
        "Earnings Calendar",
        "earnings-calendar",
        {"from": "2025-01-10", "to": "2025-01-30"}
    )
    
    # 10. IPO Calendar
    test_endpoint(
        "IPO Calendar",
        "ipo-confirmed",
        {"from": "2025-01-01", "to": "2025-02-01"}
    )
    
    # 11. Stock News
    test_endpoint(
        "Stock News",
        "news/stock-latest",
        {"limit": "5"}
    )
    
    # 12. Sector ETFs
    test_endpoint(
        "Sector ETFs",
        "quote",
        {"symbol": "XLK,XLF,XLV,XLE,XLY,XLP,XLI,XLB,XLU,XLRE"}
    )
    
    # 13. Profile (empresa)
    test_endpoint(
        "Company Profile",
        "profile",
        {"symbol": "AAPL"}
    )
    
    # 14. Gainers
    test_endpoint(
        "Stock Gainers",
        "stock-gainers",
        {}
    )
    
    # 15. Losers
    test_endpoint(
        "Stock Losers",
        "stock-losers",
        {}
    )
    
    print("\n" + "="*60)
    print("TESTES CONCLUÍDOS")
    print("="*60)
    print("\nEndpoints que funcionaram podem ser usados no terminal.")
    print("Os que falharam com 402 precisam de plano superior.")


if __name__ == "__main__":
    main()
