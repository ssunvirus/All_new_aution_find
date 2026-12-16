"""Ported from TEST.PY; original API helpers, image handling and Excel layout."""
import json
import os
import re
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.drawing.image import Image as OpenpyxlImage
from PIL import Image as PILImage

def parse_json_field(field):
    """
    JSON 문자열 또는 딕셔너리 필드를 파싱하여 파이썬 딕셔너리로 반환합니다.
    """
    if not field:
        return {}
    if isinstance(field, dict):
        return field
    try:
        return json.loads(field)
    except Exception:
        return {}

def sanitize_sheet_title(title):
    """
    엑셀 시트 탭 이름에 사용할 수 없는 문자(\\ / ? * : [ ])를 제거하고 31자로 제한합니다.
    """
    clean_title = re.sub('[\\\\/?*:[\\]]', '', title)
    return clean_title[:31].strip()

def date_matches(dt_str, target_date_input, target_year=None):
    """
    체크할 날짜 문자열(예: '2026-06-17 14:00:00')이 
    사용자가 입력한 타겟 날짜(예: '6_17', '6/17', '2026-06-17')와 일치하는지 정밀 비교합니다.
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

def find_auction_by_date(target_date_input, session, target_year=None):
    """
    진행 중, 예정, 완료 경매 목록을 교차 조회하여 날짜 혹은 타이틀에 부합하는 경매 정보를 찾습니다.
    """
    all_auctions = []
    try:
        r = session.get('https://www.seoulauction.com/api/auction/progress', timeout=8)
        if r.status_code == 200:
            all_auctions.extend(r.json().get('data', []))
        else:
            pass
    except Exception as e:
        pass
    try:
        r = session.get('https://www.seoulauction.com/api/auction/upcoming', timeout=8)
        if r.status_code == 200:
            all_auctions.extend(r.json().get('data', []))
        else:
            pass
    except Exception as e:
        pass
    try:
        r = session.post('https://www.seoulauction.com/api/auction/results', json={'from': 0, 'rows': 500, 'sale_kind_cd': None, 'find_word': None}, timeout=10)
        if r.status_code == 200:
            all_auctions.extend(r.json().get('data', {}).get('list', []))
        else:
            pass
    except Exception as e:
        pass
    seen = set()
    unique_auctions = []
    for a in all_auctions:
        s_no = a.get('SALE_NO')
        if s_no and s_no not in seen:
            seen.add(s_no)
            unique_auctions.append(a)
    for a in unique_auctions:
        to_dt = a.get('TO_DT', '')
        from_dt = a.get('FROM_DT', '')
        if date_matches(to_dt, target_date_input, target_year) or date_matches(from_dt, target_date_input, target_year):
            return a
    cleaned_target = str(target_date_input).strip()
    target_variants = [cleaned_target, cleaned_target.replace('/', '_'), cleaned_target.replace('_', '/'), cleaned_target.replace('-', '/')]
    for a in unique_auctions:
        if target_year:
            to_dt = a.get('TO_DT', '')
            from_dt = a.get('FROM_DT', '')
            dt_to_check = to_dt or from_dt
            if dt_to_check:
                match = re.match('(\\d{4})', dt_to_check)
                if match and match.group(1) != str(target_year):
                    continue
        title_dict = parse_json_field(a.get('TITLE_JSON'))
        title_ko = title_dict.get('ko', '').lower()
        title_en = title_dict.get('en', '').lower()
        for variant in target_variants:
            v_low = variant.lower()
            if v_low in title_ko or v_low in title_en:
                return a
    return None

def fetch_auction_metadata(auction_id, session):
    """
    경매 ID를 바탕으로 일자와 명칭을 상세 조회합니다.
    """
    try:
        r = session.post('https://www.seoulauction.com/api/auction/results', json={'from': 0, 'rows': 500, 'sale_kind_cd': None, 'find_word': None}, timeout=8)
        if r.status_code == 200:
            for a in r.json().get('data', {}).get('list', []):
                if a.get('SALE_NO') == auction_id:
                    return a
    except Exception:
        pass
    for path in ['progress', 'upcoming']:
        try:
            r = session.get(f'https://www.seoulauction.com/api/auction/{path}', timeout=5)
            if r.status_code == 200:
                for a in r.json().get('data', []):
                    if a.get('SALE_NO') == auction_id:
                        return a
        except Exception:
            pass
    return None

def format_date_to_md(date_str):
    """
    '2026-06-17 14:00:00' 포맷의 날짜를 '6_17' 형태로 변환합니다.
    """
    if not date_str:
        return ''
    match = re.match('(\\d{4})-(\\d{2})-(\\d{2})', date_str)
    if match:
        _, month, day = match.groups()
        return f'{int(month)}_{int(day)}'
    return ''

def parse_size_array(size_array_str):
    """
    크기(LOT_SIZE_ARRAY) JSON 문자열을 보기 좋은 텍스트(예: 32.3 × 24 cm)로 파싱합니다.
    """
    if not size_array_str:
        return ''
    try:
        sizes = json.loads(size_array_str)
        if not isinstance(sizes, list):
            return ''
        formatted_items = []
        for s in sizes:
            parts = []
            prefix = s.get('PREFIX', '').strip() if s.get('PREFIX') else ''
            if prefix:
                parts.append(prefix)
            dims = []
            for dim_name in ['SIZE1', 'SIZE2', 'SIZE3']:
                val = s.get(dim_name)
                if val is not None:
                    try:
                        val_f = float(val)
                        if val_f > 0:
                            if val_f.is_integer():
                                dims.append(str(int(val_f)))
                            else:
                                dims.append(f'{val_f:g}')
                    except ValueError:
                        pass
            if dims:
                parts.append(' × '.join(dims))
            unit = s.get('UNIT_CD', '').strip() if s.get('UNIT_CD') else ''
            if unit and dims:
                parts.append(unit)
            suffix = s.get('SUFFIX', '').strip() if s.get('SUFFIX') else ''
            if suffix:
                parts.append(suffix)
            item_str = ' '.join(parts)
            if item_str and item_str not in formatted_items:
                formatted_items.append(item_str)
        return ', '.join(formatted_items)
    except Exception:
        return ''

def download_image(lot, folder_path, session):
    """
    작품 한 개의 고화질 이미지를 다운로드하여 저장합니다.
    """
    lot_no = lot.get('LOT_NO')
    artist_dict = lot.get('ARTIST_NAME_JSON') or {}
    artist_name = artist_dict.get('ko', artist_dict.get('en', '')).strip()
    if not artist_name:
        artist_name = 'Unknown'
    title_dict = lot.get('LOT_TITLE_JSON') or {}
    title = title_dict.get('ko', title_dict.get('en', '')).strip()
    if not title:
        title = '무제'
    img_path = lot.get('LOT_IMG_PATH')
    img_name = lot.get('LOT_IMG_NAME')
    if not img_path or not img_name:
        return (lot_no, 'No image path/name', None)
    artist_clean = sanitize_filename(artist_name)
    title_clean = sanitize_filename(title)
    filename = f'[Lot {lot_no:03d}] {artist_clean} - {title_clean}.jpg'
    dest_path = os.path.join(folder_path, filename)
    if os.path.exists(dest_path) and os.path.getsize(dest_path) > 0:
        return (lot_no, 'Skipped (Already exists)', dest_path)
    img_url = f'https://public.seoulauction.io{img_path}/{img_name}'
    try:
        r = session.get(img_url, timeout=15)
        if r.status_code == 200:
            with open(dest_path, 'wb') as f:
                f.write(r.content)
            return (lot_no, 'Success', dest_path)
        else:
            return (lot_no, f'HTTP Error {r.status_code}', None)
    except Exception as e:
        return (lot_no, f'Error: {e}', None)

def make_workbook(lots, lot_image_paths, sheet_tab_title, notify=None):
    parsed_lots = []
    for lot in lots:
        lot_no = lot.get('LOT_NO')
        artist_dict = lot.get('ARTIST_NAME_JSON') or {}
        artist_name = artist_dict.get('ko', artist_dict.get('en', '')).strip()
        title_dict = lot.get('LOT_TITLE_JSON') or {}
        title = title_dict.get('ko', title_dict.get('en', '')).strip()
        mate_dict = lot.get('MATE_CD') or {}
        mate = mate_dict.get('ko', mate_dict.get('en', '')).strip()
        year_dict = lot.get('MAKE_YEAR_JSON') or {}
        year = year_dict.get('ko', year_dict.get('en', '')).strip()
        size = parse_size_array(lot.get('LOT_SIZE_ARRAY'))
        price_from = lot.get('EXPE_PRICE_FROM_JSON', {}).get('KRW')
        price_to = lot.get('EXPE_PRICE_TO_JSON', {}).get('KRW')
        start_price = price_from
        max_bid = lot.get('MAX_BID_PRICE')
        if max_bid is not None:
            bid_price = int(max_bid)
            result = '낙찰'
        else:
            bid_price = None
            result = '유찰'
        parsed_lots.append({'lot_no': lot_no, 'artist_name': artist_name, 'title': title, 'mate': mate, 'year': year, 'size': size, 'price_from': price_from, 'price_to': price_to, 'start_price': start_price, 'bid_price': bid_price, 'result': result})
    pass
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_tab_title
    ws.views.sheetView[0].showGridLines = True
    font_family = '맑은 고딕'
    header_font = Font(name=font_family, size=11, bold=True, color='FFFFFF')
    data_font = Font(name=font_family, size=10)
    header_fill = PatternFill(start_color='2A4B7C', end_color='2A4B7C', fill_type='solid')
    even_row_fill = PatternFill(start_color='F5F7FA', end_color='F5F7FA', fill_type='solid')
    sold_font = Font(name=font_family, size=10, bold=True, color='1B5E20')
    sold_fill = PatternFill(start_color='E8F5E9', end_color='E8F5E9', fill_type='solid')
    unsold_font = Font(name=font_family, size=10, color='757575')
    unsold_fill = PatternFill(start_color='F5F5F5', end_color='F5F5F5', fill_type='solid')
    align_center = Alignment(horizontal='center', vertical='center')
    align_left = Alignment(horizontal='left', vertical='center')
    align_right = Alignment(horizontal='right', vertical='center')
    thin_border_side = Side(border_style='thin', color='D2D6DC')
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
