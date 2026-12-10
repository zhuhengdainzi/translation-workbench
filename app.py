import os
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from app_version import APP_VERSION
from glossary import GENERAL, GLOSSARIES, apply_glossary, glossary_entries, source_term
from local_engine import LOCAL_MODEL, LOCAL_PROVIDER, OFFLINE_RESOURCES, LocalTranslator
from model_store import MODEL_CACHE
from model_updates import current_model_version, download_url, latest_model_release, version_key
from settings import Settings, WORK_FOLDER
from translation_config import Cancelled, DEEPL_PROVIDER, PROVIDERS, check_cancel, normalize_api_key


BG, WHITE, INK, SOFT, ACCENT, BORDER = '#eef4f3', '#ffffff', '#132c31', '#49656a', '#126663', '#cedcda'
ENGINES = (LOCAL_PROVIDER, *PROVIDERS)
SAMPLE = (
    ('Technical translation sample', '技术翻译示例'),
    ('Samples were analyzed at 530 nm after post-column derivatization. The injection volume was 1000 µL.',
     '样品经柱后衍生后在 530 nm 处检测。进样体积为 1000 µL。'),
    ('Analytical conditions', '分析条件'),
    ('The calibration curve was prepared using six concentration levels. The method detection limit was 0.003 µg/L.',
     '采用 6 个浓度水平绘制校准曲线。方法检出限为 0.003 µg/L。'),
)


def show_centered(dialog, owner):
    dialog.update_idletasks()
    min_width, min_height = dialog.minsize()
    width = max(min_width, dialog.winfo_reqwidth())
    height = max(min_height, dialog.winfo_reqheight())
    x = owner.winfo_rootx() + (owner.winfo_width() - width) // 2
    y = owner.winfo_rooty() + (owner.winfo_height() - height) // 2
    dialog.geometry(f'+{x}+{y}')
    dialog.deiconify()
    dialog.grab_set()


class FigurePicker(tk.Toplevel):
    def __init__(self, parent, path, regions, on_save):
        import pypdfium2 as pdfium

        super().__init__(parent)
        self.withdraw()
        self.title('框选 PDF 原图')
        self.transient(parent)
        self.configure(background=BG)
        try:
            self.doc = pdfium.PdfDocument(path.read_bytes())
        except Exception:
            self.destroy()
            raise
        self.index = 0
        self.regions = list(regions)
        self.on_save = on_save
        self.anchor = None
        self.drag_id = None
        self.page_width = 1
        self.page_height = 1
        self.photo = None
        self.scale_limit = max(330, min(680, self.winfo_screenheight() - 230))
        bar = ttk.Frame(self, padding=(14, 12))
        bar.pack(fill='x')
        ttk.Button(bar, text='上一页', command=lambda: self.move(-1)).pack(side='left')
        self.page_label = ttk.Label(bar, width=14, anchor='center')
        self.page_label.pack(side='left')
        ttk.Button(bar, text='下一页', command=lambda: self.move(1)).pack(side='left')
        ttk.Button(bar, text='撤销本页最后一框', command=self.undo).pack(side='right')
        self.canvas = tk.Canvas(self, bg='white', cursor='crosshair', highlightthickness=1, highlightbackground=BORDER)
        self.canvas.pack(padx=16)
        self.canvas.bind('<ButtonPress-1>', self.press)
        self.canvas.bind('<B1-Motion>', self.drag)
        self.canvas.bind('<ButtonRelease-1>', self.release)
        ttk.Label(self, text='拖动鼠标框住原图和图内标注。图题若在框外，将作为正文翻译。').pack(padx=16, pady=(8, 3))
        actions = ttk.Frame(self, padding=(14, 8))
        actions.pack(fill='x')
        ttk.Button(actions, text='取消', command=self.close).pack(side='right', padx=(7, 0))
        self.save = ttk.Button(actions, style='Accent.TButton', command=self.finish)
        self.save.pack(side='right')
        self.protocol('WM_DELETE_WINDOW', self.close)
        try:
            self.show_page()
        except Exception:
            self.close()
            raise
        show_centered(self, parent)

    def move(self, offset):
        index = self.index + offset
        if 0 <= index < len(self.doc):
            self.index = index
            self.show_page()

    def show_page(self):
        from PIL import ImageTk
        from translate import render_page

        page = self.doc[self.index]
        try:
            self.page_width, self.page_height = page.get_size()
        finally:
            page.close()
        zoom = min(self.scale_limit / self.page_height, 760 / self.page_width)
        bitmap = render_page(self.doc, self.index, zoom)
        self.photo = ImageTk.PhotoImage(bitmap, master=self)
        self.canvas.configure(width=bitmap.width, height=bitmap.height)
        self.canvas.delete('all')
        self.canvas.create_image(0, 0, image=self.photo, anchor='nw')
        self.anchor = self.drag_id = None
        self.page_label.configure(text=f'{self.index + 1} / {len(self.doc)}')
        self.draw_regions()

    def draw_regions(self):
        self.canvas.delete('selection')
        x_scale, y_scale = self.photo.width() / self.page_width, self.photo.height() / self.page_height
        for region in self.regions:
            if region.page == self.index:
                x0, y0, x1, y1 = region.box
                self.canvas.create_rectangle(x0*x_scale, y0*y_scale, x1*x_scale, y1*y_scale,
                                             outline=ACCENT, dash=(5, 2), width=3, tags='selection')
        self.save.configure(text=f'保留所选区域（{len(self.regions)}）')

    def coords(self, event):
        return (max(0, min(event.x, self.photo.width())), max(0, min(event.y, self.photo.height())))

    def press(self, event):
        self.anchor = self.coords(event)
        self.drag_id = self.canvas.create_rectangle(*self.anchor, *self.anchor, outline=ACCENT, width=2)

    def drag(self, event):
        if self.anchor is not None:
            self.canvas.coords(self.drag_id, *self.anchor, *self.coords(event))

    def release(self, event):
        if self.anchor is None:
            return
        x, y = self.coords(event)
        x0, x1 = sorted((x, self.anchor[0]))
        y0, y1 = sorted((y, self.anchor[1]))
        if x1 - x0 >= 14 and y1 - y0 >= 14:
            x_scale, y_scale = self.page_width / self.photo.width(), self.page_height / self.photo.height()
            box = (x0*x_scale, y0*y_scale, x1*x_scale, y1*y_scale)
            for existing in self.regions:
                if existing.page == self.index:
                    a, b, c, d = existing.box
                    if min(x1*x_scale, c) > max(x0*x_scale, a) and min(y1*y_scale, d) > max(y0*y_scale, b):
                        messagebox.showwarning('区域重叠', '请分别框选图形，或先撤销已有选区。', parent=self)
                        break
            else:
                from translate import Region

                self.regions.append(Region(self.index, box))
        self.canvas.delete(self.drag_id)
        self.anchor = self.drag_id = None
        self.draw_regions()

    def undo(self):
        for index in range(len(self.regions) - 1, -1, -1):
            if self.regions[index].page == self.index:
                del self.regions[index]
                self.draw_regions()
                break

    def finish(self):
        self.on_save(self.regions)
        self.close()

    def close(self):
        self.doc.close()
        self.destroy()


class TranslatorApp:
    def __init__(self, root, settings=None, auto_check=True):
        self.root = root
        self.source = None
        self.regions = []
        self.worker = None
        self.cancel = threading.Event()
        self.events = queue.SimpleQueue()
        self.result = None
        self.preview = None
        self.pending_paste = False
        self.installed_model = current_model_version(OFFLINE_RESOURCES) or current_model_version(MODEL_CACHE)
        self.latest_model = None
        self.checking_model = False
        self.manual_model_check = False
        self.pending_model_prompt = None
        self.poll_alarm = None
        self.startup_check_alarm = None
        self.mode = tk.StringVar(value='bilingual')
        self.layout = tk.StringVar(value='original')
        self.appendix = tk.BooleanVar(value=False)
        self.settings = settings or Settings()
        self.saved = {}
        self.last_import_folder = None
        self.provider = tk.StringVar(value=LOCAL_PROVIDER)
        self.key = tk.StringVar()
        self.model = tk.StringVar()
        self.remember = tk.BooleanVar()
        self.source_name = tk.StringVar(value='尚未选择文件')
        self.status = tk.StringVar(value='准备就绪')
        self.model_update_status = tk.StringVar(value='尚未检查更新')
        self.progress = tk.DoubleVar(value=0)
        self.glossary = tk.StringVar(value=GENERAL)
        root.title(f'译文工作台 v{APP_VERSION}')
        root.configure(bg=BG)
        root.minsize(740, 690)
        ttk_style = ttk.Style(root)
        ttk_style.theme_use('clam')
        ttk_style.configure('.', font=('Microsoft YaHei UI', 10), background=BG, foreground=INK)
        ttk_style.configure('TFrame', background=BG)
        ttk_style.configure('TLabel', background=BG, foreground=INK)
        ttk_style.configure('TButton', background=WHITE, foreground=INK, padding=(10, 6), bordercolor=BORDER)
        ttk_style.map('TButton', background=[('active', '#e3efed')], foreground=[('disabled', '#75878a')])
        ttk_style.configure('Accent.TButton', background=ACCENT, foreground=WHITE, bordercolor=ACCENT)
        ttk_style.map('Accent.TButton', background=[('disabled', '#779692'), ('active', '#0b514f')],
                      foreground=[('disabled', '#f0f3f2')])
        ttk_style.configure('TRadiobutton', background=BG)
        ttk_style.configure('TCheckbutton', background=BG)
        ttk_style.configure('TNotebook', background=BG, borderwidth=0)
        ttk_style.configure('TNotebook.Tab', padding=(12, 6))
        ttk_style.configure('Horizontal.TProgressbar', troughcolor='#dce8e7', background=ACCENT, bordercolor=BORDER)
        ttk_style.configure('TLabelframe', bordercolor=BORDER, background=BG)
        ttk_style.configure('TLabelframe.Label', background=BG, foreground=INK, font=('Microsoft YaHei UI', 10, 'bold'))
        ttk_style.configure('Subtle.TLabel', foreground=SOFT)
        self.build()
        try:
            self.saved = self.settings.load()
        except (OSError, ValueError):
            self.status.set('无法读取已保存的配置，请检查配置文件。')
        stored_folder = self.saved.get('last_import_folder')
        if isinstance(stored_folder, str) and stored_folder:
            self.last_import_folder = Path(stored_folder)
        stored_glossary = self.saved.get('glossary')
        if isinstance(stored_glossary, str) and stored_glossary in GLOSSARIES:
            self.glossary.set(stored_glossary)
        preferred = self.saved.get('provider')
        if preferred == 'DeepL 网页翻译':
            preferred = DEEPL_PROVIDER
        if self.saved.get('engine_settings_version') == 2 and preferred in ENGINES:
            self.provider.set(preferred)
        self.load_provider()
        self.schedule_poll()
        if auto_check:
            self.startup_map = root.bind('<Map>', self.schedule_startup_check, add='+')
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.bind('<Destroy>', self.on_destroy, add='+')

    def build_menu(self):
        menu = tk.Menu(self.root)
        self.file_menu = tk.Menu(menu, tearoff=False)
        self.file_menu.add_command(label='打开 PDF 或 TXT…', accelerator='Ctrl+O', command=self.menu_open_file)
        self.file_menu.add_command(label='导出示例…', command=lambda: self.start(sample=True))
        self.file_menu.add_separator()
        self.file_menu.add_command(label='退出', command=self.close)
        menu.add_cascade(label='文件', menu=self.file_menu)
        self.settings_menu = tk.Menu(menu, tearoff=False)
        self.settings_menu.add_command(label='翻译设置…', command=self.open_api_settings)
        menu.add_cascade(label='设置', menu=self.settings_menu)
        self.model_menu = tk.Menu(menu, tearoff=False)
        self.model_menu.add_command(label='检查模型更新', command=lambda: self.check_model_updates(manual=True))
        self.model_menu.add_command(label='模型官方下载', command=self.open_model_download)
        menu.add_cascade(label='模型', menu=self.model_menu)
        self.help_menu = tk.Menu(menu, tearoff=False)
        self.help_menu.add_command(label='关于译文工作台', command=self.open_about)
        menu.add_cascade(label='帮助', menu=self.help_menu)
        self.root.configure(menu=menu)
        self.root.bind('<Control-o>', self.menu_open_file)

    def menu_open_file(self, _event=None):
        if not self.worker:
            self.tabs.select(self.file_tab)
            self.choose_file()
        return 'break'

    def build(self):
        self.build_menu()
        shell = ttk.Frame(self.root, padding=(24, 16))
        shell.pack(fill='both', expand=True)
        ttk.Label(shell, text='译文工作台', font=('Microsoft YaHei UI', 21, 'bold'), foreground=ACCENT).pack(anchor='w')
        ttk.Label(shell, text='英文文档转简体中文 PDF', style='Subtle.TLabel').pack(anchor='w', pady=(0, 10))
        self.tabs = ttk.Notebook(shell)
        self.tabs.pack(fill='both', expand=True)
        self.file_tab = ttk.Frame(self.tabs, padding=12)
        self.text_tab = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(self.file_tab, text='导入文件')
        self.tabs.add(self.text_tab, text='粘贴英文')
        self.tabs.bind('<<NotebookTabChanged>>', self.tab_changed)
        file_row = ttk.Frame(self.file_tab)
        file_row.pack(fill='x')
        self.choose_button = ttk.Button(file_row, text='选择 PDF 或 TXT…', command=self.choose_file)
        self.choose_button.pack(side='left')
        self.file_label = ttk.Label(file_row, textvariable=self.source_name, wraplength=480)
        self.file_label.pack(side='left', padx=12, fill='x', expand=True)
        layout_row = ttk.Frame(self.file_tab)
        layout_row.pack(fill='x', pady=(12, 0))
        ttk.Label(layout_row, text='PDF 排版').pack(side='left', padx=(0, 10))
        self.original_layout = ttk.Radiobutton(layout_row, text='按原页版式', variable=self.layout, value='original',
                                               command=self.layout_changed, state='disabled')
        self.original_layout.pack(side='left', padx=(0, 14))
        self.single_layout = ttk.Radiobutton(layout_row, text='单栏重排', variable=self.layout, value='flow',
                                             command=self.layout_changed, state='disabled')
        self.single_layout.pack(side='left')
        figure_row = ttk.Frame(self.file_tab)
        figure_row.pack(fill='x', pady=(8, 0))
        self.figures_button = ttk.Button(figure_row, text='框选原图', command=self.pick_figures, state='disabled')
        self.figures_button.pack(side='left')
        self.appendix_check = ttk.Checkbutton(figure_row, text='在译文末尾附上整份原 PDF（含英文）',
                                              variable=self.appendix, state='disabled')
        self.appendix_check.pack(side='left', padx=12)
        self.layout_hint = tk.StringVar(value='按原页版式保留图表、表格和链接的位置。扫描版请先做 OCR。')
        ttk.Label(self.file_tab, textvariable=self.layout_hint, style='Subtle.TLabel', wraplength=625).pack(anchor='w', pady=(8, 0))
        ttk.Label(self.text_tab, text='英文原文').pack(anchor='w')
        self.paste = self.text_pane(self.text_tab, writable=True)
        self.paste.bind('<<Paste>>', self.queue_paste)
        self.paste.bind('<<Modified>>', self.paste_changed)
        translated_bar = ttk.Frame(self.text_tab)
        translated_bar.pack(fill='x', pady=(8, 3))
        ttk.Label(translated_bar, text='中文译文').pack(side='left')
        self.save_preview_button = ttk.Button(translated_bar, text='另存 PDF…', command=self.save_preview, state='disabled')
        self.save_preview_button.pack(side='right')
        self.copy_preview_button = ttk.Button(translated_bar, text='复制译文', command=self.copy_preview, state='disabled')
        self.copy_preview_button.pack(side='right', padx=7)
        self.preview_text = self.text_pane(self.text_tab, writable=False)
        ttk.Label(self.text_tab, text='粘贴后自动翻译。手动输入后可点「翻译文本」。',
                  style='Subtle.TLabel', wraplength=650).pack(anchor='w', pady=(5, 0))

        output = ttk.LabelFrame(shell, text='输出方式', padding=(11, 6))
        output.pack(fill='x', pady=(9, 6))
        ttk.Radiobutton(output, text='仅中文译文', value='chinese', variable=self.mode).pack(side='left', padx=(0, 21))
        ttk.Radiobutton(output, text='逐段中英对照（英文在上）', value='bilingual', variable=self.mode).pack(side='left')
        glossary_row = ttk.Frame(shell)
        glossary_row.pack(fill='x', pady=(3, 0))
        ttk.Label(glossary_row, text='术语表').pack(side='left', padx=(0, 8))
        self.glossary_choice = ttk.Combobox(glossary_row, textvariable=self.glossary, values=tuple(GLOSSARIES),
                                            state='readonly', width=22)
        self.glossary_choice.pack(side='left')
        self.glossary_choice.bind('<<ComboboxSelected>>', self.change_glossary)
        self.glossary_button = ttk.Button(glossary_row, text='编辑术语表…', command=self.show_glossary)
        self.glossary_button.pack(side='left', padx=8)
        ttk.Progressbar(shell, variable=self.progress, maximum=100, mode='determinate').pack(fill='x', pady=(12, 3))
        ttk.Label(shell, textvariable=self.status, wraplength=635).pack(anchor='w', pady=(0, 6))
        actions = ttk.Frame(shell)
        actions.pack(fill='x')
        self.open_button = ttk.Button(actions, text='打开结果', command=self.open_result, state='disabled')
        self.open_button.pack(side='left')
        self.start_button = ttk.Button(actions, text='开始翻译…', style='Accent.TButton', command=self.start)
        self.start_button.pack(side='right')
        self.cancel_button = ttk.Button(actions, text='取消', command=self.stop, state='disabled')
        self.cancel_button.pack(side='right', padx=8)

    def text_pane(self, parent, writable):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True)
        widget = tk.Text(frame, height=6, wrap='word', undo=writable, background=WHITE, foreground=INK,
                         font=('Microsoft YaHei UI', 10), highlightthickness=1, highlightbackground=BORDER,
                         relief='flat', padx=9, pady=7, state='normal' if writable else 'disabled')
        scroll = ttk.Scrollbar(frame, command=widget.yview)
        widget['yscrollcommand'] = scroll.set
        scroll.pack(side='right', fill='y')
        widget.pack(fill='both', expand=True)
        return widget

    def provider_values(self, provider):
        if provider == LOCAL_PROVIDER:
            return LOCAL_MODEL, '', False
        default, env_name, _ = PROVIDERS[provider]
        try:
            model, key, remembered = self.settings.select(self.saved, provider)
        except (OSError, ValueError, TypeError):
            model, key, remembered = None, '', False
            self.status.set('无法解密已保存的密钥，请重新输入并保存。')
        return model or default, key or os.environ.get(env_name, ''), remembered

    def load_provider(self):
        model, key, remembered = self.provider_values(self.provider.get())
        self.model.set(model)
        self.key.set(key)
        self.remember.set(remembered)

    def change_glossary(self, _event=None):
        self.preview = None
        self.show_preview('')
        try:
            self.saved = self.settings.remember_glossary(self.glossary.get())
        except (OSError, ValueError):
            self.status.set('术语表已切换，无法保存本次选择。')
            return
        self.status.set(f'已选择术语表 · {self.glossary.get()}')

    def show_glossary(self):
        if self.worker:
            return
        name = self.glossary.get()
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title(f'编辑术语表 · {name}')
        dialog.transient(self.root)
        dialog.minsize(630, 400)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text='输入英文和中文可添加词条。选中已有词条可修改译法。').pack(anchor='w', pady=(0, 7))
        table = ttk.Frame(body)
        table.pack(fill='both', expand=True)
        rows = ttk.Treeview(table, columns=('english', 'chinese', 'source'), show='headings', height=10,
                            selectmode='browse')
        for column, heading, width in (('english', '英文', 275), ('chinese', '中文译法', 220), ('source', '来源', 75)):
            rows.heading(column, text=heading)
            rows.column(column, width=width, stretch=column != 'source')
        scroll = ttk.Scrollbar(table, orient='vertical', command=rows.yview)
        rows.configure(yscrollcommand=scroll.set)
        rows.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        form = ttk.Frame(body)
        form.pack(fill='x', pady=(9, 0))
        form.columnconfigure(1, weight=1)
        english, chinese, status = (tk.StringVar(dialog) for _ in range(3))
        for index, (label, variable) in enumerate((('英文', english), ('中文', chinese))):
            ttk.Label(form, text=label).grid(row=index, column=0, sticky='w', padx=(0, 8), pady=3)
            ttk.Entry(form, textvariable=variable).grid(row=index, column=1, sticky='ew', pady=3)
        ttk.Label(body, textvariable=status, style='Subtle.TLabel', wraplength=570).pack(anchor='w', pady=(4, 0))
        actions = ttk.Frame(body)
        actions.pack(fill='x', pady=(5, 0))
        custom = {source_term(source): (source, target)
                  for source, target in self.settings.glossary_terms(self.saved, name)}

        def refresh():
            rows.delete(*rows.get_children())
            for key, (source, target, _) in glossary_entries(name, custom.values()).items():
                rows.insert('', 'end', iid=key, values=(source, target, '自定义' if key in custom else '内置'))

        def select(_event):
            selected = rows.selection()
            if selected:
                source, target, _ = rows.item(selected[0], 'values')
                english.set(source)
                chinese.set(target)

        def persist(updated, message):
            try:
                self.saved = self.settings.save_glossary_terms(name, dict(updated.values()))
            except (OSError, ValueError):
                status.set('无法保存术语表，请检查配置文件是否可写。')
                return
            custom.clear()
            custom.update(updated)
            refresh()
            self.preview = None
            self.show_preview('')
            status.set(message)
            self.status.set(f'术语表已更新 · {name}')

        def save_term():
            source, target = english.get().strip(), chinese.get().strip()
            key = source_term(source)
            if not key.strip() or not target or '|' in source:
                status.set('请填写一个英文词条和对应的中文译法。')
                return
            persist({**custom, key: (source, target)}, '已保存词条，下次翻译时生效。')
            if rows.exists(key):
                rows.selection_set(key)
                rows.see(key)

        def remove_term():
            selected = rows.selection()
            if not selected or selected[0] not in custom:
                status.set('请选择要删除的自定义词条。')
                return
            updated = custom.copy()
            updated.pop(selected[0])
            persist(updated, '已删除自定义词条。该词若有内置译法，会恢复显示。')

        rows.bind('<<TreeviewSelect>>', select)
        ttk.Button(actions, text='保存词条', style='Accent.TButton', command=save_term).pack(side='left')
        ttk.Button(actions, text='删除自定义词条', command=remove_term).pack(side='left', padx=6)
        ttk.Button(actions, text='关闭', command=dialog.destroy).pack(side='right')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())
        refresh()
        show_centered(dialog, self.root)

    def open_about(self):
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title('关于译文工作台')
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.configure(bg=BG)
        body = ttk.Frame(dialog, padding=18)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text='译文工作台', foreground=ACCENT,
                  font=('Microsoft YaHei UI', 16, 'bold')).pack(anchor='w')
        ttk.Label(body, text=f'软件版本：v{APP_VERSION}', style='Subtle.TLabel').pack(anchor='w', pady=(3, 0))
        ttk.Label(
            body, text='将英文 PDF、TXT 或粘贴的文本翻译为简体中文，支持本地和联网翻译。译文可导出为纯中文或逐段中英对照 PDF。',
            wraplength=360, justify='left',
        ).pack(anchor='w', pady=(8, 14))
        ttk.Label(body, text='作者：armstrong').pack(anchor='w')
        ttk.Label(body, text='联系邮箱：zhuhengdianzi@163.com').pack(anchor='w', pady=(4, 0))
        ttk.Separator(body).pack(fill='x', pady=(12, 9))
        model = f'Argos 英译简中 v{self.installed_model}' if self.installed_model else '未识别到本地模型'
        ttk.Label(body, text=f'本地模型版本：{model}').pack(anchor='w')
        ttk.Label(body, textvariable=self.model_update_status, style='Subtle.TLabel').pack(anchor='w', pady=(3, 0))
        ttk.Button(body, text='打开官方下载链接', command=self.open_model_download).pack(anchor='w', pady=(6, 0))
        close = ttk.Button(body, text='关闭', command=dialog.destroy)
        close.pack(anchor='e', pady=(16, 0))
        dialog.bind('<Escape>', lambda _event: dialog.destroy())
        show_centered(dialog, self.root)
        close.focus_set()

    def open_model_download(self):
        link = self.latest_model.url if self.latest_model else download_url(self.installed_model)
        try:
            shown = webbrowser.open_new_tab(link)
        except (OSError, webbrowser.Error):
            shown = False
        if not shown:
            messagebox.showinfo('模型下载地址', link, parent=self.root)

    def check_model_updates(self, manual=False):
        self.manual_model_check = self.manual_model_check or manual
        if self.checking_model:
            return
        self.checking_model = True
        self.model_update_status.set('正在检查官方模型版本…')
        threading.Thread(target=self.fetch_model_update, daemon=True).start()

    def schedule_startup_check(self, event):
        if event.widget is self.root:
            self.root.unbind('<Map>', self.startup_map)
            self.startup_check_alarm = self.root.after(350, self.startup_model_check)

    def startup_model_check(self):
        self.startup_check_alarm = None
        if self.installed_model and not self.checking_model and self.latest_model is None:
            self.check_model_updates()

    def fetch_model_update(self):
        try:
            release = latest_model_release()
        except (OSError, ValueError):
            release = None
        self.events.put(('model_checked', release))

    def model_check_finished(self, release):
        self.checking_model = False
        manual, self.manual_model_check = self.manual_model_check, False
        if release is None:
            status = '暂时无法访问官方模型索引'
            self.model_update_status.set(status)
            if manual:
                self.pending_model_prompt = (False, status + '。可以继续翻译。')
            return
        self.latest_model = release
        installed = self.installed_model
        if installed is None or version_key(release.version) > version_key(installed):
            current = f'当前版本 v{installed}' if installed else '未识别到本地模型'
            self.model_update_status.set(f'{current}，可下载 v{release.version}')
            self.pending_model_prompt = (True, f'{current}。官方版本 v{release.version} 已发布，是否打开官方下载链接？')
        else:
            current = (f'已是最新版本（v{installed}）' if version_key(installed) == version_key(release.version)
                       else f'本地 v{installed}，官方索引 v{release.version}')
            self.model_update_status.set(current)
            if manual:
                self.pending_model_prompt = (False, current + '。')

    def show_model_prompt(self):
        if not self.pending_model_prompt or self.worker or self.root.grab_current() is not None:
            return
        download, message = self.pending_model_prompt
        self.pending_model_prompt = None
        if download:
            if messagebox.askyesno('本地模型更新', message, parent=self.root):
                self.open_model_download()
        else:
            messagebox.showinfo('检查模型更新', message, parent=self.root)

    def open_api_settings(self):
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title('翻译设置')
        dialog.transient(self.root)
        dialog.configure(bg=BG)
        body = ttk.Frame(dialog, padding=17)
        body.pack(fill='both', expand=True)
        body.columnconfigure(1, weight=1)
        provider = tk.StringVar(dialog, self.provider.get())
        model = tk.StringVar(dialog, self.model.get())
        key = tk.StringVar(dialog, self.key.get())
        remember = tk.BooleanVar(dialog, self.remember.get())
        for index, label in enumerate(('翻译方式', '模型', 'API 密钥')):
            ttk.Label(body, text=label).grid(row=index, column=0, sticky='w', padx=(0, 14), pady=4)
        select = ttk.Combobox(body, textvariable=provider, values=ENGINES, state='readonly')
        select.grid(row=0, column=1, sticky='ew', pady=4)
        model_entry = ttk.Entry(body, textvariable=model)
        model_entry.grid(row=1, column=1, sticky='ew', pady=4)
        password = ttk.Entry(body, textvariable=key, show='•', width=39)
        password.grid(row=2, column=1, sticky='ew', pady=4)
        remember_button = ttk.Checkbutton(body, text='加密记住密钥', variable=remember)
        remember_button.grid(row=3, column=1, sticky='w', pady=(4, 8))
        hint = tk.StringVar(dialog)
        ttk.Label(body, textvariable=hint, style='Subtle.TLabel', wraplength=420).grid(
            row=4, column=0, columnspan=2, sticky='w',
        )

        def display(current):
            model_entry.configure(state='disabled' if current in (LOCAL_PROVIDER, DEEPL_PROVIDER) else 'normal')
            for control in (password, remember_button):
                control.configure(state='disabled' if current == LOCAL_PROVIDER else 'normal')
            hint.set({
                LOCAL_PROVIDER: '英译简中在本机运行，无需联网或 API 密钥。',
                DEEPL_PROVIDER: '请从 DeepL 账户的「API 密钥和限制」复制完整密钥。缺少密钥或联网失败时，会在本机继续翻译。',
            }.get(current, '联网翻译会发送文本。未配置密钥时自动用本地翻译。取消勾选并保存可清除密钥。'))

        def switch(_event):
            current = provider.get()
            state = (self.model.get(), self.key.get(), self.remember.get()) if current == self.provider.get() else self.provider_values(current)
            model.set(state[0])
            key.set(state[1])
            remember.set(state[2])
            display(current)

        def save():
            if self.save_settings(provider.get(), model.get(), key.get(), remember.get(), dialog):
                dialog.destroy()

        select.bind('<<ComboboxSelected>>', switch)
        actions = ttk.Frame(body)
        actions.grid(row=5, column=0, columnspan=2, sticky='e', pady=(16, 0))
        ttk.Button(actions, text='取消', command=dialog.destroy).pack(side='left', padx=(0, 6))
        ttk.Button(actions, text='保存配置', style='Accent.TButton', command=save).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())
        display(provider.get())
        show_centered(dialog, self.root)
        (select if provider.get() == LOCAL_PROVIDER else password).focus_set()

    def save_settings(self, provider, model, key, remember, parent):
        if provider == LOCAL_PROVIDER:
            model, key, remember = LOCAL_MODEL, '', False
        elif provider == DEEPL_PROVIDER:
            model = PROVIDERS[provider][0]
        else:
            model = model.strip() or PROVIDERS[provider][0]
        try:
            key = normalize_api_key(provider, key)
            self.saved = self.settings.save(provider, model, key, remember)
        except ValueError as error:
            messagebox.showerror('无法保存配置', str(error), parent=parent)
            return False
        except OSError:
            messagebox.showerror('无法保存配置', '请检查配置目录是否可写，再重试。', parent=parent)
            return False
        self.provider.set(provider)
        self.model.set(model)
        self.key.set(key)
        self.remember.set(remember)
        self.preview = None
        self.show_preview('')
        result = '已切换为本地翻译' if provider == LOCAL_PROVIDER else (
            f'已保存 {provider} 配置 · ' + ('密钥已加密保存' if remember else '未保留此服务商的密钥')
        )
        self.status.set(result)
        return True

    def choose_file(self):
        initial = self.last_import_folder
        try:
            has_recent = initial is not None and initial.is_dir()
        except OSError:
            has_recent = False
        if not has_recent:
            initial = WORK_FOLDER if WORK_FOLDER.is_dir() else None
        selected = filedialog.askopenfilename(parent=self.root, title='选择要翻译的文件',
                                              initialdir=str(initial) if initial else None,
                                              filetypes=[('PDF 和文本', '*.pdf *.txt'), ('PDF', '*.pdf'), ('文本', '*.txt')])
        if not selected:
            return
        self.source = Path(selected)
        directory = self.source.parent
        self.last_import_folder = directory
        if str(directory) != self.saved.get('last_import_folder'):
            try:
                self.saved = self.settings.remember_import_folder(directory)
            except (OSError, ValueError):
                self.status.set('已打开文件。配置暂时无法保存，本次运行仍会记住文件夹。')
        self.source_name.set(self.source.name)
        self.regions = []
        self.appendix.set(False)
        self.figures_button.configure(text='框选原图')
        self.layout.set('original')
        self.layout_changed()

    def layout_changed(self):
        is_pdf = bool(self.source and self.source.suffix.lower() == '.pdf')
        enabled = is_pdf and not self.worker
        for control in (self.original_layout, self.single_layout, self.appendix_check):
            control.configure(state='normal' if enabled else 'disabled')
        use_flow = self.layout.get() == 'flow'
        self.figures_button.configure(state='normal' if enabled and use_flow else 'disabled')
        if use_flow:
            self.layout_hint.set('单栏重排按阅读顺序排列内容。可框选要保留的原图。')
        else:
            self.layout_hint.set('按原页版式保留图表、表格和链接的位置。扫描版请先做 OCR。')

    def tab_changed(self, _event=None):
        self.start_button.configure(text='翻译文本' if self.tabs.select() == str(self.text_tab) else '开始翻译…')

    def paste_value(self):
        return self.paste.get('1.0', 'end-1c').strip()

    def queue_paste(self, _event=None):
        self.pending_paste = True
        self.root.after_idle(self.translate_paste_when_ready)

    def translate_paste_when_ready(self):
        if not self.pending_paste or self.worker:
            return
        self.pending_paste = False
        if self.tabs.select() == str(self.text_tab) and self.paste_value():
            self.start()

    def paste_changed(self, _event=None):
        if not self.paste.edit_modified():
            return
        self.paste.edit_modified(False)
        if self.preview and self.preview[0] != self.paste_value():
            self.preview = None
            self.show_preview('')

    def show_preview(self, text):
        self.preview_text.configure(state='normal')
        self.preview_text.delete('1.0', 'end')
        if text:
            self.preview_text.insert('1.0', text)
        self.preview_text.configure(state='disabled')
        state = 'normal' if text and not self.worker else 'disabled'
        self.save_preview_button.configure(state=state)
        self.copy_preview_button.configure(state=state)

    def copy_preview(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.preview_text.get('1.0', 'end-1c'))
        self.status.set('译文已复制')

    def save_preview(self):
        if self.worker or not self.preview:
            return
        _, blocks, translations = self.preview
        destination = self.pick_destination(None, '英文译文')
        if destination:
            self.run_worker(False, None, '', (), False, False, '', '', '', self.mode.get() == 'bilingual',
                            destination, (blocks, translations))

    def pick_figures(self):
        try:
            FigurePicker(self.root, self.source, self.regions, self.set_figures)
        except Exception:
            messagebox.showerror('无法预览', '无法打开这份 PDF，请确认文件可读且无需密码。', parent=self.root)

    def set_figures(self, regions):
        self.regions = regions
        self.figures_button.configure(text=f'框选原图（{len(regions)}）' if regions else '框选原图')

    def start(self, sample=False):
        if self.worker:
            return
        bilingual = self.mode.get() == 'bilingual'
        from_file = not sample and self.tabs.select() == str(self.file_tab)
        source = self.source if from_file else None
        pasted = self.paste_value() if not sample and not from_file else ''
        if not sample and ((from_file and source is None) or (not from_file and not pasted)):
            messagebox.showinfo('缺少原文', '请先选择文件或粘贴要翻译的英文。', parent=self.root)
            return
        provider = self.provider.get()
        key, model = self.key.get().strip(), self.model.get().strip()
        destination = None
        if sample or from_file:
            destination = self.pick_destination(source, source.stem if source else '技术翻译示例')
            if not destination:
                return
        elif self.preview and self.preview[0] == pasted:
            self.status.set('译文已显示在下方')
            return
        is_pdf = bool(source and source.suffix.lower() == '.pdf')
        positioned = is_pdf and self.layout.get() == 'original'
        regions = tuple(self.regions) if is_pdf and not positioned else ()
        append = is_pdf and self.appendix.get()
        glossary = self.glossary.get()
        self.run_worker(sample, source, pasted, regions, append, positioned, provider, key, model, bilingual, destination,
                        glossary=glossary, custom_terms=self.settings.glossary_terms(self.saved, glossary))

    def pick_destination(self, source, stem):
        default = f"{stem}_{'中英对照' if self.mode.get() == 'bilingual' else '仅中文'}.pdf"
        initial = WORK_FOLDER if WORK_FOLDER.is_dir() else (source.parent if source else Path.home() / 'Documents')
        target = filedialog.asksaveasfilename(
            parent=self.root, title='保存翻译 PDF', defaultextension='.pdf', initialfile=default,
            initialdir=str(initial),
            filetypes=[('PDF 文件', '*.pdf')],
        )
        if not target:
            return
        destination = Path(target)
        if source and destination.resolve() == source.resolve():
            messagebox.showerror('请选择其他文件名', '译文的保存位置不能覆盖原文件。', parent=self.root)
            return
        return destination

    def run_worker(self, *args, **options):
        self.result = None
        self.open_button.configure(state='disabled')
        self.cancel.clear()
        self.progress.set(0)
        self.status.set('正在准备文档')
        self.work_state(True)
        self.worker = threading.Thread(target=self.process, daemon=True, args=args, kwargs=options)
        self.worker.start()

    def process(self, sample, source, pasted, regions, append, positioned, provider, key, model, bilingual, destination,
                cached=None, glossary=GENERAL, custom_terms=()):
        unreadable = []
        pages = []
        engine_note = ''
        try:
            from translate import Grid, Text, candidate_text, export_pdf, read_pdf, read_txt, text_blocks

            if positioned:
                from positioned import export_original_layout, read_original_layout

            if cached:
                blocks, translations = cached
            elif sample:
                blocks = [Text(original, index in (0, 2)) for index, (original, _) in enumerate(SAMPLE)]
                blocks.append(Grid([['Parameter', 'Value'], ['Wavelength', '530 nm'], ['Injection volume', '1000 µL']]))
                translations = dict(SAMPLE) | {'Parameter': '参数', 'Value': '数值', 'Wavelength': '波长', 'Injection volume': '进样体积'}
            else:
                if positioned:
                    pages, unreadable = read_original_layout(source, self.cancel, self.report)
                    blocks = [item for page in pages for item in page.text if not item.glyphs]
                elif source and source.suffix.lower() == '.pdf':
                    blocks, unreadable = read_pdf(source, regions, self.cancel, self.report)
                elif source:
                    blocks = read_txt(source)
                else:
                    blocks = text_blocks(pasted)
                if not any(candidate_text(blocks)):
                    raise ValueError('没有提取到可翻译的文字。扫描件请先做 OCR。')
                if unreadable:
                    numbers = '、'.join(map(str, unreadable[:12])) + ('等' if len(unreadable) > 12 else '')
                    self.events.put(('notice', f'第 {numbers} 页没有可提取文字；这些页面的正文需要先做 OCR。'))
                translations, engine_note = self.translate_document(blocks, provider, key, model)
                def translate_fragments(fragments):
                    nonlocal engine_note
                    revised, note = self.translate_document([Text(fragment) for fragment in fragments], provider, key, model)
                    if note != engine_note:
                        engine_note = f'{engine_note} / {note}'
                    return revised

                apply_glossary(translations, glossary, custom_terms, translate_fragments, candidate_text(blocks))
                if glossary != GENERAL or custom_terms:
                    engine_note += f' · {glossary}'
            check_cancel(self.cancel)
            if destination is None:
                self.events.put(('preview', ((pasted, blocks, translations), engine_note)))
                return
            self.report('正在排版并导出 PDF', 91)
            if positioned:
                export_original_layout(destination, source, pages, translations, bilingual, append, self.cancel)
            else:
                export_pdf(destination, destination.stem, blocks, translations, bilingual, source if append else None, self.cancel)
            self.events.put(('done', (destination, bool(unreadable), engine_note)))
        except Cancelled:
            self.events.put(('cancelled', None))
        except PermissionError:
            self.events.put(('error', '无法写入或读取文件，请关闭正在使用该文件的程序，或改用其他保存位置。'))
        except ValueError as error:
            self.events.put(('error', str(error)))
        except Exception as error:
            self.events.put(('error', f'处理失败（{type(error).__name__}）。请检查文件能否正常打开，或另存后重试。'))

    def report(self, text, amount):
        self.events.put(('progress', (text, amount)))

    def translate_document(self, blocks, provider, key, model):
        from translate import DeepLTranslator, OnlineUnavailable, TranslationAPI, translate_blocks

        if provider == LOCAL_PROVIDER:
            return translate_blocks(blocks, LocalTranslator(), self.cancel, self.report), '本地翻译'
        if key and model:
            try:
                engine = DeepLTranslator(key) if provider == DEEPL_PROVIDER else TranslationAPI(provider, key, model)
                name = 'DeepL API' if provider == DEEPL_PROVIDER else provider
                return translate_blocks(blocks, engine, self.cancel, self.report), name
            except OnlineUnavailable as error:
                self.report(f'{error} 改用本地翻译', 13)
                reason = str(error).split('。', 1)[0] if provider == DEEPL_PROVIDER else f'{provider} 暂不可用'
        else:
            reason = f'{provider} 未配置密钥或模型'
        return translate_blocks(blocks, LocalTranslator(), self.cancel, self.report), f'{reason}，已用本地翻译'

    def work_state(self, working):
        self.start_button.configure(state='disabled' if working else 'normal')
        self.choose_button.configure(state='disabled' if working else 'normal')
        self.cancel_button.configure(state='normal' if working else 'disabled')
        menu_state = 'disabled' if working else 'normal'
        self.glossary_choice.configure(state='disabled' if working else 'readonly')
        self.glossary_button.configure(state=menu_state)
        self.file_menu.entryconfigure(0, state=menu_state)
        self.file_menu.entryconfigure(1, state=menu_state)
        self.settings_menu.entryconfigure(0, state=menu_state)
        for control in (self.save_preview_button, self.copy_preview_button):
            control.configure(state='normal' if self.preview and not working else 'disabled')
        if working:
            for control in (self.original_layout, self.single_layout, self.appendix_check, self.figures_button):
                control.configure(state='disabled')
        else:
            self.layout_changed()

    def schedule_poll(self):
        if self.poll_alarm is None:
            self.poll_alarm = self.root.after(100, self.poll_from_timer)

    def poll_from_timer(self):
        self.poll_alarm = None
        self.poll()

    def poll(self):
        while True:
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == 'notice':
                messagebox.showwarning('部分页面需要 OCR', value, parent=self.root)
            elif event == 'model_checked':
                self.model_check_finished(value)
            elif event == 'progress':
                if not self.cancel.is_set():
                    self.status.set(value[0])
                    self.progress.set(value[1])
            else:
                self.worker = None
                self.work_state(False)
                self.installed_model = current_model_version(OFFLINE_RESOURCES) or current_model_version(MODEL_CACHE)
                if event == 'done':
                    self.result, incomplete, engine = value
                    self.progress.set(100)
                    suffix = '（有页面需要 OCR）' if incomplete else ''
                    mode = f'  ·  {engine}' if engine else ''
                    self.status.set(f'已保存{suffix}  ·  {self.result.name}{mode}')
                    self.open_button.configure(state='normal')
                elif event == 'preview':
                    preview, engine = value
                    if preview[0] == self.paste_value():
                        self.preview = preview
                        _, blocks, translations = preview
                        self.show_preview('\n\n'.join(translations.get(item.value, item.value) for item in blocks))
                        self.progress.set(100)
                        self.status.set(f'译文已显示在下方  ·  {engine}')
                    else:
                        self.progress.set(0)
                        self.status.set('英文已更新')
                elif event == 'cancelled':
                    self.status.set('已取消')
                    self.progress.set(0)
                else:
                    self.status.set('处理失败')
                    self.progress.set(0)
                    messagebox.showerror('翻译未完成', value, parent=self.root)
                self.translate_paste_when_ready()
        self.schedule_poll()
        self.show_model_prompt()

    def stop(self):
        self.pending_paste = False
        self.cancel.set()
        self.cancel_button.configure(state='disabled')
        self.status.set('正在取消，等待当前请求返回…')

    def open_result(self):
        if self.result:
            try:
                os.startfile(self.result)
            except OSError:
                messagebox.showinfo('PDF 保存位置', str(self.result), parent=self.root)

    def close(self):
        if self.worker:
            self.stop()
            return
        self.root.destroy()

    def on_destroy(self, event):
        if event.widget is self.root:
            for alarm in (self.poll_alarm, self.startup_check_alarm):
                if alarm is not None:
                    self.root.after_cancel(alarm)


if __name__ == '__main__':
    if WORK_FOLDER.is_dir():
        os.chdir(WORK_FOLDER)
    root = tk.Tk()
    TranslatorApp(root)
    root.mainloop()
