import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from app_version import APP_VERSION


HERE = Path(__file__).parent.resolve()
ROOT = HERE.parent
STAGE = ROOT / '构建'
BUNDLE = STAGE / 'Translator'
RUNTIME = BUNDLE / 'runtime'
OFFLINE = BUNDLE / 'offline'
WHEELHOUSE = STAGE / '离线依赖'
SOURCE = Path(sys.executable).parent
DEPENDENCIES = {
    'certifi', 'cffi', 'charset_normalizer', 'cryptography', 'packaging', 'pdfminer',
    'pdfminer_six', 'pdfplumber', 'PIL', 'pillow', 'pycparser', 'pypdf', 'pypdfium2',
    'pypdfium2_cfg', 'pypdfium2_raw', 'reportlab', 'typing_extensions',
}
MODEL_SHA256 = '433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab'
MODEL_URL = 'https://data.argosopentech.com/argospm/v1/translate-en_zh-1_9.argosmodel'


def ignored_std(parent, names):
    skip = {'__pycache__', 'test', 'tests', 'ensurepip', 'site-packages', 'idlelib', 'turtledemo', 'venv'}
    return skip.intersection(names)


def stage():
    RUNTIME.mkdir(parents=True, exist_ok=True)
    for path in SOURCE.iterdir():
        if path.suffix in {'.exe', '.dll'} or path.name == 'LICENSE.txt':
            shutil.copy2(path, RUNTIME / path.name)
    for directory in ('DLLs', 'tcl', 'Lib'):
        shutil.copytree(SOURCE / directory, RUNTIME / directory, dirs_exist_ok=True, ignore=ignored_std)
    site = RUNTIME / 'Lib' / 'site-packages'
    site.mkdir(exist_ok=True)
    for path in (SOURCE / 'Lib' / 'site-packages').iterdir():
        prefix = path.name.split('-', 1)[0].split('.', 1)[0]
        if prefix not in DEPENDENCIES and not path.name.startswith('_cffi_backend.'):
            continue
        if path.is_dir():
            shutil.copytree(path, site / path.name, dirs_exist_ok=True, ignore=ignored_std)
        else:
            shutil.copy2(path, site / path.name)
    app = BUNDLE / 'app'
    app.mkdir(exist_ok=True)
    for name in ('app.py', 'translate.py', 'settings.py', 'positioned.py', 'local_engine.py', 'model_updates.py',
                 'glossary.py', 'translation_config.py', 'app_version.py'):
        shutil.copy2(HERE / name, app / name)
    shutil.copy2(HERE / '使用说明.txt', BUNDLE / '使用说明.txt')
    launcher = BUNDLE / '译文工作台.exe'
    csc = Path('C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe')
    subprocess.run([
        str(csc), '/nologo', '/target:winexe', '/optimize+', '/codepage:65001',
        '/out:' + str(launcher), '/reference:System.Windows.Forms.dll', str(HERE / 'Launcher.cs'),
    ], check=True)


def stage_offline():
    site = OFFLINE / 'site'
    site.mkdir(parents=True, exist_ok=True)
    if not all((site / name).is_dir() for name in ('ctranslate2-4.9.2.dist-info', 'sentencepiece-0.2.1.dist-info', 'numpy', 'yaml')):
        subprocess.run([
            sys.executable, '-m', 'pip', '--isolated', 'install', '--disable-pip-version-check',
            '--no-index', '--no-compile', '--find-links', str(WHEELHOUSE), '--target', str(site),
            'ctranslate2==4.9.2', 'sentencepiece==0.2.1',
        ], check=True)
    archives = sorted(WHEELHOUSE.glob('*.argosmodel'))
    model_package = next((path for path in archives if file_sha256(path) == MODEL_SHA256), None)
    if model_package is None:
        raise ValueError(f'No verified Argos package found under {WHEELHOUSE}. Expected {MODEL_URL}.')
    destination = OFFLINE / 'en-zh'
    with zipfile.ZipFile(model_package) as archive:
        for item in archive.infolist():
            path = Path(item.filename)
            parts = path.parts
            if item.is_dir() or len(parts) < 2 or any(part in ('..', '.', '') for part in parts):
                continue
            relative = Path(*parts[1:])
            if not (len(relative.parts) == 2 and relative.parts[0] == 'model'
                    or len(relative.parts) == 1 and relative.name.lower() in (
                        'metadata.json', 'sentencepiece.model', 'readme.md', 'readme.txt', 'license', 'license.txt')):
                continue
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source, target.open('wb') as output:
                shutil.copyfileobj(source, output)
    required = ('metadata.json', 'sentencepiece.model', 'model/model.bin')
    if not all((destination / path).is_file() for path in required):
        raise ValueError('Argos package is missing model or tokenizer files.')
    notices = (
        'Local English → Simplified Chinese model: Argos translate-en_zh 1.9.\n'
        f'Model distribution: {MODEL_URL}\nModel package SHA-256: {MODEL_SHA256}\n'
        'Original OPUS-MT model by Jörg Tiedemann and Santhosh Thottingal.\n'
        'Creative Commons Attribution 4.0: https://creativecommons.org/licenses/by/4.0/\n'
        'See en-zh/README.md for the model attribution supplied by Argos Translate.\n'
        'Runtime: CTranslate2, SentencePiece, NumPy and PyYAML.\n'
        'Runtime licence notices are included in offline/site package metadata.\n'
        'Only the model, tokenizer and notices are extracted from the Argos package.\n'
    )
    (OFFLINE / 'THIRD-PARTY-NOTICES.txt').write_text(notices, encoding='utf-8')


def file_sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def release_version(previous, fingerprint, initial):
    if not previous:
        return initial
    version = previous['version']
    if previous['fingerprint'] == fingerprint:
        return version
    major, minor, patch = (int(part) for part in version.split('.'))
    return f'{major}.{minor}.{patch+1}'


def archive():
    destination = ROOT / '译文工作台_Windows便携版_本地翻译版.zip'
    release_record = STAGE / '软件发布记录.json'
    files = [path for path in (BUNDLE / 'app').glob('*.py') if path.name != 'app_version.py']
    files.extend(BUNDLE / name for name in ('译文工作台.exe', '使用说明.txt', 'offline/en-zh/metadata.json'))
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.relative_to(BUNDLE).as_posix().encode('utf-8'))
        digest.update(path.read_bytes())
    fingerprint = digest.hexdigest()
    previous = json.loads(release_record.read_text(encoding='utf-8')) if release_record.is_file() else {}
    version = release_version(previous, fingerprint, APP_VERSION)
    version_file = f"# Updated by package.py when a release changes.\nAPP_VERSION = {version!r}\n"
    (BUNDLE / 'app' / 'app_version.py').write_text(version_file, encoding='utf-8')
    temporary = STAGE / 'package.tmp'
    with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        for path in sorted(BUNDLE.rglob('*')):
            if path.is_file() and '__pycache__' not in path.parts:
                target.write(path, path.relative_to(STAGE))
    temporary.replace(destination)
    pending = release_record.with_suffix('.tmp')
    pending.write_text(json.dumps({'version': version, 'fingerprint': fingerprint}, indent=2) + '\n', encoding='utf-8')
    pending.replace(release_record)
    (HERE / 'app_version.py').write_text(version_file, encoding='utf-8')
    print(destination, destination.stat().st_size, f'v{version}')


if __name__ == '__main__':
    stage()
    stage_offline()
    if '--stage-only' not in sys.argv:
        archive()
