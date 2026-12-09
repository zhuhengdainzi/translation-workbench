import json
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

MODEL_INDEX = 'https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json'
OFFICIAL_DOWNLOAD = 'https://data.argosopentech.com/argospm/v1/'
BASELINE_MODEL = '1.9'


@dataclass(frozen=True)
class ModelRelease:
    version: str
    url: str


def version_key(version):
    if not isinstance(version, str) or not re.fullmatch(r'\d{1,5}(?:\.\d{1,5}){0,4}', version):
        raise ValueError('无效的模型版本号。')
    return tuple(int(part) for part in version.split('.')) + (0,) * (4 - version.count('.'))


def current_model_version(resources):
    try:
        directory = resources / 'en-zh'
        if not (directory / 'model' / 'model.bin').is_file() or not (directory / 'sentencepiece.model').is_file():
            return None
        model = json.loads((directory / 'metadata.json').read_text(encoding='utf-8'))
        if model.get('from_code') == 'en' and model.get('to_code') == 'zh':
            version = model.get('package_version')
            version_key(version)
            return version
    except (OSError, ValueError, AttributeError):
        pass
    return None


def download_url(version=None):
    version = version or BASELINE_MODEL
    version_key(version)
    return OFFICIAL_DOWNLOAD + f"translate-en_zh-{version.replace('.', '_')}.argosmodel"


def official_link(url, version):
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
        name = f"translate-en_zh-{version.replace('.', '_')}.argosmodel"
        return (parsed.scheme == 'https' and not parsed.username and not parsed.password
                and parsed.port in (None, 443) and not parsed.query and not parsed.fragment
                and ((parsed.hostname == 'argos-net.com' and parsed.path == '/v1/' + name)
                     or (parsed.hostname == 'data.argosopentech.com' and parsed.path == '/argospm/v1/' + name)))
    except ValueError:
        return False


def choose_latest(index):
    if not isinstance(index, list):
        raise ValueError('官方模型索引格式不可识别。')
    releases = []
    for package in index:
        if not isinstance(package, dict) or package.get('from_code') != 'en' or package.get('to_code') != 'zh':
            continue
        version = package.get('package_version')
        try:
            order = version_key(version)
        except ValueError:
            continue
        links = package.get('links')
        if not isinstance(links, list):
            continue
        link = next((value for value in links if official_link(value, version)), None)
        if link:
            releases.append((order, ModelRelease(version, link)))
    if not releases:
        raise ValueError('官方模型索引没有可识别的英译简中版本。')
    return max(releases, key=lambda match: match[0])[1]


def latest_model_release():
    import ssl
    import urllib.request

    import certifi

    request = urllib.request.Request(MODEL_INDEX, headers={
        'Accept': 'application/json, text/plain',
        'User-Agent': 'TranslationWorkspace model-update-check',
    })
    context = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(request, timeout=8, context=context) as response:
        data = response.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError('官方模型索引超出大小限制。')
    return choose_latest(json.loads(data))
