import base64
import ctypes
import json
import os
import tempfile
from ctypes import wintypes
from pathlib import Path


WORK_FOLDER = Path('F:/中英互译')


class Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def dpapi(payload: bytes, decrypt=False):
    """Use Windows user-scoped Data Protection with interactive prompts disabled."""
    data = ctypes.create_string_buffer(payload)
    source = Blob(len(payload), ctypes.cast(data, ctypes.POINTER(ctypes.c_ubyte)))
    output = Blob()
    crypt = ctypes.WinDLL('crypt32.dll', use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    operation.argtypes = (
        ctypes.POINTER(Blob), ctypes.c_void_p if decrypt else wintypes.LPCWSTR,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob),
    )
    operation.restype = wintypes.BOOL
    try:
        if not operation(ctypes.byref(source), None if decrypt else '译文工作台 API 密钥',
                         None, None, None, 1, ctypes.byref(output)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.memset(data, 0, ctypes.sizeof(data))
        if output.data:
            ctypes.memset(output.data, 0, output.size)
            release = ctypes.WinDLL('kernel32.dll').LocalFree
            release.argtypes = (ctypes.c_void_p,)
            release.restype = ctypes.c_void_p
            release(output.data)


class Settings:
    def __init__(self, path=None):
        fallback = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local') / 'TranslatorWorkspace'
        directory = WORK_FOLDER / '配置' if WORK_FOLDER.is_dir() else fallback
        self.path = path or directory / 'settings.json'

    def load(self):
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {}
        if not isinstance(saved, dict) or not isinstance(saved.get('profiles', {}), dict):
            raise ValueError('配置文件格式无效。')
        return saved

    def select(self, saved, provider):
        profile = saved.get('profiles', {}).get(provider, {})
        if not isinstance(profile, dict):
            raise ValueError('服务商配置格式无效。')
        model = profile.get('model')
        if not isinstance(model, str):
            model = None
        token = profile.get('encrypted_key')
        key = dpapi(base64.b64decode(token, validate=True), decrypt=True).decode('utf-8') if token else ''
        return model, key, bool(token)

    def save(self, provider, model, key, remember):
        data = self.load()
        profile = {'model': model}
        if remember:
            if not key:
                raise ValueError('请先输入要保存的 API 密钥。')
            profile['encrypted_key'] = base64.b64encode(dpapi(key.encode('utf-8'))).decode('ascii')
        data.setdefault('profiles', {})[provider] = profile
        data['provider'] = provider
        data['engine_settings_version'] = 2
        return self.write(data)

    def remember_import_folder(self, directory):
        data = self.load()
        data['last_import_folder'] = str(directory)
        return self.write(data)

    def remember_glossary(self, glossary):
        data = self.load()
        data['glossary'] = glossary
        return self.write(data)

    def glossary_terms(self, saved, name):
        categories = saved.get('custom_glossaries', {})
        terms = categories.get(name, {}) if isinstance(categories, dict) else {}
        if not isinstance(terms, dict):
            return ()
        return tuple((english, chinese) for english, chinese in terms.items()
                     if english.strip() and isinstance(chinese, str) and chinese.strip())

    def save_glossary_terms(self, name, terms):
        data = self.load()
        categories = data.get('custom_glossaries')
        if not isinstance(categories, dict):
            categories = data['custom_glossaries'] = {}
        if terms:
            categories[name] = terms
        else:
            categories.pop(name, None)
        return self.write(data)

    def write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.settings-', dir=self.path.parent) as temp:
            pending = Path(temp) / 'settings.json'
            pending.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            pending.replace(self.path)
        return data
