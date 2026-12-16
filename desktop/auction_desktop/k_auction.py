"""Ported from K_TEST.PY; original API helpers, image handling and Excel layout."""
import json
import os
import re
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.drawing.image import Image as OpenpyxlImage
from PIL import Image as PILImage

def date_matches(dt_str, target_date_input, target_year=None):
    """
    체크할 날짜 문자열(예: '2026-06-24 16:00:00')이 
    사용자가 입력한 타겟 날짜(예: '6_24', '6/24', '2026-06-24')와 일치하는지 비교합니다.
    """
    if not dt_str or not target_date_input:
        return False
    target = str(target_date_input).strip().replace('/', '_').replace('-', '_')
    match = re.match('(\\d{4})-(\\d{2})-(\\d{2})', dt_str)
    if not match:
        return False
    year, month, day = match.groups()
    if target_year and str(year) != str(target_year):
        return False
    m_int, d_int = (int(month), int(day))
    candidates = [f'{m_int}_{d_int}', f'{month}_{day}', f'{year}_{month}_{day}', f'{year}_{m_int}_{d_int}', f'{month}_{d_int}', f'{m_int}_{day}']
    return target in candidates

def find_auction_by_date(target_date_input, session, target_year=None, auc_kind='1'):
    """
    케이옥션 경매 일정 목록을 조회하여 날짜 혹은 타이틀에 부합하는 경매 정보를 찾습니다.
    """
    if auc_kind == '2':
        schedule_type = 'Premium'
    elif auc_kind == '4':
        schedule_type = 'Weekly'
    else:
        schedule_type = 'Major'
    url = f'https://www.k-auction.com/api/Auction/Schedule/{schedule_type}'
    params = {'page': 1, 'page_size': 200}
    headers_api = {'Accept': 'application/json, text/javascript, */*; q=0.01', 'Content-Type': 'application/json; charset=utf-8', 'X-Requested-With': 'XMLHttpRequest'}
    try:
        response = session.post(url, json=params, headers=headers_api, timeout=10)
        if response.status_code == 200:
            data = response.json()
            schedules = data.get('data', [])
            for s in schedules:
                end_date = s.get('auc_end_date', '')
                start_date = s.get('auc_start_date', '')
                if date_matches(end_date, target_date_input, target_year) or date_matches(start_date, target_date_input, target_year):
                    return s
            cleaned_target = str(target_date_input).strip()
            target_variants = [cleaned_target, cleaned_target.replace('/', '_'), cleaned_target.replace('_', '/'), cleaned_target.replace('-', '/')]
            for s in schedules:
                if target_year:
                    end_date = s.get('auc_end_date', '')
                    if end_date:
                        match = re.match('(\\d{4})', end_date)
                        if match and match.group(1) != str(target_year):
                            continue
                title = s.get('auc_title') or ''
                title_kr = s.get('auc_title_kr') or ''
                title_lower = title.lower()
                title_kr_lower = title_kr.lower()
                for variant in target_variants:
                    v_low = variant.lower()
                    if v_low in title_lower or v_low in title_kr_lower:
                        return s
    except Exception as e:
        pass
    return None

def sanitize_sheet_title(title):
    """
    엑셀 시트 탭 이름에 사용할 수 없는 문자(\\ / ? * : [ ])를 제거하고 31자로 제한합니다.
    """
    clean_title = re.sub('[\\\\/?*:[\\]]', '', title)
    return clean_title[:31].strip()

def format_date_to_md(date_str):
    """
    '2026-06-24 16:00:00' 포맷의 날짜를 '6_24' 형태로 변환합니다.
    """
    if not date_str:
        return ''
    match = re.match('(\\d{4})-(\\d{2})-(\\d{2})', date_str)
    if match:
        _, month, day = match.groups()
        return f'{int(month)}_{int(day)}'
    return ''

def download_image(lot, folder_path, auc_num, auc_kind, session):
    """
    케이옥션 작품의 고화질 이미지를 다운로드합니다.
    """
    lot_no = lot.get('lot_num')
    artist_name = lot.get('artist_name')
    artist_name = artist_name.strip() if artist_name else ''
    if not artist_name:
        artist_name = 'Unknown'
    title = lot.get('title')
    title = title.strip() if title else ''
    if not title:
        title = '무제'
    img_name = lot.get('img_file_name')
    thum_name = lot.get('thum_file_name')
    if not img_name:
        return (lot_no, 'No image file name', None)
    artist_clean = sanitize_filename(artist_name)
    title_clean = sanitize_filename(title)
    filename = f'[Lot {lot_no:03d}] {artist_clean} - {title_clean}.jpg'
    dest_path = os.path.join(folder_path, filename)
    if os.path.exists(dest_path) and os.path.getsize(dest_path) > 0:
        return (lot_no, 'Skipped (Already exists)', dest_path)
    auc_num_int = int(auc_num)
    if auc_kind == '2':
        img_url = f'https://images.k-auction.com/www/KMall/Work/{auc_num_int:04d}/{img_name}'
    elif auc_kind == '4':
        img_url = f'https://images.k-auction.com/www/Konline/Work/{auc_num_int:04d}/{img_name}'
    else:
        img_url = f'https://images.k-auction.com/www/Work/{auc_num_int:04d}/{img_name}'
    try:
        r = session.get(img_url, timeout=15)
        if r.status_code == 200:
            with open(dest_path, 'wb') as f:
                f.write(r.content)
            return (lot_no, 'Success', dest_path)
        else:
            if auc_kind == '2' and thum_name:
                backup_url = f'https://images.k-auction.com/www/KMall/Work/{auc_num_int:04d}/{thum_name}'
            elif auc_kind == '4' and thum_name:
                backup_url = f'https://images.k-auction.com/www/Konline/Work/{auc_num_int:04d}/{thum_name}'
            else:
                backup_url = f'https://images.k-auction.com/www/Work/{auc_num_int:04d}/T/{img_name}'
            r_backup = session.get(backup_url, timeout=15)
            if r_backup.status_code == 200:
                with open(dest_path, 'wb') as f:
                    f.write(r_backup.content)
                return (lot_no, 'Success (Thumbnail fallback)', dest_path)
            return (lot_no, f'HTTP Error {r.status_code}', None)
    except Exception as e:
        return (lot_no, f'Error: {e}', None)

def make_workbook(lots, lot_image_paths, sheet_tab_title, notify=None):
    parsed_lots = []
    for lot in lots:
        lot_no = lot.get('lot_num')
        artist_name = lot.get('artist_name')
        artist_name = artist_name.strip() if artist_name else ''
        title = lot.get('title')
        title = title.strip() if title else ''
        mate = lot.get('material')
        mate = mate.strip() if mate else ''
        year = lot.get('make_date', '')
        if not year:
            year = ''
        else:
            year = str(year).strip()
        size = lot.get('size')
        size = size.strip() if size else ''
        price_from = lot.get('price_estimated_low')
        price_to = lot.get('price_estimated_high')
        start_price = lot.get('price_start')
        bid_price, result = classify_result(lot)
        parsed_lots.append({'lot_no': lot_no, 'artist_name': artist_name, 'title': title, 'mate': mate, 'year': year, 'size': size, 'price_from': price_from, 'price_to': price_to, 'start_price': start_price, 'bid_price': bid_price, 'result': result})
    pass
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_tab_title
    ws.views.sheetView[0].showGridLines = True
    font_family = '맑은 고딕'
    header_font = Font(name=font_family, size=11, bold=True, color='FFFFFF')
    data_font = Font(name=font_family, size=10)
    header_fill = PatternFill(start_color='8B0000', end_color='8B0000', fill_type='solid')
    even_row_fill = PatternFill(start_color='FFF5F5', end_color='FFF5F5', fill_type='solid')
    sold_font = Font(name=font_family, size=10, bold=True, color='8B0000')
    sold_fill = PatternFill(start_color='FFE4E1', end_color='FFE4E1', fill_type='solid')
    unsold_font = Font(name=font_family, size=10, color='757575')
    unsold_fill = PatternFill(start_color='F5F5F5', end_color='F5F5F5', fill_type='solid')
    align_center = Alignment(horizontal='center', vertical='center')
    align_left = Alignment(horizontal='left', vertical='center')
    align_right = Alignment(horizontal='right', vertical='center')
    thin_border_side = Side(border_style='thin', color='E0D0D0')
    thin_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)
    headers = ['Lot', '이미지', '작가명', '작품명', '재료/기법', '제작년도', '크기', '추정가 최저(KRW)', '추정가 최고(KRW)', '시작가(KRW)', '낙찰가(KRW)', '결과']
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = align_center
        cell.border = thin_border
    for row_idx, row_data in enumerate(parsed_lots, start=2):
        row_fill = even_row_fill if row_idx % 2 == 0 else None
        ws.row_dimensions[row_idx].height = 45
        lot_no = row_data['lot_no']
        values = [lot_no, '', row_data['artist_name'], row_data['title'], row_data['mate'], row_data['year'], row_data['size'], row_data['price_from'], row_data['price_to'], row_data['start_price'], row_data['bid_price'], row_data['result']]
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.font = data_font
            cell.border = thin_border
            if row_fill:
                cell.fill = row_fill
            if col_idx in [1, 6]:
                cell.alignment = align_center
            elif col_idx in [8, 9, 10, 11]:
                cell.alignment = align_right
                if val is not None:
                    cell.number_format = '#,##0'
            elif col_idx == 12:
                cell.alignment = align_center
                if val == '낙찰':
                    cell.font = sold_font
                    cell.fill = sold_fill
                else:
                    cell.font = unsold_font
                    cell.fill = unsold_fill
            else:
                cell.alignment = align_left
        local_img_path = lot_image_paths.get(lot_no)
        if local_img_path and os.path.exists(local_img_path):
            try:
                with PILImage.open(local_img_path) as pil_img:
                    orig_width, orig_height = pil_img.size
                    aspect_ratio = orig_width / orig_height
                    new_height = 50
                    new_width = int(new_height * aspect_ratio)
                xl_img = OpenpyxlImage(local_img_path)
                xl_img.width = new_width
                xl_img.height = new_height
                ws.add_image(xl_img, f'B{row_idx}')
            except Exception as img_err:
                if notify:
                    notify(f"LOT {lot_no}: Excel image insertion failed", -1)
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        col_idx = col[0].column
        if col_idx == 2:
            ws.column_dimensions[col_letter].width = 12
            continue
        for cell in col:
            if cell.value is not None:
                val_str = str(cell.value)
                length = sum((2 if ord(char) > 127 else 1 for char in val_str))
                if length > max_len:
                    max_len = length
        ws.column_dimensions[col_letter].width = max(max_len + 3, 10)
    return wb


def sanitize_filename(name):
    clean = re.sub(r'[\\/*?:"<>|\x00-\x1f]', '_', str(name)).strip().rstrip('. ')
    return clean[:60] or 'Auction'


def classify_result(lot):
    # Zero is not evidence of an unsold lot: anonymous responses are redacted.
    from decimal import Decimal, InvalidOperation
    value = lot.get('price_hammer')
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and amount > 0 and amount == amount.to_integral_value():
            return int(amount), '낙찰'
    except (InvalidOperation, ValueError, TypeError):
        pass
    return None, '결과 확인 불가'
