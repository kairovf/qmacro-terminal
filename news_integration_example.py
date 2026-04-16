"""
QMACRO Terminal v8 - Exemplo de Integração de Notícias
======================================================
Este arquivo mostra como integrar os serviços de notícias
no seu terminal principal.

Adicione este código ao seu main.py ou app principal.
"""

import os
import json
import logging

# Configurar logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s'
)

# =============================================================================
# EXEMPLO DE INTEGRAÇÃO
# =============================================================================

def setup_news_services(config_path: str):
    """
    Configura todos os serviços de notícias.
    
    Retorna:
        news_service: Serviço principal de notícias
        outlook_reader: Leitor de newsletters (pode ser None)
    """
    from engine.news_service import NewsService
    from engine.outlook_integration import OutlookNewsReader, load_outlook_config
    
    # Carregar config
    with open(config_path, 'r') as f:
        config = json.load(f)
    
    api_key = config.get("fmp_api_key") or config.get("FMP_API_KEY") or config.get("api_key")
    
    # Criar serviço de notícias (atualização a cada 5 segundos para intraday)
    news_service = NewsService(
        api_key=api_key,
        update_interval=5.0,  # 5 segundos
        max_news=300,
        news_limit_per_fetch=50,
    )
    
    # Tentar criar leitor de Outlook (opcional)
    outlook_reader = None
    outlook_config = load_outlook_config(config_path)
    
    if outlook_config and outlook_config.email and outlook_config.password:
        try:
            outlook_reader = OutlookNewsReader(outlook_config)
            logging.info("Outlook configurado para newsletters")
        except Exception as e:
            logging.warning(f"Outlook não configurado: {e}")
    else:
        logging.info("Outlook não configurado - newsletters corporativas desabilitadas")
    
    return news_service, outlook_reader


def create_news_window(parent, news_service, outlook_reader=None):
    """
    Cria janela de notícias.
    
    Exemplo de uso no seu terminal:
        news_service, outlook_reader = setup_news_services("config.json")
        news_service.start()
        if outlook_reader:
            outlook_reader.start()
        
        # Quando o usuário clicar em "Notícias"
        news_window = create_news_window(root, news_service, outlook_reader)
    """
    from ui.news_panel import NewsWindow
    return NewsWindow(parent, news_service=news_service, outlook_reader=outlook_reader)


# =============================================================================
# EXEMPLO PARA ADICIONAR AO SEU MAIN.PY
# =============================================================================

"""
# No seu main.py, adicione:

# 1. Importe os módulos necessários
from engine.news_service import NewsService
from engine.outlook_integration import OutlookNewsReader, load_outlook_config
from ui.news_panel import NewsWindow

# 2. Na inicialização do seu app:
class QMACROTerminal:
    def __init__(self):
        # ... seu código existente ...
        
        # Configurar serviços de notícias
        self.news_service, self.outlook_reader = setup_news_services("config.json")
        self.news_service.start()
        if self.outlook_reader:
            self.outlook_reader.start()
        
        # Adicionar callback para notícias novas (alertas)
        self.news_service.add_new_news_callback(self.on_new_news)
    
    def on_new_news(self, news_item):
        '''Chamado quando chega nova notícia.'''
        # Você pode mostrar um alerta, tocar um som, etc.
        if news_item.priority >= 1:  # Notícia importante
            print(f"🔔 Nova notícia importante: {news_item.title}")
    
    def open_news_window(self):
        '''Abre janela de notícias.'''
        NewsWindow(self.root, news_service=self.news_service, outlook_reader=self.outlook_reader)
    
    def on_close(self):
        '''Chamado ao fechar o terminal.'''
        self.news_service.stop()
        if self.outlook_reader:
            self.outlook_reader.stop()
        # ... resto do seu código ...
"""


# =============================================================================
# CONFIG.JSON EXEMPLO
# =============================================================================

EXAMPLE_CONFIG = """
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

IMPORTANTE sobre Outlook:
-------------------------
Para usar newsletters do Outlook, você precisa criar uma "Senha de App":
1. Acesse https://account.microsoft.com
2. Segurança > Opções de segurança avançadas
3. Senhas de app > Criar nova senha de app
4. Use essa senha no config.json (NÃO a senha normal do email)

Se você não configurar o Outlook, apenas as notícias do FMP serão exibidas.
"""

if __name__ == "__main__":
    print("="*60)
    print("QMACRO - Exemplo de Integração de Notícias")
    print("="*60)
    print("\nEste arquivo é um exemplo. Veja o código para entender")
    print("como integrar os serviços de notícias no seu terminal.")
    print("\nExemplo de config.json:")
    print(EXAMPLE_CONFIG)
