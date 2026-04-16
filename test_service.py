"""
Teste rápido do FMP Data Service (Stable API)
=============================================
Execute para verificar se o serviço funciona.
"""

import os
import sys
import json

# Adicionar diretório ao path
sys.path.insert(0, os.path.dirname(__file__))

from engine.fmp_data_service import FMPDataService


def main():
    print("="*60)
    print("TESTE DO FMP DATA SERVICE (STABLE API)")
    print("="*60)
    
    # Carregar config
    config_path = os.path.join(os.path.dirname(__file__), "config.json")
    
    if not os.path.exists(config_path):
        print(f"❌ config.json não encontrado em {config_path}")
        return
    
    print(f"✅ Config encontrado: {config_path}")
    
    # Criar serviço
    try:
        service = FMPDataService(config_path=config_path, max_workers=3)
        print(f"✅ Serviço criado com sucesso")
        print(f"   API Key: {service.api_key[:8]}...{service.api_key[-4:]}")
    except Exception as e:
        print(f"❌ Erro criando serviço: {e}")
        return
    
    # Buscar dados
    print("\n🔄 Buscando dados (isso pode demorar 10-20 segundos)...")
    
    try:
        data = service.fetch_now()
        print(f"✅ Dados buscados!")
        print(f"\n📊 RESUMO DOS DADOS:")
        print(f"   Índices: {len(data.indices)}")
        print(f"   Ações: {len(data.stocks)}")
        print(f"   Setores: {len(data.sectors)}")
        print(f"   Treasury: {len(data.treasury)}")
        print(f"   Forex: {len(data.forex)}")
        print(f"   Crypto: {len(data.crypto)}")
        print(f"   Commodities: {len(data.commodities)}")
        print(f"   Notícias: {len(data.market_news)}")
        
        # Mostrar alguns dados
        print(f"\n📈 ÍNDICES (ETFs):")
        for idx in data.indices[:3]:
            print(f"   {idx.name}: ${idx.price:,.2f} ({idx.change_pct:+.2f}%)")
        
        print(f"\n💰 AÇÕES:")
        for stock in data.stocks[:5]:
            print(f"   {stock.symbol}: ${stock.price:.2f} ({stock.change_pct:+.2f}%)")
        
        print(f"\n🏛️ TREASURY:")
        for rate in data.treasury:
            print(f"   {rate.maturity}: {rate.rate:.3f}%")
        
        print(f"\n💱 FOREX:")
        for fx in data.forex[:3]:
            print(f"   {fx.pair}: {fx.mid:.5f}")
        
        print(f"\n₿ CRYPTO:")
        for c in data.crypto[:3]:
            print(f"   {c.name}: ${c.price:,.2f} ({c.change_pct:+.2f}%)")
        
        print(f"\n📰 NOTÍCIAS (últimas 3):")
        for n in data.market_news[:3]:
            print(f"   [{n.symbol or 'GERAL'}] {n.title[:50]}...")
        
        print(f"\n📊 STATS:")
        stats = service.stats()
        print(f"   API calls: {stats['api_calls']}")
        print(f"   Erros: {stats['error_count']}")
        
        print(f"\n{'='*60}")
        print("✅ TESTE CONCLUÍDO COM SUCESSO!")
        print("="*60)
        
    except Exception as e:
        print(f"❌ Erro buscando dados: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()
