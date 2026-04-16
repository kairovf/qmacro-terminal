#!/usr/bin/env python3
"""
QMACRO Terminal v8 - Telegram Login Script
============================================
One-shot script for Telegram session setup.
Run this once to authenticate, then run the terminal.

Usage:
    python scripts/telegram_login.py
    python scripts/telegram_login.py --config /path/to/config.json
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))


async def login_telegram(
    api_id: int,
    api_hash: str,
    session_path: str,
    phone: str = None,
):
    """
    Authenticate with Telegram and create session file.
    """
    try:
        from telethon import TelegramClient
        from telethon.errors import SessionPasswordNeededError
    except ImportError:
        print("ERROR: telethon not installed. Run: pip install telethon")
        return False
    
    print(f"Session file: {session_path}")
    print("Connecting to Telegram...")
    
    client = TelegramClient(session_path, api_id, api_hash)
    
    try:
        await client.connect()
        
        if not await client.is_user_authorized():
            if not phone:
                phone = input("Enter your phone number (with country code): ").strip()
            
            await client.send_code_request(phone)
            code = input("Enter the code you received: ").strip()
            
            try:
                await client.sign_in(phone, code)
            except SessionPasswordNeededError:
                password = input("Two-factor auth enabled. Enter password: ").strip()
                await client.sign_in(password=password)
        
        me = await client.get_me()
        print(f"\n✅ Successfully logged in as: {me.first_name} (@{me.username})")
        print(f"Session saved to: {session_path}")
        
        # List joined channels
        print("\n📢 Your Telegram channels:")
        dialogs = await client.get_dialogs()
        channels = [d for d in dialogs if d.is_channel]
        
        for i, channel in enumerate(channels[:20], 1):
            username = f"@{channel.entity.username}" if channel.entity.username else "(private)"
            print(f"  {i}. {channel.name} {username}")
        
        if len(channels) > 20:
            print(f"  ... and {len(channels) - 20} more")
        
        print("\nAdd channel usernames to 'telegram_channels' in config.json")
        return True
        
    except Exception as e:
        print(f"❌ Error: {e}")
        return False
    finally:
        await client.disconnect()


def main():
    parser = argparse.ArgumentParser(
        description="QMACRO Terminal - Telegram Login"
    )
    parser.add_argument(
        "--config", "-c",
        default="config.json",
        help="Path to config.json file"
    )
    parser.add_argument(
        "--session", "-s",
        default=None,
        help="Path for session file (default: from config or qmacro_telegram.session)"
    )
    parser.add_argument(
        "--phone", "-p",
        default=None,
        help="Phone number (optional, will prompt if not provided)"
    )
    
    args = parser.parse_args()
    
    # Load config
    config_path = Path(args.config)
    config = {}
    
    if config_path.exists():
        try:
            with open(config_path) as f:
                config = json.load(f)
            print(f"Loaded config from: {config_path}")
        except Exception as e:
            print(f"Warning: Could not load config: {e}")
    
    # Get credentials
    api_id = config.get('telegram_api_id') or config.get('api_id')
    api_hash = config.get('telegram_api_hash') or config.get('api_hash')
    
    if not api_id or not api_hash:
        print("\n⚠️  Telegram credentials not found in config.")
        print("You can get these from: https://my.telegram.org/apps")
        api_id = input("Enter API ID: ").strip()
        api_hash = input("Enter API Hash: ").strip()
    
    try:
        api_id = int(api_id)
    except ValueError:
        print("ERROR: API ID must be a number")
        sys.exit(1)
    
    # Session path
    session_path = (
        args.session or 
        config.get('telegram_session_path') or 
        config.get('telegram_session_file') or 
        'qmacro_telegram'
    )
    if not session_path.endswith('.session'):
        session_path = session_path.replace('.session', '')
    
    # Run login
    success = asyncio.run(login_telegram(
        api_id=api_id,
        api_hash=api_hash,
        session_path=session_path,
        phone=args.phone,
    ))
    
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
