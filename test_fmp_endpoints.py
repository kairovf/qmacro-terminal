"""
Script de teste para verificar endpoints FMP (Starter Plan)
============================================================
Este script testa cada endpoint para verificar quais funcionam.
"""

import requests
import json

API_KEY = "7FP9PvOUxdaSWtnXSdeWdTULBdsgBnZ5"
BASE_URL = "https://financialmodelingprep.com/api/v3"


def test_endpoint(name: str, endpoint: str, params: dict = None):
    """Testa um endpoint e mostra resultado."""
    url = f"{BASE_URL}/{endpoint}"
    params = params or {}
    params["apikey"] = API_KEY
    
    print(f"\n{'='*60}")
    print(f"Testando: {name}")
    print(f"URL: {url}")
    
    try:
        resp = requests.get(url, params=params, timeout=15)
        print(f"Status: {resp.status_code}")
        
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list):
                print(f"✅ OK - Retornou {len(data)} items")
                if data:
                    print(f"   Primeiro item: {json.dumps(data[0], indent=2)[:200]}...")
            elif isinstance(data, dict):
                print(f"✅ OK - Retornou dict")
                print(f"   Keys: {list(data.keys())[:5]}")
            else:
                print(f"✅ OK - Retornou: {type(data)}")
        else:
            print(f"❌ ERRO: {resp.status_code} - {resp.text[:100]}")
            
    except Exception as e:
        print(f"❌ ERRO: {e}")


def main():
    print("="*60)
    print("TESTE DE ENDPOINTS FMP - STARTER PLAN")
    print("="*60)
    
    # 1. Quote para ETFs de índice
    test_endpoint(
        "Quote ETFs (Índices)",
        "quote/SPY,DIA,QQQ,IWM,EWZ,EFA"
    )
    
    # 2. Quote para ações
    test_endpoint(
        "Quote Stocks",
        "quote/AAPL,MSFT,GOOGL"
    )
    
    # 3. Quote para Forex
    test_endpoint(
        "Quote Forex",
        "quote/EURUSD,GBPUSD,USDJPY,USDBRL"
    )
    
    # 4. Quote para Crypto
    test_endpoint(
        "Quote Crypto",
        "quote/BTCUSD,ETHUSD,BNBUSD"
    )
    
    # 5. Quote para Commodities
    test_endpoint(
        "Quote Commodities",
        "quote/GCUSD,SIUSD,CLUSD,NGUSD"
    )
    
    # 6. Treasury Rates
    test_endpoint(
        "Treasury Rates",
        "treasury"
    )
    
    # 7. ETFs de Setor
    test_endpoint(
        "Sector ETFs",
        "quote/XLK,XLF,XLV,XLE,XLY"
    )
    
    # 8. Economic Calendar
    test_endpoint(
        "Economic Calendar",
        "economic_calendar",
        {"from": "2025-01-15", "to": "2025-01-22"}
    )
    
    # 9. Earnings Calendar
    test_endpoint(
        "Earnings Calendar",
        "earning_calendar",
        {"from": "2025-01-15", "to": "2025-01-29"}
    )
    
    # 10. IPO Calendar
    test_endpoint(
        "IPO Calendar",
        "ipo_calendar",
        {"from": "2025-01-15", "to": "2025-02-15"}
    )
    
    # 11. Stock News
    test_endpoint(
        "Stock News",
        "stock_news",
        {"limit": 5}
    )
    
    print("\n" + "="*60)
    print("TESTES CONCLUÍDOS")
    print("="*60)


if __name__ == "__main__":
    main()
