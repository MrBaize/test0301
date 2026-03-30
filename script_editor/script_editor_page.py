from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel, QTextEdit

# 导入统一UI样式
from themes.ui_styles import get_common_stylesheet


class ScriptEditorPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setStyleSheet(get_common_stylesheet() + """
            QWidget {
                background-color: #ffffff;
            }
            QLabel {
                color: #333333;
            }
        """)  # 应用白色背景
        layout = QVBoxLayout()
        layout.setContentsMargins(15, 15, 15, 15)
        
        # 标题
        title_label = QLabel("📝 脚本编辑器")
        title_label.setStyleSheet("""
            QLabel {
                font-size: 18px;
                font-weight: bold;
                color: #333333;
                margin-bottom: 15px;
            }
        """)
        layout.addWidget(title_label)
        
        # 脚本编辑器（浅色主题代码编辑器风格）
        script_editor = QTextEdit()
        script_editor.setPlaceholderText("在此处编写您的脚本代码...")
        script_editor.setStyleSheet("""
            QTextEdit {
                background-color: #f8f8f8;
                color: #333333;
                border: 2px solid #cccccc;
                border-radius: 6px;
                padding: 12px;
                font-family: 'Consolas', 'Monaco', monospace;
                font-size: 12px;
                line-height: 1.4;
            }
            QTextEdit:focus {
                border-color: #3399ff;
            }
        """)
        layout.addWidget(script_editor)
        
        self.setLayout(layout)
