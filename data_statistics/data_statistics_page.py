import os
import re
from datetime import datetime
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit, 
    QTableWidget, QTableWidgetItem, QHeaderView, QGroupBox,
    QTabWidget, QScrollArea, QGridLayout, QFrame, QLineEdit,
    QPushButton, QMessageBox, QSplitter
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QPalette, QColor
import matplotlib.pyplot as plt
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side


class LogDataParser:
    """日志数据解析器"""
    
    def __init__(self, log_dir=None):
        if log_dir is None:
            self.log_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "log")
        else:
            self.log_dir = log_dir
    
    def parse_all_logs(self):
        """解析所有日志文件"""
        if not os.path.exists(self.log_dir):
            return []
        
        all_sessions = []
        for filename in os.listdir(self.log_dir):
            if filename.endswith('.log'):
                filepath = os.path.join(self.log_dir, filename)
                session_data = self.parse_log_file(filepath)
                if session_data:
                    all_sessions.append(session_data)
        
        # 按开始时间倒序排列
        all_sessions.sort(key=lambda x: x.get('start_time', ''), reverse=True)
        return all_sessions
    
    def parse_log_file(self, filepath):
        """解析单个日志文件"""
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        except Exception as e:
            print(f"读取日志文件失败 {filepath}: {e}")
            return None
        
        if not lines:
            return None
        
        # 提取设备名称
        filename = os.path.basename(filepath)
        device_name = self.extract_device_name(filename)
        
        session_data = {
            'filepath': filepath,
            'filename': filename,
            'device_name': device_name,
            'start_time': None,
            'end_time': None,
            'total_rounds': 0,
            'successful_rounds': 0,
            'failed_rounds': 0,
            'rounds': [],
            'commands': [],
            'total_tests': 0
        }
        
        current_round = None
        round_pattern = re.compile(r'正在执行第 (\d+)/(\d+) 轮')
        time_pattern = re.compile(r'\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]')
        ping_pattern = re.compile(r'(\d+) packets transmitted, (\d+) received')
        
        for line in lines:
            # 提取时间戳
            time_match = time_pattern.search(line)
            if time_match:
                timestamp = time_match.group(1)
                if session_data['start_time'] is None:
                    session_data['start_time'] = timestamp
                session_data['end_time'] = timestamp
            
            # 提取轮次信息
            round_match = round_pattern.search(line)
            if round_match:
                current_round = int(round_match.group(1))
                total_rounds = int(round_match.group(2))
                session_data['total_rounds'] = total_rounds
                
                # 创建新轮次记录
                round_data = {
                    'round_number': current_round,
                    'start_time': timestamp,
                    'end_time': None,
                    'commands': [],
                    'success': None,
                    'packet_loss': None,
                    'avg_rtt': None
                }
                session_data['rounds'].append(round_data)
                continue
            
            # 提取ping统计
            ping_match = ping_pattern.search(line)
            if ping_match and current_round and session_data['rounds']:
                transmitted = int(ping_match.group(1))
                received = int(ping_match.group(2))
                
                # 计算成功率
                if transmitted > 0:
                    success_rate = (received / transmitted) * 100
                    if success_rate == 100:
                        session_data['successful_rounds'] += 1
                        session_data['rounds'][-1]['success'] = True
                    else:
                        session_data['failed_rounds'] += 1
                        session_data['rounds'][-1]['success'] = False
                    session_data['rounds'][-1]['packet_loss'] = 100 - success_rate
                else:
                    session_data['failed_rounds'] += 1
                    session_data['rounds'][-1]['success'] = False
                    session_data['rounds'][-1]['packet_loss'] = 100
                
                # 提取平均延迟
                if 'rtt min/avg/max/mdev' in line:
                    parts = line.split('=')
                    if len(parts) > 1:
                        rtt_part = parts[1].split('/')[1].strip()
                        try:
                            session_data['rounds'][-1]['avg_rtt'] = float(rtt_part)
                        except:
                            pass
        
        session_data['total_tests'] = len(session_data['rounds'])
        return session_data
    
    def extract_device_name(self, filename):
        """从文件名提取设备名称"""
        # 格式: IP_YYYYMMDD_HHMMSS.log 或 COM3_YYYYMMDD_HHMMSS.log
        parts = filename.split('_')
        if len(parts) >= 3:
            return parts[0]
        return filename.replace('.log', '')


class DataStatisticsPage(QWidget):
    """数据统计页面"""
    
    def __init__(self):
        super().__init__()
        self.parser = LogDataParser()
        self.init_ui()
        self.load_statistics()
        
        # 定时刷新（每30秒）
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.load_statistics)
        self.refresh_timer.start(30000)
    
    def init_ui(self):
        """初始化UI"""
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(0, 0, 0, 0)
        
        # 创建标签页
        tab_widget = QTabWidget()
        
        # 概览页面
        overview_tab = self.create_overview_tab()
        tab_widget.addTab(overview_tab, "📊 概览")
        
        # 详细数据页面
        details_tab = self.create_details_tab()
        tab_widget.addTab(details_tab, "📋 详细数据")
        
# 设备统计页面
        device_tab = self.create_device_tab()
        tab_widget.addTab(device_tab, "🖥️ 设备统计")
        
        # 关键字提取页面
        keyword_tab = self.create_keyword_tab()
        tab_widget.addTab(keyword_tab, "🔍 关键字提取")
        
        main_layout.addWidget(tab_widget)
        self.setLayout(main_layout)
    
    def create_overview_tab(self):
        """创建概览标签页"""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        
        container = QWidget()
        layout = QVBoxLayout()
        layout.setSpacing(15)
        
        # 统计卡片布局
        cards_layout = QGridLayout()
        cards_layout.setSpacing(15)
        
        # 总测试次数卡片
        self.total_tests_card = self.create_stat_card("总测试次数", "0", "#3498db")
        cards_layout.addWidget(self.total_tests_card, 0, 0)
        
        # 总轮次卡片
        self.total_rounds_card = self.create_stat_card("总执行轮次", "0", "#2ecc71")
        cards_layout.addWidget(self.total_rounds_card, 0, 1)
        
        # 成功率卡片
        self.success_rate_card = self.create_stat_card("平均成功率", "0%", "#e74c3c")
        cards_layout.addWidget(self.success_rate_card, 0, 2)
        
        # 设备数量卡片
        self.device_count_card = self.create_stat_card("测试设备数", "0", "#f39c12")
        cards_layout.addWidget(self.device_count_card, 1, 0)
        
        # 平均延迟卡片
        self.avg_rtt_card = self.create_stat_card("平均延迟", "0ms", "#9b59b6")
        cards_layout.addWidget(self.avg_rtt_card, 1, 1)
        
        # 今日测试卡片
        self.today_tests_card = self.create_stat_card("今日测试", "0", "#1abc9c")
        cards_layout.addWidget(self.today_tests_card, 1, 2)
        
        layout.addLayout(cards_layout)
        
        # 图表区域
        chart_group = QGroupBox("📈 成功率趋势")
        chart_group.setStyleSheet("""
            QGroupBox {
                font-size: 16px;
                font-weight: bold;
                color: #333333;
                border: 2px solid #dddddd;
                border-radius: 8px;
                margin-top: 10px;
                padding: 15px;
            }
        """)
        chart_layout = QVBoxLayout()
        
        # 创建趋势图
        self.trend_figure = Figure(figsize=(8, 4), dpi=100)
        self.trend_canvas = FigureCanvas(self.trend_figure)
        chart_layout.addWidget(self.trend_canvas)
        
        chart_group.setLayout(chart_layout)
        layout.addWidget(chart_group)
        
        container.setLayout(layout)
        scroll.setWidget(container)
        return scroll
    
    def create_stat_card(self, title, value, color):
        """创建统计卡片"""
        card = QFrame()
        card.setStyleSheet(f"""
            QFrame {{
                background-color: {color};
                border-radius: 10px;
                padding: 20px;
                min-width: 150px;
                min-height: 100px;
            }}
        """)
        
        card_layout = QVBoxLayout()
        card_layout.setSpacing(5)
        
        title_label = QLabel(title)
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_label.setStyleSheet("""
            QLabel {
                font-size: 14px;
                color: white;
                font-weight: bold;
            }
        """)
        
        value_label = QLabel(value)
        value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        value_label.setStyleSheet("""
            QLabel {
                font-size: 28px;
                font-weight: bold;
                color: white;
            }
        """)
        
        card_layout.addWidget(title_label)
        card_layout.addWidget(value_label)
        card.setLayout(card_layout)
        
        # 保存值标签的引用
        card.value_label = value_label
        return card
    
    def create_details_tab(self):
        """创建详细数据标签页"""
        layout = QVBoxLayout()
        
        # 表格
        self.details_table = QTableWidget()
        self.details_table.setColumnCount(8)
        self.details_table.setHorizontalHeaderLabels([
            "设备", "开始时间", "轮次", "成功", "失败", "成功率", "平均延迟(ms)", "日志文件"
        ])
        
        # 设置表格样式
        self.details_table.setAlternatingRowColors(True)
        self.details_table.horizontalHeader().setStretchLastSection(True)
        self.details_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.details_table.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #f9f9f9;
                gridline-color: #e0e0e0;
                border: none;
            }
            QTableWidget::item {
                padding: 8px;
                border-bottom: 1px solid #e0e0e0;
            }
            QHeaderView::section {
                background-color: #3498db;
                color: white;
                font-weight: bold;
                padding: 8px;
                border: none;
            }
        """)
        
        layout.addWidget(self.details_table)
        
        container = QWidget()
        container.setLayout(layout)
        return container
    
    def create_device_tab(self):
        """创建设备统计标签页"""
        layout = QVBoxLayout()
        
        # 设备统计表格
        self.device_table = QTableWidget()
        self.device_table.setColumnCount(6)
        self.device_table.setHorizontalHeaderLabels([
            "设备", "测试次数", "总轮次", "成功轮次", "失败轮次", "成功率"
        ])
        
        self.device_table.setAlternatingRowColors(True)
        self.device_table.horizontalHeader().setStretchLastSection(True)
        self.device_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.device_table.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #f9f9f9;
                gridline-color: #e0e0e0;
                border: none;
            }
            QTableWidget::item {
                padding: 8px;
                border-bottom: 1px solid #e0e0e0;
            }
            QHeaderView::section {
                background-color: #3498db;
                color: white;
                font-weight: bold;
                padding: 8px;
                border: none;
            }
        """)
        
        layout.addWidget(self.device_table)
        
        container = QWidget()
        container.setLayout(layout)
        return container
    
    def load_statistics(self):
        """加载统计数据"""
        sessions = self.parser.parse_all_logs()
        
        if not sessions:
            return
        
        # 计算概览数据
        self.update_overview(sessions)
        
        # 更新详细表格
        self.update_details_table(sessions)
        
        # 更新设备统计
        self.update_device_table(sessions)
        
        # 更新趋势图
        self.update_trend_chart(sessions)
    
    def update_overview(self, sessions):
        """更新概览数据"""
        total_tests = len(sessions)
        total_rounds = sum(s['total_rounds'] for s in sessions)
        successful_rounds = sum(s['successful_rounds'] for s in sessions)
        failed_rounds = sum(s['failed_rounds'] for s in sessions)
        
        # 成功率
        success_rate = (successful_rounds / total_rounds * 100) if total_rounds > 0 else 0
        
        # 平均延迟
        all_rtts = []
        for session in sessions:
            for round_data in session['rounds']:
                if round_data.get('avg_rtt') is not None:
                    all_rtts.append(round_data['avg_rtt'])
        avg_rtt = sum(all_rtts) / len(all_rtts) if all_rtts else 0
        
        # 设备数量
        devices = set(s['device_name'] for s in sessions)
        device_count = len(devices)
        
        # 今日测试
        today = datetime.now().strftime("%Y-%m-%d")
        today_tests = sum(1 for s in sessions if s['start_time'] and s['start_time'].startswith(today))
        
        # 更新卡片
        self.update_stat_card(self.total_tests_card, str(total_tests))
        self.update_stat_card(self.total_rounds_card, str(total_rounds))
        self.update_stat_card(self.success_rate_card, f"{success_rate:.1f}%")
        self.update_stat_card(self.device_count_card, str(device_count))
        self.update_stat_card(self.avg_rtt_card, f"{avg_rtt:.1f}ms")
        self.update_stat_card(self.today_tests_card, str(today_tests))
    
    def update_stat_card(self, card, value):
        """更新统计卡片值"""
        card.value_label.setText(value)
    
    def update_details_table(self, sessions):
        """更新详细数据表格"""
        self.details_table.setRowCount(len(sessions))
        
        for row, session in enumerate(sessions):
            # 设备
            self.details_table.setItem(row, 0, QTableWidgetItem(session['device_name']))
            
            # 开始时间
            self.details_table.setItem(row, 1, QTableWidgetItem(session['start_time'] or "N/A"))
            
            # 轮次
            self.details_table.setItem(row, 2, QTableWidgetItem(str(session['total_rounds'])))
            
            # 成功
            self.details_table.setItem(row, 3, QTableWidgetItem(str(session['successful_rounds'])))
            
            # 失败
            self.details_table.setItem(row, 4, QTableWidgetItem(str(session['failed_rounds'])))
            
            # 成功率
            if session['total_rounds'] > 0:
                rate = session['successful_rounds'] / session['total_rounds'] * 100
                rate_text = f"{rate:.1f}%"
            else:
                rate_text = "N/A"
            self.details_table.setItem(row, 5, QTableWidgetItem(rate_text))
            
            # 平均延迟
            round_rtts = [r.get('avg_rtt') for r in session['rounds'] if r.get('avg_rtt') is not None]
            avg_rtt = sum(round_rtts) / len(round_rtts) if round_rtts else 0
            self.details_table.setItem(row, 6, QTableWidgetItem(f"{avg_rtt:.1f}"))
            
            # 日志文件
            self.details_table.setItem(row, 7, QTableWidgetItem(session['filename']))
    
    def update_device_table(self, sessions):
        """更新设备统计表格"""
        # 按设备分组
        device_stats = {}
        for session in sessions:
            device = session['device_name']
            if device not in device_stats:
                device_stats[device] = {
                    'tests': 0,
                    'total_rounds': 0,
                    'successful_rounds': 0,
                    'failed_rounds': 0
                }
            device_stats[device]['tests'] += 1
            device_stats[device]['total_rounds'] += session['total_rounds']
            device_stats[device]['successful_rounds'] += session['successful_rounds']
            device_stats[device]['failed_rounds'] += session['failed_rounds']
        
        self.device_table.setRowCount(len(device_stats))
        
        for row, (device, stats) in enumerate(device_stats.items()):
            # 设备
            self.device_table.setItem(row, 0, QTableWidgetItem(device))
            
            # 测试次数
            self.device_table.setItem(row, 1, QTableWidgetItem(str(stats['tests'])))
            
            # 总轮次
            self.device_table.setItem(row, 2, QTableWidgetItem(str(stats['total_rounds'])))
            
            # 成功轮次
            self.device_table.setItem(row, 3, QTableWidgetItem(str(stats['successful_rounds'])))
            
            # 失败轮次
            self.device_table.setItem(row, 4, QTableWidgetItem(str(stats['failed_rounds'])))
            
            # 成功率
            if stats['total_rounds'] > 0:
                rate = stats['successful_rounds'] / stats['total_rounds'] * 100
                rate_text = f"{rate:.1f}%"
            else:
                rate_text = "N/A"
            self.device_table.setItem(row, 5, QTableWidgetItem(rate_text))
    
    def update_trend_chart(self, sessions):
        """更新趋势图"""
        self.trend_figure.clear()
        ax = self.trend_figure.add_subplot(111)
        
        if not sessions:
            return
        
        # 按日期统计
        daily_stats = {}
        for session in sessions:
            if session['start_time']:
                date = session['start_time'].split()[0]
                if date not in daily_stats:
                    daily_stats[date] = {'total': 0, 'success': 0}
                
                daily_stats[date]['total'] += session['total_rounds']
                daily_stats[date]['success'] += session['successful_rounds']
        
        if not daily_stats:
            return
        
        # 排序日期
        sorted_dates = sorted(daily_stats.keys())
        dates = [datetime.strptime(d, "%Y-%m-%d") for d in sorted_dates]
        success_rates = []
        
        for date in sorted_dates:
            stats = daily_stats[date]
            if stats['total'] > 0:
                rate = stats['success'] / stats['total'] * 100
            else:
                rate = 0
            success_rates.append(rate)
        
        # 绘制图表
        ax.plot(dates, success_rates, marker='o', linewidth=2, markersize=6, color='#2ecc71')
        ax.set_title('每日测试成功率趋势', fontsize=14, fontweight='bold')
        ax.set_xlabel('日期', fontsize=12)
        ax.set_ylabel('成功率 (%)', fontsize=12)
        ax.grid(True, alpha=0.3)
        ax.set_ylim(0, 100)
        
        # 旋转日期标签
        self.trend_figure.autofmt_xdate()
        
        self.trend_canvas.draw()
    
    def create_keyword_tab(self):
        """创建关键字提取标签页"""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        
        container = QWidget()
        layout = QVBoxLayout()
        layout.setSpacing(15)
        
        # 关键字输入区域
        keyword_group = QGroupBox("关键字设置")
        keyword_group.setStyleSheet("""
            QGroupBox {
                font-size: 16px;
                font-weight: bold;
                color: #333333;
                border: 2px solid #dddddd;
                border-radius: 8px;
                margin-top: 10px;
                padding: 15px;
            }
        """)
        keyword_layout = QVBoxLayout()
        
        # 默认关键字
        default_keywords = "<CTP>,TUname=,IUname=,IUvalue="
        keyword_label = QLabel(f"输入关键字（用逗号分隔）：")
        keyword_label.setStyleSheet("""
            QLabel {
                font-size: 14px;
                font-weight: bold;
                color: #333333;
                margin-bottom: 5px;
            }
        """)
        keyword_layout.addWidget(keyword_label)
        
        self.keyword_input = QLineEdit(default_keywords)
        self.keyword_input.setStyleSheet("""
            QLineEdit {
                padding: 10px;
                font-size: 14px;
                border: 2px solid #cccccc;
                border-radius: 6px;
                background-color: #ffffff;
            }
            QLineEdit:focus {
                border-color: #3498db;
            }
        """)
        keyword_layout.addWidget(self.keyword_input)
        
        # 按钮布局
        button_layout = QHBoxLayout()
        
        self.scan_button = QPushButton("📁 扫描日志文件")
        self.scan_button.setStyleSheet("""
            QPushButton {
                background-color: #3498db;
                color: white;
                padding: 10px 20px;
                font-size: 14px;
                font-weight: bold;
                border: none;
                border-radius: 6px;
                min-width: 150px;
            }
            QPushButton:hover {
                background-color: #2980b9;
            }
            QPushButton:pressed {
                background-color: #2471a3;
            }
        """)
        self.scan_button.clicked.connect(self.scan_log_files)
        button_layout.addWidget(self.scan_button)
        
        self.extract_button = QPushButton("🔍 提取关键字")
        self.extract_button.setStyleSheet("""
            QPushButton {
                background-color: #2ecc71;
                color: white;
                padding: 10px 20px;
                font-size: 14px;
                font-weight: bold;
                border: none;
                border-radius: 6px;
                min-width: 150px;
            }
            QPushButton:hover {
                background-color: #27ae60;
            }
            QPushButton:pressed {
                background-color: #219653;
            }
        """)
        self.extract_button.clicked.connect(self.extract_keywords)
        self.extract_button.setEnabled(False)
        button_layout.addWidget(self.extract_button)
        
        self.export_button = QPushButton("📊 导出Excel")
        self.export_button.setStyleSheet("""
            QPushButton {
                background-color: #e74c3c;
                color: white;
                padding: 10px 20px;
                font-size: 14px;
                font-weight: bold;
                border: none;
                border-radius: 6px;
                min-width: 150px;
            }
            QPushButton:hover {
                background-color: #c0392b;
            }
            QPushButton:pressed {
                background-color: #a93226;
            }
        """)
        self.export_button.clicked.connect(self.export_to_excel)
        self.export_button.setEnabled(False)
        button_layout.addWidget(self.export_button)
        
        button_layout.addStretch()
        keyword_layout.addLayout(button_layout)
        
        keyword_group.setLayout(keyword_layout)
        layout.addWidget(keyword_group)
        
        # 文件列表区域
        file_group = QGroupBox("匹配的日志文件 (可勾选选择)")
        file_group.setStyleSheet("""
            QGroupBox {
                font-size: 16px;
                font-weight: bold;
                color: #333333;
                border: 2px solid #dddddd;
                border-radius: 8px;
                margin-top: 10px;
                padding: 15px;
            }
        """)
        file_layout = QVBoxLayout()
        
        # 创建文件选择表格
        self.file_table = QTableWidget()
        self.file_table.setColumnCount(3)
        self.file_table.setHorizontalHeaderLabels(["选择", "文件名", "路径"])
        self.file_table.setAlternatingRowColors(True)
        self.file_table.horizontalHeader().setStretchLastSection(True)
        self.file_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.setMaximumHeight(200)
        self.file_table.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #f9f9f9;
                gridline-color: #e0e0e0;
                border: 1px solid #cccccc;
                border-radius: 6px;
            }
            QTableWidget::item {
                padding: 8px;
                border-bottom: 1px solid #e0e0e0;
            }
            QHeaderView::section {
                background-color: #3498db;
                color: white;
                font-weight: bold;
                padding: 8px;
                border: none;
            }
        """)
        file_layout.addWidget(self.file_table)
        
        # 全选/反选按钮
        select_button_layout = QHBoxLayout()
        
        self.select_all_button = QPushButton("全选")
        self.select_all_button.setStyleSheet("""
            QPushButton {
                background-color: #95a5a6;
                color: white;
                padding: 5px 15px;
                font-size: 12px;
                border: none;
                border-radius: 4px;
                min-width: 80px;
            }
            QPushButton:hover {
                background-color: #7f8c8d;
            }
        """)
        self.select_all_button.clicked.connect(self.select_all_files)
        select_button_layout.addWidget(self.select_all_button)
        
        self.deselect_all_button = QPushButton("全不选")
        self.deselect_all_button.setStyleSheet("""
            QPushButton {
                background-color: #95a5a6;
                color: white;
                padding: 5px 15px;
                font-size: 12px;
                border: none;
                border-radius: 4px;
                min-width: 80px;
            }
            QPushButton:hover {
                background-color: #7f8c8d;
            }
        """)
        self.deselect_all_button.clicked.connect(self.deselect_all_files)
        select_button_layout.addWidget(self.deselect_all_button)
        
        select_button_layout.addStretch()
        file_layout.addLayout(select_button_layout)
        
        file_group.setLayout(file_layout)
        layout.addWidget(file_group)
        
        # 结果表格区域
        result_group = QGroupBox("提取结果")
        result_group.setStyleSheet("""
            QGroupBox {
                font-size: 16px;
                font-weight: bold;
                color: #333333;
                border: 2px solid #dddddd;
                border-radius: 8px;
                margin-top: 10px;
                padding: 15px;
            }
        """)
        result_layout = QVBoxLayout()
        
        self.result_table = QTableWidget()
        self.result_table.setColumnCount(4)
        self.result_table.setHorizontalHeaderLabels([
            "文件名", "关键字", "匹配行内容", "时间戳"
        ])
        self.result_table.setAlternatingRowColors(True)
        self.result_table.horizontalHeader().setStretchLastSection(True)
        self.result_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.result_table.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #f9f9f9;
                gridline-color: #e0e0e0;
                border: none;
            }
            QTableWidget::item {
                padding: 8px;
                border-bottom: 1px solid #e0e0e0;
            }
            QHeaderView::section {
                background-color: #3498db;
                color: white;
                font-weight: bold;
                padding: 8px;
                border: none;
            }
        """)
        result_layout.addWidget(self.result_table)
        
        # 统计信息
        self.stats_label = QLabel("准备就绪")
        self.stats_label.setStyleSheet("""
            QLabel {
                font-size: 14px;
                color: #666666;
                margin-top: 10px;
                padding: 10px;
                background-color: #f0f0f0;
                border-radius: 6px;
            }
        """)
        result_layout.addWidget(self.stats_label)
        
        result_group.setLayout(result_layout)
        layout.addWidget(result_group)
        
        container.setLayout(layout)
        scroll.setWidget(container)
        return scroll
    
    def scan_log_files(self):
        """扫描日志文件"""
        # 获取脚本所在目录
        script_dir = os.path.dirname(os.path.dirname(__file__))
        log_dir = os.path.join(script_dir, "log")
        
        if not os.path.exists(log_dir):
            QMessageBox.warning(self, "警告", f"日志目录不存在: {log_dir}")
            return
        
        # 扫描.log和.txt文件
        log_files = []
        for filename in os.listdir(log_dir):
            if filename.endswith('.log') or filename.endswith('.txt'):
                log_files.append({
                    'path': os.path.join(log_dir, filename),
                    'name': filename
                })
        
        if not log_files:
            QMessageBox.information(self, "提示", "未找到日志文件")
            return
        
        # 在表格中显示文件列表
        self.file_table.setRowCount(len(log_files))
        for row, file_info in enumerate(log_files):
            # 复选框
            checkbox_item = QTableWidgetItem()
            checkbox_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            checkbox_item.setCheckState(Qt.CheckState.Checked)
            self.file_table.setItem(row, 0, checkbox_item)
            
            # 文件名
            self.file_table.setItem(row, 1, QTableWidgetItem(file_info['name']))
            
            # 路径
            self.file_table.setItem(row, 2, QTableWidgetItem(file_info['path']))
        
        # 调整列宽
        self.file_table.setColumnWidth(0, 50)  # 选择列
        self.file_table.setColumnWidth(1, 250)  # 文件名列
        # 路径列自动拉伸
        
        self.all_log_files = log_files
        self.extract_button.setEnabled(True)
        self.stats_label.setText(f"扫描完成，找到 {len(log_files)} 个日志文件，请选择要处理的文件")
    
    def select_all_files(self):
        """全选文件"""
        for row in range(self.file_table.rowCount()):
            item = self.file_table.item(row, 0)
            if item:
                item.setCheckState(Qt.CheckState.Checked)
    
    def deselect_all_files(self):
        """全不选文件"""
        for row in range(self.file_table.rowCount()):
            item = self.file_table.item(row, 0)
            if item:
                item.setCheckState(Qt.CheckState.Unchecked)
    
    def get_selected_files(self):
        """获取选中的文件"""
        selected_files = []
        for row in range(self.file_table.rowCount()):
            checkbox_item = self.file_table.item(row, 0)
            if checkbox_item and checkbox_item.checkState() == Qt.CheckState.Checked:
                selected_files.append(self.all_log_files[row]['path'])
        return selected_files
    
    def extract_keywords(self):
        """提取关键字"""
        if not hasattr(self, 'all_log_files') or not self.all_log_files:
            QMessageBox.warning(self, "警告", "请先扫描日志文件")
            return
        
        # 获取选中的文件
        selected_files = self.get_selected_files()
        if not selected_files:
            QMessageBox.warning(self, "警告", "请至少选择一个日志文件")
            return
        
        # 获取关键字
        keywords_text = self.keyword_input.text().strip()
        if not keywords_text:
            QMessageBox.warning(self, "警告", "请输入关键字")
            return
        
        # 分割关键字
        keywords = [kw.strip() for kw in keywords_text.split(',') if kw.strip()]
        if not keywords:
            QMessageBox.warning(self, "警告", "请输入有效的关键字")
            return
        
        # 清空表格
        self.result_table.setRowCount(0)
        
        # 提取匹配行
        results = []
        total_matches = 0
        
        for filepath in selected_files:
            try:
                with open(filepath, 'r', encoding='utf-8') as f:
                    lines = f.readlines()
            except Exception as e:
                print(f"读取文件失败 {filepath}: {e}")
                continue
            
            filename = os.path.basename(filepath)
            
            for line_num, line in enumerate(lines, 1):
                line = line.strip()
                if not line:
                    continue
                
                # 检查是否包含任意关键字
                for keyword in keywords:
                    if keyword in line:
                        # 提取时间戳（如果存在）
                        timestamp = ""
                        line_content = line
                        time_match = re.search(r'\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]', line)
                        if time_match:
                            timestamp = time_match.group(1)
                            # 从行内容中移除时间戳
                            line_content = line.replace(f"[{timestamp}]", "").strip()
                        
                        results.append({
                            'filename': filename,
                            'keyword': keyword,
                            'line_content': line_content,
                            'timestamp': timestamp,
                            'line_number': line_num
                        })
                        total_matches += 1
                        break
        
        # 填充表格
        self.result_table.setRowCount(len(results))
        for row, result in enumerate(results):
            self.result_table.setItem(row, 0, QTableWidgetItem(result['filename']))
            self.result_table.setItem(row, 1, QTableWidgetItem(result['keyword']))
            self.result_table.setItem(row, 2, QTableWidgetItem(result['line_content']))
            self.result_table.setItem(row, 3, QTableWidgetItem(result['timestamp']))
        
        # 启用导出按钮
        self.export_button.setEnabled(len(results) > 0)
        self.results = results
        
        # 更新统计
        selected_count = len(selected_files)
        self.stats_label.setText(f"提取完成！找到 {total_matches} 条匹配记录（来自 {selected_count} 个文件）")
        
        if len(results) == 0:
            QMessageBox.information(self, "提示", "未找到匹配的关键字")
    
    def export_to_excel(self):
        """导出到Excel"""
        if not hasattr(self, 'results') or not self.results:
            QMessageBox.warning(self, "警告", "没有可导出的数据")
            return
        
        # 获取保存路径
        script_dir = os.path.dirname(os.path.dirname(__file__))
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_filename = f"关键字提取结果_{timestamp}.xlsx"
        save_path = os.path.join(script_dir, default_filename)
        
        try:
            # 创建Excel工作簿
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "关键字提取结果"
            
            # 设置标题行样式
            title_font = Font(name='微软雅黑', size=12, bold=True, color='FFFFFF')
            title_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
            title_alignment = Alignment(horizontal='center', vertical='center')
            border = Border(
                left=Side(style='thin'),
                right=Side(style='thin'),
                top=Side(style='thin'),
                bottom=Side(style='thin')
            )
            
            # 写入标题
            headers = ['序号', '文件名', '关键字', '匹配行内容', '时间戳', '行号']
            for col, header in enumerate(headers, 1):
                cell = ws.cell(row=1, column=col, value=header)
                cell.font = title_font
                cell.fill = title_fill
                cell.alignment = title_alignment
                cell.border = border
            
            # 写入数据
            data_font = Font(name='微软雅黑', size=11)
            data_alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
            
            for row, result in enumerate(self.results, 2):
                ws.cell(row=row, column=1, value=row-1).font = data_font
                ws.cell(row=row, column=1, value=row-1).alignment = data_alignment
                ws.cell(row=row, column=1, value=row-1).border = border
                
                ws.cell(row=row, column=2, value=result['filename']).font = data_font
                ws.cell(row=row, column=2, value=result['filename']).alignment = data_alignment
                ws.cell(row=row, column=2, value=result['filename']).border = border
                
                ws.cell(row=row, column=3, value=result['keyword']).font = data_font
                ws.cell(row=row, column=3, value=result['keyword']).alignment = data_alignment
                ws.cell(row=row, column=3, value=result['keyword']).border = border
                
                ws.cell(row=row, column=4, value=result['line_content']).font = data_font
                ws.cell(row=row, column=4, value=result['line_content']).alignment = data_alignment
                ws.cell(row=row, column=4, value=result['line_content']).border = border
                
                ws.cell(row=row, column=5, value=result['timestamp']).font = data_font
                ws.cell(row=row, column=5, value=result['timestamp']).alignment = data_alignment
                ws.cell(row=row, column=5, value=result['timestamp']).border = border
                
                ws.cell(row=row, column=6, value=result['line_number']).font = data_font
                ws.cell(row=row, column=6, value=result['line_number']).alignment = data_alignment
                ws.cell(row=row, column=6, value=result['line_number']).border = border
            
            # 调整列宽
            ws.column_dimensions['A'].width = 8
            ws.column_dimensions['B'].width = 25
            ws.column_dimensions['C'].width = 15
            ws.column_dimensions['D'].width = 80
            ws.column_dimensions['E'].width = 20
            ws.column_dimensions['F'].width = 10
            
            # 保存文件
            wb.save(save_path)
            
            QMessageBox.information(self, "成功", f"数据已导出到:\n{save_path}")
            self.stats_label.setText(f"导出成功！文件已保存到: {save_path}")
            
        except Exception as e:
            QMessageBox.critical(self, "错误", f"导出失败: {str(e)}")


class StatisticsChart(FigureCanvas):
    """统计图表组件"""
    
    def __init__(self, parent=None):
        self.figure = Figure(figsize=(8, 6), dpi=100)
        super().__init__(self.figure)
        self.setParent(parent)
    
    def plot_success_rate(self, sessions):
        """绘制成功率图表"""
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        
        # 计算每个会话的成功率
        success_rates = []
        labels = []
        
        for session in sessions[:10]:  # 只显示最近10个
            if session['total_rounds'] > 0:
                rate = session['successful_rounds'] / session['total_rounds'] * 100
                success_rates.append(rate)
                labels.append(session['filename'][:20])
        
        if success_rates:
            bars = ax.bar(range(len(success_rates)), success_rates, color='#3498db', alpha=0.8)
            ax.set_title('最近10次测试成功率', fontsize=14, fontweight='bold')
            ax.set_ylabel('成功率 (%)', fontsize=12)
            ax.set_ylim(0, 100)
            ax.set_xticks(range(len(labels)))
            ax.set_xticklabels(labels, rotation=45, ha='right')
            
            # 添加数值标签
            for bar, rate in zip(bars, success_rates):
                height = bar.get_height()
                ax.text(bar.get_x() + bar.get_width()/2., height,
                        f'{rate:.1f}%', ha='center', va='bottom')
        
        self.draw()
