import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch

from app import TranslatorApp
from glossary import GENERAL, ION_CHROMATOGRAPHY, apply_glossary
from model_updates import ModelRelease, download_url
from settings import Settings


def widgets(parent):
    for widget in parent.winfo_children():
        yield widget
        yield from widgets(widget)


def wait(root, condition):
    deadline = time.monotonic() + 8
    while not condition():
        root.update()
        if time.monotonic() > deadline:
            raise AssertionError('The desktop operation timed out')
        time.sleep(0.01)


def main():
    assert not {'pdfplumber', 'pypdfium2', 'reportlab', 'ct2', 'translate'}.intersection(sys.modules)
    text = 'Test the Acme Port at 530 nm.'
    preferred = '爱科接口'
    assert apply_glossary(
        {text: '在 530 nm 下测试接口。'}, GENERAL, [('Acme Port', preferred)],
        lambda parts: {'Test the': '测试', 'at 530 nm.': '，条件为 530 nm。'}
    )[text] == '测试爱科接口，条件为 530 nm。'
    assert apply_glossary({}, GENERAL, [('MDL', '方法检出限')], originals=['MDL']) == {'MDL': '方法检出限'}
    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(Path(folder) / 'settings.json')
        settings.remember_glossary(ION_CHROMATOGRAPHY)
        root = tk.Tk()
        checked = threading.Event()
        release_check = threading.Event()

        def delayed_model_check():
            checked.set()
            release_check.wait(3)
            return ModelRelease('1.9', download_url('1.9'))

        try:
            with patch('app.latest_model_release', side_effect=delayed_model_check), \
                    patch('app.current_model_version', return_value='1.9'):
                app = TranslatorApp(root, settings)
                root.update()
                assert root.winfo_viewable() and not checked.is_set()
                wait(root, checked.is_set)
                assert app.checking_model and not release_check.is_set()
                app.glossary_button.invoke()
                dialog = next(widget for widget in root.winfo_children() if isinstance(widget, tk.Toplevel))
                editors = [widget for widget in widgets(dialog) if type(widget) is ttk.Entry]
                buttons = {widget.cget('text'): widget for widget in widgets(dialog) if isinstance(widget, ttk.Button)}
                editors[0].insert(0, 'flow cell')
                editors[1].insert(0, '流动检测池')
                buttons['保存词条'].invoke()
                assert settings.glossary_terms(settings.load(), ION_CHROMATOGRAPHY) == (('flow cell', '流动检测池'),)
                buttons['删除自定义词条'].invoke()
                assert settings.glossary_terms(settings.load(), ION_CHROMATOGRAPHY) == ()
                assert apply_glossary({'flow cell': '其他'}, ION_CHROMATOGRAPHY)['flow cell'] == '流通池'
                for editor, value in zip(editors, ['Acme Port', preferred], strict=True):
                    editor.delete(0, 'end')
                    editor.insert(0, value)
                buttons['保存词条'].invoke()
                buttons['关闭'].invoke()
                release_check.set()
                wait(root, lambda: not app.checking_model)
            app.tabs.select(app.text_tab)
            app.paste.insert('1.0', text)

            def provider(blocks, *_):
                fixture = {text: '在 530 nm 下测试接口。', 'Test the': '测试', 'at 530 nm.': '，条件为 530 nm。'}
                return {block.value: fixture[block.value] for block in blocks}, '测试引擎'

            with patch.object(app, 'translate_document', side_effect=provider):
                app.start()
                wait(root, lambda: app.worker is None)
            assert app.preview_text.get('1.0', 'end-1c') == '测试爱科接口，条件为 530 nm。'
        finally:
            release_check.set()
            root.destroy()
        assert settings.glossary_terms(settings.load(), ION_CHROMATOGRAPHY) == (('Acme Port', preferred),)
    print('Deferred PDF imports, visible window before background update, custom glossary persistence and forced terms passed.')


if __name__ == '__main__':
    main()
