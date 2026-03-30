from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, 
                             QTextEdit, QLabel, QFrame, QSplitter,
                             QComboBox, QLineEdit, QCheckBox, QSpinBox,
                             QListWidget, QListWidgetItem, QFileDialog,
                             QMessageBox, QProgressBar, QScrollArea,
                             QDialog, QDialogButtonBox, QFormLayout,
                             QTextBrowser, QGroupBox, QPlainTextEdit)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QThread, QStringListModel, QEvent
from PyQt6.QtGui import QFont, QTextCursor, QColor, QTextCharFormat, QAction, QPalette, QKeyEvent
import serial
import serial.tools.list_ports
import paramiko
import time
import threading
import json
import os
from datetime import datetime

import re  # 高性能ANSI清理
import pyte  # 虚拟终端引擎

# 导入统一UI样式
from themes.ui_styles import (
    COLOR_PRIMARY_BG, COLOR_PANEL_BG, COLOR_INPUT_BG, COLOR_ACCENT,
    COLOR_SUCCESS, COLOR_WARNING, COLOR_ERROR, COLOR_TEXT, COLOR_TEXT_DIM, COLOR_BORDER,
    COLOR_TERMINAL_BG, COLOR_TERMINAL_TEXT,
    get_common_stylesheet, get_success_button_style, get_danger_button_style,
    get_compact_button_style, get_icon_button_style, get_group_style
)

# 兼容旧代码的别名
STYLE_DARK_BG = COLOR_PRIMARY_BG
STYLE_PANEL_BG = COLOR_PANEL_BG
STYLE_INPUT_BG = COLOR_INPUT_BG
STYLE_ACCENT = COLOR_ACCENT
STYLE_SUCCESS = COLOR_SUCCESS
STYLE_WARNING = COLOR_WARNING
STYLE_ERROR = COLOR_ERROR
STYLE_TEXT = COLOR_TEXT
STYLE_TEXT_DIM = COLOR_TEXT_DIM
STYLE_BORDER = COLOR_BORDER


def get_common_style():
    """获取通用样式"""
    return get_common_stylesheet()


class SerialTerminal(QPlainTextEdit):
    """
    高性能串口终端控件 - 基于 pyte 虚拟终端引擎
    
    核心架构：
    1. pyte.Screen: 虚拟屏幕缓冲区（完整模拟 VT100 终端）
    2. pyte.Stream: 字节流解析器（处理控制字符和 ANSI 序列）
    3. 增量渲染：只更新变化的部分，避免全量刷新
    
    优势：
    - 完整支持 VT100/VT102 终端标准
    - 正确处理所有控制字符（\r, \n, \b 等）
    - 支持 ANSI 转义序列（颜色、光标移动等）
    - 性能优异（pyte 使用优化的正则）
    """
    
    command_entered = pyqtSignal(str)
    data_received = pyqtSignal(str)
    
    def __init__(self, parent=None):
        super().__init__(parent)
        
        # ========== 基础配置 ==========
        self.setReadOnly(True)
        self.setMaximumBlockCount(10000)
        self.setUndoRedoEnabled(False)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        
        # 禁用输入法
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, False)
        self.setAttribute(Qt.WidgetAttribute.WA_KeyCompression, False)
        
        # 样式设置 - 浅色主题终端
        self.setStyleSheet("""
            QPlainTextEdit {
                background-color: #f5f5f5;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 6px;
                font-family: 'Consolas', 'Courier New', monospace;
                font-size: 12px;
                padding: 5px;
            }
        """)
        
        # ========== pyte 虚拟终端引擎（双缓冲架构）==========
        # WindTerm 风格：显示缓冲区和日志缓冲区分离
        
        # 1. 显示缓冲区（用于终端显示，实时更新）
        self.display_screen = pyte.Screen(200, 10000)
        self.display_stream = pyte.Stream(self.display_screen)
        
        # 2. 日志缓冲区（用于日志保存，独立更新）
        self.log_screen = pyte.Screen(200, 10000)
        self.log_stream = pyte.Stream(self.log_screen)
        
        # ========== 性能优化：增量更新 ==========
        self._last_display_lines = []
        self._permanent_log_buffer = []  # 永久日志缓冲区
        self._refresh_timer = QTimer()
        
        # 禁用初始滚动到底部
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self._refresh_display)
        self._refresh_delay = 50  # 20fps，高频率批量刷新
        
        # 缓存模式：始终开启，批量刷新
        self._cache_mode = False  # 默认显示，但通过批量刷新
        self._cached_text = ""
        
        # 鼠标拖动状态 - 窗口拖动时暂停刷新
        self._mouse_pressed = False
        self._cached_during_press = ""  # 按下期间累积的数据
        self._in_scroll_drag = False  # 滚动条拖动状态
        
        # 窗口状态监听定时器 - 降低频率减少开销
        self._window_state_timer = QTimer(self)
        self._window_state_timer.timeout.connect(self._check_window_state)
        self._window_state_timer.start(200)  # 改为200ms检查一次
        self._last_geometry = None
        self._geometry_stable_count = 0  # 稳定计数器
        
        # 滚动条拖动检测 - 直接覆盖事件处理
        self._scroll_bar = self.verticalScrollBar()
        self._scroll_bar.sliderPressed.connect(self._on_scroll_start)
        self._scroll_bar.sliderReleased.connect(self._on_scroll_end)
        

        
        # ========== 输入模式管理 ==========
        self.input_mode = False
        self.command_buffer = ""
        
        # ========== 键盘事件去重 ==========
        self._last_key_time = 0
        self._last_key_text = ""
        
        # ========== 自动滚动控制 ==========
        self._auto_scroll = True  # 默认开启自动跟随
        self._is_initializing = True  # 初始化标志
        self.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)
        
        # ========== 日志文件管理（实时写入） ==========
        self._log_file = None
        self._log_file_path = ""
        self._last_log_line_count = 0     # 上次写入日志的行数，防止重复写入
        
        # ========== 回显检测（方案B）==========
        self._pending_command = ""        # 待检测的发送命令
        self._echo_buffer = ""            # 回显累积缓冲
        self._echo_mode = False           # 回显检测模式
        
        # 连接线程安全信号
        self.data_received.connect(self._on_data_received)
    
    # ==================== 数据接收与处理 ====================
    
    def _on_data_received(self, text):
        """线程安全的数据接收槽"""
        if not text:
            return
        # 鼠标按下时，累积数据不刷新
        if self._mouse_pressed:
            self._cached_during_press += text
            print(f"[DEBUG] 数据已缓存，当前缓存: {len(self._cached_during_press)} 字符")
            return
        # 初始化完成后，收到新数据时开启自动滚动
        if not self._is_initializing:
            self._auto_scroll = True
        # 正常情况下，直接刷新显示
        self.append_raw(text)
    
    def set_cache_mode(self, enabled):
        """设置缓存模式 - 执行命令时暂存数据不立即显示"""
        self._cache_mode = enabled
        if not enabled:
            # 缓存模式关闭后，显示累积的数据
            if self._cached_text:
                cached = self._cached_text
                self._cached_text = ""
                self.append_raw(cached)
    
    def _check_window_state(self):
        """检查窗口是否在移动/调整大小，如果是则暂停刷新"""
        try:
            # 检查鼠标是否已释放（备用机制）
            self._check_mouse_released()
            
            window = self.window()
            if not window:
                return
            
            current_geometry = (window.x(), window.y(), window.width(), window.height())
            
            if self._last_geometry is not None:
                # 如果窗口位置或大小发生变化
                if current_geometry != self._last_geometry:
                    # 窗口正在移动或调整大小
                    self._geometry_stable_count = 0  # 重置稳定计数器
                    if not self._mouse_pressed:
                        self._mouse_pressed = True
                else:
                    # 窗口位置不变
                    if self._mouse_pressed and not (hasattr(self, '_in_scroll_drag') and self._in_scroll_drag):
                        # 需要稳定2次（约400ms）才恢复，且不是在滚动条拖动中
                        self._geometry_stable_count += 1
                        if self._geometry_stable_count >= 2:
                            self._mouse_pressed = False
                            self._geometry_stable_count = 0
                            # 刷新累积的数据
                            if self._cached_during_press:
                                self.append_raw(self._cached_during_press)
                                self._cached_during_press = ""
            
            self._last_geometry = current_geometry
        except Exception:
            pass
    
    def start_log_file(self, device_name):
        """创建日志文件并开始记录"""
        import os
        from datetime import datetime
        
        # 创建日志目录
        log_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "log")
        os.makedirs(log_dir, exist_ok=True)
        
        # 生成带时间戳的文件名
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_name = device_name.replace("/", "_").replace("\\", "_").replace(":", "")
        self._log_file_path = os.path.join(log_dir, f"{safe_name}_{timestamp}.log")
        
        # 打开文件（每次写入flush，确保数据安全）
        self._log_file = open(self._log_file_path, 'a', encoding='utf-8')
        self._last_log_line_count = 0  # 重置日志行数计数器
        print(f"[日志] 开始记录: {self._log_file_path}")
    
    def stop_log_file(self):
        """关闭日志文件"""
        if self._log_file:
            try:
                self._log_file.flush()
                self._log_file.close()
                print(f"[日志] 已保存: {self._log_file_path}")
            except Exception as e:
                print(f"[日志] 关闭失败: {e}")
            self._log_file = None
            self._log_file_path = ""
    
    def _strip_ansi(self, text):
        """清理 ANSI 转义码和控制字符"""
        # 1. 清理完整的 ANSI 转义序列
        ansi_escape = re.compile(r'\x1b\[[0-9;?=>]*[a-zA-Z]|\x1b\][^\x07]*\x07|\x1b[()][AB012]')
        text = ansi_escape.sub('', text)
        
        # 2. 清理残留的 CSI 片段（缺少 ESC 字符的转义序列残片）
        # 匹配: [?1l> [?2004l [?2004h [?25h [?=l [?=h 等终端控制残留
        csi_fragments = re.compile(r'\[\?[0-9;=]*[a-zA-Z>]|[<>]')
        text = csi_fragments.sub('', text)
        
        # 3. 清理其他控制字符（保留换行符）- 必须先于 = 符号清理
        text = re.sub(r'[\x00-\x09\x0b-\x1f\x7f]', '', text)
        
        # 4. 清理孤立的 = 符号（来自终端模式控制残留，如 ESC[?2004l 清理后的残片）
        # 匹配命令提示符后的孤立 =，如 "└─# =" 或 "└─# =ℹ"
        text = re.sub(r'(└─[#\$])\s*=\s*', r'\1 ', text)
        
        # 5. 处理换行符
        text = text.replace('\r\n', '\n').replace('\r', '\n')
        
        return text.strip()
    
    # ==================== 回显检测方法（方案B）====================
    
    def set_pending_command(self, command):
        """设置待检测的命令（发送命令时调用）"""
        # 清理命令：移除末尾换行符
        self._pending_command = command.strip()
        self._echo_buffer = ""
        self._echo_mode = True
        print(f"[回显检测] 设置待检测命令: {self._pending_command}")
    
    def _detect_prompt(self, text):
        """
        检测提示符（Linux + 交换机）
        
        Linux: user@host:~$ , root@kali:~# , ~$ , ~# , /#
        交换机: <H3C> , <Huawei> , <CTP> , [H3C] , Switch# , Router> , >
        """
        prompt_patterns = [
            # Linux 提示符
            r'[\w\-]+@[\w\-]+:[~$][#$]?\s*$',           # user@host:~$ 或 user@host:~#
            r'\[[\w\-]+@[\w\-]+\s*[^\]]*\][#$]\s*$',    # [user@host ~]#
            r'root@[\w\-]+:[#$][#$]?\s*$',               # root@kali:~# 或 root@kali:~$
            r'~\s*[#$]?\s*$',                           # ~ , ~$ 或 ~#
            r'/\s*[#$]?\s*$',                            # / , /# 或 /$ (root 用户)
            
            # 交换机提示符
            r'<[\w\-]+>\s*$',                           # <H3C> , <Huawei> , <CTP>
            r'\[[\w\-]+\]\s*$',                         # [H3C] , [Huawei]
            r'\[[\w\-]+\-[^\]]*\][#$]\s*$',             # [H3C-vlan100] , [H3C-GigabitEthernet0/0/1]
            r'[\w]+[#>]\s*$',                           # Switch# , Router> , Router#
            r'\(config[^)]*\)#\s*$',                    # (config)# , (config-if)#
            r'>\s*$',                                   # > (简单提示符)
        ]
        
        for pattern in prompt_patterns:
            if re.search(pattern, text):
                print(f"[回显检测] 检测到提示符: {text.strip()}")
                return True
        return False
    
    def _is_command_echo(self, text):
        """
        检测是否为命令回显
        
        匹配逻辑：
        1. 完全匹配：text == command
        2. 包含匹配：command 被 text 包含（处理 ANSI 码插入）
        """
        if not self._pending_command:
            return False
        
        # 清理文本：移除 ANSI 码和控制字符
        clean_text = self._strip_ansi(text)
        
        # 清理命令：移除特殊字符和 CSI 残留
        clean_command = self._strip_ansi(self._pending_command)
        clean_command = clean_command.replace('\n', '').replace('\r', '').strip()
        
        if not clean_command or not clean_text:
            return False
        
        # 跳过太短的文本（避免误判）
        if len(clean_text) < 3:
            return False
        
        # 1. 完全匹配
        if clean_text == clean_command:
            print(f"[回显检测] 完全匹配回显: {clean_text}")
            return True
        
        # 2. 包含匹配（命令回显通常包含完整命令）
        if clean_text.startswith(clean_command):
            # 完全匹配或前缀匹配：收到的文本是命令的前缀
            print(f"[回显检测] 前缀匹配回显: {clean_text[:30]}...")
            return True
        
        return False
    
    # ============================================================
    
    def append_raw(self, text):
        """
        高性能文本追加 - WindTerm风格双缓冲架构
        
        数据流：
        1. 同时进入显示缓冲区（用于实时显示）
        2. 同时进入日志缓冲区（用于批量保存）
        
        关键改进：在接收时记录时间戳，保证日志时间准确性
        
        pyte 会自动处理：
        - \r: 光标移到行首
        - \n: 光标移到下一行
        - \b: 退格
        - ANSI 转义序列：颜色、光标移动等
        """
        if not text:
            return
        
        # 缓存模式：累积数据不立即显示，但仍要记录到日志
        if self._cache_mode:
            self._cached_text += text
            # 即使在缓存模式下也要直接写入日志文件，确保轮次等信息被保存
            if self._log_file:
                current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                # 按行分割并写入
                for line in text.split('\n'):
                    clean_line = self._strip_ansi(line)
                    if clean_line.strip():  # 跳过空行
                        self._log_file.write(f"[{current_time}] {clean_line}\n")
                self._log_file.flush()
            else:
                print(f"[警告] 缓存模式下 _log_file 为 None，无法写入日志: {text[:50]}...")
            return
        
        # 拖动暂停：窗口拖动或滚动条拖动时，累积数据不刷新
        if self._mouse_pressed or self._in_scroll_drag:
            self._cached_during_press += text
            return
        
        # 保存原始数据和时间戳（用于日志）
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._permanent_log_buffer.append((current_time, text))
        print(f"[调试] append_raw 追加到日志缓冲区: {text[:50]}...")
        
        # WindTerm风格：双缓冲架构
        # 1. 更新显示缓冲区（实时显示）
        try:
            self.display_stream.feed(text)
        except Exception as e:
            print(f"[显示缓冲区错误] {e}")
            clean_text = text.replace('\x1b', '')
            self.display_stream.feed(clean_text)
        
        # 2. 更新日志缓冲区（批量保存）
        try:
            self.log_stream.feed(text)
        except Exception as e:
            print(f"[日志缓冲区错误] {e}")
            clean_text = text.replace('\x1b', '')
            self.log_stream.feed(clean_text)
        
        # 3. 触发刷新（节流）- 日志将在刷新时统一写入
        if not self._refresh_timer.isActive():
            self._refresh_timer.start(self._refresh_delay)
    
    def _refresh_display(self):
        """
        刷新显示（WindTerm风格）
        
        显示逻辑：
        1. 从显示缓冲区获取内容（无时间戳）
        2. 终端显示保持原始SSH输出格式
        3. 同时写入新增行到日志文件
        """
        # 从显示缓冲区获取内容
        current_lines = list(self.display_screen.display)
        
        # 检查是否有变化
        if current_lines == self._last_display_lines:
            return
        
        # 去除右侧空白的行
        display_lines = []
        for line in current_lines:
            # 去除右侧空白，但保留至少一个空格（空行）
            stripped = line.rstrip()
            display_lines.append(stripped if stripped else '')
        
        # ========== 关键修复：裁剪末尾的空行 ==========
        # 找到最后一个非空行，裁剪掉后面的空行
        last_content_line = len(display_lines) - 1
        while last_content_line >= 0 and not display_lines[last_content_line].strip():
            last_content_line -= 1
        
        # 只保留有内容的行（至少保留一行）
        display_lines = display_lines[:max(1, last_content_line + 1)]
        
        # ========== 写入新增行到日志 ==========
        if self._log_file and len(display_lines) > self._last_log_line_count:
            new_lines_count = len(display_lines) - self._last_log_line_count
            print(f"[调试] 写入日志: 新增 {new_lines_count} 行，总行数 {len(display_lines)}, 从第 {self._last_log_line_count} 行开始")
            current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            # 只写入新增的行
            for i in range(self._last_log_line_count, len(display_lines)):
                line = display_lines[i]
                # 清理 ANSI 转义码
                clean_line = self._strip_ansi(line)
                if clean_line.strip():  # 跳过空行
                    log_line = f"[{current_time}] {clean_line}\n"
                    self._log_file.write(log_line)
                    # 调试：打印实际写入的前50个字符
                    if i < self._last_log_line_count + 3:  # 只打印前3行
                        print(f"[调试] 实际写入日志: {log_line[:60]}...")
            self._log_file.flush()
            self._last_log_line_count = len(display_lines)
            print(f"[调试] 日志写入完成，更新 _last_log_line_count = {self._last_log_line_count}")
        
        # 设置文本（不带时间戳，保持原始格式）
        text = '\n'.join(display_lines)
        
        # 设置文本
        self.setPlainText(text)
        
        # 如果自动跟随开启，滚动到最新内容
        if self._auto_scroll:
            self._scroll_to_bottom()
        
        self._last_display_lines = current_lines
    
    def _scroll_to_bottom(self):
        """滚动到底部"""
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()
    
    def _on_scroll_changed(self, value):
        """智能检测用户滚动意图"""
        scroll_bar = self.verticalScrollBar()
        max_val = scroll_bar.maximum()
        
        if max_val == 0:
            return
        
        # 用户滚动到底部附近（95%），恢复自动跟随
        if value >= max_val * 0.95:
            self._auto_scroll = True
        elif value < max_val * 0.9:
            # 用户向上滚动查看历史，禁用自动跟随
            self._auto_scroll = False
    
    def _on_scroll_start(self):
        """滚动条开始拖动，暂停刷新"""
        print("[DEBUG] 滚动条开始拖动")
        self._in_scroll_drag = True  # 标记滚动条拖动状态
        self._mouse_pressed = True  # 强制设置，不管之前状态
    
    def _on_scroll_end(self):
        """滚动条结束拖动，恢复刷新"""
        print("[DEBUG] 滚动条结束拖动")
        self._in_scroll_drag = False  # 清除滚动条拖动状态
        self._mouse_pressed = False
        # 刷新累积的数据
        if self._cached_during_press:
            print(f"[DEBUG] 滚动条结束，刷新缓存: {len(self._cached_during_press)} 字符")
            self.append_raw(self._cached_during_press)
            self._cached_during_press = ""
    
    def _check_mouse_released(self):
        """检查鼠标是否已释放（备用机制）- 仅在非滚动条拖动时使用"""
        # 如果当前正在滚动条拖动中，不通过这个函数恢复
        if hasattr(self, '_in_scroll_drag') and self._in_scroll_drag:
            return
        
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtCore import Qt
        buttons = QApplication.mouseButtons()
        
        # 如果鼠标已释放，且当前是暂停状态，则恢复
        if not (buttons & Qt.MouseButton.LeftButton):
            if self._mouse_pressed:
                print("[DEBUG] 鼠标释放，恢复刷新")
                self._mouse_pressed = False
                if self._cached_during_press:
                    print(f"[DEBUG] 刷新缓存数据: {len(self._cached_during_press)} 字符")
                    self.append_raw(self._cached_during_press)
                    self._cached_during_press = ""
    
    # ==================== 输入处理 ====================
    
    def set_input_mode(self, enabled):
        """设置输入模式"""
        self.input_mode = enabled
        if enabled:
            self.setFocus()
    
    def keyPressEvent(self, event: QKeyEvent):
        """键盘事件处理"""
        # 忽略自动重复
        if event.isAutoRepeat():
            event.accept()
            return
        
        if not self.input_mode:
            event.ignore()
            return
        
        key = event.key()
        text = event.text()
        modifiers = event.modifiers()
        
        # 去重检查
        current_time = time.time() * 1000
        if text and text == self._last_key_text and (current_time - self._last_key_time) < 50:
            event.accept()
            return
        
        if text:
            self._last_key_time = current_time
            self._last_key_text = text
        
        # Ctrl+C - 中断
        if modifiers == Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_C:
            self.command_entered.emit("\x03")
            event.accept()
            return
        
        # Ctrl+L - 清屏
        if modifiers == Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_L:
            self.clear_screen()
            self.command_entered.emit("\x0c")
            event.accept()
            return
        
        # Enter/Return
        if key == Qt.Key.Key_Enter or key == Qt.Key.Key_Return:
            self.command_entered.emit("\r")
            self._last_key_text = ""
            event.accept()
            return
        
        # Backspace
        if key == Qt.Key.Key_Backspace:
            self.command_entered.emit("\x7f")  # DEL 字符（SSH标准）
            event.accept()
            return
        
        # Tab
        if key == Qt.Key.Key_Tab:
            self.command_entered.emit("\t")
            event.accept()
            return
        
        # 方向键（ANSI序列）
        arrow_keys = {
            Qt.Key.Key_Up: "\x1b[A",
            Qt.Key.Key_Down: "\x1b[B",
            Qt.Key.Key_Right: "\x1b[C",
            Qt.Key.Key_Left: "\x1b[D"
        }
        if key in arrow_keys:
            self.command_entered.emit(arrow_keys[key])
            event.accept()
            return
        
        # 普通字符
        if text:
            self.command_entered.emit(text)
            event.accept()
            return
        
        event.ignore()
    
    def inputMethodEvent(self, event):
        """阻止输入法"""
        event.ignore()
    
    def mousePressEvent(self, event):
        """鼠标按下事件"""
        # 不再清空缓存，让数据累积
        self._mouse_pressed = True
        super().mousePressEvent(event)
    
    def mouseReleaseEvent(self, event):
        """鼠标释放事件"""
        # 不再在这里处理，由定时器和滚动条事件处理
        super().mouseReleaseEvent(event)
    
    def event(self, event):
        """过滤输入法查询"""
        if event.type() == QEvent.Type.InputMethodQuery:
            event.ignore()
            return True
        return super().event(event)
    
    # ==================== 辅助方法 ====================
    
    def clear_screen(self):
        """清屏（双缓冲）"""
        # 重置显示缓冲区
        self.display_screen = pyte.Screen(200, 10000)
        self.display_stream = pyte.Stream(self.display_screen)
        
        # 重置日志缓冲区
        self.log_screen = pyte.Screen(200, 10000)
        self.log_stream = pyte.Stream(self.log_screen)
        
        self._last_display_lines = []
        self.clear()
    
    def resize_screen(self, cols, rows):
        """调整屏幕大小（双缓冲）"""
        self.display_screen.resize(rows, cols)
        self.log_screen.resize(rows, cols)
    
    def get_all_text(self):
        """获取所有文本"""
        return self.toPlainText()
    

    
    def get_timestamp(self):
        """获取时间戳"""
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    def append_output(self, text, with_timestamp=False, auto_scroll=True):
        """
        追加程序消息到终端
        
        参数:
            auto_scroll: 是否自动滚动到底部，默认True
        """
        # 进入显示缓冲区（在终端显示）
        self.append_raw(text + "\r\n")
        
        # 设置自动滚动（仅当是串口数据时启用，程序消息不启用）
        if auto_scroll:
            self._auto_scroll = True
    
    def append_info(self, text):
        """追加信息（分离处理）"""
        self.append_output(f"ℹ {text}", auto_scroll=False)
    
    def append_error(self, text):
        """追加错误（分离处理）"""
        self.append_output(f"✗ {text}", auto_scroll=False)
    
    def append_warning(self, text):
        """追加警告（分离处理）"""
        self.append_output(f"⚠ {text}", auto_scroll=False)
    
    def append_command(self, text):
        """追加命令（分离处理）"""
        self.append_output(f"> {text}", auto_scroll=False)
    
    def append_response(self, text):
        """追加响应（兼容旧接口）"""
        self.append_raw(text)
    
    def search_text(self, keyword):
        """搜索文本"""
        matches = []
        text = self.toPlainText()
        for i, line in enumerate(text.split('\n')):
            if keyword in line:
                matches.append(i)
        return matches
    
    def closeEvent(self, event):
        """窗口关闭时确保日志完整保存"""
        # 停止日志文件，确保数据不丢失
        self.stop_log_file()
        event.accept()


class ConnectionThread(QThread):
    """设备连接线程 - 避免阻塞UI"""
    
    connection_success = pyqtSignal(str, object)  # 协议类型, 连接对象
    connection_failed = pyqtSignal(str)  # 错误信息
    status_update = pyqtSignal(str)  # 状态更新
    
    def __init__(self, protocol, params):
        super().__init__()
        self.protocol = protocol
        self.params = params
        self.running = True
    
    def run(self):
        """后台执行连接"""
        try:
            print(f"[连接线程] 开始执行，协议: {self.protocol}")
            if self.protocol == "ssh":
                self._connect_ssh()
            elif self.protocol == "serial":
                self._connect_serial()
            elif self.protocol == "telnet":
                self._connect_telnet()
            print("[连接线程] 执行完成")
        except Exception as e:
            print(f"[连接线程] 异常: {str(e)}")
            if self.running:
                self.connection_failed.emit(f"连接失败: {str(e)}")
    
    def _connect_ssh(self):
        """SSH连接"""
        import paramiko
        
        ip = self.params.get('ip', '')
        port = int(self.params.get('port', 22))
        username = self.params.get('username', '')
        password = self.params.get('password', '')
        
        print(f"[SSH连接] 准备连接 {username}@{ip}:{port}")
        self.status_update.emit(f"正在连接 {username}@{ip}:{port}...")
        
        ssh_client = paramiko.SSHClient()
        ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        try:
            print("[SSH连接] 开始执行SSH连接...")
            # 在后台线程执行连接
            ssh_client.connect(
                hostname=ip,
                port=port,
                username=username,
                password=password,
                timeout=10,
                banner_timeout=10,
                auth_timeout=10
            )
            print("[SSH连接] SSH连接成功，创建shell通道...")
            
            # 创建shell通道
            ssh_channel = ssh_client.invoke_shell(term='xterm', width=80, height=24)
            ssh_channel.settimeout(1)
            print("[SSH连接] Shell通道创建成功")
            
            if self.running:
                print("[SSH连接] 发送连接成功信号")
                self.connection_success.emit("ssh", (ssh_client, ssh_channel))
                
        except paramiko.AuthenticationException as e:
            print(f"[SSH连接] 认证失败: {str(e)}")
            if self.running:
                self.connection_failed.emit("SSH认证失败，请检查用户名和密码")
        except paramiko.SSHException as e:
            print(f"[SSH连接] SSH异常: {str(e)}")
            if self.running:
                self.connection_failed.emit(f"SSH连接失败: {str(e)}")
        except Exception as e:
            print(f"[SSH连接] 其他异常: {str(e)}, 类型: {type(e).__name__}")
            if self.running:
                self.connection_failed.emit(f"连接失败: {str(e)}")
    
    def _connect_serial(self):
        """串口连接"""
        import serial
        
        port_name = self.params.get('com_port', '')
        baudrate = int(self.params.get('baud_rate', 115200))
        
        self.status_update.emit(f"正在连接串口 {port_name}...")
        
        try:
            serial_client = serial.Serial(
                port=port_name,
                baudrate=baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.1
            )
            
            if self.running:
                self.connection_success.emit("serial", serial_client)
                
        except Exception as e:
            if self.running:
                self.connection_failed.emit(f"串口连接失败: {str(e)}")
    
    def _connect_telnet(self):
        """Telnet连接"""
        from connection_protocols.telnet_client import TelnetClient
        
        ip = self.params.get('ip', '')
        port = int(self.params.get('port', 23))
        username = self.params.get('username', '')
        password = self.params.get('password', '')
        
        self.status_update.emit(f"正在连接 Telnet {ip}:{port}...")
        
        try:
            telnet_client = TelnetClient()
            result = telnet_client.connect(ip, username, password, port, timeout=10)
            
            if result.get('success'):
                if self.running:
                    self.connection_success.emit("telnet", telnet_client)
            else:
                if self.running:
                    self.connection_failed.emit(result.get('message', 'Telnet连接失败'))
        except Exception as e:
            if self.running:
                self.connection_failed.emit(f"Telnet连接失败: {str(e)}")
    
    def stop(self):
        """停止连接"""
        self.running = False


class CommandExecutor(QThread):
    """命令执行线程"""
    
    command_sent = pyqtSignal(str)
    response_received = pyqtSignal(str)
    execution_finished = pyqtSignal(bool, str)
    progress_updated = pyqtSignal(int, int)
    status_updated = pyqtSignal(str)
    execution_started = pyqtSignal()  # 执行开始信号
    execution_completed = pyqtSignal()  # 执行完成信号
    
    def __init__(self, serial_client, ssh_channel, telnet_client, commands, loop_count, loop_delay,
                 wait_complete_enabled, wait_keyword, wait_timeout, wait_failure_action,
                 stop_enabled, stop_keyword, stop_action, serial_execute=False):
        super().__init__()
        self.serial_client = serial_client
        self.ssh_channel = ssh_channel
        self.telnet_client = telnet_client  # Telnet客户端
        self.commands = commands
        self.loop_count = loop_count
        self.loop_delay = loop_delay
        self.wait_complete_enabled = wait_complete_enabled
        self.wait_keyword = wait_keyword
        self.wait_timeout = wait_timeout
        self.wait_failure_action = wait_failure_action
        self.stop_enabled = stop_enabled
        self.stop_keyword = stop_keyword
        self.stop_action = stop_action
        self.serial_execute = serial_execute  # 串行执行模式
        self.running = True
        self.response_buffer = ""
    
    def run(self):
        success_count = 0
        fail_count = 0
        self.execution_log = []  # 执行日志缓存

        # 判断是否需要等待响应
        # 串行模式 或 开启了等待完成，都需要等待响应
        need_wait_response = self.serial_execute or self.wait_complete_enabled
        
        # 通知UI开始执行
        self.execution_started.emit()
        
        try:
            for loop in range(1, self.loop_count + 1):
                if not self.running:
                    break
                
                self.progress_updated.emit(loop, self.loop_count)
                
                # 实时显示执行进度（同时记录到日志，通过on_status_updated处理）
                self.status_updated.emit(f"▶ 正在执行第 {loop}/{self.loop_count} 轮...")
                
                for cmd in self.commands:
                    if not self.running:
                        break
                    
                    self.command_sent.emit(cmd)
                    try:
                        # 优先使用SSH发送
                        if self.ssh_channel:
                            self.ssh_channel.send(cmd + '\n')
                        # 其次使用Telnet发送
                        elif self.telnet_client and self.telnet_client.connected:
                            # 与SSH保持一致：只发送命令，不立即读取响应
                            self.telnet_client.send_command(cmd, wait_time=0)
                        # 最后使用串口发送
                        elif self.serial_client:
                            command_bytes = cmd.encode('utf-8') + b'\r\n'
                            self.serial_client.write(command_bytes)
                        else:
                            self.execution_finished.emit(False, "未连接设备")
                            return
                    except Exception as e:
                        self.execution_finished.emit(False, f"发送命令失败: {str(e)}")
                        return
                    
                    # 串行执行模式：每个命令后都等待响应完成
                    if self.serial_execute:
                        keyword_found = False
                        start_time = time.time()
                        
                        # 如果用户配置了关键字则使用，否则使用#作为默认关键字（SSH提示符）
                        wait_keyword = self.wait_keyword if self.wait_complete_enabled else "#"
                        
                        while self.running and not keyword_found:
                            try:
                                # SSH读取 - 串行执行模式下，由CommandExecutor独占读取SSH数据
                                # 主线程的read_from_ssh会在ssh_read_paused=True时暂停
                                if self.ssh_channel:
                                    if self.ssh_channel.recv_ready():
                                        data = self.ssh_channel.recv(8192)
                                        if data:
                                            text = data.decode('utf-8', errors='ignore')
                                            self.response_buffer += text
                                            self.response_received.emit(text)
                                    
                                    if self.ssh_channel.recv_stderr_ready():
                                        data = self.ssh_channel.recv_stderr(8192)
                                        if data:
                                            text = data.decode('utf-8', errors='ignore')
                                            self.response_buffer += text
                                            self.response_received.emit(text)
                                # 串口读取
                                elif self.serial_client and self.serial_client.in_waiting > 0:
                                    data = self.serial_client.read(self.serial_client.in_waiting)
                                    text = data.decode('utf-8', errors='replace')
                                    self.response_buffer += text
                                    self.response_received.emit(text)
                                # Telnet读取
                                elif self.telnet_client and self.telnet_client.connected:
                                    result = self.telnet_client.read_output()
                                    if result.get('success'):
                                        output = result.get('output', '')
                                        if output:
                                            self.response_buffer += output
                                            self.response_received.emit(output)
                                
                                if self.stop_enabled and self.stop_keyword:
                                    if self.stop_keyword in self.response_buffer:
                                        if self.stop_action == 0:
                                            self.execution_finished.emit(False, f"检测到停止条件: {self.stop_keyword}")
                                            return
                                        else:
                                            log_msg = f"⚠ 检测到停止条件: {self.stop_keyword}，继续执行"
                                            self.status_updated.emit(log_msg)
                                            self.response_buffer = ""
                                
                                # 检查关键字
                                if wait_keyword and wait_keyword in self.response_buffer:
                                    print(f"[串行执行] 找到关键字: {wait_keyword}")
                                    keyword_found = True
                                    break
                                
                                # 超时检测
                                if self.wait_complete_enabled:
                                    timeout = self.wait_timeout
                                else:
                                    timeout = self.loop_delay * 2  # 默认等待loop_delay的2倍
                                
                                if (time.time() - start_time) * 1000 > timeout:
                                    print(f"[串行执行] 超时，当前buffer: {self.response_buffer[:200]}")
                                    if self.wait_complete_enabled and self.wait_failure_action == 2:
                                        self.execution_finished.emit(False, f"等待关键字超时: {wait_keyword}")
                                        return
                                    else:
                                        # 超时但不是严重错误，继续下一条
                                        log_msg = "⚠ 命令超时，跳过继续"
                                        self.status_updated.emit(log_msg)
                                        break
                                
                                time.sleep(0.01)
                            except Exception as e:
                                self.response_received.emit(f"读取错误: {str(e)}\n")
                                break
                        
                        if keyword_found:
                            self.response_buffer = ""
                            success_count += 1
                        else:
                            fail_count += 1
                    
                    # 原有等待完成模式（仅当未开启串行执行时）
                    elif self.wait_complete_enabled and self.wait_keyword:
                        keyword_found = False
                        start_time = time.time()
                        
                        while self.running and not keyword_found:
                            try:
                                if self.serial_client.in_waiting > 0:
                                    data = self.serial_client.read(self.serial_client.in_waiting)
                                    text = data.decode('utf-8', errors='replace')
                                    self.response_buffer += text
                                    self.response_received.emit(text)
                                    
                                    if self.stop_enabled and self.stop_keyword:
                                        if self.stop_keyword in self.response_buffer:
                                            if self.stop_action == 0:
                                                self.execution_finished.emit(False, f"检测到停止条件: {self.stop_keyword}")
                                                return
                                            else:
                                                self.status_updated.emit(f"⚠ 检测到停止条件: {self.stop_keyword}，继续执行")
                                                self.response_buffer = ""
                                    
                                if self.wait_keyword in self.response_buffer:
                                    keyword_found = True
                                    break

                                if (time.time() - start_time) * 1000 > self.wait_timeout:
                                    if self.wait_failure_action == 0:
                                        continue
                                    elif self.wait_failure_action == 1:
                                        self.status_updated.emit(f"⚠ 命令超时，跳过继续")
                                        break
                                    else:
                                        self.execution_finished.emit(False, f"等待关键字超时: {self.wait_keyword}")
                                        return
                                
                                time.sleep(0.01)
                            except Exception as e:
                                self.response_received.emit(f"读取错误: {str(e)}\n")
                                break
                        
                        # 统计成功/失败
                        if keyword_found:
                            self.response_buffer = ""
                            success_count += 1
                        else:
                            # 超时且未找到关键字
                            if self.wait_failure_action == 1:
                                fail_count += 1
                    else:
                        # 普通模式：等待loop_delay毫秒，默认算作成功
                        # Telnet/SSH：尝试读取响应（如果有）
                        if self.telnet_client and self.telnet_client.connected:
                            start_time = time.time()
                            while (time.time() - start_time) < (self.loop_delay / 1000.0):
                                try:
                                    result = self.telnet_client.read_output()
                                    if result.get('success'):
                                        output = result.get('output', '')
                                        if output:
                                            self.response_buffer += output
                                            self.response_received.emit(output)
                                    time.sleep(0.01)
                                except:
                                    break
                        elif self.loop_delay > 0:
                            time.sleep(self.loop_delay / 1000.0)
                        success_count += 1
                    
                    # 处理停止条件（串行模式缓存消息）
                    if self.stop_enabled and self.stop_keyword:
                        if self.stop_keyword in self.response_buffer:
                            if self.stop_action == 0:
                                self.execution_finished.emit(False, f"检测到停止条件: {self.stop_keyword}")
                                return
                            else:
                                log_msg = f"⚠ 检测到停止条件: {self.stop_keyword}，继续执行"
                                self.status_updated.emit(log_msg)
                    
                    if self.loop_delay > 0:
                        time.sleep(self.loop_delay / 1000.0)
                
                if self.loop_delay > 0 and loop < self.loop_count:
                    time.sleep(self.loop_delay / 1000.0)
            
            # 等待命令完成输出（最后一条命令需要额外等待时间）
            if self.wait_complete_enabled and self.wait_keyword:
                # 如果开启了等待完成，等待3秒让最后输出完成
                time.sleep(3)
            elif not self.wait_complete_enabled:
                # 如果没有开启等待完成，等待2秒让命令完成
                time.sleep(2)
            
            # 通知UI执行即将完成，准备恢复串口读取
            self.execution_completed.emit()
            
            self.execution_finished.emit(True, f"✓ 执行完成！成功: {success_count}, 失败: {fail_count}")
        
        except Exception as e:
            self.execution_finished.emit(False, f"执行错误: {str(e)}")
    
    def stop(self):
        self.running = False


class TemplateDialog(QDialog):
    def __init__(self, parent=None, template_data=None):
        super().__init__(parent)
        self.template_data = template_data or {}
        self.setStyleSheet(get_common_style())
        self.init_ui()
    
    def init_ui(self):
        self.setWindowTitle("编辑模板")
        self.setMinimumSize(450, 350)
        
        layout = QFormLayout(self)
        layout.setSpacing(10)
        
        self.name_edit = QLineEdit()
        self.name_edit.setText(self.template_data.get("name", ""))
        self.name_edit.setPlaceholderText("输入模板名称...")
        layout.addRow("模板名称:", self.name_edit)
        
        self.commands_edit = QTextEdit()
        self.commands_edit.setPlaceholderText("每行一条命令...")
        self.commands_edit.setText(self.template_data.get("commands", ""))
        layout.addRow("命令列表:", self.commands_edit)
        
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | 
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
    
    def get_data(self):
        return {
            "name": self.name_edit.text(),
            "commands": self.commands_edit.toPlainText()
        }


class TestExecutionPage(QWidget):
    """测试执行器页面"""
    
    def __init__(self):
        super().__init__()
        self.setStyleSheet(get_common_style() + """
            QWidget {
                background-color: #ffffff;
            }
            QLabel {
                color: #333333;
            }
            QGroupBox {
                color: #333333;
                font-weight: bold;
            }
            QCheckBox {
                color: #333333;
            }
            QCheckBox::indicator {
                border: 1px solid #cccccc;
                border-radius: 3px;
                background-color: #ffffff;
            }
            QCheckBox::indicator:checked {
                background-color: #3399ff;
                border-color: #3399ff;
            }
        """)
        
        self.serial_client = None
        self.serial_thread = None
        self.ssh_client = None
        self.ssh_channel = None
        self.telnet_client = None  # Telnet客户端
        self.telnet_thread = None  # Telnet读取线程
        self.running = False
        self.command_executor = None
        self.connection_thread = None  # 连接线程
        self.serial_read_paused = False  # 串行执行时暂停串口读取
        self.ssh_read_paused = False  # 串行执行时暂停SSH读取
        self.ssh_echo_mode = False  # SSH字符回显模式
        self.timer = QTimer()
        self.timer.start_time = None
        self.success_count = 0
        self.fail_count = 0
        
        self.device_configs = self.load_device_configs()
        self.templates = self.load_templates()
        
        self.init_ui()
    
    def load_device_configs(self):
        config_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), "device_configs.json")
        try:
            with open(config_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            return {}
    
    def load_templates(self):
        template_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates.json")
        try:
            with open(template_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            return {}
    
    def save_templates(self):
        template_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates.json")
        try:
            with open(template_file, 'w', encoding='utf-8') as f:
                json.dump(self.templates, f, ensure_ascii=False, indent=2)
        except Exception as e:
            QMessageBox.warning(self, "保存失败", f"无法保存模板: {str(e)}")
    
    def init_ui(self):
        """初始化UI"""
        main_layout = QHBoxLayout()
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)
        
        # 左侧 - 终端显示区域
        left_widget = self.create_terminal_panel()
        main_layout.addWidget(left_widget, 2)
        
        # 右侧 - 命令执行区域
        right_widget = self.create_control_panel()
        main_layout.addWidget(right_widget, 1)
        
        self.setLayout(main_layout)
        
        self.timer.timeout.connect(self.update_timer)
        
        # 初始化默认日志
    def create_terminal_panel(self):
        """创建串口终端面板"""
        panel = QFrame()
        panel.setStyleSheet("""
            QFrame {
                background-color: #ffffff;
                border-radius: 8px;
                border: 1px solid #cccccc;
            }
        """)
        
        layout = QVBoxLayout()
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        
        # ==================== 终端显示区域 ====================
        terminal_group = QGroupBox("终端输出")
        terminal_group.setStyleSheet("""
            QGroupBox {
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 6px;
                margin-top: 8px;
                padding-top: 8px;
                font-weight: bold;
                font-size: 14px;
                background-color: #f5f5f5;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                padding: 0 8px;
                color: #3399ff;
            }
        """)
        
        terminal_layout = QVBoxLayout()
        terminal_layout.setSpacing(5)
        
        # 终端工具栏（紧凑）
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        
        # 搜索框（紧凑）
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索...")
        self.search_input.setFixedWidth(120)
        self.search_input.setStyleSheet("""
            QLineEdit {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 3px 8px;
                font-size: 11px;
            }
            QLineEdit:focus {
                border-color: #3399ff;
            }
        """)
        self.search_input.textChanged.connect(self.on_search_text_changed)
        toolbar.addWidget(self.search_input)
        
        toolbar.addStretch()
        
        # 日志操作按钮组
        log_btn_layout = QHBoxLayout()
        log_btn_layout.setSpacing(4)
        
        self.save_log_btn = QPushButton("保存")
        self.save_log_btn.setToolTip("保存日志")
        self.save_log_btn.setMinimumWidth(50)
        self.save_log_btn.setStyleSheet("""
            QPushButton {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 4px 8px;
            }
            QPushButton:hover {
                background-color: #e6f7ff;
                border-color: #3399ff;
            }
        """)
        self.save_log_btn.clicked.connect(self.save_log)
        log_btn_layout.addWidget(self.save_log_btn)
        
        self.copy_log_btn = QPushButton("复制")
        self.copy_log_btn.setToolTip("复制")
        self.copy_log_btn.setMinimumWidth(50)
        self.copy_log_btn.setStyleSheet("""
            QPushButton {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 4px 8px;
            }
            QPushButton:hover {
                background-color: #e6f7ff;
                border-color: #3399ff;
            }
        """)
        self.copy_log_btn.clicked.connect(self.copy_log)
        log_btn_layout.addWidget(self.copy_log_btn)
        
        self.clear_btn = QPushButton("清空")
        self.clear_btn.setToolTip("清空")
        self.clear_btn.setMinimumWidth(50)
        self.clear_btn.setStyleSheet("""
            QPushButton {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 4px 8px;
            }
            QPushButton:hover {
                background-color: #fff1f0;
                border-color: #ff7875;
            }
        """)
        self.clear_btn.clicked.connect(self.clear_terminal)
        log_btn_layout.addWidget(self.clear_btn)
        
        toolbar.addLayout(log_btn_layout)
        
        terminal_layout.addLayout(toolbar)
        
        # 终端
        self.terminal = SerialTerminal()
        self.terminal.append_output("═══ 终端就绪 ═══")
        self.terminal.append_output("请选择设备并连接开始测试...")
        
        # 初始化完成，允许自动滚动
        self.terminal._is_initializing = False
        terminal_layout.addWidget(self.terminal)

        # 连接终端命令输入信号（确保只连接一次）
        try:
            self.terminal.command_entered.disconnect()
        except:
            pass
        self.terminal.command_entered.connect(self.send_command)
        
        terminal_group.setLayout(terminal_layout)
        
        # 终端显示区域
        layout.addWidget(terminal_group)
        
        panel.setLayout(layout)
        
        return panel
    
    def create_control_panel(self):
        """创建右侧命令控制面板"""
        panel = QFrame()
        panel.setStyleSheet("""
            QFrame {{
                background-color: #f5f5f5;
                border-radius: 8px;
                border: 1px solid #cccccc;
            }}
        """)
        
        layout = QVBoxLayout()
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        
        # ==================== 设备连接区域 ====================
        conn_group = QGroupBox("设备连接")
        conn_group.setStyleSheet("""
            QGroupBox {
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 6px;
                margin-top: 8px;
                padding-top: 8px;
                font-weight: bold;
                font-size: 14px;
                background-color: #f5f5f5;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                padding: 0 8px;
                color: #3399ff;
            }
        """)
        
        conn_layout = QHBoxLayout()
        conn_layout.setSpacing(8)
        conn_layout.setContentsMargins(10, 12, 10, 10)
        
        # 设备选择
        conn_layout.addWidget(QLabel("设备:"))
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(110)
        self.device_combo.setStyleSheet("""
            QComboBox {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 4px 8px;
            }
            QComboBox:focus {
                border-color: #3399ff;
            }
            QComboBox::drop-down {
                border: none;
                width: 20px;
            }
        """)
        
        # 加载设备配置
        self.device_combo.addItem("请选择设备", None)
        for device_name in self.device_configs.keys():
            self.device_combo.addItem(device_name, device_name)
        self.device_combo.currentTextChanged.connect(self.on_device_changed)
        conn_layout.addWidget(self.device_combo)
        
        conn_layout.addSpacing(10)
        
        # 协议选择
        conn_layout.addWidget(QLabel("协议:"))
        self.protocol_combo = QComboBox()
        self.protocol_combo.setMinimumWidth(90)
        self.protocol_combo.setStyleSheet("""
            QComboBox {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 4px 8px;
            }
            QComboBox:focus {
                border-color: #3399ff;
            }
            QComboBox::drop-down {
                border: none;
                width: 20px;
            }
        """)
        self.protocol_combo.currentIndexChanged.connect(self.on_protocol_changed)
        conn_layout.addWidget(self.protocol_combo)
        
        # 参数显示标签（用于显示IP/端口等信息）
        self.param_label = QLabel()
        self.param_label.setStyleSheet("color: #666666; font-size: 11px;")
        conn_layout.addWidget(self.param_label)
        
        conn_layout.addSpacing(10)
        
        # 连接按钮
        self.connect_btn = QPushButton("连接")
        self.connect_btn.setMinimumWidth(60)
        self.connect_btn.setStyleSheet("""
            QPushButton {
                background-color: #52c41a;
                color: #ffffff;
                border: none;
                border-radius: 4px;
                padding: 5px 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #73d13d;
            }
            QPushButton:pressed {
                background-color: #389e0d;
            }
            QPushButton:disabled {
                background-color: #cccccc;
                color: #999999;
            }
        """)
        self.connect_btn.clicked.connect(self.toggle_connection)
        conn_layout.addWidget(self.connect_btn)
        
        self.disconnect_btn = QPushButton("断开")
        self.disconnect_btn.setMinimumWidth(60)
        self.disconnect_btn.setEnabled(False)
        self.disconnect_btn.setStyleSheet("""
            QPushButton {
                background-color: #ff4d4f;
                color: #ffffff;
                border: none;
                border-radius: 4px;
                padding: 5px 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #ff7875;
            }
            QPushButton:pressed {
                background-color: #cf1322;
            }
            QPushButton:disabled {
                background-color: #cccccc;
                color: #999999;
            }
        """)
        self.disconnect_btn.clicked.connect(self.disconnect)
        conn_layout.addWidget(self.disconnect_btn)
        
        conn_layout.addStretch()
        
        conn_group.setLayout(conn_layout)
        layout.addWidget(conn_group)
        
        # ==================== 命令执行区域 ====================
        exec_group = QGroupBox("命令执行")
        exec_group.setStyleSheet("""
            QGroupBox {
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 6px;
                margin-top: 8px;
                padding-top: 8px;
                font-weight: bold;
                font-size: 14px;
                background-color: #f5f5f5;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                padding: 0 8px;
                color: #3399ff;
            }
        """)
        
        exec_layout = QVBoxLayout()
        exec_layout.setSpacing(8)
        
        # 命令输入
        cmd_label = QLabel("命令列表（每行一条）:")
        cmd_label.setStyleSheet("color: #666666; font-weight: normal;")
        exec_layout.addWidget(cmd_label)
        
        self.command_text = QTextEdit()
        self.command_text.setPlaceholderText("输入命令，每行一条...")
        self.command_text.setMinimumHeight(100)
        self.command_text.setStyleSheet("""
            QTextEdit {
                background-color: #f8f8f8;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 4px;
                font-family: 'Consolas', monospace;
                font-size: 12px;
                padding: 5px;
            }
        """)
        exec_layout.addWidget(self.command_text)
        
        # ==================== 动态参数区域 ====================
        params_group = QGroupBox("动态参数")
        params_group.setStyleSheet("""
            QGroupBox {
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 6px;
                margin-top: 8px;
                padding-top: 8px;
                font-weight: bold;
                font-size: 12px;
                background-color: #f5f5f5;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                padding: 0 8px;
                color: #ff9900;
            }}
        """)
        
        params_layout = QVBoxLayout()
        params_layout.setSpacing(4)
        
        params_hint = QLabel("💡 使用 $A $B $C $D $E $F 变量，如: ping $A -c $B -i $D")
        params_hint.setStyleSheet("color: #666666; font-weight: normal; font-size: 10px;")
        params_layout.addWidget(params_hint)
        
        # 第一行参数输入
        params_row1 = QHBoxLayout()
        params_row1.setSpacing(8)
        
        params_row1.addWidget(QLabel("$A:"))
        self.param_a_input = QLineEdit()
        self.param_a_input.setPlaceholderText("IP/范围/列表")
        self.param_a_input.setStyleSheet("""
            QLineEdit {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                font-family: 'Consolas', monospace;
                font-size: 11px;
                padding: 3px 6px;
            }
            QLineEdit:focus {
                border-color: #3399ff;
            }
        """)
        params_row1.addWidget(self.param_a_input)
        
        params_row1.addWidget(QLabel("$B:"))
        self.param_b_input = QLineEdit()
        self.param_b_input.setPlaceholderText("数字/范围/列表")
        self.param_b_input.setStyleSheet("""
            QLineEdit {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                font-family: 'Consolas', monospace;
                font-size: 11px;
                padding: 3px 6px;
            }
            QLineEdit:focus {
                border-color: #3399ff;
            }
        """)
        params_row1.addWidget(self.param_b_input)
        
        params_row1.addWidget(QLabel("$C:"))
        self.param_c_input = QLineEdit()
        self.param_c_input.setPlaceholderText("网卡/列表")
        self.param_c_input.setStyleSheet("""
            QLineEdit {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                font-family: 'Consolas', monospace;
                font-size: 11px;
                padding: 3px 6px;
            }
            QLineEdit:focus {
                border-color: #3399ff;
            }
        """)
        params_row1.addWidget(self.param_c_input)
        
        # 第二行参数输入
        params_row2 = QHBoxLayout()
        params_row2.setSpacing(8)
        
        params_row2.addWidget(QLabel("$D:"))
        self.param_d_input = QLineEdit()
        self.param_d_input.setPlaceholderText("接口/端口/列表")
        self.param_d_input.setStyleSheet("""
            QLineEdit {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                font-family: 'Consolas', monospace;
                font-size: 11px;
                padding: 3px 6px;
            }
            QLineEdit:focus {
                border-color: #3399ff;
            }
        """)
        params_row2.addWidget(self.param_d_input)
        
        params_row2.addWidget(QLabel("$E:"))
        self.param_e_input = QLineEdit()
        self.param_e_input.setPlaceholderText("时间/长度/列表")
        self.param_e_input.setStyleSheet("""
            QLineEdit {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                font-family: 'Consolas', monospace;
                font-size: 11px;
                padding: 3px 6px;
            }
            QLineEdit:focus {
                border-color: #3399ff;
            }
        """)
        params_row2.addWidget(self.param_e_input)
        
        params_row2.addWidget(QLabel("$F:"))
        self.param_f_input = QLineEdit()
        self.param_f_input.setPlaceholderText("协议/类型/列表")
        self.param_f_input.setStyleSheet("""
            QLineEdit {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                font-family: 'Consolas', monospace;
                font-size: 11px;
                padding: 3px 6px;
            }
            QLineEdit:focus {
                border-color: #3399ff;
            }
        """)
        params_row2.addWidget(self.param_f_input)
        
        params_layout.addLayout(params_row1)
        params_layout.addLayout(params_row2)
        params_group.setLayout(params_layout)
        exec_layout.addWidget(params_group)
        
        # ==================== 等待完成和停止条件 ====================
        wait_stop_row = QHBoxLayout()
        wait_stop_row.setSpacing(12)
        
        # 等待完成
        wait_group = QHBoxLayout()
        wait_group.setSpacing(6)
        
        self.wait_complete_check = QCheckBox("等待完成")
        self.wait_complete_check.setStyleSheet("color: #333333; font-size: 11px;")
        wait_group.addWidget(self.wait_complete_check)
        
        wait_group.addWidget(QLabel("关键字:"))
        self.wait_keyword_input = QLineEdit()
        self.wait_keyword_input.setPlaceholderText("如: root@~]")
        self.wait_keyword_input.setFixedWidth(70)
        self.wait_keyword_input.setStyleSheet("""
            QLineEdit {{
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 2px 5px;
                font-size: 11px;
            }}
        """)
        wait_group.addWidget(self.wait_keyword_input)
        
        wait_group.addWidget(QLabel("超时:"))
        self.wait_timeout_spin = QSpinBox()
        self.wait_timeout_spin.setRange(100, 60000)
        self.wait_timeout_spin.setValue(3000)
        self.wait_timeout_spin.setFixedWidth(60)
        self.wait_timeout_spin.setStyleSheet("""
            QSpinBox {{
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 2px;
                font-size: 11px;
            }}
        """)
        wait_group.addWidget(self.wait_timeout_spin)
        
        wait_group.addWidget(QLabel("ms"))
        
        wait_group.addWidget(QLabel("失败:"))
        self.wait_failure_combo = QComboBox()
        self.wait_failure_combo.addItems(["继续", "跳过", "停止"])
        self.wait_failure_combo.setFixedWidth(60)
        self.wait_failure_combo.setStyleSheet("""
            QComboBox {{
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 2px;
                font-size: 11px;
            }}
        """)
        wait_group.addWidget(self.wait_failure_combo)
        
        wait_stop_row.addLayout(wait_group)
        
        # 分隔线
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.VLine)
        separator.setStyleSheet("color: #cccccc;")
        wait_stop_row.addWidget(separator)
        
        # 停止条件
        stop_group = QHBoxLayout()
        stop_group.setSpacing(6)
        
        self.stop_check = QCheckBox("停止条件")
        self.stop_check.setStyleSheet("color: #333333; font-size: 11px;")
        stop_group.addWidget(self.stop_check)
        
        stop_group.addWidget(QLabel("关键字:"))
        self.stop_keyword_input = QLineEdit()
        self.stop_keyword_input.setPlaceholderText("如: ERROR")
        self.stop_keyword_input.setFixedWidth(70)
        self.stop_keyword_input.setStyleSheet("""
            QLineEdit {{
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 2px 5px;
                font-size: 11px;
            }}
        """)
        stop_group.addWidget(self.stop_keyword_input)
        
        stop_group.addWidget(QLabel("处理:"))
        self.stop_action_combo = QComboBox()
        self.stop_action_combo.addItems(["停止", "继续"])
        self.stop_action_combo.setFixedWidth(60)
        self.stop_action_combo.setStyleSheet("""
            QComboBox {{
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 2px;
                font-size: 11px;
            }}
        """)
        stop_group.addWidget(self.stop_action_combo)
        
        wait_stop_row.addLayout(stop_group)
        wait_stop_row.addStretch()
        
        exec_layout.addLayout(wait_stop_row)
        
        # 循环设置
        loop_layout = QHBoxLayout()
        loop_layout.setSpacing(10)

        loop_layout.addWidget(QLabel("循环:"))
        self.loop_count_spin = QSpinBox()
        self.loop_count_spin.setRange(1, 9999)
        self.loop_count_spin.setValue(1)
        self.loop_count_spin.setFixedWidth(60)
        self.loop_count_spin.setStyleSheet("""
            QSpinBox {{
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 2px;
                font-size: 11px;
            }}
        """)
        loop_layout.addWidget(self.loop_count_spin)

        loop_layout.addWidget(QLabel("次"))

        loop_layout.addWidget(QLabel("延时:"))
        self.loop_delay_spin = QSpinBox()
        self.loop_delay_spin.setRange(0, 60000)
        self.loop_delay_spin.setValue(500)
        self.loop_delay_spin.setFixedWidth(60)
        self.loop_delay_spin.setStyleSheet("""
            QSpinBox {{
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 3px;
                padding: 2px;
                font-size: 11px;
            }}
        """)
        loop_layout.addWidget(self.loop_delay_spin)

        loop_layout.addWidget(QLabel("ms"))
        loop_layout.addStretch()

        exec_layout.addLayout(loop_layout)

        # 串行执行选项
        serial_exec_layout = QHBoxLayout()
        serial_exec_layout.setSpacing(10)

        self.serial_execute_check = QCheckBox("串行执行")
        self.serial_execute_check.setStyleSheet("color: #333333; font-size: 11px;")
        self.serial_execute_check.setToolTip("开启后，等待当前命令响应完成后再发送下一条命令")
        serial_exec_layout.addWidget(self.serial_execute_check)

        serial_exec_layout.addStretch()

        exec_layout.addLayout(serial_exec_layout)
        
        # 进度和统计
        progress_layout = QHBoxLayout()
        progress_layout.setSpacing(8)
        
        self.progress_label = QLabel("进度: 0/0")
        self.progress_label.setStyleSheet("color: #666666; font-size: 11px;")
        progress_layout.addWidget(self.progress_label)
        
        self.timer_label = QLabel("⏱ 00:00")
        self.timer_label.setStyleSheet("color: #666666; font-size: 11px;")
        progress_layout.addWidget(self.timer_label)
        
        self.stats_label = QLabel("成功:0 失败:0")
        self.stats_label.setStyleSheet("color: #666666; font-size: 11px;")
        progress_layout.addWidget(self.stats_label)
        
        progress_layout.addStretch()
        exec_layout.addLayout(progress_layout)
        
        exec_group.setLayout(exec_layout)
        layout.addWidget(exec_group)
        
        # 执行按钮
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        
        self.start_btn = QPushButton("▶ 开始执行")
        self.start_btn.setMinimumWidth(100)
        self.start_btn.setStyleSheet("""
            QPushButton {
                background-color: #52c41a;
                color: #ffffff;
                border: none;
                border-radius: 4px;
                padding: 8px 20px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #73d13d;
            }
            QPushButton:pressed {
                background-color: #389e0d;
            }
            QPushButton:disabled {
                background-color: #d9d9d9;
                color: #999999;
            }
        """)
        self.start_btn.clicked.connect(self.start_execution)
        btn_layout.addWidget(self.start_btn)
        
        self.stop_exec_btn = QPushButton("⏹ 停止")
        self.stop_exec_btn.setMinimumWidth(80)
        self.stop_exec_btn.setStyleSheet("""
            QPushButton {
                background-color: #ff4d4f;
                color: #ffffff;
                border: none;
                border-radius: 4px;
                padding: 8px 16px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #ff7875;
            }
            QPushButton:pressed {
                background-color: #cf1322;
            }
        """)
        self.stop_exec_btn.clicked.connect(self.stop_execution)
        btn_layout.addWidget(self.stop_exec_btn)
        
        layout.addLayout(btn_layout)
        
        # 即时命令输入（用于SSH交互模式）
        cmd_input_layout = QHBoxLayout()
        cmd_input_layout.setSpacing(6)
        
        self.cmd_input = QLineEdit()
        self.cmd_input.setPlaceholderText("即时命令...")
        self.cmd_input.setStyleSheet("""
            QLineEdit {
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #cccccc;
                border-radius: 4px;
                font-family: 'Consolas', monospace;
                font-size: 12px;
                padding: 6px 10px;
            }
            QLineEdit:focus {
                border-color: #3399ff;
            }
        """)
        self.cmd_input.returnPressed.connect(self.on_send_command)
        cmd_input_layout.addWidget(self.cmd_input)
        
        self.send_cmd_btn = QPushButton("发送")
        self.send_cmd_btn.setMinimumWidth(60)
        self.send_cmd_btn.setStyleSheet("""
            QPushButton {
                background-color: #3399ff;
                color: #ffffff;
                border: none;
                border-radius: 4px;
                padding: 6px 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #69c0ff;
            }
            QPushButton:pressed {
                background-color: #1890ff;
            }
        """)
        self.send_cmd_btn.clicked.connect(self.on_send_command)
        cmd_input_layout.addWidget(self.send_cmd_btn)
        
        layout.addLayout(cmd_input_layout)
        
        layout.addStretch()
        
        panel.setLayout(layout)
        
        return panel
    

    
    def on_device_changed(self, device_name):
        self.protocol_combo.clear()
        
        if device_name and device_name in self.device_configs:
            device = self.device_configs[device_name]
            protocols = device.get("protocols", [])
            
            valid_protocols = [p for p in protocols 
                              if p.get("protocol", "").lower() in ["serial", "ssh", "telnet"]]
            
            for p in valid_protocols:
                protocol_name = p.get("protocol", "").upper()
                self.protocol_combo.addItem(protocol_name, p)
    
    def on_protocol_changed(self, index):
        if index >= 0:
            protocol_data = self.protocol_combo.currentData()
            if protocol_data:
                protocol = protocol_data.get("protocol", "").lower()
                
                if protocol == "serial":
                    com = protocol_data.get("com_port", "N/A")
                    baud = protocol_data.get("baud_rate", "N/A")
                    self.param_label.setText(f"│ {com} │ {baud} bps │")
                elif protocol in ["ssh", "telnet"]:
                    ip = protocol_data.get("ip", "N/A")
                    port = protocol_data.get("port", "N/A")
                    self.param_label.setText(f"│ {ip} │ {port} │")
            else:
                self.param_label.setText("请选择设备和协议")
        else:
            self.param_label.setText("请选择设备和协议")
    
    def refresh_ports(self):
        self.on_device_changed(self.device_combo.currentText())
    
    def toggle_connection(self):
        """切换连接状态 - 使用QTimer确保UI响应"""
        # 使用QTimer.singleShot确保不在任何阻塞操作中
        QTimer.singleShot(10, self._do_toggle_connection)
    
    def _do_toggle_connection(self):
        """实际执行连接切换"""
        print("[DEBUG] 开始执行连接切换")
        
        protocol_data = self.protocol_combo.currentData()
        if not protocol_data:
            self.terminal.append_error("请先选择设备和协议")
            print("[DEBUG] 未选择设备和协议")
            return
        
        protocol = protocol_data.get("protocol", "").lower()
        print(f"[DEBUG] 协议类型: {protocol}")
        
        # 判断当前连接状态
        is_connected = False
        if protocol == "serial" and self.serial_client and self.serial_client.is_open:
            is_connected = True
        elif protocol in ["ssh", "telnet"] and self.ssh_client:
            is_connected = True
        
        print(f"[DEBUG] 当前连接状态: {is_connected}")
        
        if not is_connected:
            if protocol == "serial":
                print("[DEBUG] 调用串口连接")
                self.connect_serial()
            elif protocol == "ssh":
                print("[DEBUG] 调用SSH连接")
                self.connect_ssh()
            elif protocol == "telnet":
                self.connect_telnet()
            else:
                self.terminal.append_warning(f"⚠ {protocol.upper()} 暂未实现")
        else:
            print("[DEBUG] 断开连接")
            self.disconnect()
    
    def connect_serial(self):
        """串口连接 - 使用后台线程"""
        protocol_data = self.protocol_combo.currentData()
        if not protocol_data:
            self.terminal.append_error("请先选择设备和协议")
            return
        
        protocol = protocol_data.get("protocol", "").lower()
        
        if protocol != "serial":
            self.terminal.append_warning(f"⚠ 当前协议不是串口")
            return
        
        port_name = protocol_data.get("com_port", "")
        baudrate = int(protocol_data.get("baud_rate", 115200))
        
        if not port_name:
            self.terminal.append_error("串口配置不完整，缺少COM端口")
            return
        
        # 禁用连接按钮，防止重复连接
        self.connect_btn.setEnabled(False)
        self.terminal.append_info(f"正在连接串口 {port_name}...")
        
        # 创建连接线程
        self.connection_thread = ConnectionThread("serial", protocol_data)
        self.connection_thread.status_update.connect(self.on_connection_status_update)
        self.connection_thread.connection_success.connect(self.on_serial_connected)
        self.connection_thread.connection_failed.connect(self.on_connection_failed)
        self.connection_thread.start()
    
    def connect_ssh(self):
        """SSH连接 - 使用后台线程"""
        print("[DEBUG] connect_ssh 开始执行")
        
        protocol_data = self.protocol_combo.currentData()
        if not protocol_data:
            self.terminal.append_error("请先选择设备和协议")
            return
        
        protocol = protocol_data.get("protocol", "").lower()
        if protocol != "ssh":
            self.terminal.append_warning(f"当前协议不是SSH")
            return
        
        ip = protocol_data.get("ip", "")
        port = int(protocol_data.get("port", 22))
        username = protocol_data.get("username", "")
        password = protocol_data.get("password", "")
        
        print(f"[DEBUG] SSH配置: ip={ip}, port={port}, username={username}")
        
        if not ip or not username:
            self.terminal.append_error("SSH配置不完整，请检查IP和用户名")
            return
        
        # 立即禁用连接按钮
        self.connect_btn.setEnabled(False)
        self.disconnect_btn.setEnabled(False)
        self.device_combo.setEnabled(False)
        self.protocol_combo.setEnabled(False)
        
        # 不在这里显示连接信息，由 ConnectionThread 的 status_update 信号触发
        print("[DEBUG] 准备创建连接线程")
        
        # 创建连接线程
        self.connection_thread = ConnectionThread("ssh", protocol_data)
        self.connection_thread.status_update.connect(self.on_connection_status_update)
        self.connection_thread.connection_success.connect(self.on_ssh_connected)
        self.connection_thread.connection_failed.connect(self.on_connection_failed)
        
        print("[DEBUG] 启动连接线程")
        self.connection_thread.start()
        print("[DEBUG] 连接线程已启动")
    
    def connect_telnet(self):
        """Telnet连接"""
        print("[DEBUG] connect_telnet 开始执行")
        
        protocol_data = self.protocol_combo.currentData()
        if not protocol_data:
            self.terminal.append_error("请先选择设备和协议")
            return
        
        protocol = protocol_data.get("protocol", "").lower()
        if protocol != "telnet":
            self.terminal.append_warning(f"当前协议不是Telnet")
            return
        
        ip = protocol_data.get("ip", "")
        port = int(protocol_data.get("port", 23))
        username = protocol_data.get("username", "")
        password = protocol_data.get("password", "")
        
        print(f"[DEBUG] Telnet配置: ip={ip}, port={port}, username={username}")
        
        if not ip:
            self.terminal.append_error("Telnet配置不完整，请检查IP")
            return
        
        # 禁用连接按钮
        self.connect_btn.setEnabled(False)
        self.disconnect_btn.setEnabled(False)
        self.device_combo.setEnabled(False)
        self.protocol_combo.setEnabled(False)
        
        # 创建Telnet连接线程
        self.connection_thread = ConnectionThread("telnet", protocol_data)
        self.connection_thread.status_update.connect(self.on_connection_status_update)
        self.connection_thread.connection_success.connect(self.on_telnet_connected)
        self.connection_thread.connection_failed.connect(self.on_connection_failed)
        
        print("[DEBUG] 启动Telnet连接线程")
        self.connection_thread.start()
        print("[DEBUG] Telnet连接线程已启动")
    
    def on_telnet_connected(self, protocol, connection_obj):
        """Telnet连接成功回调"""
        print(f"[主线程] Telnet连接成功")
        self.telnet_client = connection_obj
        
        # 清空终端并显示正确的协议标题
        self.terminal.clear_screen()
        self.terminal.append_output("═══ Telnet终端就绪 ═══")
        
        # 启动日志文件记录
        protocol_data = self.protocol_combo.currentData()
        ip = protocol_data.get("ip", "telnet") if protocol_data else "telnet"
        self.terminal.start_log_file(ip)
        
        # 启动Telnet读取线程
        self.telnet_thread = threading.Thread(target=self.read_from_telnet, daemon=True)
        self.telnet_thread.start()
        
        # 启用断开按钮
        self.connect_btn.setEnabled(False)
        self.disconnect_btn.setEnabled(True)
        
        # 更新连接状态
        self.update_connection_state(True)
        
        self.terminal.append_info(f"✓ Telnet已连接 {connection_obj.connection_info.get('ip', '')}")
    
    def read_from_telnet(self):
        """Telnet读取线程"""
        print("[DEBUG] read_from_telnet 线程启动")
        while self.running and self.telnet_client and self.telnet_client.connected:
            try:
                # 串行执行模式：暂停读取
                if hasattr(self, 'ssh_read_paused') and self.ssh_read_paused:
                    time.sleep(0.05)
                    continue
                
                # 使用Telnet的expect来读取输出
                if self.telnet_client.telnet:
                    # 尝试非阻塞读取
                    try:
                        self.telnet_client.telnet.sock.setblocking(False)
                        data = self.telnet_client.telnet.read_very_eager()
                        if data:
                            text = data.decode('utf-8', errors='ignore')
                            if text:
                                # 清理特殊字符，防止编码问题
                                text = self._clean_special_characters(text)
                                self.terminal.data_received.emit(text)
                    except:
                        pass
                
                time.sleep(0.01)
            except Exception as e:
                if self.running:
                    self.terminal.data_received.emit(f"\n[错误] Telnet读取错误: {str(e)}\n")
                break
        
        if self.running:
            self.terminal.data_received.emit("\n[信息] Telnet连接已断开\n")
            QTimer.singleShot(0, lambda: self.disconnect())
    
    def read_from_ssh(self):
        """SSH读取线程"""
        while self.running and self.ssh_channel:
            try:
                # 串行执行模式：暂停读取，等待命令执行完成
                if self.ssh_read_paused:
                    time.sleep(0.05)
                    continue
                    
                # 检查是否有数据可读
                if self.ssh_channel.recv_ready():
                    data = self.ssh_channel.recv(8192)
                    if data:
                        text = data.decode('utf-8', errors='ignore')
                        if text:
                            # 清理特殊字符，防止编码问题
                            text = self._clean_special_characters(text)
                            # 使用信号更新 GUI（线程安全）
                            self.terminal.data_received.emit(text)
                            


                if self.ssh_channel.recv_stderr_ready():
                    data = self.ssh_channel.recv_stderr(8192)
                    if data:
                        text = data.decode('utf-8', errors='ignore')
                        if text:
                            # 清理特殊字符，防止编码问题
                            text = self._clean_special_characters(text)
                            self.terminal.data_received.emit(text)
                            


                time.sleep(0.01)
            except Exception as e:
                if self.running:
                    # 使用信号显示错误
                    self.terminal.data_received.emit(f"\n[错误] SSH读取错误: {str(e)}\n")
                break

        if self.running:
            self.terminal.data_received.emit("\n[信息] SSH连接已断开\n")
            QTimer.singleShot(0, lambda: self.disconnect())
    
    def on_connection_status_update(self, status):
        """连接状态更新"""
        print(f"[主线程] 连接状态更新: {status}")
        self.terminal.append_info(status)
    
    def on_serial_connected(self, protocol, connection_obj):
        """串口连接成功回调"""
        print(f"[主线程] 串口连接成功")
        self.serial_client = connection_obj
        baudrate = int(self.protocol_combo.currentData().get("baud_rate", 115200))
        port_name = self.protocol_combo.currentData().get("com_port", "")
        
        # 清空终端并显示正确的协议标题
        self.terminal.clear_screen()
        self.terminal.append_output("═══ 串口终端就绪 ═══")
        self.terminal.append_info(f"✓ 已连接 {port_name} @ {baudrate} bps")
        
        # 启动日志文件记录
        self.terminal.start_log_file(port_name)
        
        self.update_connection_state(True)
        
        self.running = True
        self.serial_thread = threading.Thread(target=self.read_from_serial, daemon=True)
        self.serial_thread.start()
        
        # 只在当前没有执行命令时才启用开始按钮
        if not self.command_executor or not self.command_executor.isRunning():
            self.start_btn.setEnabled(True)
        
        # 启用终端输入模式
        self.terminal.set_input_mode(True)
        
        # 清理连接线程
        if self.connection_thread:
            self.connection_thread = None
    
    def _clean_special_characters(self, text):
        """
        清理无法用GBK编码的特殊字符
        
        参数:
            text: 原始文本
            
        返回: 清理后的文本
        """
        try:
            # 尝试用GBK编码，如果失败则清理特殊字符
            text.encode('gbk')
            return text
        except UnicodeEncodeError as e:
            # 清理无法编码的字符
            cleaned = ''
            for char in text:
                try:
                    char.encode('gbk')
                    cleaned += char
                except UnicodeEncodeError:
                    # 替换无法编码的字符为'?'
                    cleaned += '?'
            return cleaned
    
    def on_ssh_connected(self, protocol, connection_obj):
        """SSH连接成功回调"""
        print(f"[主线程] SSH连接成功回调触发")
        self.ssh_client, self.ssh_channel = connection_obj
        print(f"[主线程] ssh_client: {self.ssh_client}, ssh_channel: {self.ssh_channel}")
        
        # 清空终端并显示正确的协议标题
        self.terminal.clear_screen()
        self.terminal.append_output("═══ SSH终端就绪 ═══")
        self.terminal.append_info(f"✓ SSH连接成功")
        
        # 启动日志文件记录
        protocol_data = self.protocol_combo.currentData()
        ip = protocol_data.get("ip", "ssh") if protocol_data else "ssh"
        self.terminal.start_log_file(ip)
        
        print("[主线程] 更新连接状态")
        self.update_connection_state(True)
        
        print("[主线程] 启动SSH读取线程")
        self.running = True
        self.ssh_thread = threading.Thread(target=self.read_from_ssh, daemon=True)
        self.ssh_thread.start()
        
        # 只在当前没有执行命令时才启用开始按钮
        if not self.command_executor or not self.command_executor.isRunning():
            print("[主线程] 启用开始按钮")
            self.start_btn.setEnabled(True)
        
        # 启用终端输入模式
        print("[主线程] 启用终端输入模式")
        self.terminal.set_input_mode(True)
        
        # 清理连接线程
        if self.connection_thread:
            self.connection_thread = None
        
        print("[主线程] SSH连接成功处理完成")
    
    def on_connection_failed(self, error_msg):
        """连接失败回调"""
        print(f"[主线程] 连接失败: {error_msg}")
        self.terminal.append_error(error_msg)
        
        # 恢复连接按钮
        self.connect_btn.setEnabled(True)
        self.disconnect_btn.setEnabled(False)
        self.device_combo.setEnabled(True)
        self.protocol_combo.setEnabled(True)
        
        # 清理连接线程
        if self.connection_thread:
            self.connection_thread = None
        
        # 清理连接线程
        if self.connection_thread:
            self.connection_thread = None
    
    def update_connection_state(self, connected):
        self.connect_btn.setEnabled(not connected)
        self.disconnect_btn.setEnabled(connected)
        self.device_combo.setEnabled(not connected)
        self.protocol_combo.setEnabled(not connected)
    
    def disconnect(self):
        self.running = False
        
        # 停止连接线程（如果正在进行）
        if self.connection_thread and self.connection_thread.isRunning():
            self.connection_thread.stop()
            self.connection_thread.wait()
            self.connection_thread = None
        
        # 恢复串口和SSH读取
        self.serial_read_paused = False
        self.ssh_read_paused = False
        
        # 关闭缓存模式
        self.terminal.set_cache_mode(False)
        
        # 停止日志文件记录
        self.terminal.stop_log_file()
        
        # 断开串口
        if self.serial_client and self.serial_client.is_open:
            self.serial_client.close()
        self.serial_client = None
        
        # 断开SSH
        if self.ssh_client:
            try:
                self.ssh_client.close()
            except:
                pass
        self.ssh_client = None
        self.ssh_channel = None
        
        # 断开Telnet
        if self.telnet_client:
            try:
                self.telnet_client.disconnect()
            except:
                pass
        self.telnet_client = None
        self.telnet_thread = None
        
        self.terminal.append_info("✓ 已断开连接")
        self.update_connection_state(False)
        self.start_btn.setEnabled(False)
        self.stop_execution()

        # 禁用终端输入模式
        self.terminal.set_input_mode(False)

    def read_from_serial(self):
        print("[DEBUG] read_from_serial 线程启动")
        while self.running and self.serial_client and self.serial_client.is_open:
            try:
                # 串行执行模式：暂停读取，等待命令执行完成
                if self.serial_read_paused:
                    time.sleep(0.05)
                    continue
                    
                if self.serial_client.in_waiting > 0:
                    data = self.serial_client.read(self.serial_client.in_waiting)
                    print(f"[DEBUG] 收到串口数据: {len(data)} 字节")
                    try:
                        text = data.decode('utf-8', errors='replace')
                        # 清理特殊字符，防止编码问题
                        text = self._clean_special_characters(text)
                        # 通过信号发送，让缓存模式生效
                        self.terminal.data_received.emit(text)
                    except Exception as e:
                        print(f"[DEBUG] 解码错误: {e}")
                time.sleep(0.01)
            except Exception as e:
                if self.running:
                    self.terminal.append_error(f"读取错误: {str(e)}")
                break
        print("[DEBUG] read_from_serial 线程结束")
    
    def on_send_command(self):
        """即时命令输入处理"""
        command = self.cmd_input.text().strip()
        if command:
            self.send_command(command + '\n')  # 及时命令需要换行
            self.cmd_input.clear()
    
    def send_command(self, command):
        """发送命令或字符到设备"""
        # 优先使用SSH发送
        if self.ssh_channel:
            try:
                # 直接发送，不过滤回显（和串口一样直接记录原始数据）
                self.ssh_channel.send(command)
                return True
            except Exception as e:
                self.terminal.append_error(f"SSH发送失败: {str(e)}")
                return False

        # 其次使用串口发送
        if not self.serial_client or not self.serial_client.is_open:
            self.terminal.append_error("未连接设备")
            return False

        try:
            # 直接发送，不过滤回显
            command_bytes = command.encode('utf-8')
            self.serial_client.write(command_bytes)
            return True
        except Exception as e:
            self.terminal.append_error(f"发送失败: {str(e)}")
            return False
    
    def clear_terminal(self):
        """清空终端"""
        self.terminal.clear_screen()
        self.terminal.log_lines = []
        self.terminal.append_output("═══ 终端已清空 ═══")
    
    def save_log(self):
        filepath, _ = QFileDialog.getSaveFileName(
            self, "保存日志", 
            os.path.join(os.path.dirname(os.path.dirname(__file__)), "log"),
            "日志文件 (*.log *.txt)"
        )
        
        if filepath:
            try:
                with open(filepath, 'w', encoding='utf-8') as f:
                    f.write(self.terminal.get_all_text())
                QMessageBox.information(self, "保存成功", f"日志已保存到:\n{filepath}")
            except Exception as e:
                QMessageBox.warning(self, "保存失败", f"无法保存日志:\n{str(e)}")
    
    def copy_log(self):
        from PyQt6.QtWidgets import QApplication
        clipboard = QApplication.clipboard()
        clipboard.setText(self.terminal.toPlainText())
        self.terminal.append_info("✓ 日志已复制到剪贴板")
    
    def on_search_text_changed(self, text):
        if not text:
            return
        
        matches = self.terminal.search_text(text)
        if matches:
            self.terminal.append_info(f"🔍 找到 {len(matches)} 处匹配")
    
    def parse_parameter_value(self, param_value):
        """
        解析参数值，支持多种格式：
        - 单个值: "192.168.1.1" -> ["192.168.1.1"]
        - 数字范围: "1-99" 或 "{1,10}" -> [1, 2, 3, ..., 99]
        - IP范围: "192.168.1.1-192.168.1.10" -> ["192.168.1.1", ..., "192.168.1.10"]
        - 列表: "a,b,c" -> ["a", "b", "c"]
        
        返回: 值列表
        """
        if not param_value or not param_value.strip():
            return []
        
        param_value = param_value.strip()
        
        # 尝试解析为 {start,end} 格式范围 (如: {1,10} -> [1,2,3,...,10])
        if param_value.startswith('{') and param_value.endswith('}'):
            inner = param_value[1:-1].strip()
            if ',' in inner:
                parts = inner.split(',')
                if len(parts) == 2:
                    try:
                        start = int(parts[0].strip())
                        end = int(parts[1].strip())
                        if start <= end:
                            return list(range(start, end + 1))
                    except ValueError:
                        pass
        
        # 尝试解析为数字范围 (如: 1-99)
        if '-' in param_value and not ',' in param_value:
            parts = param_value.split('-')
            if len(parts) == 2:
                try:
                    start = int(parts[0].strip())
                    end = int(parts[1].strip())
                    if start <= end:
                        return list(range(start, end + 1))
                except ValueError:
                    pass
        
        # 尝试解析为IP范围 (如: 192.168.1.1-192.168.1.10)
        if '-' in param_value and param_value.count('.') >= 6:  # 至少6个点（两个IP）
            parts = param_value.split('-')
            if len(parts) == 2:
                try:
                    ip1_parts = parts[0].strip().split('.')
                    ip2_parts = parts[1].strip().split('.')
                    if len(ip1_parts) == 4 and len(ip2_parts) == 4:
                        # 提取最后一段数字范围
                        last_octet_start = int(ip1_parts[3])
                        last_octet_end = int(ip2_parts[3])
                        prefix = '.'.join(ip1_parts[:3])
                        return [f"{prefix}.{i}" for i in range(last_octet_start, last_octet_end + 1)]
                except ValueError:
                    pass
        
        # 尝试解析为列表 (如: a,b,c 或 192.168.1.1,192.168.1.2)
        if ',' in param_value:
            items = [item.strip() for item in param_value.split(',') if item.strip()]
            return items
        
        # 单个值
        return [param_value]
    
    def replace_parameters(self, command, param_values):
        """
        替换命令中的参数变量
        
        参数:
            command: 命令字符串，例如 "ping $A -c $B -i $D"
            param_values: 参数字典，例如 {'A': ['192.168.1.1'], 'B': [4], 'D': ['eth0']}
        
        返回: 替换后的命令列表（如果参数有多个值，会生成多条命令）
        """
        # 检查命令中是否包含参数
        if ('$A' not in command and '$B' not in command and '$C' not in command and
            '$D' not in command and '$E' not in command and '$F' not in command):
            return [command]
        
        # 获取参数值的笛卡尔积
        from itertools import product
        
        param_a_values = param_values.get('A', [''])
        param_b_values = param_values.get('B', [''])
        param_c_values = param_values.get('C', [''])
        param_d_values = param_values.get('D', [''])
        param_e_values = param_values.get('E', [''])
        param_f_values = param_values.get('F', [''])
        
        # 如果某个参数没有提供值，使用空字符串
        if not param_a_values:
            param_a_values = ['']
        if not param_b_values:
            param_b_values = ['']
        if not param_c_values:
            param_c_values = ['']
        if not param_d_values:
            param_d_values = ['']
        if not param_e_values:
            param_e_values = ['']
        if not param_f_values:
            param_f_values = ['']
        
        # 生成所有参数组合
        commands = []
        for a, b, c, d, e, f in product(param_a_values, param_b_values, param_c_values,
                                        param_d_values, param_e_values, param_f_values):
            cmd = command.replace('$A', str(a)).replace('$B', str(b)).replace('$C', str(c))
            cmd = cmd.replace('$D', str(d)).replace('$E', str(e)).replace('$F', str(f))
            commands.append(cmd)
        
        return commands
    
    def expand_command_parameters(self, commands):
        """
        扩展命令列表，替换所有参数
        
        参数:
            commands: 原始命令列表
        
        返回: 替换参数后的命令列表
        """
        # 解析参数值
        param_values = {}
        
        param_a_text = self.param_a_input.text()
        if param_a_text.strip():
            param_values['A'] = self.parse_parameter_value(param_a_text)
        
        param_b_text = self.param_b_input.text()
        if param_b_text.strip():
            param_values['B'] = self.parse_parameter_value(param_b_text)
        
        param_c_text = self.param_c_input.text()
        if param_c_text.strip():
            param_values['C'] = self.parse_parameter_value(param_c_text)
        
        param_d_text = self.param_d_input.text()
        if param_d_text.strip():
            param_values['D'] = self.parse_parameter_value(param_d_text)
        
        param_e_text = self.param_e_input.text()
        if param_e_text.strip():
            param_values['E'] = self.parse_parameter_value(param_e_text)
        
        param_f_text = self.param_f_input.text()
        if param_f_text.strip():
            param_values['F'] = self.parse_parameter_value(param_f_text)
        
        # 如果没有参数，直接返回原命令
        if not param_values:
            return commands
        
        # 替换参数
        expanded_commands = []
        for cmd in commands:
            expanded = self.replace_parameters(cmd, param_values)
            expanded_commands.extend(expanded)
        
        return expanded_commands
    
    def get_commands(self):
        """获取命令列表（已应用参数替换）"""
        text = self.command_text.toPlainText()
        commands = [line.strip() for line in text.split('\n') if line.strip()]
        
        # 应用参数扩展
        expanded_commands = self.expand_command_parameters(commands)
        
        return expanded_commands
    
    def start_execution(self):
        # 获取原始命令
        text = self.command_text.toPlainText()
        original_commands = [line.strip() for line in text.split('\n') if line.strip()]
        
        if not original_commands:
            self.terminal.append_error("请先输入命令")
            return
        
        # 获取扩展后的命令（应用参数替换）
        commands = self.get_commands()
        
        # 检查连接状态（支持串口和SSH）
        is_connected = bool((self.serial_client and self.serial_client.is_open) or (self.ssh_client and self.ssh_channel))
        if not is_connected:
            self.terminal.append_error("请先连接设备")
            return
        
        # 获取串行执行模式
        serial_execute = self.serial_execute_check.isChecked()
        
        # 启用缓存模式，减少UI更新提高拖动流畅度
        # 串行执行模式下实时显示，非串行模式使用缓存
        self.terminal.set_cache_mode(not serial_execute)
        
        loop_count = self.loop_count_spin.value()
        loop_delay = self.loop_delay_spin.value()
        
        wait_complete = self.wait_complete_check.isChecked()
        wait_keyword = self.wait_keyword_input.text() if wait_complete else ""
        wait_timeout = self.wait_timeout_spin.value()
        wait_failure = self.wait_failure_combo.currentIndex()
        
        stop_enabled = self.stop_check.isChecked()
        stop_keyword = self.stop_keyword_input.text() if stop_enabled else ""
        stop_action = self.stop_action_combo.currentIndex()
        
        # 显示命令扩展信息
        if len(commands) != len(original_commands):
            self.terminal.append_info(f"═══ 原始命令: {len(original_commands)} 条 → 扩展后: {len(commands)} 条 ═══")
        else:
            self.terminal.append_info(f"═══ 开始执行: {len(commands)} 条命令 ═══")
        
        self.command_executor = CommandExecutor(
            self.serial_client, self.ssh_channel, self.telnet_client, commands, loop_count, loop_delay,
            wait_complete, wait_keyword, wait_timeout, wait_failure,
            stop_enabled, stop_keyword, stop_action, serial_execute
        )
        
        self.command_executor.command_sent.connect(self.on_command_sent)
        self.command_executor.response_received.connect(self.on_response_received)
        self.command_executor.execution_finished.connect(self.on_execution_finished)
        self.command_executor.progress_updated.connect(self.on_progress_updated)
        self.command_executor.status_updated.connect(self.on_status_updated)
        
        # 串行执行模式：暂停串口和SSH读取线程，避免数据穿插
        if serial_execute:
            self.serial_read_paused = True
            self.ssh_read_paused = True
        
        self.start_btn.setEnabled(False)
        self.stop_exec_btn.setEnabled(True)
        self.connect_btn.setEnabled(False)
        
        self.success_count = 0
        self.fail_count = 0
        self.update_stats()
        
        self.timer.start_time = time.time()
        self.timer.start(1000)
        
        self.command_executor.start()
        
        # 注意：进度消息由 CommandExecutor 循环中自动发送，不要重复发送
    
    def on_command_sent(self, command):
        """命令发送回调"""
        # 设置回显模式
        if self.ssh_channel:
            self.ssh_echo_mode = True
    
    def on_response_received(self, response):
        self.terminal.append_response(response)
    
    def on_execution_finished(self, success, message):
        self.timer.stop()
        
        # 串行模式：先输出缓存的执行日志
        # 恢复串口读取（串行执行模式结束后）
        self.serial_read_paused = False
        self.ssh_read_paused = False
        self.ssh_echo_mode = False  # 退出回显模式
        
        # 再等待一小段时间（确保所有输出都已显示）
        QTimer.singleShot(500, lambda: self._show_execution_result(success, message))
    
    def _show_execution_result(self, success, message):
        """显示执行结果"""
        # 关闭缓存模式并刷新显示累积的数据
        self.terminal.set_cache_mode(False)
        
        if success:
            self.terminal.append_info(message)
        else:
            self.terminal.append_error(message)
        
        self.start_btn.setEnabled(True)
        self.stop_exec_btn.setEnabled(False)
        # 恢复连接按钮状态（根据当前连接状态）
        is_connected = bool((self.serial_client and self.serial_client.is_open) or (self.ssh_client and self.ssh_channel is not None))
        self.connect_btn.setEnabled(not is_connected)
        self.disconnect_btn.setEnabled(is_connected)
    
    def on_progress_updated(self, current, total):
        self.progress_label.setText(f"进度: {current}/{total}")
    
    def on_status_updated(self, status):
        print(f"[调试] on_status_updated 被调用: {status}")
        # 显示在终端
        self.terminal.append_info(status)
        # 直接写入日志文件（不依赖display_screen，避免被覆盖）
        if self.terminal._log_file:
            current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            clean_line = self.terminal._strip_ansi(status)
            if clean_line.strip():
                self.terminal._log_file.write(f"[{current_time}] ℹ {clean_line}\n")
                self.terminal._log_file.flush()
                print(f"[调试] 直接写入日志: [{current_time}] ℹ {clean_line[:50]}...")
    
    def stop_execution(self):
        if self.command_executor and self.command_executor.isRunning():
            self.command_executor.stop()
            self.command_executor.wait()
        
        self.timer.stop()
        
        # 恢复串口和SSH读取（防止被暂停）
        self.serial_read_paused = False
        self.ssh_read_paused = False
        
        # 关闭缓存模式并刷新显示
        self.terminal.set_cache_mode(False)
        
        self.terminal.append_warning("⚠ 执行已停止")
        
        self.start_btn.setEnabled(True)
        self.stop_exec_btn.setEnabled(False)
        # 恢复连接按钮状态（根据当前连接状态）
        is_connected = bool((self.serial_client and self.serial_client.is_open) or (self.ssh_client and self.ssh_channel is not None))
        self.connect_btn.setEnabled(not is_connected)
        self.disconnect_btn.setEnabled(is_connected)
    
    def update_timer(self):
        if self.timer.start_time:
            elapsed = int(time.time() - self.timer.start_time)
            hours = elapsed // 3600
            minutes = (elapsed % 3600) // 60
            seconds = elapsed % 60
            self.timer_label.setText(f"⏱ {hours:02d}:{minutes:02d}:{seconds:02d}")
    
    def update_stats(self):
        total = self.success_count + self.fail_count
        if total > 0:
            rate = (self.success_count / total) * 100
            self.stats_label.setText(f"成功: {self.success_count}  失败: {self.fail_count}  成功率: {rate:.1f}%")
        else:
            self.stats_label.setText("成功: 0  失败: 0  成功率: 0%")
    
    # 模板管理
    def update_template_list(self):
        self.template_list.clear()
        for name in self.templates.keys():
            self.template_list.addItem(name)
    
    def add_template(self):
        dialog = TemplateDialog(self)
        if dialog.exec():
            data = dialog.get_data()
            if data["name"]:
                self.templates[data["name"]] = data["commands"]
                self.save_templates()
                self.update_template_list()
    
    def edit_template(self):
        current = self.template_list.currentItem()
        if not current:
            return
        
        name = current.text()
        commands = self.templates.get(name, "")
        
        dialog = TemplateDialog(self, {"name": name, "commands": commands})
        if dialog.exec():
            data = dialog.get_data()
            if data["name"] and data["name"] != name:
                del self.templates[name]
            if data["name"]:
                self.templates[data["name"]] = data["commands"]
                self.save_templates()
                self.update_template_list()
    
    def del_template(self):
        current = self.template_list.currentItem()
        if not current:
            return
        
        name = current.text()
        reply = QMessageBox.question(self, "确认删除", f"确定要删除模板 '{name}' 吗?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            del self.templates[name]
            self.save_templates()
            self.update_template_list()
    
    def apply_template(self):
        current = self.template_list.currentItem()
        if not current:
            return
        
        name = current.text()
        commands = self.templates.get(name, "")
        if commands:
            self.command_text.setPlainText(commands)
            self.terminal.append_info(f"✓ 已加载模板: {name}")
    
    def closeEvent(self, event):
        """窗口关闭时确保日志完整保存"""
        # 停止日志文件，确保数据不丢失
        if hasattr(self, 'terminal') and self.terminal:
            self.terminal.stop_log_file()
        event.accept()
