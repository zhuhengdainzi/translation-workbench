"""Fetch the public Argos model in verified byte ranges for the offline build."""

import hashlib
import re
import shutil
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from package import MODEL_SHA256, MODEL_URL


def fetch(destination):
    with urllib.request.urlopen(urllib.request.Request(
        MODEL_URL, headers={'Range': 'bytes=0-0', 'Accept-Encoding': 'identity'},
    ), timeout=20) as response:
        content_range = response.headers.get('Content-Range', '')
        match = re.fullmatch(r'bytes 0-0/(\d+)', content_range)
        if not match:
            raise RuntimeError(f'Model server did not honor byte ranges ({response.status}).')
        total = int(match.group(1))
    print(f'Downloading and verifying {total:,} bytes of public model data.', flush=True)
    span = 4 * 1024 * 1024
    temporary = destination.parent / 'model-range-cache'
    temporary.mkdir(exist_ok=True)

    def segment(first):
        last = min(first + span, total) - 1
        range_value = f'bytes={first}-{last}'
        output = temporary / str(first)
        expected = last - first + 1
        if output.is_file() and output.stat().st_size == expected:
            return output
        pending = output.with_suffix('.partial')
        for attempt in range(4):
            try:
                request = urllib.request.Request(
                    f'{MODEL_URL}?range={first}-{last}',
                    headers={'Range': range_value, 'Accept-Encoding': 'identity'},
                )
                with urllib.request.urlopen(request, timeout=45) as response, pending.open('wb') as stream:
                    if response.headers.get('Content-Range') != f'bytes {first}-{last}/{total}':
                        raise RuntimeError(f'Model server returned the wrong range for {range_value}.')
                    shutil.copyfileobj(response, stream)
                if pending.stat().st_size != expected:
                    raise RuntimeError(f'Model segment was truncated for {range_value}.')
                pending.replace(output)
                print(f'Verified length of segment at {first:,}.', flush=True)
                return output
            except (OSError, RuntimeError):
                if attempt == 3:
                    raise
                time.sleep(attempt + 1)

    with ThreadPoolExecutor(max_workers=10) as pool:
        parts = list(pool.map(segment, range(0, total, span)))
    assembled = temporary / 'assembled.argosmodel'
    with assembled.open('wb') as target:
        for path in parts:
            with path.open('rb') as source:
                shutil.copyfileobj(source, target)
    with assembled.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != MODEL_SHA256:
            raise RuntimeError('Downloaded Argos archive did not match the published SHA-256.')
    assembled.replace(destination)
    print(f'Verified local model: {destination}', flush=True)


if __name__ == '__main__':
    fetch(Path(sys.argv[1]))
