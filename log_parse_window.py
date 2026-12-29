from PyQt5.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                             QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
                             QComboBox, QRadioButton, QDoubleSpinBox, QProgressBar,
                             QFileDialog, QMessageBox, QHeaderView, QLabel,
                             QDialog, QPlainTextEdit)
from PyQt5.QtCore import QThread, pyqtSignal, Qt
import can
import cantools
from cantools.database.namedsignalvalue import NamedSignalValue
import json
from datetime import datetime, timedelta
from pathlib import Path
import csv
import os
import re

# 英文月份缩写映射，完全规避系统locale影响
MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12
}
TIME_PATTERN = re.compile(
    r"(?P<weekday>\w+)\s+"
    r"(?P<month>\w+)\s+"
    r"(?P<day>\d{1,2})\s+"
    r"(?P<h>\d{1,2}):(?P<mi>\d{1,2}):(?P<s>\d{1,2})\.(?P<ms>\d+)\s+"
    r"(?P<ampm>am|pm)\s+"
    r"(?P<year>\d{4})",
    re.VERBOSE | re.IGNORECASE
)


def normalize_signal_value(val):
    """
    把 cantools NamedSignalValue 等特殊对象转成可 JSON 序列化的值
    NamedSignalValue → "name (value)"
    """
    if isinstance(val, NamedSignalValue):
        return f"{val.name} ({val.value})"
    return val


def normalize_decoded_dict(decoded: dict) -> dict:
    out = {}
    for k, v in decoded.items():
        out[k] = normalize_signal_value(v)
    return out


class CanLogParseWorker(QThread):
    progress = pyqtSignal(int, int)  # current, total
    finished = pyqtSignal(dict, list)
    error = pyqtSignal(str)

    def __init__(self, log_file: str, db_map: dict,
                 filter_ch=None, ts_low=None, ts_high=None,
                 id_filter=None, one_signal_per_row: bool = True):
        super().__init__()
        self.log_file = Path(log_file)
        self.db_map = db_map
        self.filter_ch = filter_ch
        self.ts_low = ts_low
        self.ts_high = ts_high
        self.id_filter = id_filter
        self.one_signal_per_row = one_signal_per_row

        self.stat = {
            "total_raw": 0,
            "filtered_out": 0,
            "no_dbc_channel": 0,
            "decode_ok": 0,
            "decode_fail": 0,
            "decode_fail_msgs": [],
        }
        self._all_rows = []
        self.PROGRESS_EMIT_STEP = 200  # 每200条发送一次进度，减少UI压力

    def _count_total_messages(self) -> int:
        """快速遍历日志，统计有效can.Message总数量，不解码"""
        cnt = 0
        with can.LogReader(str(self.log_file)) as reader:
            for msg in reader:
                if isinstance(msg, can.Message):
                    cnt += 1
        return cnt

    def run(self):
        if not self.log_file.exists():
            err_msg = f"文件不存在：{self.log_file}"
            self.error.emit(err_msg)
            self.finished.emit(self.stat, self._all_rows)
            return

        # 第一步：统计报文总数
        try:
            total_msg = self._count_total_messages()
        except Exception as e:
            err_msg = f"统计报文总数失败: {str(e)}"
            self.error.emit(err_msg)
            self.finished.emit(self.stat, self._all_rows)
            return

        try:
            reader = can.LogReader(str(self.log_file))
        except Exception as e:
            err_msg = f"打开日志失败: {str(e)}"
            self.error.emit(err_msg)
            self.finished.emit(self.stat, self._all_rows)
            return

        processed = 0
        try:
            for msg in reader:
                if not isinstance(msg, can.Message):
                    continue
                processed += 1

                # 间隔发射进度
                if processed % self.PROGRESS_EMIT_STEP == 0:
                    self.progress.emit(processed, total_msg)

                self.stat["total_raw"] += 1
                ch = msg.channel
                ts = msg.timestamp
                arb_id = msg.arbitration_id
                hex_id = f"0x{arb_id:X}"
                is_ext = msg.is_extended_id

                if self.filter_ch is not None and ch not in self.filter_ch:
                    self.stat["filtered_out"] += 1
                    continue
                if self.ts_low is not None and ts < self.ts_low:
                    self.stat["filtered_out"] += 1
                    continue
                if self.ts_high is not None and ts > self.ts_high:
                    self.stat["filtered_out"] += 1
                    continue
                if self.id_filter is not None and len(self.id_filter) > 0 and arb_id not in self.id_filter:
                    self.stat["filtered_out"] += 1
                    continue

                if ch not in self.db_map:
                    self.stat["no_dbc_channel"] += 1
                    self._all_rows.append({
                        "ts": ts,
                        "full_time": "",
                        "ch": ch,
                        "can_id": hex_id,
                        "sender": "",
                        "msg_name": "",
                        "sig_name": "",
                        "phys_val": "",
                        "unit": "",
                        "signal_json": "",
                        "status": "NO_DBC",
                        "error": "该通道未配置DBC"
                    })
                    continue

                db, db_path = self.db_map[ch]
                try:
                    msg_def = db.get_message_by_frame_id(arb_id, force_extended_id=is_ext)
                    decoded_raw = db.decode_message(
                        msg_def.frame_id,
                        msg.data,
                        allow_truncated=True
                    )
                    decoded = normalize_decoded_dict(decoded_raw)
                    msg_name = msg_def.name
                    sender = ",".join(msg_def.senders) if msg_def.senders else ""
                except KeyError as err:
                    self.stat["decode_fail"] += 1
                    err_text = f"CAN ID 不在DBC中, ext={is_ext}"
                    print(f"DECODE_FAIL: ch={ch}, id={hex_id}, ext={is_ext}, err={err_text}")
                    self._all_rows.append({
                        "ts": ts,
                        "full_time": "",
                        "ch": ch,
                        "can_id": hex_id,
                        "sender": "",
                        "msg_name": "",
                        "sig_name": "",
                        "phys_val": "",
                        "unit": "",
                        "signal_json": "",
                        "status": "DECODE_FAIL",
                        "error": err_text
                    })
                    continue
                except Exception as err:
                    self.stat["decode_fail"] += 1
                    err_text = str(err)
                    print(f"DECODE_FAIL: ch={ch}, id={hex_id}, ext={is_ext}, err={err_text}")
                    if len(self.stat["decode_fail_msgs"]) < 20:
                        self.stat["decode_fail_msgs"].append({"ch": ch, "id": hex_id, "err": err_text})
                    self._all_rows.append({
                        "ts": ts,
                        "full_time": "",
                        "ch": ch,
                        "can_id": hex_id,
                        "sender": "",
                        "msg_name": "",
                        "sig_name": "",
                        "phys_val": "",
                        "unit": "",
                        "signal_json": "",
                        "status": "DECODE_FAIL",
                        "error": err_text
                    })
                    continue

                self.stat["decode_ok"] += 1
                if self.one_signal_per_row:
                    for sig_name, sig_val in decoded.items():
                        sig_obj = msg_def.get_signal_by_name(sig_name)
                        unit = sig_obj.unit if sig_obj.unit else ""
                        self._all_rows.append({
                            "ts": ts,
                            "full_time": "",
                            "ch": ch,
                            "can_id": hex_id,
                            "sender": sender,
                            "msg_name": msg_name,
                            "sig_name": sig_name,
                            "phys_val": sig_val,
                            "unit": unit,
                            "signal_json": "",
                            "status": "OK",
                            "error": ""
                        })
                else:
                    self._all_rows.append({
                        "ts": ts,
                        "full_time": "",
                        "ch": ch,
                        "can_id": hex_id,
                        "sender": sender,
                        "msg_name": msg_name,
                        "sig_name": "",
                        "phys_val": "",
                        "unit": "",
                        "signal_json": json.dumps(decoded, ensure_ascii=False, indent=2),
                        "status": "OK",
                        "error": ""
                    })
            # 结束，设置100%
            self.progress.emit(total_msg, total_msg)
        except Exception as e:
            err_msg = f"解析循环内部异常: {str(e)}"
            self.error.emit(err_msg)

        self.finished.emit(self.stat, self._all_rows)


class LogParseWindow(QMainWindow):
    def __init__(self, db_map: dict, parent=None):
        super().__init__(parent)
        self.db_map = db_map
        self.parsed_rows = []
        self.parse_worker = None
        self.base_datetime = None

        # 排序状态
        self.sort_column_idx = 0
        self.sort_ascending = True
        self.show_rows_cache = []  # 当前界面显示的列表，用于双击取数据

        self.setWindowTitle("CAN日志解析【独立窗口】")
        self.resize(1600, 850)
        self.build_ui()
        self.refresh_dbmap_label()

    def build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)

        self.label_db_status = QLabel()
        self.label_db_status.setWordWrap(True)
        self.label_db_status.setStyleSheet("padding:6px; background-color:#f0f7ff; border:1px solid #b8d8ff;")
        main_layout.addWidget(self.label_db_status)

        h_align = QHBoxLayout()
        h_align.addWidget(QLabel("日志真实起始时间(对齐用) YYYY‑MM‑DD HH:MM:SS.fff:"))
        self.edt_base_time = QLineEdit()
        self.edt_base_time.setPlaceholderText("选择asc日志自动读取头部时间，留空不偏移")
        btn_apply_align = QPushButton("应用时间对齐")
        btn_apply_align.clicked.connect(self.apply_time_align)
        btn_clear_align = QPushButton("清除时间偏移")
        btn_clear_align.clicked.connect(self.clear_time_align)
        h_align.addWidget(self.edt_base_time)
        h_align.addWidget(btn_apply_align)
        h_align.addWidget(btn_clear_align)
        main_layout.addLayout(h_align)

        h1 = QHBoxLayout()
        self.edt_logfile = QLineEdit()
        btn_select_log = QPushButton("选择解析日志")
        btn_select_log.clicked.connect(self.select_log)
        h1.addWidget(self.edt_logfile)
        h1.addWidget(btn_select_log)
        main_layout.addLayout(h1)

        h2 = QHBoxLayout()
        self.radio_sig_row = QRadioButton("一行一个信号")
        self.radio_pkt_row = QRadioButton("一条报文一行(JSON)")
        self.radio_sig_row.setChecked(True)
        self.cbo_channel = QComboBox()
        self.cbo_channel.addItem("全部通道")
        btn_start = QPushButton("开始解析")
        btn_start.clicked.connect(self.start_parse)
        btn_export = QPushButton("导出CSV结果")
        btn_export.clicked.connect(self.export_csv)
        h2.addWidget(self.radio_sig_row)
        h2.addWidget(self.radio_pkt_row)
        h2.addWidget(self.cbo_channel)
        h2.addWidget(btn_start)
        h2.addWidget(btn_export)
        main_layout.addLayout(h2)

        h3 = QHBoxLayout()
        self.edt_search = QLineEdit()
        self.edt_search.setPlaceholderText("搜索报文名/信号名/ECU节点；点击表头排序；双击行查看详情")
        self.edt_search.textChanged.connect(self.apply_filter)
        self.edt_id_filter = QLineEdit()
        self.edt_id_filter.setPlaceholderText("CAN ID，逗号分隔")
        self.spin_t_start = QDoubleSpinBox()
        self.spin_t_end = QDoubleSpinBox()
        self.spin_t_start.setSpecialValueText("不限")
        self.spin_t_end.setSpecialValueText("不限")
        h3.addWidget(self.edt_search)
        h3.addWidget(self.edt_id_filter)
        h3.addWidget(QLabel("起始时间:"))
        h3.addWidget(self.spin_t_start)
        h3.addWidget(QLabel("结束时间:"))
        h3.addWidget(self.spin_t_end)
        main_layout.addLayout(h3)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        main_layout.addWidget(self.progress)

        self.table = QTableWidget()
        self.table.setColumnCount(11)
        self.table.setHorizontalHeaderLabels([
            "相对时间戳(s)", "对齐后真实时间", "原始通道", "CAN ID", "发送ECU", "报文名称",
            "信号名称", "物理值", "单位", "状态", "错误信息"
        ])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        # 表头点击排序
        header.sectionClicked.connect(self.on_header_click)
        # 双击行弹出详情对话框
        self.table.cellDoubleClicked.connect(self.on_table_double_click)
        main_layout.addWidget(self.table)

    def _show_detail_dialog(self, title: str, text_content: str):
        """弹出详情对话框，带复制按钮，大文本可滚动"""
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.resize(700, 520)
        lay = QVBoxLayout(dlg)
        text_edit = QPlainTextEdit()
        text_edit.setPlainText(text_content)
        text_edit.setReadOnly(True)
        lay.addWidget(text_edit)
        btn_copy = QPushButton("复制全部内容到剪贴板")
        def copy_text():
            from PyQt5.QtCore import QApplication
            QApplication.clipboard().setText(text_edit.toPlainText())
            QMessageBox.information(dlg, "提示", "已复制")
        btn_copy.clicked.connect(copy_text)
        lay.addWidget(btn_copy)
        dlg.exec_()

    def on_table_double_click(self, row, col):
        """表格双击行，弹出详情"""
        if row <0 or row >= len(self.show_rows_cache):
            return
        row_data = self.show_rows_cache[row]
        align_t = self._calc_aligned_str(row_data["ts"])
        base_info = (
            f"相对时间戳(s): {row_data['ts']:.6f}\n"
            f"对齐后真实时间: {align_t}\n"
            f"原始通道: {row_data['ch']}\n"
            f"CAN ID: {row_data['can_id']}\n"
            f"发送ECU: {row_data['sender']}\n"
            f"报文名称: {row_data['msg_name']}\n"
            f"状态: {row_data['status']}\n"
            f"错误信息: {row_data.get('error','')}\n"
            "----------------------------------------\n"
        )
        if row_data["signal_json"] and row_data["status"] == "OK":
            # 一条报文一行模式：展示格式化json全部信号
            try:
                json_obj = json.loads(row_data["signal_json"])
                pretty = json.dumps(json_obj, ensure_ascii=False, indent=2)
                full_text = base_info + "全部信号列表:\n" + pretty
            except Exception:
                full_text = base_info + row_data["signal_json"]
            self._show_detail_dialog(f"报文详情 {row_data['can_id']}", full_text)
        else:
            # 一行一个信号模式
            sig_info = (
                f"信号名称: {row_data['sig_name']}\n"
                f"物理值: {row_data['phys_val']}\n"
                f"单位: {row_data['unit']}\n"
            )
            full_text = base_info + sig_info
            self._show_detail_dialog(f"信号详情 {row_data['can_id']}", full_text)

    def _try_parse_log_start_time(self, log_path: str) -> str:
        p = Path(log_path)
        suffix = p.suffix.lower()
        if suffix == ".asc":
            try:
                with open(log_path, "r", encoding="latin-1") as f:
                    for _ in range(50):
                        line = f.readline()
                        if not line:
                            break
                        line = line.strip()

                        raw_text = None
                        if line.startswith("date "):
                            raw_text = line[5:].strip()
                        elif line.startswith("Begin TriggerBlock "):
                            raw_text = line.replace("Begin TriggerBlock ", "").strip()

                        if raw_text is not None:
                            match = TIME_PATTERN.search(raw_text)
                            if match:
                                gd = match.groupdict()
                                year = int(gd["year"])
                                month = MONTH_MAP[gd["month"].lower()]
                                day = int(gd["day"])
                                h = int(gd["h"])
                                mi = int(gd["mi"])
                                s = int(gd["s"])
                                ms = int(gd["ms"])
                                ampm = gd["ampm"].lower()
                                if ampm == "pm":
                                    if h != 12:
                                        h += 12
                                else:
                                    if h == 12:
                                        h = 0
                                us = ms * 1000
                                dt = datetime(year, month, day, h, mi, s, us)
                                return dt.strftime("%Y-%m-%d %H:%M:%S.%f")

                        if line.startswith("$DATE"):
                            m_date = re.search(r"\$DATE\s+([\d\-\/]+)", line)
                            date_str = m_date.group(1) if m_date else None
                        if line.startswith("$TIME"):
                            m_time = re.search(r"\$TIME\s+([\d:.]+)", line)
                            time_str = m_time.group(1) if m_time else None
                            if date_str and time_str:
                                try:
                                    dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S.%f")
                                    return dt.strftime("%Y-%m-%d %H:%M:%S.%f")
                                except ValueError:
                                    pass
            except Exception:
                return ""
        elif suffix == ".blf":
            try:
                with can.LogReader(log_path) as reader:
                    first_msg = next(reader, None)
                    if isinstance(first_msg, can.Message):
                        dt = datetime.fromtimestamp(first_msg.timestamp)
                        return dt.strftime("%Y-%m-%d %H:%M:%S.%f")
            except Exception:
                return ""
        return ""

    def refresh_dbmap_label(self):
        if not self.db_map:
            text = "<b>⚠ 当前无任何通道‑DBC绑定</b><br>请回到主窗口完成通道绑定。"
        else:
            lines = ["<b>✅ 当前生效通道‑DBC绑定列表：</b>"]
            for ch in sorted(self.db_map.keys()):
                db_obj, fullpath = self.db_map[ch]
                fname = os.path.basename(fullpath)
                lines.append(f"• 通道 {ch} → {fname}")
            text = "<br>".join(lines)
        self.label_db_status.setText(text)

    def apply_time_align(self):
        txt = self.edt_base_time.text().strip()
        if not txt:
            QMessageBox.warning(self, "提示", "请输入起始对齐时间")
            return
        try:
            self.base_datetime = datetime.strptime(txt, "%Y-%m-%d %H:%M:%S.%f")
        except ValueError:
            QMessageBox.critical(self, "格式错误", "格式应为 YYYY‑MM‑DD HH:MM:SS.ffffff")
            return
        QMessageBox.information(self, "成功", "时间对齐已应用")
        self.apply_filter()

    def clear_time_align(self):
        self.base_datetime = None
        self.edt_base_time.clear()
        self.apply_filter()

    def _calc_aligned_str(self, rel_ts: float):
        if self.base_datetime is None:
            return ""
        delta = timedelta(seconds=rel_ts)
        abs_dt = self.base_datetime + delta
        return abs_dt.strftime("%Y-%m-%d %H:%M:%S.%f")

    def select_log(self):
        fp, _ = QFileDialog.getOpenFileName(self, "选择日志", "", "Log (*.asc *.blf)")
        if fp:
            self.edt_logfile.setText(fp)
            auto_time = self._try_parse_log_start_time(fp)
            if auto_time:
                self.edt_base_time.setText(auto_time)

    def on_parse_progress(self, current: int, total: int):
        if total <= 0:
            return
        pct = int(current * 100 / total)
        self.progress.setValue(pct)

    def start_parse(self):
        log_path = self.edt_logfile.text().strip()
        if not log_path:
            QMessageBox.warning(self, "提示", "请选择日志文件")
            return
        if not self.db_map:
            QMessageBox.warning(self, "提示", "主窗口先完成DBC通道绑定")
            return
        if self.parse_worker and self.parse_worker.isRunning():
            QMessageBox.warning(self, "提示", "正在解析，请等待")
            return

        t_start = self.spin_t_start.value() if self.spin_t_start.value() > 0 else None
        t_end = self.spin_t_end.value() if self.spin_t_end.value() > 0 else None
        ch_text = self.cbo_channel.currentText()
        filter_ch = None if ch_text == "全部通道" else int(ch_text)

        id_filter_text = self.edt_id_filter.text().strip()
        id_filter = None
        if id_filter_text:
            id_filter = set()
            for part in id_filter_text.split(","):
                part = part.strip()
                try:
                    id_filter.add(int(part, 16) if part.startswith("0x") else int(part))
                except ValueError:
                    pass

        one_sig_row = self.radio_sig_row.isChecked()
        self.progress.setVisible(True)
        self.progress.setValue(0)

        self.parse_worker = CanLogParseWorker(
            log_path, self.db_map, filter_ch, t_start, t_end, id_filter, one_sig_row
        )
        self.parse_worker.progress.connect(self.on_parse_progress)
        self.parse_worker.finished.connect(self.on_parse_finished)
        self.parse_worker.error.connect(self.on_parse_error)
        self.parse_worker.start()

    def on_parse_finished(self, stat: dict, all_rows: list):
        self.progress.setVisible(False)
        msg = (
            f"原始报文总数: {stat['total_raw']}\n"
            f"被过滤丢弃: {stat['filtered_out']}\n"
            f"通道无DBC: {stat['no_dbc_channel']}\n"
            f"解码成功: {stat['decode_ok']}\n"
            f"解码失败: {stat['decode_fail']}\n"
        )
        if stat["decode_fail_msgs"]:
            msg += "\n【前20条解码失败示例】\n"
            for item in stat["decode_fail_msgs"]:
                msg += f"ch={item['ch']}, id={item['id']}, err={item['err'][:120]}\n"
        print(msg)
        self.parsed_rows = all_rows
        self.apply_filter()

    def on_parse_error(self, err_msg):
        self.progress.setVisible(False)
        QMessageBox.critical(self, "解析异常", err_msg)

    def apply_filter(self):
        kw = self.edt_search.text().lower()
        show = []
        for r in self.parsed_rows:
            combined = f"{r['msg_name']} {r['sig_name']} {r['sender']}".lower()
            if kw in combined:
                show.append(r)
        self._sort_show_list(show)
        self.show_rows_cache = show
        self.fill_table(show)

    def _sort_show_list(self, show_list):
        """根据 self.sort_column_idx / sort_ascending 对过滤后列表排序"""
        col = self.sort_column_idx

        def get_key(row):
            if col == 0:  # 相对时间戳(s) float
                return row["ts"]
            elif col == 1:  #对齐后真实时间
                return self._calc_aligned_str(row["ts"])
            elif col == 2: #原始通道
                return row["ch"]
            elif col == 3: #CAN ID
                return row["can_id"].upper()
            elif col ==4: #发送ECU
                return row["sender"].lower()
            elif col ==5: #报文名称
                return row["msg_name"].lower()
            elif col ==6: #信号名称
                return row["sig_name"].lower()
            elif col ==7: #物理值
                try:
                    return float(row["phys_val"])
                except (ValueError, TypeError):
                    return str(row["phys_val"])
            elif col ==8: #单位
                return row["unit"].lower()
            elif col ==9: #状态
                return row["status"].lower()
            elif col ==10: #错误信息
                return row.get("error","").lower()
            else:
                return row["ts"]

        show_list.sort(key=get_key, reverse=not self.sort_ascending)

    def on_header_click(self, logicalIndex):
        """表头点击事件，切换排序"""
        if self.sort_column_idx == logicalIndex:
            #同一列点击，反转升降序
            self.sort_ascending = not self.sort_ascending
        else:
            self.sort_column_idx = logicalIndex
            self.sort_ascending = True
        self.apply_filter()

    def fill_table(self, row_list):
        self.table.setRowCount(0)
        for r in row_list:
            idx = self.table.rowCount()
            self.table.insertRow(idx)
            align_time_str = self._calc_aligned_str(r["ts"])
            self.table.setItem(idx, 0, QTableWidgetItem(f"{r['ts']:.6f}"))
            self.table.setItem(idx, 1, QTableWidgetItem(align_time_str))
            self.table.setItem(idx, 2, QTableWidgetItem(str(r["ch"])))
            self.table.setItem(idx, 3, QTableWidgetItem(r["can_id"]))
            self.table.setItem(idx, 4, QTableWidgetItem(r["sender"]))
            self.table.setItem(idx, 5, QTableWidgetItem(r["msg_name"]))
            self.table.setItem(idx, 6, QTableWidgetItem(r["sig_name"]))
            self.table.setItem(idx, 7, QTableWidgetItem(str(r["phys_val"])))
            self.table.setItem(idx, 8, QTableWidgetItem(r["unit"]))
            self.table.setItem(idx, 9, QTableWidgetItem(r["status"]))
            self.table.setItem(idx, 10, QTableWidgetItem(r.get("error", "")))

    def export_csv(self):
        if not self.parsed_rows:
            QMessageBox.information(self, "提示", "没有解析结果")
            return
        fp, _ = QFileDialog.getSaveFileName(self, "保存CSV", "", "CSV(*.csv)")
        if not fp:
            return
        export_rows = []
        for r in self.parsed_rows:
            d = dict(r)
            d["align_time"] = self._calc_aligned_str(r["ts"])
            export_rows.append(d)
        with open(fp, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=export_rows[0].keys())
            w.writeheader()
            w.writerows(export_rows)
        QMessageBox.information(self, "完成", "导出CSV成功")
