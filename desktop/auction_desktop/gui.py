"""Small, local-only Qt Widgets application. No credential persistence."""
from datetime import datetime
from pathlib import Path
import threading

import requests
from PySide6.QtCore import QThread, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget,
    QScrollArea, QLayout,
)

from . import __version__
from .auth import AppError, Cancelled
from .engine import CrawlOptions, Engine


class Worker(QThread):
    progress = Signal(str, int)
    completed = Signal(str, object)
    failed = Signal(str)

    def __init__(self, engine, action, payload=None, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.action = action
        self.payload = payload
        self.cancel = threading.Event()

    def run(self):
        self.engine.k.http.cancel = self.cancel
        try:
            if self.action == 'login':
                username, password = self.payload
                self.payload = None
                try:
                    self.engine.k.login(username, password)
                finally:
                    username = password = ''
                result = None
            elif self.action == 'logout':
                self.engine.k.clear()
                result = None
            else:
                result = self.engine.crawl(self.payload, self.progress.emit, self.cancel)
            self.completed.emit(self.action, result)
        except Cancelled:
            self.failed.emit('작업을 취소했습니다.')
        except AppError as error:
            self.failed.emit(str(error))
        except requests.exceptions.SSLError:
            self.failed.emit('서버 인증서를 확인할 수 없습니다. PC 시간과 네트워크를 확인하세요.')
        except requests.exceptions.Timeout:
            self.failed.emit('서버 응답 시간이 초과됐습니다. 잠시 후 다시 시도하세요.')
        except requests.exceptions.RequestException:
            self.failed.emit('사이트에 연결할 수 없거나 요청이 거부됐습니다. 네트워크와 로그인 상태를 확인하세요.')
        except PermissionError:
            self.failed.emit('저장 권한이 없거나 파일이 열려 있습니다. 엑셀을 닫거나 다른 경로를 선택하세요.')
        except OSError:
            self.failed.emit('파일을 저장하지 못했습니다. 드라이브 연결, 경로 길이와 남은 공간을 확인하세요. 저장 폴더에 미완료 파일이 남았는지도 확인하세요.')
        except Exception:
            # Raw exception strings may contain request bodies or account information.
            self.failed.emit('데이터 처리 중 오류가 발생했습니다. 경매 유형·번호와 사이트 응답 변경 여부를 확인하세요.')
        finally:
            self.payload = None
            self.engine.k.http.cancel = None


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.engine = Engine()
        self.worker = None
        self.result_folder = None
        self.close_pending = False
        self.setWindowTitle(f'Auction Crawler Desktop · v{__version__}')
        self.resize(800, 880)
        self.setMinimumSize(620, 650)

        central = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(central)
        self.setCentralWidget(scroll)
        layout = QVBoxLayout(central)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)
        title = QLabel('Auction Crawler Desktop')
        title.setObjectName('title')
        subtitle = QLabel(f'v{__version__}  ·  서울옥션 & 케이옥션 개인용 수집 도구')
        subtitle.setObjectName('subtitle')
        layout.addWidget(title)
        layout.addWidget(subtitle)

        group = QGroupBox('경매 선택')
        form = QFormLayout(group)
        form.setSpacing(12)
        self.company = QComboBox()
        for text, value in [('서울옥션', 'seoul'), ('케이옥션 · 메이저', '1'), ('케이옥션 · 프리미엄', '2'), ('케이옥션 · 위클리', '4')]:
            self.company.addItem(text, value)
        self.target = QLineEdit()
        self.target.setPlaceholderText('경매번호 또는 날짜·제목 (예: 204, 11/25)')
        self.target.setMaxLength(200)
        self.year = QComboBox()
        self.year.addItem('전체 연도', None)
        for value in range(datetime.now().year + 1, 1997, -1):
            self.year.addItem(str(value), str(value))
        form.addRow('경매사 / 유형', self.company)
        form.addRow('경매번호 / 날짜', self.target)
        form.addRow('연도', self.year)
        layout.addWidget(group)

        self.auth_group = QGroupBox('케이옥션 로그인')
        auth = QVBoxLayout(self.auth_group)
        self.permission = QCheckBox('이 계정의 자동 조회·저장 허용 범위를 확인했습니다.')
        auth.addWidget(self.permission)
        fields = QHBoxLayout()
        self.username = QLineEdit()
        self.username.setPlaceholderText('아이디')
        self.username.setMaxLength(100)
        self.password = QLineEdit()
        self.password.setPlaceholderText('비밀번호 (저장하지 않음)')
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setMaxLength(200)
        self.login = QPushButton('로그인')
        self.logout = QPushButton('로그아웃')
        for item in (self.username, self.password, self.login, self.logout):
            fields.addWidget(item)
        auth.addLayout(fields)
        self.auth_status = QLabel('로그인 필요 · 비밀번호와 쿠키는 파일에 저장하지 않습니다.')
        self.auth_status.setWordWrap(True)
        auth.addWidget(self.auth_status)
        info = QLabel('<a href="https://www.k-auction.com/">케이옥션 공식 사이트</a> · 추가 인증이 필요하면 공식 사이트에서 확인하세요.')
        info.setOpenExternalLinks(True)
        info.setWordWrap(True)
        auth.addWidget(info)
        layout.addWidget(self.auth_group)

        save_group = QGroupBox('결과 저장')
        save = QVBoxLayout(save_group)
        row = QHBoxLayout()
        self.output = QLineEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText('결과를 저장할 폴더를 선택하세요')
        self.browse = QPushButton('저장 폴더 선택')
        row.addWidget(self.output, 1)
        row.addWidget(self.browse)
        save.addLayout(row)
        note = QLabel('경매날짜·옥션명·유형·번호·제목으로 파일명을 자동 생성합니다. 중복되면 번호를 붙여 저장합니다.')
        note.setWordWrap(True)
        save.addWidget(note)
        layout.addWidget(save_group)

        actions = QHBoxLayout()
        self.start = QPushButton('수집 시작')
        self.start.setObjectName('primary')
        self.cancel_button = QPushButton('취소')
        self.open_folder = QPushButton('결과 폴더 열기')
        actions.addWidget(self.start, 1)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.open_folder)
        layout.addLayout(actions)
        self.status = QLabel('경매와 저장 위치를 선택하세요.')
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.logs = QPlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.setMaximumBlockCount(300)
        self.logs.setMinimumHeight(100)
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        layout.addWidget(self.logs, 1)

        self.company.currentIndexChanged.connect(self.update_controls)
        self.permission.toggled.connect(self.update_controls)
        self.login.clicked.connect(self.do_login)
        self.password.returnPressed.connect(self.do_login)
        self.logout.clicked.connect(lambda: self.launch('logout'))
        self.browse.clicked.connect(self.choose_output)
        self.start.clicked.connect(self.do_crawl)
        self.cancel_button.clicked.connect(self.cancel_work)
        self.open_folder.clicked.connect(self.show_folder)
        for widget in central.findChildren(QLineEdit) + central.findChildren(QComboBox) + central.findChildren(QPushButton):
            widget.setMinimumHeight(36)
        self.update_controls()

    def update_controls(self, *_):
        busy = self.worker is not None
        is_k = self.company.currentData() != 'seoul'
        self.auth_group.setVisible(is_k)
        for widget in (self.company, self.target, self.year, self.browse, self.permission, self.username, self.password):
            widget.setEnabled(not busy)
        self.login.setEnabled(not busy and self.permission.isChecked())
        self.logout.setEnabled(not busy and self.engine.k.authenticated)
        self.start.setEnabled(not busy and (not is_k or (self.permission.isChecked() and self.engine.k.authenticated)))
        self.cancel_button.setEnabled(busy)
        self.open_folder.setEnabled(not busy and self.result_folder is not None)
        self.auth_status.setText('로그인됨 · 세션은 이번 실행 중에만 유지됩니다.' if self.engine.k.authenticated else '로그인 필요 · 비밀번호와 쿠키는 파일에 저장하지 않습니다.')

    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, '결과 저장 폴더', self.output.text() or str(Path.home()))
        if path:
            self.output.setText(path)

    def do_login(self):
        if self.worker or not self.permission.isChecked():
            return
        username = self.username.text().strip()
        password = self.password.text()
        self.password.clear()
        if not username or not password:
            QMessageBox.information(self, '로그인', '아이디와 비밀번호를 입력하세요.')
            return
        self.launch('login', (username, password))
        password = ''

    def do_crawl(self):
        if self.worker:
            return
        if not self.target.text().strip() or not self.output.text():
            QMessageBox.information(self, '수집 시작', '경매번호·날짜를 입력하고 저장 폴더를 선택하세요.')
            return
        company = self.company.currentData()
        if company != 'seoul' and (not self.permission.isChecked() or not self.engine.k.authenticated):
            QMessageBox.information(self, '로그인 필요', '허용 범위를 확인하고 케이옥션에 로그인하세요.')
            return
        self.logs.clear()
        self.launch('crawl', CrawlOptions(company, self.target.text().strip(), self.year.currentData(), Path(self.output.text())))

    def launch(self, action, payload=None):
        if self.worker:
            return
        self.progress.setRange(0, 0)
        self.status.setText({'login': '정상 로그인 절차 진행 중…', 'logout': '로그아웃 중…', 'crawl': '수집 준비 중…'}[action])
        self.worker = Worker(self.engine, action, payload, self)
        self.worker.progress.connect(self.show_progress)
        self.worker.completed.connect(self.done)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.finished)
        self.update_controls()
        self.worker.start()

    def show_progress(self, text, value):
        self.status.setText(text)
        if value < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(value)
        self.logs.appendPlainText(text)

    def done(self, action, result):
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        if action == 'crawl':
            path, failures, unknown = result
            self.result_folder = str(Path(path).parent)
            self.status.setText(f'저장 완료 · 이미지 실패 {failures}개 · 결과 확인 불가 {unknown}개')
            self.logs.appendPlainText(path)
        else:
            self.status.setText('로그인 완료' if action == 'login' else '로그아웃 완료')

    def failed(self, message):
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status.setText(message)
        self.logs.appendPlainText(message)

    def finished(self):
        worker = self.worker
        self.worker = None
        worker.deleteLater()
        self.update_controls()
        if self.close_pending:
            self.close()

    def cancel_work(self):
        if self.worker:
            self.worker.cancel.set()
            self.cancel_button.setEnabled(False)
            self.status.setText('중단 요청 중… 진행 중인 네트워크 요청이 끝나면 정리합니다.')

    def show_folder(self):
        if self.result_folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.result_folder))

    def closeEvent(self, event):
        if self.worker:
            self.close_pending = True
            self.cancel_work()
            event.ignore()
        else:
            self.password.clear()
            self.username.clear()
            self.engine.close()
            event.accept()


def create_window():
    app = QApplication.instance() or QApplication([])
    app.setApplicationName('Auction Crawler Desktop')
    app.setApplicationVersion(__version__)
    app.setStyle('Fusion')
    app.setStyleSheet('''
        QWidget { font-family: "Malgun Gothic"; font-size: 10pt; }
        QMainWindow { background: #f4f6fa; }
        QLabel#title { font-size: 22pt; font-weight: 700; color: #17253f; }
        QLabel#subtitle { color: #5e6b80; }
        QGroupBox { background: white; border: 1px solid #dce1e9; border-radius: 8px;
                    margin-top: 12px; padding: 16px 12px 12px; font-weight: 600; }
        QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 5px; }
        QLineEdit, QComboBox { background: white; border: 1px solid #cbd3df; border-radius: 5px; padding: 7px; }
        QPushButton { padding: 8px 14px; border: 1px solid #cbd3df; border-radius: 5px; background: white; }
        QPushButton:hover { background: #eaf0fb; }
        QPushButton:disabled { color: #939dac; background: #eef0f3; }
        QPushButton#primary { color: white; background: #245bd6; border-color: #245bd6; font-weight: 600; }
        QPushButton#primary:disabled { background: #a2b7e2; border-color: #a2b7e2; }
        QPlainTextEdit { border: 1px solid #dce1e9; border-radius: 5px; background: white; }
        QProgressBar { border: 1px solid #dce1e9; border-radius: 4px; text-align: center; min-height: 18px; }
        QProgressBar::chunk { background: #6f9cf1; }
    ''')
    window = MainWindow()
    return app, window
