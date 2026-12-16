"""Normal K Auction login. Credentials and cookies are never serialized."""
import base64
import html
import re

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding

BASE = 'https://www.k-auction.com'
USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36'


class AppError(Exception):
    """A message safe to show without exposing HTTP bodies or credentials."""


class Cancelled(AppError):
    pass


class HttpSession(requests.Session):
    def __init__(self, cancel=None):
        super().__init__()
        self.headers['User-Agent'] = USER_AGENT
        self.cancel = cancel
        # Explicit proxy support is left to the OS/network configuration;
        # .netrc credentials must never be picked up implicitly.
        self.trust_env = False

    def request(self, method, url, **kwargs):
        if self.cancel and self.cancel.is_set():
            raise Cancelled('작업을 취소했습니다.')
        kwargs.setdefault('timeout', (10, 25))
        return super().request(method, url, **kwargs)


class KSession:
    def __init__(self):
        self.http = HttpSession()
        self.http.headers['Accept-Language'] = 'ko-KR,ko;q=0.9,en;q=0.5'
        self.authenticated = False

    def use_korean(self):
        # Use the site's own KR language switch, not guessed translations.
        # The culture cookie remains in this in-memory session only.
        response = self.http.get(BASE + '/Home/SetLanguage', params={'culture': 'KOR'})
        response.raise_for_status()
        if not any(cookie.name == '.AspNetCore.Culture' for cookie in self.http.cookies):
            raise AppError('케이옥션 한국어 설정을 확인하지 못했습니다. 사이트 언어 설정을 확인하세요.')

    def clear(self):
        self.http.cookies.clear()
        self.authenticated = False

    def close(self):
        self.clear()
        self.http.close()

    def check(self):
        response = self.http.post(BASE + '/api/Member/LoginCheck', json={}, allow_redirects=False)
        if response.status_code != 200:
            self.clear()
            return False
        try:
            valid = response.json().get('code') == '00'
        except (ValueError, AttributeError):
            valid = False
        self.authenticated = valid
        if not valid:
            self.clear()
        return valid

    def login(self, username, password):
        self.clear()
        try:
            self.use_korean()
            page = self.http.get(BASE + '/', allow_redirects=False)
            if page.status_code != 200:
                raise AppError('로그인 페이지를 열 수 없습니다. 사이트에서 정상 접속 가능한지 확인하세요.')
            match = re.search(r'<textarea[^>]*id=[\"\']public-key[\"\'][^>]*>(.*?)</textarea>', page.content.decode('utf-8'), re.S)
            if not match:
                raise AppError('로그인 공개키를 확인할 수 없습니다. 사이트 로그인 방식 확인이 필요합니다.')
            key = serialization.load_pem_public_key(html.unescape(match.group(1)).strip().encode('ascii'))
            encrypted = base64.b64encode(key.encrypt(password.encode('utf-8'), padding.PKCS1v15())).decode('ascii')
            payload = {'id': username, 'pwd': encrypted, 'is_saved': 'F', 'highlight_read': ''}
            try:
                response = self.http.post(BASE + '/api/Member/Login', json=payload,
                                          headers={'Referer': BASE + '/', 'X-Requested-With': 'XMLHttpRequest'},
                                          allow_redirects=False)
            finally:
                payload.clear()
                password = encrypted = ''
            if response.status_code != 200:
                raise AppError('로그인이 거부되었습니다. 추가 인증 또는 사이트 접속 상태를 확인하세요.')
            result = response.json()
            if result.get('code') != '00':
                # Do not replay, solve captchas, select accounts, or bypass extra steps.
                raise AppError('로그인을 완료하지 못했습니다. 아이디·비밀번호를 확인하세요. 캡차·계정 선택·비밀번호 변경 등 추가 절차는 공식 사이트에서 확인해야 합니다.')
            if not self.check():
                raise AppError('인증 세션이 확인되지 않았습니다. 다시 로그인하세요.')
        except BaseException:
            self.clear()
            raise
        finally:
            password = ''
