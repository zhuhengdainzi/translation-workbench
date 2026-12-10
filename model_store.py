import os
import shutil
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from model_updates import BASELINE_MODEL, current_model_version, download_url
from translation_config import check_cancel


MODEL_URL = download_url()
MODEL_SHA256 = '433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab'
MODEL_BYTES = 70743021
MODEL_FILES = (
    'metadata.json', 'sentencepiece.model', 'README.md',
    'model/config.json', 'model/model.bin', 'model/shared_vocabulary.json',
)
MODEL_CACHE = (Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
               / 'TranslatorWorkspace' / 'models')


def model_location(resources, cache=MODEL_CACHE):
    for store in (resources, cache):
        if current_model_version(store) and all(
            (store / 'en-zh' / name).is_file() and (store / 'en-zh' / name).stat().st_size
            for name in MODEL_FILES if name != 'README.md'
        ):
            return store / 'en-zh'
    return None


def extract_model(archive, destination, cancel=None):
    package_root = f"translate-en_zh-{BASELINE_MODEL.replace('.', '_')}"
    with zipfile.ZipFile(archive) as bundle:
        for name in MODEL_FILES:
            if cancel is not None:
                check_cancel(cancel)
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(f'{package_root}/{name}') as source, target.open('wb') as output:
                shutil.copyfileobj(source, output)


def ensure_model(resources, cancel, progress, cache=MODEL_CACHE):
    check_cancel(cancel)
    if model := model_location(resources, cache):
        return model

    from fetch_model import fetch

    try:
        cache.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix='.download-', dir=cache) as scratch:
            staging = Path(scratch)
            archive = staging / 'model.argosmodel'
            progress('首次使用本地翻译，正在下载英译中模型（约 71 MB）', 13)

            def report_download(downloaded, total):
                progress(f'正在下载本地模型 {downloaded / 1e6:.1f} / {total / 1e6:.1f} MB',
                         13 + 11 * downloaded / total)

            fetch(archive, cancel, report_download)
            progress('正在安装本地英译中模型…', 25)
            pending = staging / 'en-zh'
            extract_model(archive, pending, cancel)
            if not model_location(staging, staging) or current_model_version(staging) != BASELINE_MODEL:
                raise ValueError('离线模型文件不完整。')
            check_cancel(cancel)
            target = cache / 'en-zh'
            try:
                if target.exists() and not model_location(cache, cache):
                    target.rename(staging / 'previous')
                pending.rename(target)
            except OSError:
                if not model_location(cache, cache):
                    raise
            return target
    except PermissionError:
        raise ValueError('无法写入本地模型目录。请确认当前 Windows 账户有可用的磁盘空间和写入权限。') from None
    except (OSError, RuntimeError, ValueError, KeyError, zipfile.BadZipFile):
        raise ValueError('离线模型下载或校验失败。请检查网络和磁盘空间，然后重新开始翻译。') from None
