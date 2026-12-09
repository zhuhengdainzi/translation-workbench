import json
import os
import tempfile
import time
import tkinter as tk
from io import BytesIO
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.error import HTTPError

import pdfplumber

from app import TranslatorApp
from glossary import ION_CHROMATOGRAPHY
from settings import Settings
from translate import DEEPL_PROVIDER, DeepLTranslator, OnlineUnavailable, Text


SOURCE = 'The method detection limit was 0.003 µg/L after post-column derivatization.'
ANSWER = '经柱后衍生化，该方法的检测限为0.003 µg/L。'


def fixture(request, **_):
    payload = json.loads(request.data)
    assert request.method == 'POST'
    assert request.full_url == 'https://api-free.deepl.com/v2/translate'
    assert request.get_header('Authorization') == 'DeepL-Auth-Key fixture:fx'
    assert payload['source_lang'] == 'EN' and payload['target_lang'] == 'ZH-HANS'
    assert len(payload['text']) <= 50 and len(request.data) <= 128 * 1024
    return BytesIO(json.dumps({'translations': [
        {'text': ANSWER if value == SOURCE else value} for value in payload['text']
    ]}).encode())


def wait(app):
    deadline = time.monotonic() + 10
    while app.worker is not None:
        app.root.update()
        if time.monotonic() > deadline:
            raise AssertionError(app.status.get())
        time.sleep(0.02)


def main():
    assert DeepLTranslator('fixture-developer').url == 'https://api.deepl.com/v2/translate'
    client = DeepLTranslator('\r\nfixture:fx\t')
    texts = [f'Text {index}' for index in range(169)]
    with patch('urllib.request.urlopen', side_effect=fixture) as request:
        assert client.translate_many(texts, Event(), lambda *_: None) == texts
    assert request.call_count == 4
    with patch('urllib.request.urlopen', return_value=BytesIO(b'{"translations": []}')):
        try:
            client.translate_many(texts[:1], Event(), lambda *_: None)
        except OnlineUnavailable:
            pass
        else:
            raise AssertionError('Accepted incomplete translation')
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'DEEPL_AUTH_KEY': ''}):
        config = Settings(Path(folder) / 'settings.json')
        config.save('DeepL 网页翻译', '网页英译简中', '', False)
        config.remember_glossary(ION_CHROMATOGRAPHY)
        root = tk.Tk()
        try:
            app = TranslatorApp(root, config, auto_check=False)
            assert app.provider.get() == DEEPL_PROVIDER and app.key.get() == ''
            blocks = [Text(SOURCE)]
            local = type('LocalFixture', (), {'translate_many': lambda *args: ['本地译文']})
            previous = config.path.read_bytes()
            for invalid in ('无效的密钥串', 'fake\nkey', 'fake key', 'fullwidth－key'):
                with patch('app.messagebox.showerror') as popup:
                    assert not app.save_settings(DEEPL_PROVIDER, '', invalid, True, root)
                    assert '密钥格式无效' in popup.call_args.args[1] and invalid not in popup.call_args.args[1]
                assert config.path.read_bytes() == previous
                with patch('app.LocalTranslator', return_value=local()), patch('urllib.request.urlopen') as request:
                    values, note = app.translate_document(blocks, DEEPL_PROVIDER, invalid, 'DeepL API v2')
                    assert values[SOURCE] == '本地译文' and '密钥格式无效' in note
                    assert '已用本地翻译' in note and invalid not in note
                    request.assert_not_called()
            with patch('app.LocalTranslator', return_value=local()), patch('urllib.request.urlopen') as request:
                values, note = app.translate_document(blocks, DEEPL_PROVIDER, '', 'DeepL API v2')
                assert values[SOURCE] == '本地译文' and '本地翻译' in note
                request.assert_not_called()
            quota = HTTPError(client.url, 456, 'Quota', None, BytesIO(b'{}'))
            with patch('app.LocalTranslator', return_value=local()), patch('urllib.request.urlopen', side_effect=quota):
                values, note = app.translate_document(blocks, DEEPL_PROVIDER, 'fixture:fx', 'DeepL API v2')
                assert values[SOURCE] == '本地译文' and '额度不足' in note
            assert app.save_settings(DEEPL_PROVIDER, '', 'fixture:fx', True, root)
            saved = config.load()
            assert config.select(saved, DEEPL_PROVIDER) == ('DeepL API v2', 'fixture:fx', True)
            assert 'fixture:fx' not in config.path.read_text(encoding='utf-8')
            app.tabs.select(app.text_tab)
            app.paste.insert('1.0', SOURCE)
            with patch('urllib.request.urlopen', side_effect=fixture) as request:
                app.queue_paste()
                root.update()
                wait(app)
                request.assert_called_once()
            assert 'DeepL API' in app.status.get()
            preview = app.preview_text.get('1.0', 'end-1c')
            assert '方法检出限' in preview and '柱后衍生' in preview and '0.003 µg/L' in preview
            app.mode.set('bilingual')
            destination = Path(folder) / 'deepl.pdf'
            with patch('app.filedialog.asksaveasfilename', return_value=str(destination)):
                app.save_preview()
            wait(app)
            with pdfplumber.open(destination) as pdf:
                content = pdf.pages[0].extract_text()
                assert 'The method detection limit' in content and '方法检出限' in content
        finally:
            root.destroy()
    print('DeepL authentication, batching, migration, fallback, encrypted settings, preview and PDF export passed.')


if __name__ == '__main__':
    main()
