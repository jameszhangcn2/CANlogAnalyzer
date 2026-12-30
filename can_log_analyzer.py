import sys
import json
import os
import re
import bisect
import numpy as np
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLineEdit, QLabel, QTableWidget, QTableWidgetItem,
    QTabWidget, QGroupBox, QDoubleSpinBox, QFileDialog,
    QMessageBox, QComboBox, QFormLayout, QListWidget, QListWidgetItem,
    QDialog, QRadioButton, QButtonGroup
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPalette, QColor
import can
import cantools
import matplotlib.pyplot as plt
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qt5agg import NavigationToolbar2QT
from matplotlib.widgets import Slider
from period_stat_window import MessagePeriodStatWindow
from signal_change_window import SignalChangeWindow
from capl_generator_window import CaplGeneratorWindow

plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei"]
plt.rcParams["axes.unicode_minus"] = False

CONFIG_FILE = "can_analyzer_config.json"


def load_config():
    default = {
        "dbc_a_path": "",
        "dbc_b_path": "",
        "channel_bind": {},
        "log1_path": "",
        "log2_path": "",
        "filter_t_start": 0.0,
        "filter_t_end": 0.0
    }
    if not os.path.exists(CONFIG_FILE):
        return default
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        for k, v in default.items():
            if k not in cfg:
                cfg[k] = v
        return cfg
    except Exception:
        return default


def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


class MplCanvas(FigureCanvas):
    def __init__(self, parent=None, width=8, height=5, dpi=100):
        fig = plt.Figure(figsize=(width, height), dpi=dpi)
        self.fig = fig
        super().__init__(fig)
        self.setParent(parent)


from log_parse_window import LogParseWindow


class PlotZoomDialog(QDialog):
    def __init__(self, parent, sig_data_list):
        super().__init__(parent)
        self.setWindowTitle("放大视图 - 时间对齐")
        self.resize(1300, 900)
        self.sig_data_list = sig_data_list
        self.align_t = 0.0
        layout = QVBoxLayout(self)
        self.fig = plt.Figure()
        self.canvas = FigureCanvas(self.fig)
        self.toolbar = NavigationToolbar2QT(self.canvas, self)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas)
        n = len(self.sig_data_list)
        if n == 0:
            return
        gs = self.fig.add_gridspec(n + 1, 1, height_ratios=[1] * n + [0.06], hspace=0.3)
        self.axes = []
        self.vlines = []
        for i, sdata in enumerate(self.sig_data_list):
            ax = self.fig.add_subplot(gs[i, 0])
            ax.plot(sdata["ts"], sdata["val"], label=sdata["name"], linewidth=1.1)
            ax.set_ylabel(sdata["name"], fontsize=9)
            ax.grid(True, alpha=0.3)
            vl = ax.axvline(x=self.align_t, color="red", lw=1.5)
            self.axes.append(ax)
            self.vlines.append(vl)
        self.axes[-1].set_xlabel("时间 s")
        slider_ax = self.fig.add_subplot(gs[n, 0])
        t_min = min(s["ts"][0] for s in self.sig_data_list if len(s["ts"]) > 0)
        t_max = max(s["ts"][-1] for s in self.sig_data_list if len(s["ts"]) > 0)
        self.slider = Slider(slider_ax, "对齐时间", t_min, t_max, valinit=(t_min + t_max) / 2)
        self.align_t = self.slider.val
        self.slider.on_changed(self.on_slider_change)
        self.info_text = self.fig.text(0.02, 0.98, "", va="top", fontsize=10)
        self._update_info()
        self.canvas.draw()

    def get_val_at_t(self, ts_arr, val_arr, t):
        idx = bisect.bisect_left(ts_arr, t)
        if idx <= 0:
            return val_arr[0]
        if idx >= len(ts_arr):
            return val_arr[-1]
        t0, v0 = ts_arr[idx - 1], val_arr[idx - 1]
        t1, v1 = ts_arr[idx], val_arr[idx]
        if t1 == t0:
            return v0
        return v0 + (v1 - v0) * (t - t0) / (t1 - t0)

    def on_slider_change(self, val):
        self.align_t = val
        for vl in self.vlines:
            vl.set_xdata([val, val])
        self._update_info()
        self.canvas.draw_idle()

    def _update_info(self):
        lines = [f"t = {self.align_t:.4f} s"]
        for s in self.sig_data_list:
            if len(s["ts"]) == 0:
                continue
            v = self.get_val_at_t(np.array(s["ts"]), np.array(s["val"]), self.align_t)
            lines.append(f"{s['name']}: {v:.4f}")
        self.info_text.set_text("\n".join(lines))


class CanLogAnalyzerMain(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("CAN日志工具 - 主窗口")
        self.resize(1400, 900)
        self.config = load_config()
        self.db_map = dict()
        self.db_a = None
        self.db_b = None
        self.db_a_path = self.config.get("dbc_a_path", "")
        self.db_b_path = self.config.get("dbc_b_path", "")
        self.log1 = []
        self.log2 = []
        self.parse_sub_win = None
        self.parsed_rows = []
        self.parsed_t_min = None
        self.parsed_t_max = None
        self.plot_mode = "stacked"
        self.current_sig_data = []
        self.period_stat_win = None
        self.signal_change_win = None
        self.capl_gen_win = None

        self._build_ui()
        self._restore_all_settings()

    def _restore_all_settings(self):
        if self.db_a_path:
            try:
                self.db_a = cantools.database.load_file(self.db_a_path)
                self.edt_dbc_a.setText(self.db_a_path)
            except Exception:
                self.db_a_path = ""
        if self.db_b_path:
            try:
                self.db_b = cantools.database.load_file(self.db_b_path)
                self.edt_dbc_b.setText(self.db_b_path)
            except Exception:
                self.db_b_path = ""
        bind_dict = self.config.get("channel_bind", {})
        for ch_str, db_tag in bind_dict.items():
            ch = int(ch_str)
            if db_tag == "A" and self.db_a is not None:
                self.db_map[ch] = (self.db_a, self.db_a_path)
            elif db_tag == "B" and self.db_b is not None:
                self.db_map[ch] = (self.db_b, self.db_b_path)
        self.sync_dbmap_to_subwindow()
        self.edt_log1.setText(self.config.get("log1_path", ""))
        self.edt_log2.setText(self.config.get("log2_path", ""))
        self.sp_filter_t_start.setValue(self.config.get("filter_t_start", 0.0))
        self.sp_filter_t_end.setValue(self.config.get("filter_t_end", 0.0))

    def _save_current_config(self):
        bind_out = {}
        for ch, (db, _) in self.db_map.items():
            if db is self.db_a:
                bind_out[str(ch)] = "A"
            elif db is self.db_b:
                bind_out[str(ch)] = "B"
        self.config["dbc_a_path"] = self.db_a_path
        self.config["dbc_b_path"] = self.db_b_path
        self.config["channel_bind"] = bind_out
        self.config["log1_path"] = self.edt_log1.text()
        self.config["log2_path"] = self.edt_log2.text()
        self.config["filter_t_start"] = self.sp_filter_t_start.value()
        self.config["filter_t_end"] = self.sp_filter_t_end.value()
        save_config(self.config)

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setSpacing(6)
        main_layout.setContentsMargins(8, 8, 8, 8)
        grp_dbc = QGroupBox("DBC 与通道绑定")
        lay_dbc = QFormLayout(grp_dbc)
        lay_dbc.setSpacing(4)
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
        main_layout.addWidget(grp_dbc, stretch=0)
        grp_log = QGroupBox("日志加载")
        lay_log = QVBoxLayout(grp_log)
        lay_log.setSpacing(4)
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
        main_layout.addWidget(grp_log, stretch=0)

        h_btn = QHBoxLayout()
        btn_fetch_data_top = QPushButton("拉取解析窗口结果")
        btn_fetch_data_top.clicked.connect(self.fetch_parse_result_from_subwin)
        btn_open_parser = QPushButton("打开【独立CAN日志解析窗口】")
        btn_open_parser.clicked.connect(self.open_parse_subwindow)
        btn_period_stat = QPushButton("打开报文周期统计")
        btn_period_stat.clicked.connect(self.open_period_stat_window)
        btn_sig_change = QPushButton("信号变更点分析")
        btn_sig_change.clicked.connect(self.open_signal_change_window)
        btn_capl_gen = QPushButton("CAPL脚本生成")
        btn_capl_gen.clicked.connect(self.open_capl_generator_window)

        h_btn.addWidget(btn_fetch_data_top)
        h_btn.addWidget(btn_period_stat)
        h_btn.addWidget(btn_sig_change)
        h_btn.addWidget(btn_capl_gen)
        h_btn.addStretch()
        h_btn.addWidget(btn_open_parser)
        main_layout.addLayout(h_btn)

        grp_stat_plot = QGroupBox("信号统计与绘图（使用解析窗口的数据）")
        lay_stat = QVBoxLayout(grp_stat_plot)
        lay_stat.setSpacing(5)
        h_row0 = QHBoxLayout()
        self.radio_stack = QRadioButton("层叠绘图")
        self.radio_sep = QRadioButton("分图对齐绘图")
        self.radio_stack.setChecked(True)
        self.bg_mode = QButtonGroup()
        self.bg_mode.addButton(self.radio_stack, 0)
        self.bg_mode.addButton(self.radio_sep, 1)
        self.bg_mode.buttonClicked.connect(self.on_plot_mode_change)
        h_row0.addWidget(QLabel("绘图模式："))
        h_row0.addWidget(self.radio_stack)
        h_row0.addWidget(self.radio_sep)
        h_row0.addStretch()
        lay_stat.addLayout(h_row0)
        h_row1 = QHBoxLayout()
        h_row1.addWidget(QLabel("多选信号(Ctrl/Shift):"))
        self.list_sig = QListWidget()
        self.list_sig.setSelectionMode(QListWidget.ExtendedSelection)
        self.list_sig.setMinimumHeight(80)
        self.list_sig.setMaximumHeight(130)
        self.list_sig.itemSelectionChanged.connect(self.on_sel_changed)
        h_row1.addWidget(self.list_sig)
        lay_stat.addLayout(h_row1)
        h_row2 = QHBoxLayout()
        h_row2.addWidget(QLabel("统计/绘图时间过滤：起始(s)"))
        self.sp_filter_t_start = QDoubleSpinBox()
        self.sp_filter_t_start.setMinimum(0.0)
        self.sp_filter_t_start.setSpecialValueText("不限")
        h_row2.addWidget(self.sp_filter_t_start)
        h_row2.addWidget(QLabel("结束(s)"))
        self.sp_filter_t_end = QDoubleSpinBox()
        self.sp_filter_t_end.setMinimum(0.0)
        self.sp_filter_t_end.setSpecialValueText("不限")
        h_row2.addWidget(self.sp_filter_t_end)
        btn_save_fig = QPushButton("导出图表图片")
        btn_save_fig.clicked.connect(self.export_figure_image)
        btn_pop_zoom = QPushButton("弹窗放大绘图")
        btn_pop_zoom.clicked.connect(self.pop_zoom_plot_window)
        h_row2.addStretch()
        h_row2.addWidget(btn_save_fig)
        h_row2.addWidget(btn_pop_zoom)
        lay_stat.addLayout(h_row2)
        self.label_time_range = QLabel("数据时间范围：暂无")
        lay_stat.addWidget(self.label_time_range)
        self.label_sig_stat = QLabel("统计：暂无数据，请先加载解析结果")
        lay_stat.addWidget(self.label_sig_stat)
        main_layout.addWidget(grp_stat_plot, stretch=0)
        self.tab = QTabWidget()
        self.canvas = MplCanvas()
        self.tab.addTab(self.canvas, "绘图")
        main_layout.addWidget(self.tab, stretch=10)
        self.sp_filter_t_start.valueChanged.connect(self._save_current_config)
        self.sp_filter_t_end.valueChanged.connect(self._save_current_config)

    def on_plot_mode_change(self):
        if self.bg_mode.checkedId() == 0:
            self.plot_mode = "stacked"
        else:
            self.plot_mode = "separate"
        self.draw_multi_signal_curve()

    def pop_zoom_plot_window(self):
        if not self.current_sig_data:
            QMessageBox.information(self, "提示", "当前没有绘图数据，请先选中信号绘图！")
            return
        dlg = PlotZoomDialog(self, self.current_sig_data)
        dlg.exec_()

    def _set_label_red(self, label: QLabel, text: str):
        pal = label.palette()
        pal.setColor(QPalette.WindowText, QColor("#bb0000"))
        label.setPalette(pal)
        label.setText(text)

    def _set_label_normal(self, label: QLabel, text: str):
        pal = label.palette()
        pal.setColor(QPalette.WindowText, QColor("#000000"))
        label.setPalette(pal)
        label.setText(text)

    def on_sel_changed(self):
        self.calc_selected_signals_stat()
        self.draw_multi_signal_curve()

    def on_select_dbc_a(self):
        fp, _ = QFileDialog.getOpenFileName(self, "选择DBC文件", "", "DBC (*.dbc)")
        if not fp:
            return
        try:
            self.db_a = cantools.database.load_file(fp)
            self.db_a_path = fp
            self.edt_dbc_a.setText(fp)
            self._save_current_config()
            QMessageBox.information(self, "OK", "DBC‑A加载成功，已保存配置")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"DBC‑A加载失败：{e}")

    def on_select_dbc_b(self):
        fp, _ = QFileDialog.getOpenFileName(self, "选择DBC文件", "", "DBC (*.dbc)")
        if not fp:
            return
        try:
            self.db_b = cantools.database.load_file(fp)
            self.db_b_path = fp
            self.edt_dbc_b.setText(fp)
            self._save_current_config()
            QMessageBox.information(self, "OK", "DBC‑B加载成功，已保存配置")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"DBC‑B加载失败：{e}")

    def on_bind_channel(self):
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
        self._save_current_config()
        QMessageBox.information(self, "完成", f"通道{ch}绑定 {target}，配置已保存")
        self.sync_dbmap_to_subwindow()

    def sync_dbmap_to_subwindow(self):
        if self.parse_sub_win is not None and self.parse_sub_win.isVisible():
            self.parse_sub_win.db_map = self.db_map
            self.parse_sub_win.refresh_dbmap_label()

    def open_parse_subwindow(self):
        if self.parse_sub_win is None or not self.parse_sub_win.isVisible():
            self.parse_sub_win = LogParseWindow(db_map=self.db_map)
            self.parse_sub_win.show()
        else:
            self.sync_dbmap_to_subwindow()
            self.parse_sub_win.raise_()
            self.parse_sub_win.activateWindow()

    def open_period_stat_window(self):
        if self.period_stat_win is None or not self.period_stat_win.isVisible():
            self.period_stat_win = MessagePeriodStatWindow(self)
        all_msg = []
        all_msg.extend([x["msg"] for x in self.log1])
        all_msg.extend([x["msg"] for x in self.log2])
        self.period_stat_win.set_log_data(all_msg, self.db_map)
        self.period_stat_win.show()
        self.period_stat_win.raise_()
        self.period_stat_win.activateWindow()

    def open_signal_change_window(self):
        if self.signal_change_win is None or not self.signal_change_win.isVisible():
            self.signal_change_win = SignalChangeWindow(self)
        self.signal_change_win.set_input_data(self.parsed_rows)
        self.signal_change_win.show()
        self.signal_change_win.raise_()
        self.signal_change_win.activateWindow()

    def open_capl_generator_window(self):
        """打开CAPL脚本生成窗口，传入当前db_map"""
        if self.capl_gen_win is None or not self.capl_gen_win.isVisible():
            self.capl_gen_win = CaplGeneratorWindow(self, db_map=self.db_map)
        self.capl_gen_win.show()
        self.capl_gen_win.raise_()
        self.capl_gen_win.activateWindow()

    def fetch_parse_result_from_subwin(self):
        if self.parse_sub_win is None or not self.parse_sub_win.isVisible():
            QMessageBox.warning(self, "提示", "请先打开独立解析窗口，并完成日志解析")
            return
        rows = self.parse_sub_win.get_parsed_rows()
        if not rows:
            QMessageBox.warning(self, "提示", "解析窗口暂无解析结果，请执行【开始解析】")
            return
        self.parsed_rows = rows
        all_ts = []
        sig_set = set()
        for r in self.parsed_rows:
            if r.get("status") == "OK" and r.get("msg_name") and r.get("sig_name"):
                try:
                    ts = float(r["ts"])
                    all_ts.append(ts)
                    sig_set.add(f"{r['msg_name']}.{r['sig_name']}")
                except Exception:
                    continue
        self.list_sig.clear()
        for s in sorted(sig_set):
            QListWidgetItem(s, self.list_sig)
        if all_ts:
            self.parsed_t_min = min(all_ts)
            self.parsed_t_max = max(all_ts)
            self._set_label_normal(self.label_time_range,
                                   f"数据时间范围：{self.parsed_t_min:.2f} ~ {self.parsed_t_max:.2f} s")
        else:
            self.parsed_t_min = None
            self.parsed_t_max = None
            self._set_label_normal(self.label_time_range, "数据时间范围：无有效时间戳")
        self._set_label_normal(self.label_sig_stat, f"已加载解析数据，共 {len(sig_set)} 个可用信号")

    def _check_filter_overlap(self, filter_start, filter_end):
        if self.parsed_t_min is None or self.parsed_t_max is None:
            return True, ""
        data_low = self.parsed_t_min
        data_high = self.parsed_t_max
        min_sp = self.sp_filter_t_start.minimum()
        use_start = not (abs(filter_start - min_sp) < 1e-9)
        use_end = not (abs(filter_end - min_sp) < 1e-9)
        f_low = filter_start if use_start else -float("inf")
        f_high = filter_end if use_end else float("inf")
        if f_high < data_low or f_low > data_high:
            return False, "过滤区间超出原始数据范围"
        return True, ""

    def _get_filtered_signal_data(self, sig_full_name: str):
        msg_name, sig_name = sig_full_name.split(".", 1)
        min_sp = self.sp_filter_t_start.minimum()
        t_start_filter = self.sp_filter_t_start.value()
        t_end_filter = self.sp_filter_t_end.value()
        use_start = not (abs(t_start_filter - min_sp) < 1e-9)
        use_end = not (abs(t_end_filter - min_sp) < 1e-9)
        if use_start and use_end and (t_start_filter >= t_end_filter):
            return [], [], {}, "时间过滤区间非法：起始 >= 结束"
        ts_list = []
        val_list = []
        enum_mapping = dict()
        pat_enum = re.compile(r"^(.*?)\s*\(([\-+]?\d+\.?\d*)\)$")
        for r in self.parsed_rows:
            if r.get("status") != "OK":
                continue
            if r.get("msg_name") != msg_name or r.get("sig_name") != sig_name:
                continue
            try:
                ts = float(r["ts"])
            except Exception:
                continue
            if use_start and ts < t_start_filter:
                continue
            if use_end and ts > t_end_filter:
                continue
            raw_val = r.get("phys_val")
            v = None
            try:
                v = float(raw_val)
            except (ValueError, TypeError):
                s = str(raw_val)
                m = pat_enum.search(s)
                if m:
                    enum_name = m.group(1).strip()
                    num_str = m.group(2)
                    try:
                        v = float(num_str)
                        enum_mapping[enum_name] = v
                    except ValueError:
                        v = None
            if v is not None:
                ts_list.append(ts)
                val_list.append(v)
        return ts_list, val_list, enum_mapping, ""

    def calc_selected_signals_stat(self):
        items = self.list_sig.selectedItems()
        if not items:
            self._set_label_normal(self.label_sig_stat, "统计：未选中信号")
            return
        min_sp = self.sp_filter_t_start.minimum()
        f_start = self.sp_filter_t_start.value()
        f_end = self.sp_filter_t_end.value()
        overlap_ok, overlap_msg = self._check_filter_overlap(f_start, f_end)
        out_text = []
        if not overlap_ok:
            out_text.append(f"⚠️ {overlap_msg}")
        for item in items:
            sig = item.text()
            ts_list, val_list, enum_mapping, err_msg = self._get_filtered_signal_data(sig)
            if err_msg:
                out_text.append(f"【{sig}】：{err_msg}")
                continue
            if not val_list:
                out_text.append(f"【{sig}】：该区间无有效采样点")
                continue
            arr = np.array(val_list)
            cnt = len(arr)
            v_min = float(np.min(arr))
            v_max = float(np.max(arr))
            v_mean = float(np.mean(arr))
            line = f"【{sig}】采样={cnt} | min={v_min:.4f} | max={v_max:.4f} | avg={v_mean:.4f}"
            if enum_mapping:
                map_str = ", ".join([f"{k}({v})" for k, v in enum_mapping.items()])
                line += f"\n    枚举映射：{map_str}"
            out_text.append(line)
        final_text = "\n".join(out_text)
        if not overlap_ok:
            self._set_label_red(self.label_sig_stat, final_text)
        else:
            self._set_label_normal(self.label_sig_stat, final_text)

    def draw_multi_signal_curve(self):
        items = self.list_sig.selectedItems()
        self.current_sig_data = []
        for item in items:
            sig = item.text()
            ts_list, val_list, enum_mapping, err_msg = self._get_filtered_signal_data(sig)
            if err_msg or len(ts_list) == 0:
                continue
            self.current_sig_data.append({"name": sig, "ts": ts_list, "val": val_list, "enum": enum_mapping})
        fig = self.canvas.fig
        fig.clear()
        if len(self.current_sig_data) == 0:
            ax = fig.add_subplot(111)
            ax.grid(True, alpha=0.3)
            self.canvas.draw()
            return
        if self.plot_mode == "stacked":
            ax = fig.add_subplot(111)
            for s in self.current_sig_data:
                ax.plot(s["ts"], s["val"], label=s["name"], linewidth=1.1)
            ax.set_xlabel("相对时间戳 s")
            ax.set_ylabel("物理值")
            ax.grid(True, alpha=0.3)
            ax.legend(fontsize=8)
        else:
            n = len(self.current_sig_data)
            gs = fig.add_gridspec(n, 1, hspace=0.3)
            axes = []
            for i, s in enumerate(self.current_sig_data):
                ax = fig.add_subplot(gs[i, 0])
                ax.plot(s["ts"], s["val"], label=s["name"], linewidth=1.1)
                ax.set_ylabel(s["name"], fontsize=9)
                ax.grid(True, alpha=0.3)
                axes.append(ax)
                if i != n - 1:
                    ax.set_xticklabels([])
            axes[-1].set_xlabel("相对时间戳 s")

            def sync_xlim(src_ax):
                xlo, xhi = src_ax.get_xlim()
                for a in axes:
                    if a is not src_ax:
                        a.set_xlim(xlo, xhi)
                fig.canvas.draw_idle()

            for a in axes:
                a.callbacks.connect("xlim_changed", sync_xlim)
        self.canvas.draw()
        self.tab.setCurrentIndex(0)

    def export_figure_image(self):
        fp, _ = QFileDialog.getSaveFileName(self, "导出图表图片", "", "PNG图片 (*.png)")
        if not fp:
            return
        try:
            self.canvas.fig.savefig(fp, dpi=150, bbox_inches="tight")
            QMessageBox.information(self, "完成", f"图片已保存至：{fp}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"导出图片失败：{str(e)}")

    def load_log_file(self, idx):
        fp, _ = QFileDialog.getOpenFileName(self, "选择日志", "", "Log (*.asc *.blf)")
        if not fp:
            return
        try:
            out = []
            ch_set = set()
            with can.LogReader(fp) as reader:
                for msg in reader:
                    if isinstance(msg, can.Message):
                        out.append({"msg": msg, "channel": msg.channel})
                        ch_set.add(str(msg.channel))
            if idx == 1:
                self.log1 = out
                self.edt_log1.setText(fp)
            else:
                self.log2 = out
                self.edt_log2.setText(fp)
            self._save_current_config()
            self.cbo_log_chan.clear()
            self.cbo_log_chan.addItems(sorted(ch_set))
            QMessageBox.information(self, "成功", f"日志读取成功，报文数量 {len(out)}")
        except Exception as e:
            QMessageBox.critical(self, "错误", str(e))


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = CanLogAnalyzerMain()
    win.show()
    sys.exit(app.exec_())
