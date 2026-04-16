"""
telegram_login.py
=================
Login interativo (1x) para criar/atualizar a sessão do Telethon usada pelo QMacro News Terminal.
- NÃO altera feeds/fontes.
- Apenas autentica o Telegram para evitar prompt dentro do terminal (Tkinter).
"""

import json
import os
import sys

from telethon import TelegramClient

def load_config():
    cfg_path = os.path.join(os.getcwd(), "config.json")
    if not os.path.exists(cfg_path):
        raise FileNotFoundError(f"config.json não encontrado em: {cfg_path}")
    with open(cfg_path, "r", encoding="utf-8") as f:
        return json.load(f)

def main():
    cfg = load_config()
    api_id = cfg.get("api_id")
    api_hash = cfg.get("api_hash")
    if not api_id or not api_hash:
        raise RuntimeError("Faltando api_id/api_hash no config.json (credenciais Telegram).")

    session_name = cfg.get("telegram_session_name", "qmacro_session")
    session_base = session_name[:-8] if str(session_name).endswith(".session") else str(session_name)

    print("== QMacro Telegram Login ==")
    print(f"Session: {session_base}.session (será criada/atualizada na pasta: {os.getcwd()})")
    print("Obs: este script pode pedir telefone e código 2FA. Depois disso, o terminal não pedirá mais.")

    client = TelegramClient(session_base, api_id, api_hash)
    client.start()  # aqui é OK ser interativo (fora do Tkinter)
    me = client.get_me()
    print(f"[OK] Autenticado como: {getattr(me, 'username', None) or getattr(me, 'first_name', '')}")
    client.disconnect()
    print("[OK] Sessão salva. Agora rode: python qmacro_terminal.py")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[ERRO] {e}")
        sys.exit(1)
