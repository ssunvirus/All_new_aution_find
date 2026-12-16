"""One local task at a time; the legacy web application is not imported."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from html import unescape
from pathlib import Path
import re
import shutil
import tempfile
import threading
from uuid import uuid4
import zipfile

from . import k_auction, seoul
from .auth import AppError, Cancelled, HttpSession, KSession, BASE


@dataclass(frozen=True)
class CrawlOptions:
    company: str
    target: str
    year: str | None
    output_dir: Path


class Engine:
    def __init__(self):
        self.k = KSession()

    def close(self):
        self.k.close()

    def crawl(self, options, notify, cancel):
        """Preserve original image bytes, workbook layout and ZIP compression."""
        output_dir = options.output_dir.resolve()
        if not output_dir.is_dir():
            raise AppError('저장 폴더가 없습니다. 연결된 드라이브에서 다시 선택하세요.')
        self.k.http.cancel = cancel
        with HttpSession(cancel) as public:
            notify('경매 검색 및 작품 정보 조회 중…', -1)
            module, lots, title, auction_date, number = self._fetch(options, public, notify)
            self._cancel(cancel)
            if not lots:
                raise AppError('작품 데이터가 없습니다. 경매번호와 유형을 확인하세요.')
            if any(not isinstance(lot, dict) for lot in lots):
                raise AppError('작품 API 구조가 변경되었습니다.')
            output, archive, image_dest = self._result_paths(output_dir, options.company, auction_date, number, title, module)
            sheet = module.sanitize_sheet_title(title) or 'Auction'
            notify(f'{title} · 작품 {len(lots)}개', -1)
            notify(f'자동 파일명: {output.name}', -1)
            # Task scratch data is never created next to the executable.
            with tempfile.TemporaryDirectory(prefix='auction-desktop-') as work:
                folder = Path(work) / 'images'
                folder.mkdir()
                images, failures = self._images(options, lots, module, folder, notify, cancel)
                self._cancel(cancel)
                if options.company != 'seoul' and not self.k.check():
                    raise AppError('로그인이 만료됐습니다. 다시 로그인한 후 수집하세요.')
                notify('엑셀 작성 및 이미지 삽입 중…', -1)
                workbook = module.make_workbook(lots, images, sheet, notify)
                pending_excel = output.parent / ('.acd-' + uuid4().hex + '.xlsx')
                pending_zip = output.parent / ('.acd-' + uuid4().hex + '.zip')
                pending_images = output.parent / ('.acd-' + uuid4().hex)
                created = []
                try:
                    # Stage on the destination volume; publishing uses non-overwrite rename.
                    workbook.save(pending_excel)
                    workbook.close()
                    self._cancel(cancel)
                    notify('원본 이미지 ZIP 생성 중…', -1)
                    with zipfile.ZipFile(pending_zip, 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as z:
                        for image in folder.iterdir():
                            self._cancel(cancel)
                            z.write(image, arcname=image.name)
                    shutil.copytree(folder, pending_images)
                    self._cancel(cancel)
                    for source, dest in [(pending_images, image_dest), (pending_zip, archive), (pending_excel, output)]:
                        if dest.exists():
                            raise AppError('저장 중 같은 이름의 결과가 생성됐습니다. 다시 수집하면 새 번호로 저장합니다.')
                        source.rename(dest)
                        created.append(dest)
                except BaseException:
                    # Only results created by this task are removed on a failed publication.
                    for item in created:
                        self._remove(item)
                    raise
                finally:
                    for item in (pending_excel, pending_zip, pending_images):
                        self._remove(item)
                unknown = sum(k_auction.classify_result(x)[1] == '결과 확인 불가' for x in lots) if options.company != 'seoul' else 0
                notify(f'저장 완료 · 이미지 실패 {failures}개 · 결과 확인 불가 {unknown}개', 100)
                return str(output), failures, unknown

    @staticmethod
    def _result_paths(directory, company, auction_date, number, title, module):
        # Use the auction's date, never today's collection date as a substitute.
        match = re.search(r'(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})', str(auction_date or ''))
        date = f'{match[1]}-{int(match[2]):02d}-{int(match[3]):02d}' if match else '날짜미확인'
        auction = {'seoul': '서울옥션', '1': '케이옥션_메이저', '2': '케이옥션_프리미엄', '4': '케이옥션_위클리'}[company]
        stem = f'{date}_{auction}_{number}_{module.sanitize_filename(title)}_경매결과'
        index = 1
        while True:
            name = stem if index == 1 else f'{stem}_{index}'
            excel = directory / (name + '.xlsx')
            archive = directory / (name + '.zip')
            images = directory / (name + '_작품사진')
            if not any(path.exists() for path in (excel, archive, images)):
                return excel, archive, images
            index += 1

    @staticmethod
    def _remove(path):
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            # An unplugged removable drive may require manual cleanup after reconnection.
            pass

    @staticmethod
    def _cancel(cancel):
        if cancel.is_set():
            raise Cancelled('작업을 취소했습니다.')

    def _fetch(self, options, public, notify):
        target = options.target.strip()
        if options.company == 'seoul':
            if target.isdigit():
                number = int(target)
            else:
                match = seoul.find_auction_by_date(target, public, options.year)
                if not match:
                    raise AppError('해당 날짜·제목의 서울옥션 경매를 찾지 못했습니다.')
                number = match['SALE_NO']
            info = seoul.fetch_auction_metadata(number, public) or {}
            titles = seoul.parse_json_field(info.get('TITLE_JSON'))
            title = titles.get('ko') or titles.get('en') or f'서울옥션 {number}번 경매'
            response = public.get(f'https://www.seoulauction.com/api/auction/live/list/{number}', params={'size': 500})
            response.raise_for_status()
            data = response.json()
            if not data.get('success') or not isinstance(data.get('data'), dict):
                raise AppError('서울옥션 작품 정보를 읽을 수 없습니다.')
            lots = data['data'].get('list')
            if not isinstance(lots, list):
                raise AppError('서울옥션 작품 API 구조가 변경되었습니다.')
            return seoul, lots, title, info.get('TO_DT') or info.get('FROM_DT'), number

        if not self.k.check():
            raise AppError('케이옥션 로그인이 필요하거나 세션이 만료됐습니다.')
        kind = options.company
        name = {'1': 'Major', '2': 'Premium', '4': 'Weekly'}[kind]
        self.k.use_korean()
        http = self.k.http
        if target.isdigit():
            number = int(target)
        else:
            match = k_auction.find_auction_by_date(target, http, options.year, kind)
            if not match:
                raise AppError('해당 날짜·제목의 케이옥션 경매를 찾지 못했습니다.')
            number = int(match['auc_num'])
        url = f'{BASE}/Auction/{name}/{number}'
        page = http.get(url)
        page.raise_for_status()
        match = re.search(r'<h1[^>]*>(.*?)</h1>', page.text, re.S)
        title = unescape(re.sub('<[^>]+>', '', match.group(1))).strip() if match else f'케이옥션 {number} {name}'
        response = http.post(f'{BASE}/api/Auction/{kind}/{number}',
                             json={'page': 1, 'page_size': 500, 'page_type': 'P', 'artist_sort': ''},
                             headers={'Referer': url, 'X-Requested-With': 'XMLHttpRequest'})
        response.raise_for_status()
        data = response.json()
        lots = data.get('data')
        if data.get('code') != '00' or not isinstance(lots, list):
            raise AppError('케이옥션 작품 정보를 읽을 수 없습니다.')
        if any(isinstance(x, dict) and x.get('is_login') is not None and x.get('is_login') is not True for x in lots) or not self.k.check():
            self.k.clear()
            raise AppError('작품 응답의 로그인 상태가 확인되지 않습니다. 다시 로그인하세요.')
        if lots and isinstance(lots[0], dict) and int(lots[0].get('total_count') or len(lots)) > len(lots):
            raise AppError('작품 수가 한 번의 조회 범위를 초과했습니다. 일부만 저장하지 않고 중단했습니다.')
        # Preserve auction number for the original image URL constructor.
        for lot in lots:
            if not isinstance(lot, dict):
                raise AppError('케이옥션 작품 API 구조가 변경되었습니다.')
            lot['_desktop_auc_num'] = number
        if lots and all(k_auction.classify_result(x)[0] is None for x in lots):
            notify('낙찰가가 전부 0 또는 미제공입니다. 유찰로 단정하지 않고 결과 확인 불가로 기록합니다.', -1)
        auction_date = next((lot.get('auc_date') for lot in lots if lot.get('auc_date')), None)
        return k_auction, lots, title, auction_date, number

    def _images(self, options, lots, module, folder, notify, cancel):
        images = {}
        failed = 0
        local = threading.local()
        sessions = []
        lock = threading.Lock()

        def download(lot):
            self._cancel(cancel)
            if not hasattr(local, 'http'):
                local.http = HttpSession(cancel)
                with lock:
                    sessions.append(local.http)
            if options.company == 'seoul':
                return module.download_image(lot, str(folder), local.http)
            return module.download_image(lot, str(folder), lot['_desktop_auc_num'], options.company, local.http)

        # Original parallel download model; authentication cookies never enter these sessions.
        try:
            with ThreadPoolExecutor(max_workers=10) as pool:
                futures = [pool.submit(download, lot) for lot in lots]
                try:
                    for count, future in enumerate(as_completed(futures), 1):
                        self._cancel(cancel)
                        lot, status, image = future.result()
                        if image:
                            images[lot] = image
                        else:
                            failed += 1
                        notify(f'작품 이미지 수집 {count}/{len(lots)} · 실패 {failed}개', int(count / len(lots) * 100))
                except BaseException:
                    for future in futures:
                        future.cancel()
                    raise
        finally:
            for session in sessions:
                session.close()
        return images, failed
