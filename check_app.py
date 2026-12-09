import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pdfplumber
from pypdf import PdfReader

from app_version import APP_VERSION
from model_updates import ModelRelease, choose_latest, download_url, version_key
from package import release_version
from positioned import export_original_layout, read_original_layout
from settings import Settings
from translate import (
    Cancelled, Figure, Grid, Region, Text, TranslationAPI, export_pdf, read_pdf, text_blocks,
    translate_blocks,
)


class FixtureResponse:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self.value

    def __exit__(self, *exc):
        self.value.close()


def fixture_api(request, **kwargs):
    from io import BytesIO
    data = json.loads(request.data)
    terms = {'Analysis conditions': '分析条件', 'Wavelength': '波长', 'Value': '数值',
             'The wavelength was 530 nm.': '检测波长为 530 nm。'}
    if request.full_url == 'https://api.deepseek.com/chat/completions':
        assert 'response_format' not in data
        assert data['model'] == 'deepseek-flash'
        assert data['thinking'] == {'type': 'disabled'}
        assert request.get_header('Authorization') == 'Bearer fake-deepseek'
        text = data['messages'][1]['content']
        assert isinstance(text, str) and text.strip()
        return deepseek_fixture(terms.get(text, '译文示例'))
    assert request.full_url == 'https://api.openai.com/v1/responses'
    assert data['store'] is False
    assert request.get_header('Authorization') == 'Bearer fake'
    text = data['input']
    assert isinstance(text, str) and text.strip() and 'text' not in data
    response = {'status': 'completed', 'output': [{'content': [{'type': 'output_text', 'text': terms.get(text, '译文示例')}]}]}
    return FixtureResponse(BytesIO(json.dumps(response).encode()))


def deepseek_fixture(payload, reason='stop'):
    from io import BytesIO
    content = payload if isinstance(payload, str) else json.dumps(payload)
    response = {'choices': [{'finish_reason': reason, 'message': {'content': content}}]}
    return FixtureResponse(BytesIO(json.dumps(response).encode()))


def verify_model_versions():
    def item(version, link, target='zh'):
        return {'from_code': 'en', 'to_code': target, 'package_version': version, 'links': [link]}

    newest = choose_latest([
        item('1.9', download_url('1.9')),
        item('1.10', download_url('1.10')),
        item('2.0', 'https://other.invalid/v1/translate-en_zh-2_0.argosmodel'),
        item('2.1', download_url('2.1'), 'zt'),
    ])
    assert newest.version == '1.10' and version_key('1.9.0') == version_key('1.9')
    assert version_key(newest.version) > version_key('1.9')
    previous = {'version': '1.1.0', 'fingerprint': 'first'}
    assert release_version({}, 'first', '1.1.0') == '1.1.0'
    assert release_version(previous, 'first', '1.1.0') == '1.1.0'
    assert release_version(previous, 'next', '1.1.0') == '1.1.1'


def wait_for_model_check(app, started=False):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        app.root.update()
        if not app.checking_model and (not started or app.latest_model is not None):
            return
        time.sleep(.025)
    raise AssertionError('Background model check did not finish')


def check_update_dialog(app):
    release = ModelRelease('1.10', download_url('1.10'))
    with patch('app.latest_model_release', return_value=release), \
            patch('app.messagebox.askyesno', return_value=True) as prompt, \
            patch('app.webbrowser.open_new_tab', return_value=True) as browser:
        app.model_menu.invoke(0)
        wait_for_model_check(app)
        assert prompt.call_count == 1 and 'v1.10' in prompt.call_args.args[1]
        browser.assert_called_once_with(release.url)
    app.installed_model = '1.10'
    with patch('app.latest_model_release', side_effect=OSError('offline')), \
            patch('app.messagebox.showinfo') as panel:
        app.check_model_updates()
        wait_for_model_check(app)
        panel.assert_not_called()
        assert '暂时无法访问' in app.model_update_status.get()


def test_direct_translation():
    cancel = threading.Event()
    provider = TranslationAPI('DeepSeek', 'fake-deepseek', 'deepseek-flash')
    actual_inputs = []

    def incomplete(request, **kwargs):
        data = json.loads(request.data)['messages'][1]['content']
        actual_inputs.append(data)
        if len(actual_inputs) == 1:
            return deepseek_fixture('   ')
        return fixture_api(request, **kwargs)

    with patch('urllib.request.urlopen', incomplete):
        assert provider.translate('The wavelength was 530 nm.', cancel) == '检测波长为 530 nm。'
    assert actual_inputs == ['The wavelength was 530 nm.'] * 2

    with patch('urllib.request.urlopen', return_value=None) as request:
        cancel.set()
        try:
            provider.translate('Wavelength', cancel)
        except Cancelled:
            request.assert_not_called()
        else:
            raise AssertionError('A canceled request should not start')
    cancel.clear()
    with patch('urllib.request.urlopen', side_effect=lambda *a, **k: deepseek_fixture('  ')) as request:
        try:
            provider.translate('Wavelength', cancel)
        except ValueError as error:
            assert '重试后' in str(error) and request.call_count == 2
        else:
            raise AssertionError('A missing translation should never be exported as a completed result')


def test_source(source, folder):
    cancel = threading.Event()
    regions = [
        Region(0, (55, 595, 284, 804)), Region(0, (323, 581, 542, 684)),
        Region(0, (323, 697, 534, 801)), Region(1, (56, 276, 284, 400)),
        Region(1, (316, 267, 540, 410)), Region(2, (67, 143, 149, 205))
    ]
    blocks, unreadable = read_pdf(source, regions, cancel)
    print('Original PDF extraction:', len(blocks), 'blocks;',
          sum(isinstance(item, Grid) for item in blocks), 'grids;',
          sum(isinstance(item, Figure) for item in blocks), 'figures;', unreadable)
    assert sum(isinstance(item, Figure) for item in blocks) == 6
    assert sum(isinstance(item, Grid) for item in blocks) >= 3
    assert not unreadable
    assert any('Price Inquiry' in item.value for item in blocks if isinstance(item, Text))
    assert any(item.labels for item in blocks if isinstance(item, Figure))
    with patch('urllib.request.urlopen', fixture_api):
        translations = translate_blocks(blocks, TranslationAPI('DeepSeek', 'fake-deepseek', 'deepseek-flash'), cancel, lambda *_: None)
    dest = folder / '原件附录.pdf'
    export_pdf(dest, '原件附录', blocks, translations, True, source, cancel)
    assert len(PdfReader(dest).pages) > 3
    assert any('questionnaire' in a.get_object().get('/A', {}).get('/URI', '') for a in PdfReader(dest).pages[-1].get('/Annots', ()))
    chinese = folder / 'DeepSeek-仅中文.pdf'
    export_pdf(chinese, '仅中文', blocks, translations, False, None, cancel)
    with pdfplumber.open(chinese) as result:
        translated_text = ' '.join(page.extract_text() for page in result.pages)
        assert '译文示例' in translated_text and '0.0095' in translated_text

    original_pages, unreadable = read_original_layout(source, cancel, lambda *_: None)
    assert not unreadable
    assert any(item.glyphs for item in original_pages[1].text)
    label = next(item for item in original_pages[2].text if item.value == 'Price Inquiry')
    mapping = {label.value: '价格询价'}
    for bilingual in (False, True):
        coords = folder / f'原位置-{bilingual}.pdf'
        export_original_layout(coords, source, original_pages, mapping, bilingual, False, cancel)
        with pdfplumber.open(source) as raw, pdfplumber.open(coords) as result:
            assert len(result.pages) == len(raw.pages)
            scale = 1.52 if bilingual else 1.0
            for old, new in zip(raw.pages, result.pages, strict=True):
                assert len(new.curves) == len(old.curves) and len(new.lines) == len(old.lines)
                assert len(new.images) == len(old.images) and len(new.hyperlinks) == len(old.hyperlinks)
                for before, after in zip(old.images, new.images, strict=True):
                    for attr in ('x0', 'x1', 'top', 'bottom'):
                        assert abs(after[attr] - before[attr] * scale) < .02
            last = result.pages[2]
            translated = last.search('价格询价')[0]
            assert abs(translated['x0'] - label.box[0] * scale) < 1
            assert abs(translated['top'] - label.box[1] * scale) < 14
            assert ('Price Inquiry' in last.extract_text()) == bilingual


def main():
    folder = Path(__file__).parent / 'verification'
    folder.mkdir(exist_ok=True)
    cancel = threading.Event()
    verify_model_versions()
    test_direct_translation()
    blocks = text_blocks('Analysis conditions\n\nThe wavelength was 530 nm.')
    assert len(blocks) == 2
    blocks.append(Grid([['Wavelength', 'Value'], ['530 nm', '0.003 µg/L']]))
    with patch('urllib.request.urlopen', fixture_api):
        result = translate_blocks(blocks, TranslationAPI('OpenAI', 'fake', 'fixture'), cancel, lambda *_: None)
        deepseek = translate_blocks(blocks, TranslationAPI('DeepSeek', 'fake-deepseek', 'deepseek-flash'), cancel, lambda *_: None)
    assert deepseek == result
    assert result['Analysis conditions'] == '分析条件'
    assert '530 nm' not in result and '0.003 µg/L' not in result
    for mode in (True, False):
        dest = folder / f'译文-{mode}.pdf'
        export_pdf(dest, '译文', blocks, result, mode, None, cancel)
        with pdfplumber.open(dest) as doc:
            data = ' '.join(p.extract_text() for p in doc.pages)
        assert '检测波长为' in data and '0.003' in data and '\x00' not in data
        assert ('The wavelength was 530 nm.' in data) == mode
        assert ('Wavelength' in data) == mode
    cancel.set()
    try:
        export_pdf(dest, 'Canceled', blocks, result, False, None, cancel)
    except Cancelled:
        assert 'Canceled' not in dest.read_bytes().decode('latin-1')
    else:
        raise AssertionError('Cancellation ignored')

    if len(sys.argv) > 1:
        test_source(Path(sys.argv[1]), folder)

    from tkinter import Tk
    from app import FigurePicker, TranslatorApp
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        config_path = Path(temp) / 'settings.json'
        settings = Settings(config_path)
        settings.save('OpenAI', 'gpt-4.1-mini', 'fixture-openai-secret', True)
        settings.save('DeepSeek', 'deepseek-flash', 'fixture-deepseek-secret', True)
        persisted = config_path.read_text(encoding='utf-8')
        assert 'fixture-' not in persisted and 'encrypted_key' in persisted
        root = Tk()
        app = TranslatorApp(root, settings, auto_check=False)
        root.update()
        assert app.provider.get() == 'DeepSeek' and app.key.get() == 'fixture-deepseek-secret'
        assert app.remember.get() and app.mode.get() == 'bilingual' and app.progress.get() == 0
        app.provider.set('OpenAI')
        app.load_provider()
        assert app.key.get() == 'fixture-openai-secret'
        app.save_settings('OpenAI', app.model.get(), app.key.get(), False, root)
        reloaded = Settings(config_path)
        assert reloaded.select(reloaded.load(), 'OpenAI') == ('gpt-4.1-mini', '', False)
        assert reloaded.select(reloaded.load(), 'DeepSeek') == ('deepseek-flash', 'fixture-deepseek-secret', True)
        from tkinter import Toplevel
        from tkinter import ttk

        def all_widgets(widget):
            for child in widget.winfo_children():
                yield child
                yield from all_widgets(child)

        assert not any(type(widget) is ttk.Entry for widget in all_widgets(root))
        app.installed_model = '1.9'
        app.help_menu.invoke(0)
        about = next(widget for widget in root.winfo_children() if isinstance(widget, Toplevel))
        assert about.title() == '关于译文工作台'
        labels = [widget.cget('text') for widget in all_widgets(about) if isinstance(widget, ttk.Label)]
        assert '作者：armstrong' in labels and '联系邮箱：zhuhengdianzi@163.com' in labels
        assert f'软件版本：v{APP_VERSION}' in labels and '本地模型版本：Argos 英译简中 v1.9' in labels
        assert any('逐段中英对照 PDF' in label for label in labels)
        link = next(widget for widget in all_widgets(about)
                    if isinstance(widget, ttk.Button) and widget.cget('text') == '打开官方下载链接')
        with patch('app.webbrowser.open_new_tab', return_value=True) as opened:
            link.invoke()
            opened.assert_called_once_with(download_url('1.9'))
        about.destroy()
        check_update_dialog(app)
        app.settings_menu.invoke(0)
        popup = next(widget for widget in root.winfo_children() if isinstance(widget, Toplevel))
        assert popup.title() == '翻译设置'
        assert len([widget for widget in all_widgets(popup) if isinstance(widget, ttk.Entry)]) >= 2
        popup.destroy()
        if len(sys.argv) > 1:
            picker = FigurePicker(root, Path(sys.argv[1]), [], app.set_figures)
            root.update()
            from types import SimpleNamespace
            picker.press(SimpleNamespace(x=40, y=40))
            picker.drag(SimpleNamespace(x=150, y=140))
            picker.release(SimpleNamespace(x=150, y=140))
            picker.move(1)
            assert picker.index == 1
            picker.finish()
            assert len(app.regions) == 1
        for mode in ('chinese', 'bilingual'):
            app.mode.set(mode)
            dest = folder / f'界面示例-{mode}.pdf'
            with patch('app.filedialog.asksaveasfilename', return_value=str(dest)) as dialog:
                app.start(sample=True)
            from settings import WORK_FOLDER
            if WORK_FOLDER.is_dir():
                assert Path(dialog.call_args.kwargs['initialdir']) == WORK_FOLDER
            worker = app.worker
            worker.join(timeout=15)
            assert not worker.is_alive()
            app.poll()
            root.update()
            assert app.result == dest and app.progress.get() == 100
        app.key.set('fake')
        app.tabs.select(app.text_tab)
        root.update()
        tags = app.paste.bindtags()
        app.paste.bindtags(tuple(tag for tag in tags if tag != 'Text'))
        app.paste.insert('1.0', 'Analysis conditions\n\nThe wavelength was 530 nm.')
        with patch('urllib.request.urlopen', side_effect=fixture_api) as online, patch('app.filedialog.asksaveasfilename') as dialog:
            app.paste.event_generate('<<Paste>>')
            root.update()
            app.paste.bindtags(tags)
            assert app.worker is not None
            app.worker.join(timeout=15)
            app.poll()
            root.update()
            assert app.preview_text.get('1.0', 'end-1c') == '分析条件\n\n检测波长为 530 nm。'
            assert online.call_count == 2
            dialog.assert_not_called()
        dest = folder / '粘贴译文.pdf'
        with patch('urllib.request.urlopen') as online, patch('app.filedialog.asksaveasfilename', return_value=str(dest)):
            app.save_preview()
            app.worker.join(timeout=15)
            app.poll()
            assert app.result == dest
            online.assert_not_called()
        from settings import WORK_FOLDER
        first = Path(temp) / 'PDF 文件夹'
        latest = Path(temp) / 'TXT 文件夹'
        first.mkdir()
        latest.mkdir()
        with patch('app.filedialog.askopenfilename', return_value=str(first / 'example.pdf')) as dialog:
            app.choose_file()
            if WORK_FOLDER.is_dir():
                assert Path(dialog.call_args.kwargs['initialdir']) == WORK_FOLDER
        with patch('app.filedialog.askopenfilename', return_value=str(latest / 'example.txt')) as dialog:
            app.choose_file()
            assert Path(dialog.call_args.kwargs['initialdir']) == first
        with patch('app.filedialog.askopenfilename', return_value='') as dialog:
            app.choose_file()
            assert Path(dialog.call_args.kwargs['initialdir']) == latest
        saved = reloaded.load()
        assert Path(saved['last_import_folder']) == latest
        assert reloaded.select(saved, 'DeepSeek')[2]
        root.destroy()
        reopened = Tk()
        try:
            installed_release = ModelRelease('1.9', download_url('1.9'))
            with patch('app.latest_model_release', return_value=installed_release) as checked, \
                    patch('app.current_model_version', return_value='1.9'), \
                    patch('app.messagebox.askyesno') as offered:
                second = TranslatorApp(reopened, Settings(config_path))
                wait_for_model_check(second, started=True)
                checked.assert_called_once_with()
                offered.assert_not_called()
                assert '已是最新版本' in second.model_update_status.get()
            with patch('app.filedialog.askopenfilename', return_value='') as dialog:
                second.choose_file()
                assert Path(dialog.call_args.kwargs['initialdir']) == latest
            latest.rmdir()
            with patch('app.filedialog.askopenfilename', return_value='') as dialog:
                second.choose_file()
                if WORK_FOLDER.is_dir():
                    assert Path(dialog.call_args.kwargs['initialdir']) == WORK_FOLDER
        finally:
            reopened.destroy()
    print('Direct text translation, API settings dialog, automatic clipboard preview, and PDF export checks passed.')


if __name__ == '__main__':
    main()
