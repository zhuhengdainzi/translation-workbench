import os
import runpy
import tempfile
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

import app
from settings import Settings, WORK_FOLDER


def assert_centered(root, dialog):
    root.update()
    assert dialog.winfo_viewable() and dialog.grab_current() is dialog
    for axis, dimension in (('x', 'width'), ('y', 'height')):
        popup_center = getattr(dialog, f'winfo_root{axis}')() + getattr(dialog, f'winfo_{dimension}')() / 2
        owner_center = getattr(root, f'winfo_root{axis}')() + getattr(root, f'winfo_{dimension}')() / 2
        assert abs(popup_center - owner_center) <= 45, (axis, popup_center, owner_center)


def main():
    with tempfile.TemporaryDirectory() as folder:
        root = tk.Tk()
        try:
            window = app.TranslatorApp(root, Settings(Path(folder) / 'settings.json'), auto_check=False)
            for position in ('+85+65', '+220+110'):
                root.geometry(f'740x690{position}')
                root.update()
                for command in (lambda: window.settings_menu.invoke(0), lambda: window.help_menu.invoke(0),
                                window.glossary_button.invoke):
                    command()
                    dialog = next(widget for widget in root.winfo_children() if isinstance(widget, tk.Toplevel))
                    assert_centered(root, dialog)
                    dialog.destroy()
                pdf = WORK_FOLDER / '构建' / '六价铬-测试原件.pdf'
                if pdf.is_file():
                    picker = app.FigurePicker(root, pdf, [], lambda _: None)
                    try:
                        assert_centered(root, picker)
                    finally:
                        picker.close()
        finally:
            root.destroy()
    if WORK_FOLDER.is_dir():
        class StartupReached(Exception):
            pass

        def verify_cwd():
            assert Path.cwd() == WORK_FOLDER
            raise StartupReached()

        script = app.__file__
        original_dir = Path.cwd()
        try:
            with patch('tkinter.Tk', side_effect=verify_cwd):
                runpy.run_path(script, run_name='__main__')
        except StartupReached:
            pass
        finally:
            os.chdir(original_dir)
    print('Menu dialogs follow the main window, and startup uses the configured F: work directory.')


if __name__ == '__main__':
    main()
