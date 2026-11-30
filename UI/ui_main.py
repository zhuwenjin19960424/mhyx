# -*- coding: utf-8 -*-
"""
UI 主控类（PyQt5 版，class 形式重构）

说明：本机业务解释器 D:/python 无 tkinter，故 UI 采用 PyQt5 实现。

约定
────
1. 实例化 UI 类时**只把界面画出来**；「抓宝宝/跑环/跑玉/打图/师门」等功能按钮默认禁用，
   所有全局变量集中在 __init__ 里，同时创建**进程管道 log_queue** 用于日志打印；
2. 【初始化】查找【梦幻西游窗口】，查找成功才把功能按钮解除禁用；
3. 【抓宝宝/跑环/跑玉/打图/师门】按钮只负责给全局变量 self.task 赋值；
4. 【开始任务】开启**新进程**调用后端入口 backend_entry，并把 self.task 送过去，
   由后端的 main() 判定具体跑哪一条业务；
5. 【结束任务】经命令管道调用后端的 end_task 停止函数，同时置停止事件、
   回收并**删除该子进程**。

启动:
    D:/python/python.exe UI/ui_main.py
"""
import multiprocessing
import queue as pyqueue
import sys
from datetime import datetime
from html import escape as html_escape
from pathlib import Path

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QTextCursor
from PyQt5.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

# ── 把项目根目录加入 sys.path，保证能 import backend / drive / sub_function ──
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# ── 日志级别配色 ──────────────────────────────────────────────────
COLORS = {
    "info":     "#1f2733",
    "success":  "#15803d",
    "warning":  "#b45309",
    "error":    "#dc2626",
    "accent":   "#2563eb",
    "timestamp": "#64748b",
}

QSS = """
QMainWindow, QWidget#central { background: #ffffff; }
QWidget#sidebar { background: #f4f6f9; }
QPushButton {
    background: #e8edf3; color: #1f2733; border: none; border-radius: 4px;
    padding: 9px 12px; text-align: left; font-size: 11pt;
}
QPushButton:hover:!disabled { background: #d6dde6; }
QPushButton:disabled { color: #a0aab8; background: #eef1f5; }
QPushButton#accent { background: #2563eb; color: #ffffff; }
QPushButton#accent:hover { background: #1d4ed8; }
QPushButton#danger { background: #dc2626; color: #ffffff; }
QPushButton#danger:hover { background: #b91c1c; }
QTextEdit { background: #ffffff; color: #1f2733; border: none; font-size: 10pt; }
QLabel#title { color: #2563eb; font-size: 14pt; font-weight: bold; }
QLabel#subtitle { color: #64748b; font-size: 9pt; }
QLabel#statusbar { color: #64748b; font-size: 9pt; }
"""


class UI(QMainWindow):
    """工具面板主控类（Qt5）：界面 + 进程管道 + 任务调度。"""

    # 功能按钮名：初始化成功后才会解除禁用
    TASK_BUTTONS = ("抓宝宝", "跑环", "跑玉", "打图", "师门")

    def __init__(self, app=None):
        super().__init__()

        # ══ 全局变量：全部集中在这里 ══════════════════════════════
        self.app = app if app is not None else (
            QApplication.instance() or QApplication(sys.argv)
        )
        self._running = True

        # ── 进程管道与句柄 ──
        self._ctx = multiprocessing.get_context("spawn")
        self.log_queue = self._ctx.Queue()      # 进程管道：后端 -> UI 日志打印
        self.cmd_queue = self._ctx.Queue()      # 进程管道：UI -> 后端 指令
        self.stop_event = self._ctx.Event()     # 停止事件
        self.backend_process = None             # 后端子进程句柄

        # ── 业务状态 ──
        self.task = None                        # 当前选中的任务名
        self.game_windows = {}                  # find_game_windows() 结果
        self.window_ready = False               # 初始化是否完成

        # ── UI 组件引用 ──
        self.console = None
        self.btn_map = {}                       # {按钮名: QPushButton}
        self.log_count = 0
        self.status_label = None
        self.counter_label = None
        self.time_label = None
        self._log_timer = None
        self._clock_timer = None

        # 只做一件事：把界面画出来
        self._build_ui()
        # 定时消费进程管道里的日志 + 检查子进程状态
        self._start_timers()
        self.write_log("✨ 欢迎使用工具面板！", "info")
        self.write_log("请先点击左侧【初始化】查找梦幻西游窗口。", "info")

    # ═══════════════════════════════════════════════════════════════
    #  界面构建
    # ═══════════════════════════════════════════════════════════════
    def _build_ui(self):
        self.setWindowTitle("梦幻西游 · 工具面板 v2.0 (PyQt5)")
        self.resize(1100, 680)
        self.setMinimumSize(900, 500)
        self.setStyleSheet(QSS)

        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)

        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_sidebar())

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(20, 16, 20, 12)
        right_layout.setSpacing(8)
        right_layout.addLayout(self._build_header())
        right_layout.addWidget(self._build_console(), 1)
        right_layout.addLayout(self._build_status_bar())
        root_layout.addWidget(right, 1)

    def _build_sidebar(self):
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(220)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 20, 16, 16)
        layout.setSpacing(4)

        title = QLabel("🔧 Tool Panel")
        title.setObjectName("title")
        layout.addWidget(title)
        sub = QLabel("v2.0 · class 版 · PyQt5")
        sub.setObjectName("subtitle")
        layout.addWidget(sub)
        layout.addSpacing(8)
        layout.addWidget(self._h_line())

        # ── 初始化 ──
        layout.addWidget(self._make_button("初始化", self.init))

        layout.addSpacing(8)
        layout.addWidget(self._h_line())
        layout.addSpacing(4)

        # ── 任务按钮（默认禁用，初始化成功后解禁）──
        for name in self.TASK_BUTTONS:
            btn = self._make_button(name, lambda _=False, n=name: self.select_task(n))
            btn.setEnabled(False)
            layout.addWidget(btn)

        layout.addSpacing(8)
        layout.addWidget(self._h_line())
        layout.addSpacing(4)

        # ── 开始 / 结束 ──
        start_btn = self._make_button("开始任务", self.start_task)
        start_btn.setObjectName("accent")
        layout.addWidget(start_btn)
        end_btn = self._make_button("结束任务", self.end_task)
        end_btn.setObjectName("danger")
        layout.addWidget(end_btn)

        layout.addStretch(1)
        clear_btn = QPushButton("🗑️ 清除日志")
        clear_btn.clicked.connect(self.clear_console)
        layout.addWidget(clear_btn)
        return sidebar

    def _h_line(self):
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("background:#e2e8f0; max-height:1px;")
        return line

    def _make_button(self, name, slot):
        """统一创建侧边栏按钮并登记到 self.btn_map。"""
        btn = QPushButton(f"  {name}")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(slot)
        self.btn_map[name] = btn
        return btn

    def _build_header(self):
        layout = QHBoxLayout()
        title = QLabel("📋 Console Output")
        title.setStyleSheet("font-size:13pt; font-weight:bold; color:#1f2733;")
        layout.addWidget(title)
        layout.addStretch(1)
        self.status_label = QLabel("就绪")
        self.status_label.setStyleSheet("color:#15803d; font-size:10pt;")
        layout.addWidget(self.status_label)
        return layout

    def _build_console(self):
        self.console = QTextEdit()
        self.console.setReadOnly(True)
        self.console.setFont(QFont("Cascadia Code", 10))
        return self.console

    def _build_status_bar(self):
        layout = QHBoxLayout()
        self.counter_label = QLabel("日志条数: 0")
        self.counter_label.setObjectName("statusbar")
        layout.addWidget(self.counter_label)
        layout.addStretch(1)
        self.time_label = QLabel("")
        self.time_label.setObjectName("statusbar")
        layout.addWidget(self.time_label)
        return layout

    # ═══════════════════════════════════════════════════════════════
    #  定时器：消费进程管道 / 刷新时钟
    # ═══════════════════════════════════════════════════════════════
    def _start_timers(self):
        self._log_timer = QTimer(self)
        self._log_timer.timeout.connect(self._poll_log_queue)
        self._log_timer.start(100)

        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._tick_clock)
        self._clock_timer.start(1000)
        self._tick_clock()

    def _tick_clock(self):
        if self._running and self.time_label is not None:
            self.time_label.setText(datetime.now().strftime("%Y-%m-%d  %H:%M:%S"))

    # ═══════════════════════════════════════════════════════════════
    #  1) 初始化：查找梦幻西游窗口，成功则解禁任务按钮
    # ═══════════════════════════════════════════════════════════════
    def init(self):
        """查找【梦幻西游窗口】，成功则把任务按钮取消禁用。"""
        self.write_log("🔍 正在查找【梦幻西游】窗口 ...", "accent")
        self._set_status("查找中…", "#b45309")
        try:
            from drive.win_capture import find_game_windows
            wins = find_game_windows()
        except Exception as exc:
            self.write_log(f"❌ 查找窗口失败: {exc}", "error")
            self.window_ready = False
            self._set_task_buttons(False)
            self._set_status("查找失败", "#dc2626")
            return False

        self.game_windows = wins
        if not wins:
            self.write_log("❌ 未找到【梦幻西游】窗口，请先打开游戏再点【初始化】", "error")
            self.window_ready = False
            self._set_task_buttons(False)
            self._set_status("未找到窗口", "#dc2626")
            return False

        self.write_log(f"✅ 找到 {len(wins)} 个窗口：", "success")
        for wid, box in wins.items():
            self.write_log(f"    id={wid}  box={box}", "info")
        self.window_ready = True
        self._set_task_buttons(True)
        self.write_log("🔓 任务按钮已解锁，请选择任务后点【开始任务】", "success")
        self._set_status("就绪", "#15803d")
        return True

    def _set_task_buttons(self, enabled):
        """统一启用/禁用任务按钮。"""
        for name in self.TASK_BUTTONS:
            if name in self.btn_map:
                self.btn_map[name].setEnabled(bool(enabled))

    # ═══════════════════════════════════════════════════════════════
    #  2) 任务按钮：赋值 self.task
    # ═══════════════════════════════════════════════════════════════
    def select_task(self, name):
        """给全局变量 self.task 赋值，并把选中态高亮。"""
        self.task = name
        self.write_log(f"✅ 已选择任务：{name}", "accent")
        for btn_name, btn in self.btn_map.items():
            if btn_name not in self.TASK_BUTTONS:
                continue
            if btn_name == name:
                btn.setStyleSheet("background:#2563eb; color:#ffffff; font-weight:bold;")
            else:
                btn.setStyleSheet("")

    # ═══════════════════════════════════════════════════════════════
    #  3) 开始任务：开启新进程调用后端业务
    # ═══════════════════════════════════════════════════════════════
    def start_task(self):
        """开启新进程调用后端入口，由 self.task 决定跑哪条业务。"""
        if not self.window_ready:
            self.write_log("⚠️ 请先点【初始化】并完成游戏窗口查找", "warning")
            return False
        if not self.task:
            self.write_log("⚠️ 请先选择一个任务（抓宝宝/跑环/跑玉/打图/师门）", "warning")
            return False
        if self.backend_process is not None and self.backend_process.is_alive():
            self.write_log("⚠️ 已有任务在运行，请先点【结束任务】", "warning")
            return False

        try:
            from backend.backend_main import backend_entry
        except Exception as exc:
            self.write_log(f"❌ 导入后端入口失败: {exc}", "error")
            return False

        # 复位停止信号，清理残留指令
        self.stop_event.clear()
        self._drain_cmd_queue()

        proc = self._ctx.Process(
            target=backend_entry,
            args=(self.task, self.log_queue, self.cmd_queue, self.stop_event),
            daemon=True,
        )
        proc.start()
        self.backend_process = proc
        self.write_log(f"🚀 已启动子进程 PID={proc.pid}，执行任务【{self.task}】", "success")
        self._set_status("运行中…", "#b45309")
        return True

    # ═══════════════════════════════════════════════════════════════
    #  4) 结束任务：调用后端停止函数 + 删除进程
    # ═══════════════════════════════════════════════════════════════
    def end_task(self):
        """通知后端调用 end_task() 收尾，同时回收并删除子进程。"""
        proc = self.backend_process
        if proc is None:
            self.write_log("⚠️ 当前没有运行中的任务进程", "warning")
            return False

        # 1) 经命令管道下发「结束任务」，触发后端 end_task() 优雅收尾
        try:
            self.cmd_queue.put_nowait("结束任务")
            self.write_log("📤 已下发【结束任务】指令给后端", "info")
        except Exception as exc:
            self.write_log(f"下发停止指令失败: {exc}", "warning")

        # 2) 置位停止事件，让业务循环尽快退出
        try:
            self.stop_event.set()
        except Exception:
            pass

        # 3) 等待退出，超时强制终止
        proc.join(timeout=3)
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=2)
            self.write_log("⚠️ 子进程未在 3s 内退出，已强制终止", "warning")
        else:
            self.write_log("✅ 子进程已正常退出", "success")

        # 4) 删除进程
        try:
            proc.close()
        except Exception:
            pass
        self.backend_process = None
        self.write_log("🧹 已回收并删除子进程", "info")
        self._set_status("就绪", "#15803d")
        return True

    # ═══════════════════════════════════════════════════════════════
    #  日志系统
    # ═══════════════════════════════════════════════════════════════
    def _poll_log_queue(self):
        """定时从 log_queue 管道取日志（GUI 线程安全），并检查子进程是否退出。"""
        if not self._running:
            return
        try:
            while True:
                level, message = self.log_queue.get_nowait()
                self.write_log(message, level)
        except pyqueue.Empty:
            pass
        except Exception:
            pass

        self._check_process_alive()

    def _check_process_alive(self):
        """子进程自然退出后自动回收句柄并复位状态。"""
        proc = self.backend_process
        if proc is None or proc.is_alive():
            return
        try:
            proc.join(timeout=0.1)
            proc.close()
        except Exception:
            pass
        self.backend_process = None
        self.write_log(f"子进程已结束（退出码 {proc.exitcode}）", "info")
        self._set_status("就绪", "#15803d")

    def _drain_cmd_queue(self):
        """清空命令管道里的残留消息。"""
        try:
            while True:
                self.cmd_queue.get_nowait()
        except Exception:
            pass

    def write_log(self, message, level="info"):
        """把一行日志写进 Console（GUI 线程调用）。"""
        if self.console is None:
            return
        try:
            color = COLORS.get(level, COLORS["info"])
            ts = datetime.now().strftime("%H:%M:%S")
            html = (f'<span style="color:{COLORS["timestamp"]}">[{ts}] </span>'
                    f'<span style="color:{color}">{html_escape(str(message))}</span><br>')
            # 注意：PyQt5 的 QTextCursor 用 movePosition()（moveCursor() 属于 QWidget/QTextEdit）
            cursor = self.console.textCursor()
            cursor.movePosition(QTextCursor.End)
            cursor.insertHtml(html)
            self.console.setTextCursor(cursor)
            self.console.ensureCursorVisible()
            self.log_count += 1
            if self.counter_label is not None:
                self.counter_label.setText(f"日志条数: {self.log_count}")
        except Exception as exc:
            # 不让日志写入异常静默消失，便于排查
            print(f"[UI.write_log] 写入失败: {type(exc).__name__}: {exc}", file=sys.stderr)

    def clear_console(self):
        if self.console is None:
            return
        self.console.clear()
        self.log_count = 0
        if self.counter_label is not None:
            self.counter_label.setText("日志条数: 0")

    def _set_status(self, text, color):
        if self.status_label is not None:
            self.status_label.setText(text)
            self.status_label.setStyleSheet(f"color:{color}; font-size:10pt;")

    # ═══════════════════════════════════════════════════════════════
    #  关闭
    # ═══════════════════════════════════════════════════════════════
    def closeEvent(self, event):
        """关闭窗口：停止定时器，确保子进程被清理。"""
        if self.backend_process is not None and self.backend_process.is_alive():
            self.end_task()
        self._running = False
        if self._log_timer is not None:
            self._log_timer.stop()
        if self._clock_timer is not None:
            self._clock_timer.stop()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    ui = UI(app)
    ui.show()
    sys.exit(app.exec_())
