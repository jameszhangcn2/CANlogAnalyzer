import numpy as np
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QLabel, QSpinBox, QComboBox, QDoubleSpinBox
)
from PyQt5.QtGui import QColor, QBrush
from PyQt5.QtCore import Qt


class MessagePeriodStatWindow(QDialog):
    """报文周期统计窗口：区分周期发送 / 事件触发报文"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("报文周期统计（周期 / 事件区分）")
        self.resize(1250, 700)

        self.log_messages = []        # list[can.Message]
        self.db_map = {}              # ch -> (db_object, db_path)
        self.results = []             # 统计结果缓存
        self.threshold_ms = 10.0
        self.tolerance_pct = 10.0

        self._build_ui()

    # ---------------- UI ----------------
    def _build_ui(self):
        layout = QVBoxLayout(self)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("周期判定：标准差 <"))
        self.sp_thresh = QDoubleSpinBox()
        self.sp_thresh.setRange(0.1, 500.0)
        self.sp_thresh.setDecimals(1)
        self.sp_thresh.setSingleStep(1.0)
        self.sp_thresh.setValue(self.threshold_ms)
        self.sp_thresh.setSuffix(" ms")
        row1.addWidget(self.sp_thresh)

        row1.addWidget(QLabel("且 抖动 <"))
        self.sp_tol = QDoubleSpinBox()
        self.sp_tol.setRange(0.5, 100.0)
        self.sp_tol.setDecimals(1)
        self.sp_tol.setSingleStep(1.0)
        self.sp_tol.setValue(self.tolerance_pct)
        self.sp_tol.setSuffix(" %")
        row1.addWidget(self.sp_tol)

        self.btn_calc = QPushButton("开始统计")
        self.btn_calc.clicked.connect(self.run_stat)
        row1.addWidget(self.btn_calc)
        row1.addStretch()
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("显示过滤："))
        self.cbo_filter = QComboBox()
        self.cbo_filter.addItems(["全部报文", "只看周期报文", "只看事件报文", "只看样本不足"])
        self.cbo_filter.currentIndexChanged.connect(self.refresh_table)
        row2.addWidget(self.cbo_filter)
        row2.addStretch()
        self.lbl_summary = QLabel("尚未统计")
        row2.addWidget(self.lbl_summary)
        layout.addLayout(row2)

        self.table = QTableWidget()
        # 新增发送ECU列
        self.table.setColumnCount(10)
        self.table.setHorizontalHeaderLabels([
            "CAN ID", "通道", "发送ECU", "报文名称", "报文数量",
            "平均间隔(ms)", "标准差(ms)", "抖动(%)",
            "判定类型", "参考周期(ms)"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSortingEnabled(True)
        layout.addWidget(self.table)

    # ---------------- 数据入口 ----------------
    def set_log_data(self, msg_list, db_map=None):
        """msg_list: can.Message 列表；db_map: 通道 -> (dbc库, 路径)"""
        self.log_messages = msg_list or []
        if db_map is not None:
            self.db_map = db_map

    # ---------------- DBC 名称匹配，同时获取发送节点senders ----------------
    def _lookup_msg_info(self, ch, arb_id, is_ext):
        if ch not in self.db_map:
            return "", ""
        db, _ = self.db_map[ch]
        try:
            m = db.get_message_by_frame_id(arb_id, force_extended_id=is_ext)
            senders = ", ".join(m.senders) if m.senders else ""
            return m.name, senders
        except Exception:
            pass
        try:
            m = db.get_message_by_frame_id(arb_id)
            senders = ", ".join(m.senders) if m.senders else ""
            return m.name, senders
        except Exception:
            return "", ""

    # ---------------- 统计 ----------------
    def run_stat(self):
        self.results = []
        if not self.log_messages:
            self.lbl_summary.setText("无日志数据，请先在主窗口加载日志")
            self.table.setRowCount(0)
            return

        self.threshold_ms = self.sp_thresh.value()
        self.tolerance_pct = self.sp_tol.value()

        # 分组：(通道, ID, 是否扩展帧)
        group = {}
        for m in self.log_messages:
            key = (m.channel, m.arbitration_id, bool(m.is_extended_id))
            group.setdefault(key, []).append(m.timestamp)

        self.table.setSortingEnabled(False)
        for (ch, arb_id, is_ext), ts_list in group.items():
            ts_arr = np.sort(np.array(ts_list, dtype=float))
            diffs = np.diff(ts_arr) * 1000.0   # ms

            msg_name, sender_node = self._lookup_msg_info(ch, arb_id, is_ext)

            if len(diffs) < 3:
                self.results.append({
                    "can_id": arb_id, "is_ext": is_ext, "ch": ch,
                    "msg_name": msg_name,
                    "sender": sender_node,
                    "count": len(ts_arr),
                    "avg": float("nan"), "std": float("nan"),
                    "jitter": float("nan"), "ref": float("nan"),
                    "type": "样本不足"
                })
                continue

            avg_dt = float(np.mean(diffs))
            std_dt = float(np.std(diffs))
            ref_period = float(np.median(diffs))
            jitter = (std_dt / avg_dt * 100.0) if avg_dt > 0 else float("inf")

            if std_dt < self.threshold_ms and jitter < self.tolerance_pct:
                msg_type = "周期报文"
            else:
                msg_type = "事件报文"

            self.results.append({
                "can_id": arb_id, "is_ext": is_ext, "ch": ch,
                "msg_name": msg_name,
                "sender": sender_node,
                "count": len(ts_arr),
                "avg": avg_dt, "std": std_dt,
                "jitter": jitter, "ref": ref_period,
                "type": msg_type
            })
        self.table.setSortingEnabled(True)

        self.refresh_table()

    # ---------------- 渲染 ----------------
    def refresh_table(self):
        idx = self.cbo_filter.currentIndex()
        want = {0: None, 1: "周期报文", 2: "事件报文", 3: "样本不足"}[idx]

        rows = [r for r in self.results if want is None or r["type"] == want]
        rows.sort(key=lambda x: (x["ch"] if x["ch"] is not None else -1, x["can_id"]))

        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        for r in rows:
            row = self.table.rowCount()
            self.table.insertRow(row)

            id_text = f"0x{r['can_id']:08X}" if r["is_ext"] else f"0x{r['can_id']:03X}"
            name_text = r["msg_name"] if r["msg_name"] else "（DBC未匹配）"
            sender_text = r["sender"] if r["sender"] else "—"

            def fmt(v, nd=2):
                return "-" if (v is None or np.isnan(v)) else f"{v:.{nd}f}"

            self.table.setItem(row, 0, QTableWidgetItem(id_text))
            self.table.setItem(row, 1, QTableWidgetItem(str(r["ch"])))
            self.table.setItem(row, 2, QTableWidgetItem(sender_text))
            self.table.setItem(row, 3, QTableWidgetItem(name_text))
            self.table.setItem(row, 4, QTableWidgetItem(str(r["count"])))
            self.table.setItem(row, 5, QTableWidgetItem(fmt(r["avg"])))
            self.table.setItem(row, 6, QTableWidgetItem(fmt(r["std"])))
            self.table.setItem(row, 7, QTableWidgetItem(fmt(r["jitter"], 2)))
            self.table.setItem(row, 8, QTableWidgetItem(r["type"]))
            self.table.setItem(row, 9, QTableWidgetItem(fmt(r["ref"])))

            color = None
            if r["type"] == "周期报文":
                color = QColor(232, 247, 233)
            elif r["type"] == "事件报文":
                color = QColor(255, 244, 230)
            if color is not None:
                for c in range(10):
                    self.table.item(row, c).setBackground(QBrush(color))

            for c in (4,):
                self.table.item(row, c).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            for c in (0, 1, 5, 6, 7, 9):
                self.table.item(row, c).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.table.setSortingEnabled(True)

        n_period = sum(1 for r in self.results if r["type"] == "周期报文")
        n_event = sum(1 for r in self.results if r["type"] == "事件报文")
        n_few = sum(1 for r in self.results if r["type"] == "样本不足")
        self.lbl_summary.setText(
            f"共 {len(self.results)} 个报文 | 周期 {n_period} | 事件 {n_event} | 样本不足 {n_few}"
            f" | 当前显示 {len(rows)}"
        )
