"""Fetch the public Argos model in verified byte ranges for the offline build."""

import hashlib
import shutil
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Event
from tempfile import TemporaryDirectory

from model_store import MODEL_BYTES, MODEL_SHA256, MODEL_URL
from translation_config import check_cancel


def fetch(destination, cancel=None, progress=None):
    import ssl

    import certifi

    cancel = cancel if cancel is not None else Event()
    progress = progress or (lambda *_: None)
    context = ssl.create_default_context(cafile=certifi.where())
    check_cancel(cancel)
    with TemporaryDirectory(prefix='.model-parts-', dir=destination.parent) as work:
        temporary = Path(work)
        assembled = temporary / 'assembled.argosmodel'
        request = urllib.request.Request(MODEL_URL, headers={'Range': 'bytes=0-0', 'Accept-Encoding': 'identity'})
        with urllib.request.urlopen(request, timeout=15, context=context) as response:
            if response.status == 200:
                written = 0
                with assembled.open('wb') as output:
                    while data := response.read(256 * 1024):
                        check_cancel(cancel)
                        written += len(data)
                        if written > MODEL_BYTES:
                            raise RuntimeError('Unexpected model size.')
                        output.write(data)
                        progress(written, MODEL_BYTES)
            else:
                if (response.status != 206
                        or response.headers.get('Content-Range') != f'bytes 0-0/{MODEL_BYTES}'):
                    raise RuntimeError('Unexpected model range.')
        if not assembled.exists():
            fetch_ranges(temporary, assembled, context, cancel, progress)
        check_cancel(cancel)
        with assembled.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != MODEL_SHA256:
                raise RuntimeError('Downloaded Argos archive did not match the published SHA-256.')
        assembled.replace(destination)


def fetch_ranges(temporary, assembled, context, cancel, progress):
    total = MODEL_BYTES
    span = 4 * 1024 * 1024

    def segment(first):
        last = min(first + span, total) - 1
        range_value = f'bytes={first}-{last}'
        output = temporary / str(first)
        expected = last - first + 1
        for attempt in range(4):
            check_cancel(cancel)
            try:
                request = urllib.request.Request(
                    f'{MODEL_URL}?range={first}-{last}',
                    headers={'Range': range_value, 'Accept-Encoding': 'identity'},
                )
                with urllib.request.urlopen(request, timeout=15, context=context) as response, output.open('wb') as stream:
                    if response.headers.get('Content-Range') != f'bytes {first}-{last}/{total}':
                        raise RuntimeError(f'Model server returned the wrong range for {range_value}.')
                    remaining = expected
                    while remaining and (chunk := response.read(min(remaining, 256 * 1024))):
                        check_cancel(cancel)
                        stream.write(chunk)
                        remaining -= len(chunk)
                if remaining:
                    raise RuntimeError(f'Model segment was truncated for {range_value}.')
                return output
            except (OSError, RuntimeError):
                if attempt == 3:
                    raise
                cancel.wait(attempt + 1)

    downloaded = 0
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(segment, first) for first in range(0, total, span)]
        for future in as_completed(futures):
            downloaded += future.result().stat().st_size
            progress(downloaded, total)
    with assembled.open('wb') as target:
        for future in futures:
            check_cancel(cancel)
            with future.result().open('rb') as source:
                shutil.copyfileobj(source, target)


if __name__ == '__main__':
    destination = Path(sys.argv[1])
    fetch(destination, progress=lambda done, total: print(f'{done:,} / {total:,} bytes', flush=True))
    print(f'Verified local model: {destination}', flush=True)
