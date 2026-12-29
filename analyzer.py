import sys
import csv
import yaml
import json
from datetime import datetime
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLineEdit, QLabel, QTableWidget, QTableWidgetItem,
    QTabWidget, QGroupBox, QDoubleSpinBox, QHeaderView, QFileDialog,
    QMessageBox, QComboBox, QFormLayout
)
from PyQt5.QtCore import Qt
import can
import cantools
import matplotlib.pyplot as plt
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas


class MplCanvas(FigureCanvas):
    def __init__(self, parent=None, width=8, height=5, dpi=100):
        fig = plt.Figure(figsize=(width, height), dpi=dpi)
        self.axes = fig.add_subplot(111)
        super().__init__(fig)
        self.setParent(parent)
        self.axes.grid(True, alpha=0.3)


# 导入子窗口类
from log_parse_window import LogParseWindow


class CanLogAnalyzerMain(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("CAN日志工具 - 主窗口")
        self.resize(1200, 800)

        # key:int channel, value: tuple(dbc_object, full_file_path)
        self.db_map = dict()
        self.db_a = None
        self.db_b = None
        self.db_a_path = ""
        self.db_b_path = ""

        self.log1 = []
        self.log2 = []
        self.segments1 = []
        self.rule_cfg = dict()

        self.parse_sub_win = None  # 独立解析子窗口实例

        self._build_ui()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)

        # ========= DBC绑定区域 =========
        grp_dbc = QGroupBox("DBC 与通道绑定")
        lay_dbc = QFormLayout(grp_dbc)

        self.edt_dbc_a = QLineEdit()
        btn_dbc_a = QPushButton("选择 DBC‑A")
        btn_dbc_a.clicked.connect(self.on_select_dbc_a)
        lay_dbc.addRow("DBC‑A:", self.edt_dbc_a)
        lay_dbc.addRow("", btn_dbc_a)

        self.edt_dbc_b = QLineEdit()
        btn_dbc_b = QPushButton("选择 DBC‑B")
        btn_dbc_b.clicked.connect(self.on_select_dbc_b)
        lay_dbc.addRow("DBC‑B:", self.edt_dbc_b)
        lay_dbc.addRow("", btn_dbc_b)

        self.cbo_log_chan = QComboBox()
        self.cbo_target_db = QComboBox()
        self.cbo_target_db.addItems(["DBC A", "DBC B"])
        btn_bind = QPushButton("绑定通道 → DBC")
        btn_bind.clicked.connect(self.on_bind_channel)
        lay_dbc.addRow("日志原始通道", self.cbo_log_chan)
        lay_dbc.addRow("目标DBC库", self.cbo_target_db)
        lay_dbc.addRow("", btn_bind)

        main_layout.addWidget(grp_dbc)

        # ========= 日志加载区域 =========
        grp_log = QGroupBox("日志加载")
        lay_log = QVBoxLayout(grp_log)

        h_log1 = QHBoxLayout()
        self.edt_log1 = QLineEdit()
        btn_load_log1 = QPushButton("加载 Log1")
        btn_load_log1.clicked.connect(lambda: self.load_log_file(1))
        h_log1.addWidget(QLabel("Log1:"))
        h_log1.addWidget(self.edt_log1)
        h_log1.addWidget(btn_load_log1)
        lay_log.addLayout(h_log1)

        h_log2 = QHBoxLayout()
        self.edt_log2 = QLineEdit()
        btn_load_log2 = QPushButton("加载 Log2")
        btn_load_log2.clicked.connect(lambda: self.load_log_file(2))
        h_log2.addWidget(QLabel("Log2:"))
        h_log2.addWidget(self.edt_log2)
        h_log2.addWidget(btn_load_log2)
        lay_log.addLayout(h_log2)

        main_layout.addWidget(grp_log)

        # ========= 功能按钮 + 打开独立解析窗口 =========
        h_btn = QHBoxLayout()
        btn_analyze = QPushButton("分析Log1")
        btn_analyze.clicked.connect(self.analyze_log1)

        btn_plot = QPushButton("绘图 Log1")
        btn_plot.clicked.connect(self.plot_log1)

        btn_plot2 = QPushButton("双日志对比绘图")
        btn_plot2.clicked.connect(self.plot_compare)

        # 重点：打开独立解析窗口
        btn_open_parser = QPushButton("打开【独立CAN日志解析窗口】")
        btn_open_parser.clicked.connect(self.open_parse_subwindow)

        h_btn.addWidget(btn_analyze)
        h_btn.addWidget(btn_plot)
        h_btn.addWidget(btn_plot2)
        h_btn.addStretch()
        h_btn.addWidget(btn_open_parser)
        main_layout.addLayout(h_btn)

        # ========= Tab：状态分段表 + 绘图 =========
        self.tab = QTabWidget()
        self.table_seg = QTableWidget()
        self.table_seg.setColumnCount(5)
        self.table_seg.setHorizontalHeaderLabels(["起始时间","结束时间","时长(s)","通道","状态"])
        self.tab.addTab(self.table_seg, "状态分段表")

        self.canvas = MplCanvas()
        self.tab.addTab(self.canvas, "绘图")
        main_layout.addWidget(self.tab)

    # ========= DBC操作 =========
    def on_select_dbc_a(self):
        fp,_ = QFileDialog.getOpenFileName(self, "选择DBC文件", "", "DBC (*.dbc)")
        if not fp:
            return
        try:
            self.db_a = cantools.database.load_file(fp)
            self.db_a_path = fp
            self.edt_dbc_a.setText(fp)
            QMessageBox.information(self, "OK", "DBC‑A加载成功")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"DBC‑A加载失败：{e}")

    def on_select_dbc_b(self):
        fp,_ = QFileDialog.getOpenFileName(self, "选择DBC文件", "", "DBC (*.dbc)")
        if not fp:
            return
        try:
            self.db_b = cantools.database.load_file(fp)
            self.db_b_path = fp
            self.edt_dbc_b.setText(fp)
            QMessageBox.information(self, "OK", "DBC‑B加载成功")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"DBC‑B加载失败：{e}")

    def on_bind_channel(self):
        """绑定通道，绑定完成自动同步db_map给已经打开的解析子窗口"""
        ch_text = self.cbo_log_chan.currentText().strip()
        if not ch_text:
            QMessageBox.warning(self, "提示", "请先选择通道")
            return
        ch = int(ch_text)
        target = self.cbo_target_db.currentText()
        if target == "DBC A":
            if self.db_a is None:
                QMessageBox.warning(self, "提示", "请先加载DBC‑A")
                return
            self.db_map[ch] = (self.db_a, self.db_a_path)
        else:
            if self.db_b is None:
                QMessageBox.warning(self, "提示", "请先加载DBC‑B")
                return
            self.db_map[ch] = (self.db_b, self.db_b_path)

        QMessageBox.information(self, "完成", f"通道{ch}绑定 {target}")
        # =====【关键】绑定变更，同步给已经打开的子窗口 =====
        self.sync_dbmap_to_subwindow()

    def sync_dbmap_to_subwindow(self):
        """如果子窗口已经打开，更新它的db_map并刷新状态标签"""
        if self.parse_sub_win is not None and self.parse_sub_win.isVisible():
            self.parse_sub_win.db_map = self.db_map
            self.parse_sub_win.refresh_dbmap_label()

    # ========= 子窗口管理 =========
    def open_parse_subwindow(self):
        if self.parse_sub_win is None or not self.parse_sub_win.isVisible():
            # 新建子窗口，传入当前db_map
            self.parse_sub_win = LogParseWindow(db_map=self.db_map)
            self.parse_sub_win.show()
        else:
            # 已经打开，提升到前台，并再次同步db_map
            self.sync_dbmap_to_subwindow()
            self.parse_sub_win.raise_()
            self.parse_sub_win.activateWindow()

    # ========= 日志加载、分析、绘图（原有逻辑简化保留） =========
    def load_log_file(self, idx):
        fp,_ = QFileDialog.getOpenFileName(self, "选择日志", "", "Log (*.asc *.blf)")
        if not fp:
            return
        try:
            out = []
            ch_set = set()
            with can.LogReader(fp) as reader:
                for msg in reader:
                    if isinstance(msg, can.Message):
                        out.append({"msg":msg, "channel":msg.channel})
                        ch_set.add(str(msg.channel))
            if idx ==1:
                self.log1 = out
                self.edt_log1.setText(fp)
            else:
                self.log2 = out
                self.edt_log2.setText(fp)
            # 更新通道下拉框选项
            self.cbo_log_chan.clear()
            self.cbo_log_chan.addItems(sorted(ch_set))
            QMessageBox.information(self,"成功",f"日志读取成功，报文数量 {len(out)}")
        except Exception as e:
            QMessageBox.critical(self,"错误",str(e))

    def analyze_log1(self):
        QMessageBox.information(self,"提示","分析逻辑占位")

    def plot_log1(self):
        self.canvas.axes.clear()
        self.canvas.axes.grid(True)
        self.canvas.draw()

    def plot_compare(self):
        self.canvas.axes.clear()
        self.canvas.axes.grid(True)
        self.canvas.draw()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = CanLogAnalyzerMain()
    win.show()
    sys.exit(app.exec_())
