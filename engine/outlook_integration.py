"""
QMACRO Terminal v8 - Outlook Integration
=========================================
Integração com Outlook para buscar newsletters corporativas.
Usa IMAP para acessar emails de forma segura.

Configuração necessária no config.json:
{
    "outlook": {
        "email": "seu.email@outlook.com",
        "password": "sua_senha_de_app",  // Usar senha de app, não a senha normal
        "imap_server": "outlook.office365.com",
        "imap_port": 993,
        "folder": "Newsletter",  // Pasta onde estão as newsletters
        "check_interval": 60     // Intervalo de verificação em segundos
    }
}

IMPORTANTE: Para Outlook/Hotmail, você precisa criar uma "Senha de App":
1. Acesse account.microsoft.com
2. Segurança > Opções de segurança avançadas
3. Senhas de app > Criar nova senha de app
"""

import logging
import threading
import imaplib
import email
from email.header import decode_header
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Callable
from dataclasses import dataclass
import re
import html
import json
import os

logger = logging.getLogger(__name__)


@dataclass
class OutlookConfig:
    """Configuração do Outlook."""
    email: str
    password: str
    imap_server: str = "outlook.office365.com"
    imap_port: int = 993
    folder: str = "INBOX"  # ou "Newsletter" se tiver pasta específica
    check_interval: int = 60
    max_emails: int = 50
    days_back: int = 7  # Quantos dias para trás buscar
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'OutlookConfig':
        return cls(
            email=data.get("email", ""),
            password=data.get("password", ""),
            imap_server=data.get("imap_server", "outlook.office365.com"),
            imap_port=data.get("imap_port", 993),
            folder=data.get("folder", "INBOX"),
            check_interval=data.get("check_interval", 60),
            max_emails=data.get("max_emails", 50),
            days_back=data.get("days_back", 7),
        )


@dataclass
class EmailNews:
    """Notícia extraída de email."""
    id: str
    subject: str
    body: str
    sender: str
    sender_name: str
    received: datetime
    url: str = ""
    
    @property
    def title(self) -> str:
        return self.subject
    
    @property
    def text(self) -> str:
        return self.body[:500] if self.body else ""
    
    @property
    def source(self) -> str:
        return self.sender_name or self.sender


class OutlookNewsReader:
    """
    Leitor de newsletters do Outlook.
    Busca emails de newsletters e extrai notícias.
    """
    
    # Remetentes conhecidos de newsletters financeiras
    KNOWN_NEWSLETTERS = {
        # Brasileiras
        'infomoney': 'InfoMoney',
        'valor': 'Valor Econômico',
        'exame': 'Exame',
        'bloomberg': 'Bloomberg',
        'reuters': 'Reuters',
        'investing': 'Investing.com',
        'tradingview': 'TradingView',
        'b3': 'B3',
        'xp': 'XP Investimentos',
        'btg': 'BTG Pactual',
        'itau': 'Itaú',
        'bradesco': 'Bradesco',
        'santander': 'Santander',
        'nubank': 'Nubank',
        # Internacionais
        'wsj': 'Wall Street Journal',
        'ft.com': 'Financial Times',
        'cnbc': 'CNBC',
        'marketwatch': 'MarketWatch',
        'seekingalpha': 'Seeking Alpha',
        'morningstar': 'Morningstar',
        'yahoo': 'Yahoo Finance',
        'barrons': 'Barrons',
        'economist': 'The Economist',
        'finviz': 'Finviz',
    }
    
    def __init__(self, config: OutlookConfig):
        self.config = config
        self._connection: Optional[imaplib.IMAP4_SSL] = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._callbacks: List[Callable[[List[EmailNews]], None]] = []
        
        # Cache de IDs já processados
        self._processed_ids: set = set()
        
        # Stats
        self.fetch_count = 0
        self.email_count = 0
        self.error_count = 0
        self.last_check: Optional[datetime] = None
        self.is_connected = False
    
    def start(self):
        """Inicia o leitor de newsletters."""
        if not self.config.email or not self.config.password:
            logger.warning("Outlook não configurado - newsletters desabilitadas")
            return
        
        if self._worker_thread is None or not self._worker_thread.is_alive():
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._background_worker,
                daemon=True,
                name="OutlookNewsReader"
            )
            self._worker_thread.start()
            logger.info(f"OutlookNewsReader iniciado (intervalo: {self.config.check_interval}s)")
    
    def stop(self):
        """Para o leitor."""
        self._stop_event.set()
        if self._worker_thread:
            self._worker_thread.join(timeout=5.0)
            self._worker_thread = None
        self._disconnect()
        logger.info("OutlookNewsReader parado")
    
    def add_callback(self, callback: Callable[[List[EmailNews]], None]):
        """Adiciona callback para novos emails."""
        self._callbacks.append(callback)
    
    def _connect(self) -> bool:
        """Conecta ao servidor IMAP."""
        try:
            with self._lock:
                if self._connection:
                    try:
                        self._connection.noop()
                        return True
                    except:
                        self._connection = None
                
                self._connection = imaplib.IMAP4_SSL(
                    self.config.imap_server,
                    self.config.imap_port
                )
                self._connection.login(self.config.email, self.config.password)
                self.is_connected = True
                logger.info(f"Conectado ao Outlook: {self.config.email}")
                return True
                
        except Exception as e:
            logger.error(f"Erro conectando ao Outlook: {e}")
            self.is_connected = False
            self.error_count += 1
            return False
    
    def _disconnect(self):
        """Desconecta do servidor."""
        with self._lock:
            if self._connection:
                try:
                    self._connection.logout()
                except:
                    pass
                self._connection = None
            self.is_connected = False
    
    def _background_worker(self):
        """Worker thread principal."""
        while not self._stop_event.is_set():
            try:
                emails = self._fetch_newsletters()
                if emails:
                    self._notify_callbacks(emails)
            except Exception as e:
                logger.error(f"OutlookNewsReader error: {e}")
                self.error_count += 1
                self._disconnect()
            
            self._stop_event.wait(self.config.check_interval)
    
    def _fetch_newsletters(self) -> List[EmailNews]:
        """Busca newsletters recentes."""
        emails = []
        
        if not self._connect():
            return emails
        
        try:
            with self._lock:
                # Selecionar pasta
                status, _ = self._connection.select(self.config.folder)
                if status != 'OK':
                    # Tentar INBOX se a pasta não existir
                    self._connection.select('INBOX')
                
                # Buscar emails dos últimos N dias
                since_date = (datetime.now() - timedelta(days=self.config.days_back)).strftime("%d-%b-%Y")
                
                # Buscar emails recentes
                status, messages = self._connection.search(None, f'(SINCE {since_date})')
                
                if status == 'OK':
                    message_ids = messages[0].split()
                    # Pegar os mais recentes
                    recent_ids = message_ids[-self.config.max_emails:] if len(message_ids) > self.config.max_emails else message_ids
                    
                    for msg_id in reversed(recent_ids):  # Mais recente primeiro
                        try:
                            email_news = self._fetch_email(msg_id)
                            if email_news and email_news.id not in self._processed_ids:
                                # Verificar se é de newsletter conhecida
                                if self._is_newsletter(email_news.sender):
                                    emails.append(email_news)
                                    self._processed_ids.add(email_news.id)
                        except Exception as e:
                            logger.debug(f"Erro processando email {msg_id}: {e}")
            
            self.fetch_count += 1
            self.email_count += len(emails)
            self.last_check = datetime.now()
            
        except Exception as e:
            logger.warning(f"Erro buscando newsletters: {e}")
            self.error_count += 1
        
        return emails
    
    def _fetch_email(self, msg_id: bytes) -> Optional[EmailNews]:
        """Busca e processa um email."""
        try:
            status, msg_data = self._connection.fetch(msg_id, '(RFC822)')
            if status != 'OK':
                return None
            
            raw_email = msg_data[0][1]
            msg = email.message_from_bytes(raw_email)
            
            # Extrair campos
            subject = self._decode_header(msg['Subject'])
            sender = msg['From']
            sender_name = self._extract_sender_name(sender)
            sender_email = self._extract_email(sender)
            date_str = msg['Date']
            
            # Parse da data
            try:
                received = email.utils.parsedate_to_datetime(date_str)
                received = received.replace(tzinfo=None)
            except:
                received = datetime.now()
            
            # Extrair corpo
            body = self._extract_body(msg)
            
            # ID único
            msg_id_str = msg.get('Message-ID', str(msg_id))
            
            return EmailNews(
                id=msg_id_str,
                subject=subject,
                body=body,
                sender=sender_email,
                sender_name=sender_name,
                received=received,
            )
            
        except Exception as e:
            logger.debug(f"Erro processando email: {e}")
            return None
    
    def _decode_header(self, header: str) -> str:
        """Decodifica header de email."""
        if not header:
            return ""
        
        decoded_parts = decode_header(header)
        result = []
        
        for part, encoding in decoded_parts:
            if isinstance(part, bytes):
                try:
                    result.append(part.decode(encoding or 'utf-8', errors='replace'))
                except:
                    result.append(part.decode('utf-8', errors='replace'))
            else:
                result.append(str(part))
        
        return ' '.join(result)
    
    def _extract_sender_name(self, sender: str) -> str:
        """Extrai nome do remetente."""
        if not sender:
            return ""
        
        # Formato: "Nome <email@exemplo.com>"
        match = re.match(r'^"?([^"<]+)"?\s*<', sender)
        if match:
            return match.group(1).strip()
        
        return sender.split('@')[0] if '@' in sender else sender
    
    def _extract_email(self, sender: str) -> str:
        """Extrai email do remetente."""
        if not sender:
            return ""
        
        match = re.search(r'<([^>]+)>', sender)
        if match:
            return match.group(1)
        
        return sender if '@' in sender else ""
    
    def _extract_body(self, msg) -> str:
        """Extrai corpo do email."""
        body = ""
        
        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                if content_type == 'text/plain':
                    try:
                        payload = part.get_payload(decode=True)
                        charset = part.get_content_charset() or 'utf-8'
                        body = payload.decode(charset, errors='replace')
                        break
                    except:
                        pass
                elif content_type == 'text/html' and not body:
                    try:
                        payload = part.get_payload(decode=True)
                        charset = part.get_content_charset() or 'utf-8'
                        html_body = payload.decode(charset, errors='replace')
                        body = self._html_to_text(html_body)
                    except:
                        pass
        else:
            try:
                payload = msg.get_payload(decode=True)
                charset = msg.get_content_charset() or 'utf-8'
                body = payload.decode(charset, errors='replace')
                
                if msg.get_content_type() == 'text/html':
                    body = self._html_to_text(body)
            except:
                pass
        
        return body[:2000] if body else ""  # Limitar tamanho
    
    def _html_to_text(self, html_content: str) -> str:
        """Converte HTML para texto."""
        # Remover scripts e styles
        text = re.sub(r'<script[^>]*>.*?</script>', '', html_content, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL | re.IGNORECASE)
        
        # Remover tags
        text = re.sub(r'<[^>]+>', ' ', text)
        
        # Decodificar entidades HTML
        text = html.unescape(text)
        
        # Limpar espaços
        text = re.sub(r'\s+', ' ', text).strip()
        
        return text
    
    def _is_newsletter(self, sender_email: str) -> bool:
        """Verifica se é de uma newsletter conhecida."""
        if not sender_email:
            return False
        
        sender_lower = sender_email.lower()
        
        for keyword in self.KNOWN_NEWSLETTERS:
            if keyword in sender_lower:
                return True
        
        # Se não for conhecida, ainda pode ser newsletter
        # Verificar palavras-chave comuns
        newsletter_indicators = ['newsletter', 'news', 'update', 'alert', 'digest', 'daily', 'weekly']
        for indicator in newsletter_indicators:
            if indicator in sender_lower:
                return True
        
        return False
    
    def _notify_callbacks(self, emails: List[EmailNews]):
        """Notifica callbacks."""
        for callback in self._callbacks:
            try:
                callback(emails)
            except Exception as e:
                logger.warning(f"Callback error: {e}")
    
    def fetch_now(self) -> List[EmailNews]:
        """Força busca imediata."""
        return self._fetch_newsletters()
    
    def stats(self) -> Dict:
        """Retorna estatísticas."""
        return {
            "is_connected": self.is_connected,
            "fetch_count": self.fetch_count,
            "email_count": self.email_count,
            "error_count": self.error_count,
            "last_check": self.last_check.isoformat() if self.last_check else None,
            "processed_ids": len(self._processed_ids),
        }


def load_outlook_config(config_path: str) -> Optional[OutlookConfig]:
    """Carrega configuração do Outlook do config.json."""
    try:
        if os.path.exists(config_path):
            with open(config_path, 'r') as f:
                config = json.load(f)
                if 'outlook' in config:
                    return OutlookConfig.from_dict(config['outlook'])
    except Exception as e:
        logger.warning(f"Erro carregando config Outlook: {e}")
    
    return None
