DEEPL_PROVIDER = 'DeepL'
PROVIDERS = {
    DEEPL_PROVIDER: ('DeepL API v2', 'DEEPL_AUTH_KEY', 'https://api.deepl.com/v2/translate'),
    'OpenAI': ('gpt-4.1-mini', 'OPENAI_API_KEY', 'https://api.openai.com/v1/responses'),
    'DeepSeek': ('deepseek-flash', 'DEEPSEEK_API_KEY', 'https://api.deepseek.com/chat/completions'),
}


def normalize_api_key(provider, key):
    key = key.strip()
    if any(not 33 <= ord(character) <= 126 for character in key):
        raise ValueError(f'{provider} API 密钥格式无效。请从服务商的 API 密钥页面复制完整密钥。')
    return key


class Cancelled(Exception):
    pass


def check_cancel(cancel):
    if cancel.is_set():
        raise Cancelled()
