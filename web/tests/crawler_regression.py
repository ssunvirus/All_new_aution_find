"""Run unchanged crawlers against fixed HTTP responses in isolated directories."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
import zipfile

import openpyxl
from PIL import Image
import requests

ROOT = Path(__file__).resolve().parents[2]
image = io.BytesIO()
Image.new('RGB', (640, 480), 'navy').save(image, format='JPEG', quality=95)
IMAGE = image.getvalue()


class Response:
    status_code = 200
    text = '<h1>Regression Auction</h1>'
    content = IMAGE

    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def get(_session, url, **_kwargs):
    if '/live/list/' in url:
        return Response({'success': True, 'data': {'list': [{
            'LOT_NO': 1, 'ARTIST_NAME_JSON': {'ko': 'Artist'},
            'LOT_TITLE_JSON': {'ko': 'Artwork'}, 'LOT_IMG_PATH': '/test',
            'LOT_IMG_NAME': 'art.jpg', 'MAX_BID_PRICE': 1000,
        }]}})
    return Response({'data': []})


def post(_session, url, **_kwargs):
    if 'seoulauction' in url:
        return Response({'data': {'list': []}})
    return Response({'code': '00', 'data': [{
        'lot_num': 1, 'artist_name': 'Artist', 'title': 'Artwork',
        'img_file_name': 'art.jpg', 'auc_date': '2026-06-24 16:00:00',
        'price_hammer': 1000,
    }]})


def run(source, name, directory, kind):
    previous = Path.cwd()
    argv = sys.argv
    try:
        os.chdir(directory)
        sys.argv = [name, '199', 'all', kind]
        with patch.object(requests.Session, 'get', get), patch.object(requests.Session, 'post', post):
            exec(compile(source, name, 'exec'), {'__name__': '__main__'})
        excel, = Path('.').glob('*.xlsx')
        archive, = Path('.').glob('*.zip')
        workbook = openpyxl.load_workbook(excel)
        assert workbook.active.max_row == 2
        assert len(workbook.active._images) == 1
        with zipfile.ZipFile(archive) as z:
            assert len(z.namelist()) == 1
            assert z.read(z.namelist()[0]) == IMAGE
        with zipfile.ZipFile(excel) as z:
            # Workbook core metadata includes wall-clock creation timestamps.
            contents = {n: z.read(n) for n in z.namelist() if n != 'docProps/core.xml'}
        return excel.name, archive.name, contents
    finally:
        os.chdir(previous)
        sys.argv = argv


if __name__ == '__main__':
    # Do not replace stdout: the original scripts configure its UTF-8 encoding.
    for name, kind in [('TEST.PY', '1'), ('K_TEST.PY', '1'), ('K_TEST.PY', '2'), ('K_TEST.PY', '4')]:
        baseline = subprocess.check_output(['git', 'show', f'HEAD:{name}'], cwd=ROOT).decode('utf-8')
        current = (ROOT / name).read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory(prefix='auction-baseline-') as old, tempfile.TemporaryDirectory(prefix='auction-job-') as new:
            expected = run(baseline, name, old, kind)
            actual = run(current, name, new, kind)
            assert actual == expected, (name, kind)
        print(f'PASS {name} kind={kind}: workbook XML/styles/embedded image unchanged; ZIP original image bytes identical')
