import json
import re
import sys
import tempfile
import threading
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import pdfplumber

from local_engine import LOCAL_PROVIDER, LocalTranslator
from positioned import export_original_layout, read_original_layout
from settings import Settings
from translate import Text, translate_blocks


def verify(resources, sample):
    cancel = threading.Event()
    engine = LocalTranslator(resources)
    with patch('urllib.request.urlopen', side_effect=AssertionError('The offline mode made a web request')), \
            patch('socket.create_connection', side_effect=AssertionError('The offline mode opened a socket')):
        texts = [
            Text('Ion chromatography measures the concentration of dissolved ions.'),
            Text('Hexavalent chromium was detected at 530 nm after post-column derivatization.'),
            Text('The method detection limit was 0.003 µg/L.'),
        ]
        words = translate_blocks(texts, engine, cancel, lambda *_: None)
        assert all(re.search(r'[\u4e00-\u9fff]', words[item.value]) for item in texts), words
        assert '柱后衍生' in words[texts[1].value] and '530 nm' in words[texts[1].value], words
        assert '方法检出限' in words[texts[2].value] and '0.003 µg/L' in words[texts[2].value], words
        for item in texts:
            print(words[item.value], flush=True)

        pages, missing = read_original_layout(sample, cancel, lambda *_: None)
        assert not missing and len(pages) == 3
        sample_blocks = [item for page in pages for item in page.text if not item.glyphs]
        translations = translate_blocks(sample_blocks, engine, cancel, lambda label, _: print(label, flush=True))
        with tempfile.TemporaryDirectory(dir=resources.parent.parent) as temp:
            present = Path(temp)
            for bilingual in (False, True):
                result = present / f'onsite-{bilingual}.pdf'
                export_original_layout(result, sample, pages, translations, bilingual, False, cancel)
                with pdfplumber.open(result) as output, pdfplumber.open(sample) as original:
                    assert len(output.pages) == len(original.pages)
                    for before, after in zip(original.pages, output.pages, strict=True):
                        assert len(before.images) == len(after.images)
                        assert len(before.hyperlinks) == len(after.hyperlinks)
                    text = ' '.join(page.extract_text() for page in output.pages)
                    assert re.search(r'[\u4e00-\u9fff]', text) and '0.0095' in text
            test_window(present, resources)
    print('Local model translated technical text and the real PDF without any API or socket calls.')


def test_window(folder, resources):
    from tkinter import Tk
    from app import TranslatorApp
    root = Tk()
    settings = Settings(folder / 'settings.json')
    old = settings.save('DeepSeek', 'deepseek-flash', 'fixture-unused-secret', True)
    old.pop('engine_settings_version')
    settings.path.write_text(json.dumps(old), encoding='utf-8')
    root.withdraw()
    app = TranslatorApp(root, settings, auto_check=False)
    assert app.provider.get() == LOCAL_PROVIDER and not app.key.get()
    assert settings.select(settings.load(), 'DeepSeek')[2]
    app.tabs.select(app.text_tab)
    root.update()
    app.paste.insert('1.0', 'The pH of the sample was adjusted before analysis.')
    with patch('app.LocalTranslator', return_value=LocalTranslator(resources)):
        app.queue_paste()
        root.update()
        assert app.worker is not None
        app.worker.join(timeout=20)
        root.update()
        app.poll()
    assert re.search(r'[\u4e00-\u9fff]', app.preview_text.get('1.0', 'end-1c'))
    from reportlab.pdfgen.canvas import Canvas
    app.provider.set('DeepSeek')
    app.model.set('deepseek-flash')
    app.key.set('')
    app.tabs.select(app.file_tab)
    sample = folder / 'No-key sample.pdf'
    canvas = Canvas(str(sample))
    canvas.drawString(72, 750, 'Ion chromatography measures dissolved ions.')
    canvas.showPage()
    canvas.save()
    app.source = sample
    app.layout.set('original')
    destination = folder / 'No-key output.pdf'
    with patch('app.LocalTranslator', return_value=LocalTranslator(resources)), \
            patch('app.filedialog.asksaveasfilename', return_value=str(destination)), \
            patch.object(app, 'open_api_settings', side_effect=AssertionError('Missing key opened the API dialog')):
        app.start()
        assert app.worker is not None
        app.worker.join(timeout=20)
        app.poll()
    assert app.result == destination and '未配置密钥或模型，已用本地翻译' in app.status.get()
    with pdfplumber.open(destination) as result:
        assert '离子色谱' in result.pages[0].extract_text()

    app.key.set('fake-expired-key')
    with patch('app.LocalTranslator', return_value=LocalTranslator(resources)), \
            patch('urllib.request.urlopen', side_effect=HTTPError(
                'https://api.deepseek.com/chat/completions', 401, 'Unauthorized', None, BytesIO(b'{}'),
            )) as request:
        values, mode = app.translate_document([Text('Ion chromatography measures dissolved ions.')],
                                              'DeepSeek', app.key.get(), app.model.get())
    assert request.call_count == 1 and '离子色谱' in next(iter(values.values()))
    assert mode == 'DeepSeek 暂不可用，已用本地翻译'
    root.destroy()


if __name__ == '__main__':
    verify(*(Path(argument) for argument in sys.argv[1:]))
