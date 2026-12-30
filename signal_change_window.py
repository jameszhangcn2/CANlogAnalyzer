import csv
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QLabel, QLineEdit, QMessageBox
)
from PyQt5.QtGui import QColor, QBrush
from PyQt5.QtCore import Qt


class SignalChangeWindow(QDialog):
    """信号变更点检测窗口，识别哪个信号发生跳变，自动跳过Counter、CRC"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("信号变更点分析")
        self.resize(1200,720)
        self.parsed_rows = []
        self.change_records = []
        # 需要跳过的信号关键字（小写匹配）
        self.skip_keywords = {"counter", "crc"}
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        top_layout = QHBoxLayout()
        top_layout.addWidget(QLabel("过滤(报文名/信号名/ECU):"))
        self.edt_filter = QLineEdit()
        self.edt_filter.setPlaceholderText("输入关键词过滤结果")
        self.edt_filter.textChanged.connect(self._refresh_table)
        top_layout.addWidget(self.edt_filter)

        self.btn_calc = QPushButton("执行信号变更检测")
        self.btn_calc.clicked.connect(self.run_detect)
        top_layout.addWidget(self.btn_calc)

        self.btn_export = QPushButton("导出CSV")
        self.btn_export.clicked.connect(self.export_csv)
        top_layout.addWidget(self.btn_export)

        top_layout.addStretch()
        self.label_stat = QLabel("未执行检测")
        top_layout.addWidget(self.label_stat)
        layout.addLayout(top_layout)

        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels([
            "时间戳(s)","通道","CAN ID","发送ECU","报文名称",
            "信号名称","旧值","新值"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self.table)

    def set_input_data(self, parsed_rows):
        self.parsed_rows = parsed_rows or []
        self.change_records.clear()

    def run_detect(self):
        self.change_records.clear()
        if not self.parsed_rows:
            QMessageBox.warning(self,"提示","请先拉取解析窗口的解析结果！")
            self.table.setRowCount(0)
            self.label_stat.setText("无数据")
            return

        # key: (ch, can_id_str, msg_name)
        last_state = dict()

        skip_cnt = 0
        for row in self.parsed_rows:
            if row.get("status") != "OK":
                continue
            ch = row["ch"]
            can_id = row["can_id"]
            msg_name = row["msg_name"]
            sig_name = row["sig_name"]
            sender = row.get("sender","")
            ts = float(row["ts"])
            new_val = str(row["phys_val"])

            # 跳过counter / crc 字段，不记录变更
            sig_low = sig_name.lower()
            if any(k in sig_low for k in self.skip_keywords):
                skip_cnt +=1
                continue

            key = (ch, can_id, msg_name)
            sig_key = sig_name

            if key not in last_state:
                last_state[key] = dict()
            prev_val = last_state[key].get(sig_key, None)

            if prev_val is not None and prev_val != new_val:
                self.change_records.append({
                    "ts": ts,
                    "ch": ch,
                    "can_id": can_id,
                    "sender": sender,
                    "msg_name": msg_name,
                    "sig_name": sig_name,
                    "old_val": prev_val,
                    "new_val": new_val
                })
            # 更新缓存
            last_state[key][sig_key] = new_val

        self._refresh_table()
        self.label_stat.setText(f"检测完成，共 {len(self.change_records)} 处信号变更点；已跳过 {skip_cnt} 条Counter/CRC字段")

    def _refresh_table(self):
        filter_text = self.edt_filter.text().lower().strip()
        show_list = []
        for rec in self.change_records:
            text_all = f"{rec['msg_name']} {rec['sig_name']} {rec['sender']}".lower()
            if filter_text and filter_text not in text_all:
                continue
            show_list.append(rec)

        self.table.setRowCount(0)
        for r in show_list:
            idx = self.table.rowCount()
            self.table.insertRow(idx)
            self.table.setItem(idx,0, QTableWidgetItem(f"{r['ts']:.6f}"))
            self.table.setItem(idx,1, QTableWidgetItem(str(r["ch"])))
            self.table.setItem(idx,2, QTableWidgetItem(r["can_id"]))
            self.table.setItem(idx,3, QTableWidgetItem(r["sender"]))
            self.table.setItem(idx,4, QTableWidgetItem(r["msg_name"]))
            self.table.setItem(idx,5, QTableWidgetItem(r["sig_name"]))
            self.table.setItem(idx,6, QTableWidgetItem(r["old_val"]))
            self.table.setItem(idx,7, QTableWidgetItem(r["new_val"]))
            # 变更行浅红底色
            for c in range(8):
                self.table.item(idx,c).setBackground(QBrush(QColor(255,235,235)))

    def export_csv(self):
        if not self.change_records:
            QMessageBox.information(self,"提示","暂无变更记录")
            return
        from PyQt5.QtWidgets import QFileDialog
        fp,_ = QFileDialog.getSaveFileName(self,"保存信号变更点CSV","","CSV(*.csv)")
        if not fp:
            return
        headers = ["ts(s)","channel","can_id","sender_ecu","msg_name","signal_name","old_value","new_value"]
        with open(fp,"w",encoding="utf-8-sig",newline="") as f:
            writer = csv.DictWriter(f,fieldnames=headers)
            writer.writeheader()
            for r in self.change_records:
                row_dict = {
                    "ts(s)": r["ts"],
                    "channel": r["ch"],
                    "can_id": r["can_id"],
                    "sender_ecu": r["sender"],
                    "msg_name": r["msg_name"],
                    "signal_name": r["sig_name"],
                    "old_value": r["old_val"],
                    "new_value": r["new_val"]
                }
                writer.writerow(row_dict)
        QMessageBox.information(self,"完成","导出成功")
