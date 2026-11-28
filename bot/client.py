from telethon import TelegramClient, connection



bot_token = '8359462962:AAGGOe2qg_Puexf7kmEaf2ruujWbKeMsMI0'
api_id = 31243014
api_hash = '5b7f10f992bc31196524c5ceb70278dc'

bot = TelegramClient(
    'bot',
    api_id,
    api_hash,

    connection=connection.ConnectionTcpMTProxyRandomizedIntermediate,
    proxy=('127.0.0.1', 1443, 'dd630e5e3362f168b9ce8e8d0e95259443')
)