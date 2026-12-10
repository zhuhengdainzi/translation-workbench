from __future__ import annotations

import json
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

from model_store import ensure_model
from translation_config import check_cancel


LOCAL_PROVIDER = '本地翻译'
LOCAL_MODEL = 'Argos 英译简中'
OFFLINE_RESOURCES = Path(__file__).resolve().parent.parent / 'offline'
SENTENCE_BOUNDARY = re.compile(r'(?<=[.!?;])(?:["”)]*)\s+(?=["“(]*[A-Z0-9])')
ABBREVIATION = re.compile(r'(?i)\b(?:fig|no|ref|dr|mr|mrs|ms|prof|vs|al|approx|vol)\.$|\b(?:[A-Za-z]\.){2,}$')
POST_COLUMN = re.compile(r'\bpost[-‐– ]*column derivati[sz]ation\b', re.I)
TERMS = (
    (POST_COLUMN, '柱后衍生', ()),
    (re.compile(r'\bmethod detection limit\b', re.I), '方法检出限', ('方法检测极限', '方法检测限', '方法探测限度')),
    (re.compile(r'\b(?:limit of quantitation|limit of quantification|quantitation limit|quantification limit)\b', re.I),
     '定量限', ('数量限制', '量化限值', '定量极限')),
    (re.compile(r'\bminimum reporting level\b', re.I), '最低报告限', ('最低报告水平', '最小报告水平')),
    (re.compile(r'\bion chromatography\b', re.I), '离子色谱', ('离子色谱学',)),
    (re.compile(r'\bhexavalent chromium\b', re.I), '六价铬', ()),
    (re.compile(r'\bflow cell\b', re.I), '流通池', ('流动单元格',)),
    (re.compile(r'\bpeak area\b', re.I), '峰面积', ('峰区', '峰值区域')),
    (re.compile(r'\bguard column\b', re.I), '保护柱', ('警卫栏',)),
    (re.compile(r'\bmobile phase\b', re.I), '流动相', ()),
    (re.compile(r'\breaction coil\b', re.I), '反应盘管', ()),
)
MEASUREMENT = re.compile(
    r'(?<!\w)[<>≤≥±+−-]?[0-9]+(?:[.,][0-9]+)*\s*(?:[µμu]g/L|mg/L|[µμu]L|mL/min|mmol/L|nm|°\s*C|mL|%)(?![A-Za-z])',
    re.I,
)
MARKER = re.compile(r'Z\s*B\s*O\s*X\s*(\d{3})(?!\d)', re.I)


def sentences(text):
    start = 0
    for boundary in SENTENCE_BOUNDARY.finditer(text):
        end = boundary.start() + len(boundary.group(0).rstrip())
        prefix = text[start:end].strip()
        if prefix and not ABBREVIATION.search(prefix.rstrip('”")')) and not re.fullmatch(r'\d+[.]', prefix):
            yield prefix
            start = boundary.end()
    if final := text[start:].strip():
        yield final


@lru_cache(maxsize=1)
def load_model(resources, model):
    site = resources / 'site'
    if str(site) not in sys.path:
        sys.path.insert(0, str(site))
    try:
        import ctranslate2
        import sentencepiece
    except (ImportError, OSError):
        raise ValueError('本地翻译组件无法加载。请确认使用的是完整的 64 位 Windows 便携包。') from None
    try:
        meta = json.loads((model / 'metadata.json').read_text(encoding='utf-8'))
        tokenizer = sentencepiece.SentencePieceProcessor(
            model_proto=(model / 'sentencepiece.model').read_bytes(),
        )
        files = {path.name: path.read_bytes() for path in (model / 'model').iterdir() if path.is_file()}
        compute = 'int8' if 'int8' in ctranslate2.get_supported_compute_types('cpu') else 'float32'
        translator = ctranslate2.Translator(
            'argos-en-zh', files=files, device='cpu', compute_type=compute,
            inter_threads=1, intra_threads=min(4, os.cpu_count() or 1),
        )
    except (OSError, RuntimeError, ValueError):
        raise ValueError('无法加载本地英译中模型。请用完整的便携包重新解压。') from None
    return tokenizer, translator, meta.get('target_prefix') or ''


def token_chunks(tokens, size=120):
    while len(tokens) > size:
        end = next((index for index in range(size, size - 25, -1) if tokens[index].startswith('▁')), size)
        yield tokens[:end]
        tokens = tokens[end:]
    if tokens:
        yield tokens


def protect_scientific_text(text):
    protected = []
    aliased = bool(POST_COLUMN.search(text) and not re.search(r'\bPCD\b', text, re.I))
    if aliased:
        text = POST_COLUMN.sub('PCD', text)
    if MARKER.search(text):
        return text, protected, aliased

    def replace(match):
        if len(protected) == 999:
            return match.group()
        protected.append(match.group())
        return f'ZBOX{len(protected):03d}'

    return MEASUREMENT.sub(replace, text), protected, aliased


def decode_scientific_text(value, protected):
    if not protected:
        return value
    ids = [int(match[1]) for match in MARKER.finditer(value)]
    if sorted(ids) != list(range(1, len(protected) + 1)):
        return None
    return MARKER.sub(lambda match: protected[int(match[1]) - 1], value)


def correct_terminology(source, translation, aliased):
    if aliased:
        translation = re.sub(r'[PＰ][CＣ][DＤ]', '柱后衍生', translation, flags=re.I)
    for english, chinese, alternatives in TERMS:
        if english.fullmatch(source.strip()):
            return chinese
        if english.search(source):
            for alternative in alternatives:
                translation = translation.replace(alternative, chinese)
    return translation

def infer(texts, tokenizer, translator, target, cancel):
    jobs = [
        (index, pieces)
        for index, text in enumerate(texts)
        for line in sentences(text)
        for pieces in token_chunks(tokenizer.encode(line, out_type=str))
    ]
    translations = [[] for _ in texts]
    for start in range(0, len(jobs), 20):
        check_cancel(cancel)
        group = jobs[start:start+20]
        result = translator.translate_batch(
            [tokens for _, tokens in group],
            target_prefix=[[target]] * len(group) if target else None,
            beam_size=3, replace_unknowns=True, max_batch_size=640, batch_type='tokens',
            max_decoding_length=280,
        )
        for (index, _), entry in zip(group, result, strict=True):
            tokens = entry.hypotheses[0]
            if target and tokens and tokens[0] == target:
                tokens = tokens[1:]
            translations[index].append(tokenizer.decode(tokens).replace('▁', '').strip())
    return [''.join(parts) for parts in translations]


class LocalTranslator:
    def __init__(self, resources=OFFLINE_RESOURCES):
        self.resources = resources

    def translate_many(self, texts, cancel, progress):
        check_cancel(cancel)
        if not (self.resources / 'site').is_dir():
            raise ValueError('缺少本地翻译运行组件。请完整解压 Windows 便携包后再打开软件。')
        model = ensure_model(self.resources, cancel, progress)
        progress('正在加载本地英译中模型', 25)
        tokenizer, translator, target = load_model(self.resources, model)
        output = [''] * len(texts)
        for offset in range(0, len(texts), 12):
            check_cancel(cancel)
            batch = texts[offset:offset+12]
            guarded = [protect_scientific_text(text) for text in batch]
            draft = infer([text for text, _, _ in guarded], tokenizer, translator, target, cancel)
            translations = [decode_scientific_text(value, measurements)
                            for value, (_, measurements, _) in zip(draft, guarded, strict=True)]
            retry = [index for index, value in enumerate(translations) if value is None]
            if retry:
                fallback = infer([batch[index] for index in retry], tokenizer, translator, target, cancel)
                for index, value in zip(retry, fallback, strict=True):
                    translations[index] = value
            for index, value in enumerate(translations):
                output[offset + index] = correct_terminology(batch[index], value, guarded[index][2])
                if not output[offset + index]:
                    raise ValueError(f'本地模型未能翻译第 {offset + index + 1} 个文本单元。')
            done = min(offset + len(batch), len(texts))
            progress(f'本地翻译  {done} / {len(texts)} 个文本单元', 25 + 62 * done / len(texts))
        check_cancel(cancel)
        return output
