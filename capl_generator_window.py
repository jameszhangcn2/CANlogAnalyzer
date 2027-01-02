from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QLabel, QLineEdit,
    QTextEdit, QMessageBox, QFileDialog, QListWidget, QListWidgetItem,
    QGroupBox, QFormLayout, QComboBox, QCheckBox
)
from PyQt5.QtCore import Qt
from cantools.database.namedsignalvalue import NamedSignalValue


class CaplGeneratorWindow(QDialog):
    def __init__(self, parent=None, db_map=None):
        super().__init__(parent)
        self.setWindowTitle("CAPL + XVP + VSYSVAR V16 适配｜按钮通过系统变量触发")
        self.resize(1400, 950)
        self.db_map = db_map or {}
        self.all_sig_info = []
        self.msg_cfg = dict()
        self.channel_capl_text = dict()
        self.channel_xvp_text = dict()
        self.channel_vsysvar_text = dict()
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        top_row = QHBoxLayout()
        grp_sel = QGroupBox("DBC 信号列表(多选)")
        lay_sel = QVBoxLayout(grp_sel)
        self.list_sig = QListWidget()
        self.list_sig.setSelectionMode(QListWidget.ExtendedSelection)
        lay_sel.addWidget(self.list_sig)
        top_row.addWidget(grp_sel, stretch=2)

        grp_cfg = QGroupBox("生成配置")
        lay_cfg = QFormLayout(grp_cfg)
        self.cb_mode = QComboBox()
        self.cb_mode.addItems(["原始 Raw 值", "物理值 Phys"])
        self.edt_suffix = QLineEdit("_Sim")
        self.edt_panel_name = QLineEdit("Panel")
        self.chk_gen_sysvar = QCheckBox("自动生成 .vsysvar 系统变量 (CANoe V16)")
        self.chk_gen_sysvar.setChecked(True)

        lay_cfg.addRow("赋值模式：", self.cb_mode)
        lay_cfg.addRow("报文变量后缀：", self.edt_suffix)
        lay_cfg.addRow("XVP面板名称：", self.edt_panel_name)
        lay_cfg.addRow("", self.chk_gen_sysvar)

        self.btn_load = QPushButton("从 DBC 加载全部信号")
        self.btn_load.clicked.connect(self.load_signals_from_dbc)
        self.btn_sum = QPushButton("汇总报文配置")
        self.btn_sum.clicked.connect(self.build_msg_config)
        self.btn_gen = QPushButton("生成 CAPL + XVP + VSYSVAR")
        self.btn_gen.clicked.connect(self.generate_all)
        self.btn_save = QPushButton("批量保存全部文件")
        self.btn_save.clicked.connect(self.save_all_files)

        lay_cfg.addRow(self.btn_load)
        lay_cfg.addRow(self.btn_sum)
        lay_cfg.addRow(self.btn_gen)
        lay_cfg.addRow(self.btn_save)
        top_row.addWidget(grp_cfg, stretch=1)
        layout.addLayout(top_row)

        layout.addWidget(QLabel("报文配置：类型｜周期/默认延时(ms)｜启用｜信号范围校验｜DLC校验｜看门狗超时ms"))
        self.tbl_msg = QTableWidget()
        self.tbl_msg.setColumnCount(7)
        self.tbl_msg.setHorizontalHeaderLabels([
            "通道+报文名", "发送类型", "周期/默认延时(ms)", "启用",
            "信号范围校验", "DLC校验", "看门狗超时ms"
        ])
        self.tbl_msg.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        layout.addWidget(self.tbl_msg)

        lay_preview_ctrl = QHBoxLayout()
        lay_preview_ctrl.addWidget(QLabel("预览切换："))
        self.btn_pre_capl = QPushButton("预览 CAPL")
        self.btn_pre_xvp = QPushButton("预览 XVP")
        self.btn_pre_vsys = QPushButton("预览 VSYSVAR")
        self.btn_pre_capl.clicked.connect(self.show_capl_preview)
        self.btn_pre_xvp.clicked.connect(self.show_xvp_preview)
        self.btn_pre_vsys.clicked.connect(self.show_vsys_preview)
        lay_preview_ctrl.addStretch()
        lay_preview_ctrl.addWidget(self.btn_pre_capl)
        lay_preview_ctrl.addWidget(self.btn_pre_xvp)
        lay_preview_ctrl.addWidget(self.btn_pre_vsys)
        layout.addLayout(lay_preview_ctrl)

        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFontFamily("Consolas")
        layout.addWidget(self.preview, stretch=3)

    def load_signals_from_dbc(self):
        self.list_sig.clear()
        self.all_sig_info.clear()
        for ch, (db, _) in self.db_map.items():
            for msg in db.messages:
                for sig in msg.signals:
                    item_text = f"[CH{ch}] {msg.name}.{sig.name}"
                    QListWidgetItem(item_text, self.list_sig)
                    self.all_sig_info.append({
                        "ch": ch,
                        "msg_name": msg.name,
                        "sig": sig,
                        "dlc": msg.length
                    })
        QMessageBox.information(self, "完成", f"一共加载 {len(self.all_sig_info)} 条信号")

    def get_selected_signal_info(self):
        selected_texts = {item.text() for item in self.list_sig.selectedItems()}
        out = []
        for entry in self.all_sig_info:
            txt = f"[CH{entry['ch']}] {entry['msg_name']}.{entry['sig'].name}"
            if txt in selected_texts:
                out.append(entry)
        return out

    def build_msg_config(self):
        sig_list = self.get_selected_signal_info()
        if not sig_list:
            QMessageBox.warning(self, "提示", "先选中信号！")
            return
        self.msg_cfg.clear()
        for s in sig_list:
            key = (s["ch"], s["msg_name"])
            if key not in self.msg_cfg:
                self.msg_cfg[key] = {
                    "type": "periodic",
                    "period_ms": 100,
                    "enable": True,
                    "check_range": True,
                    "check_dlc": True,
                    "watchdog_ms": 0,
                    "dlc": s["dlc"],
                    "signals": []
                }
            self.msg_cfg[key]["signals"].append(s["sig"])

        self.tbl_msg.setRowCount(0)
        for (ch, msg_name), cfg in self.msg_cfg.items():
            row = self.tbl_msg.rowCount()
            self.tbl_msg.insertRow(row)
            self.tbl_msg.setItem(row, 0, QTableWidgetItem(f"CH{ch} | {msg_name}"))
            cb_type = QComboBox()
            cb_type.addItems(["周期报文", "事件触发"])
            cb_type.setCurrentText("周期报文" if cfg["type"] == "periodic" else "事件触发")
            self.tbl_msg.setCellWidget(row, 1, cb_type)
            self.tbl_msg.setItem(row, 2, QTableWidgetItem(str(cfg["period_ms"])))
            cb_en = QComboBox()
            cb_en.addItems(["启用", "关闭"])
            cb_en.setCurrentText("启用" if cfg["enable"] else "关闭")
            self.tbl_msg.setCellWidget(row, 3, cb_en)
            cb_rng = QComboBox()
            cb_rng.addItems(["校验范围", "不校验"])
            cb_rng.setCurrentText("校验范围" if cfg["check_range"] else "不校验")
            self.tbl_msg.setCellWidget(row, 4, cb_rng)
            cb_dlc = QComboBox()
            cb_dlc.addItems(["校验DLC", "不校验"])
            cb_dlc.setCurrentText("校验DLC" if cfg["check_dlc"] else "不校验")
            self.tbl_msg.setCellWidget(row, 5, cb_dlc)
            self.tbl_msg.setItem(row, 6, QTableWidgetItem(str(cfg["watchdog_ms"])))
        QMessageBox.information(self, "完成", f"汇总得到 {len(self.msg_cfg)} 条报文")

    def _read_table_to_cfg(self):
        for row in range(self.tbl_msg.rowCount()):
            cell0 = self.tbl_msg.item(row, 0)
            if cell0 is None:
                continue
            cell0_text = cell0.text()
            ch_str, msg_name = cell0_text.split(" | ")
            ch = int(ch_str.replace("CH", ""))
            key = (ch, msg_name)
            if key not in self.msg_cfg:
                continue
            w_type = self.tbl_msg.cellWidget(row, 1)
            w_en = self.tbl_msg.cellWidget(row, 3)
            w_rng = self.tbl_msg.cellWidget(row, 4)
            w_dlc = self.tbl_msg.cellWidget(row, 5)
            item_period = self.tbl_msg.item(row, 2)
            txt_period = item_period.text() if item_period is not None else "100"
            item_wd = self.tbl_msg.item(row, 6)
            txt_wd = item_wd.text() if item_wd is not None else "0"

            self.msg_cfg[key]["type"] = "periodic" if w_type.currentText() == "周期报文" else "event"
            self.msg_cfg[key]["period_ms"] = int(txt_period) if txt_period.isdigit() else 100
            self.msg_cfg[key]["enable"] = (w_en.currentText() == "启用")
            self.msg_cfg[key]["check_range"] = (w_rng.currentText() == "校验范围")
            self.msg_cfg[key]["check_dlc"] = (w_dlc.currentText() == "校验DLC")
            self.msg_cfg[key]["watchdog_ms"] = int(txt_wd) if txt_wd.isdigit() else 0

    @staticmethod
    def _num_val(v):
        if isinstance(v, NamedSignalValue):
            return v.value
        return v if v is not None else 0

    @staticmethod
    def _sysvar_name(ch, msg_name, sig_name):
        return f"Sim_Ch{ch}::{msg_name}_{sig_name}"

    @staticmethod
    def _btn_sysvar_name(ch, func_name):
        return f"Sim_Ch{ch}::Btn_{func_name}"

    @staticmethod
    def _xml_escape(s: str):
        s = s.replace("&", "&amp;")
        s = s.replace("<", "&lt;")
        s = s.replace(">", "&gt;")
        s = s.replace('"', "&quot;")
        s = s.replace("'", "&apos;")
        return s

    def generate_one_channel_vsysvar(self, target_ch):
        lines = [
            '<?xml version="1.0" encoding="utf-8"?>',
            '<systemvariables version="4">',
            '  <namespace name="" comment="" interface="">',
            f'    <namespace name="Sim_Ch{target_ch}" comment="" interface="">'
        ]
        # 按钮触发变量
        btn_vars = [
            "SimStartAllPeriodic",
            "SimStopAllPeriodic"
        ]
        for fn in btn_vars:
            var_name = self._xml_escape(f"Btn_{fn}")
            lines.append(
                f'      <variable anlyzLocal="2" readOnly="false" valueSequence="false" unit="" '
                f'name="{var_name}" comment="trigger for {fn}" bitcount="32" isSigned="false" '
                f'encoding="65001" type="int" startValue="0" />'
            )
        # 单报文控制按钮变量
        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch != target_ch or not cfg["enable"]:
                continue
            var_name_base = f"{msg_name}{self.edt_suffix.text().strip()}"
            if cfg["type"] == "periodic":
                for fn in (f"Start_{var_name_base}", f"Stop_{var_name_base}"):
                    vn = self._xml_escape(f"Btn_{fn}")
                    lines.append(
                        f'      <variable anlyzLocal="2" readOnly="false" valueSequence="false" unit="" '
                        f'name="{vn}" comment="trigger for {fn}" bitcount="32" isSigned="false" '
                        f'encoding="65001" type="int" startValue="0" />'
                    )
            else:
                fn = f"SendEvent_{var_name_base}"
                vn = self._xml_escape(f"Btn_{fn}")
                lines.append(
                    f'      <variable anlyzLocal="2" readOnly="false" valueSequence="false" unit="" '
                    f'name="{vn}" comment="trigger for {fn}" bitcount="32" isSigned="false" '
                    f'encoding="65001" type="int" startValue="0" />'
                )
            # reset counter
            fn_rst = f"ResetCnt_{var_name_base}"
            vn_rst = self._xml_escape(f"Btn_{fn_rst}")
            lines.append(
                f'      <variable anlyzLocal="2" readOnly="false" valueSequence="false" unit="" '
                f'name="{vn_rst}" comment="trigger for {fn_rst}" bitcount="32" isSigned="false" '
                f'encoding="65001" type="int" startValue="0" />'
            )
            # 信号变量
            for sig in cfg["signals"]:
                dflt = self._num_val(sig.initial)
                if isinstance(dflt, float) and not dflt.is_integer():
                    var_type = "float"
                    bitcount = "64"
                else:
                    var_type = "int"
                    bitcount = "32"
                signed = "true" if sig.is_signed else "false"
                var_name = self._xml_escape(f"{msg_name}_{sig.name}")
                start_val = self._xml_escape(str(dflt))
                lines.append(
                    f'      <variable anlyzLocal="2" readOnly="false" valueSequence="false" unit="" '
                    f'name="{var_name}" comment="" bitcount="{bitcount}" isSigned="{signed}" '
                    f'encoding="65001" type="{var_type}" startValue="{start_val}" />'
                )
        lines.append("    </namespace>")
        lines.append("  </namespace>")
        lines.append("</systemvariables>")
        return "\n".join(lines)

    def generate_one_channel_capl(self, target_ch, suffix, mode_phys):
        capl = []
        capl.append(f"/* CAPL for CAN Channel {target_ch} | V16: button trigger via sysvar */")
        capl.append("/* Signal min/max 范围校验信息 */")
        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch != target_ch or not cfg["enable"]:
                continue
            for sig in cfg["signals"]:
                smin = self._num_val(sig.minimum)
                smax = self._num_val(sig.maximum)
                dflt = self._num_val(sig.initial)
                capl.append(f"/* {msg_name}.{sig.name} : min={smin:.6g}, max={smax:.6g}, initial={dflt:.6g} */")
        capl.append("")
        capl.append("variables")
        capl.append("{")

        var_map = {}
        timer_map = {}
        event_timer_map = {}
        wd_timer_map = {}
        msg_counter = {}

        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch != target_ch or not cfg["enable"]:
                continue
            var_name = f"{msg_name}{suffix}"
            var_map[(ch, msg_name)] = var_name
            dlc_def = cfg["dlc"]
            wd_timeout = cfg["watchdog_ms"]
            cnt_var = f"cnt_{msg_name}{suffix}"
            msg_counter[(ch, msg_name)] = cnt_var
            capl.append(f"  dword {cnt_var} = 0;")

            if cfg["type"] == "periodic":
                tname = f"t_{msg_name}{suffix}"
                timer_map[(ch, msg_name)] = tname
                capl.append(f"  msTimer {tname};")
            else:
                t_ev = f"tEv_{msg_name}{suffix}"
                event_timer_map[(ch, msg_name)] = t_ev
                capl.append(f"  msTimer {t_ev};")

            if wd_timeout > 0:
                t_wd = f"tWd_{msg_name}{suffix}"
                wd_timer_map[(ch, msg_name)] = t_wd
                capl.append(f"  msTimer {t_wd};")

            capl.append(f"  message {msg_name} {var_name};")

        capl.append("}")
        capl.append("")

        capl.append("on start")
        capl.append("{")
        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch == target_ch and cfg["enable"] and cfg["type"] == "periodic":
                capl.append(f"  Start_{msg_name}{suffix}();")
        capl.append("}")
        capl.append("")

        # 信号 sysvar 回调
        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch != target_ch or not cfg["enable"]:
                continue
            for sig in cfg["signals"]:
                sysvar = self._sysvar_name(ch, msg_name, sig.name)
                capl.append(f"on sysvar {sysvar}")
                capl.append("{")
                if cfg["check_range"]:
                    capl.append(f"  if(@this < {self._num_val(sig.minimum)} || @this > {self._num_val(sig.maximum)})")
                    capl.append(f'    write("WARN: signal out of range: {sysvar}");')
                capl.append(f"  {msg_name}{suffix}.{sig.name} = @this;")
                capl.append("}")
                capl.append("")

        # 按钮触发 sysvar 转发
        def add_trigger_wrap(func_name):
            sv = self._btn_sysvar_name(target_ch, func_name)
            capl.append(f"on sysvar {sv}")
            capl.append("{")
            capl.append("  if(@this == 1)")
            capl.append("  {")
            capl.append(f"    {func_name}();")
            capl.append("    @this = 0;")
            capl.append("  }")
            capl.append("}")
            capl.append("")

        # 全局
        add_trigger_wrap("SimStartAllPeriodic")
        add_trigger_wrap("SimStopAllPeriodic")

        start_funcs = []
        stop_funcs = []
        event_send_funcs = []
        event_timer_cb = []
        timer_cb = []
        wd_cb = []
        reset_cnt_funcs = []

        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch != target_ch or not cfg["enable"]:
                continue
            var_name = f"{msg_name}{suffix}"
            cnt_var = f"cnt_{msg_name}{suffix}"
            send_code = f"  {cnt_var}++;\n"
            if cfg["check_dlc"]:
                send_code += f'  if({var_name}.dlc != {cfg["dlc"]}) write("DLC mismatch {msg_name}");\n'
            send_code += f"  output({var_name});\n"
            if cfg["watchdog_ms"] > 0 and cfg["type"] == "periodic":
                send_code += f"  setTimer({wd_timer_map[(ch, msg_name)]}, {cfg['watchdog_ms']});\n"

            if cfg["type"] == "periodic":
                tn = timer_map[(ch, msg_name)]
                start_body = f"  setTimer({tn}, {cfg['period_ms']});\n"
                if cfg["watchdog_ms"] > 0:
                    start_body += f"  setTimer({wd_timer_map[(ch, msg_name)]}, {cfg['watchdog_ms']});\n"
                start_funcs.append(f"""void Start_{var_name}()
{{
{start_body}}}
""")
                stop_body = f"  cancelTimer({tn});\n"
                if cfg["watchdog_ms"] > 0:
                    stop_body += f"  cancelTimer({wd_timer_map[(ch, msg_name)]});\n"
                stop_funcs.append(f"""void Stop_{var_name}()
{{
{stop_body}}}
""")
                timer_cb.append(f"""on timer {tn}
{{
{send_code}
  setTimer({tn}, {cfg['period_ms']});
}}
""")
                add_trigger_wrap(f"Start_{var_name}")
                add_trigger_wrap(f"Stop_{var_name}")
                if cfg["watchdog_ms"] > 0:
                    twd = wd_timer_map[(ch, msg_name)]
                    wd_cb.append(f"""on timer {twd}
{{
  write("WARNING: {msg_name} watchdog timeout");
}}
""")
            else:
                t_ev = event_timer_map[(ch, msg_name)]
                default_delay = cfg["period_ms"]
                event_send_funcs.append(f"""void SendEvent_{var_name}(long delayMs)
{{
  if(delayMs < 0) delayMs = {default_delay};
  setTimer({t_ev}, delayMs);
}}
""")
                event_timer_cb.append(f"""on timer {t_ev}
{{
{send_code}
}}
""")
                add_trigger_wrap(f"SendEvent_{var_name}")

            reset_cnt_funcs.append(f"""void ResetCnt_{var_name}()
{{
  {cnt_var} = 0;
}}
""")
            add_trigger_wrap(f"ResetCnt_{var_name}")

        capl.append("void SimStartAllPeriodic()")
        capl.append("{")
        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch == target_ch and cfg["enable"] and cfg["type"] == "periodic":
                capl.append(f"  Start_{msg_name}{suffix}();")
        capl.append("}")
        capl.append("")

        capl.append("void SimStopAllPeriodic()")
        capl.append("{")
        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch == target_ch and cfg["enable"] and cfg["type"] == "periodic":
                capl.append(f"  Stop_{msg_name}{suffix}();")
        capl.append("}")
        capl.append("")

        for s in start_funcs:
            capl.append(s)
        for s in stop_funcs:
            capl.append(s)
        for s in event_send_funcs:
            capl.append(s)
        for s in reset_cnt_funcs:
            capl.append(s)
        for tcb in event_timer_cb:
            capl.append(tcb)
        for tcb in timer_cb:
            capl.append(tcb)
        for tcb in wd_cb:
            capl.append(tcb)

        return "\n".join(capl)

    def generate_one_channel_xvp(self, target_ch, suffix):
        obj_list = []
        y = 12
        dy_step = 32

        def add_button(ctrl_name, text, trigger_func, loc=(12, 12)):
            sysvar = self._btn_sysvar_name(target_ch, trigger_func)
            obj_list.append(f'''    <Object Type="Vector.CANalyzer.Panels.Design.ButtonControl, Vector.CANalyzer.Panels.CommonControls, Version=10.0.127.0, Culture=neutral, PublicKeyToken=null" Name="{ctrl_name}" Children="Controls" ControlName="{ctrl_name}">
      <Property Name="Name">{ctrl_name}</Property>
      <Property Name="Size">100,26</Property>
      <Property Name="Location">{loc[0]}, {loc[1]}</Property>
      <Property Name="Text">{self._xml_escape(text)}</Property>
      <Property Name="SymbolConfiguration">{self._xml_escape(sysvar)}</Property>
      <Property Name="PressedValue">1</Property>
      <Property Name="ReleasedValue">0</Property>
    </Object>''')

        def add_statictext(ctrl_name, text, loc):
            obj_list.append(f'''    <Object Type="Vector.CANalyzer.Panels.Design.StaticTextControl, Vector.CANalyzer.Panels.CommonControls, Version=10.0.127.0, Culture=neutral, PublicKeyToken=null" Name="{ctrl_name}" Children="Controls" ControlName="{ctrl_name}">
      <Property Name="Name">{ctrl_name}</Property>
      <Property Name="Size">130,22</Property>
      <Property Name="Location">{loc[0]}, {loc[1]}</Property>
      <Property Name="Text">{self._xml_escape(text)}</Property>
    </Object>''')

        def add_numeric_bind_sysvar(ctrl_name, sysvar, loc):
            obj_list.append(f'''    <Object Type="Vector.CANalyzer.Panels.Design.NumericUpDownControl, Vector.CANalyzer.Panels.CommonControls, Version=10.0.127.0, Culture=neutral, PublicKeyToken=null" Name="{ctrl_name}" Children="Controls" ControlName="{ctrl_name}">
      <Property Name="Name">{ctrl_name}</Property>
      <Property Name="Size">110,26</Property>
      <Property Name="Location">{loc[0]}, {loc[1]}</Property>
      <Property Name="SymbolConfiguration">{self._xml_escape(sysvar)}</Property>
    </Object>''')

        def add_combo_bind_sysvar(ctrl_name, sysvar, items, loc):
            item_str = ";".join(f"{self._xml_escape(str(t))}={self._xml_escape(str(v))}" for t, v in items)
            obj_list.append(f'''    <Object Type="Vector.CANalyzer.Panels.Design.ComboBoxControl, Vector.CANalyzer.Panels.CommonControls, Version=10.0.127.0, Culture=neutral, PublicKeyToken=null" Name="{ctrl_name}" Children="Controls" ControlName="{ctrl_name}">
      <Property Name="Name">{ctrl_name}</Property>
      <Property Name="Size">160,26</Property>
      <Property Name="Location">{loc[0]}, {loc[1]}</Property>
      <Property Name="Items">{item_str}</Property>
      <Property Name="SymbolConfiguration">{self._xml_escape(sysvar)}</Property>
      <Property Name="UsedValueTable">RawValue</Property>
    </Object>''')

        add_button("btnAllStart", "全部启动", "SimStartAllPeriodic", loc=(12, 12))
        add_button("btnAllStop", "全部停止", "SimStopAllPeriodic", loc=(120, 12))
        y += dy_step * 2

        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch != target_ch or not cfg["enable"]:
                continue
            add_statictext(f"lbl_msg_{msg_name}", f"==== {msg_name} ====", loc=(12, y))
            y += dy_step
            var_name = f"{msg_name}{suffix}"
            bx = 12
            if cfg["type"] == "periodic":
                add_button(f"btnStart_{msg_name}", "Start", f"Start_{var_name}", loc=(bx, y))
                bx += 105
                add_button(f"btnStop_{msg_name}", "Stop", f"Stop_{var_name}", loc=(bx, y))
            else:
                add_button(f"btnSendEvt_{msg_name}", "SendEvent", f"SendEvent_{var_name}", loc=(bx, y))
            bx += 105
            add_button(f"btnRstCnt_{msg_name}", "ResetCnt", f"ResetCnt_{var_name}", loc=(bx, y))
            y += dy_step

            for sig in cfg["signals"]:
                sig_name = sig.name
                sysvar = self._sysvar_name(ch, msg_name, sig_name)
                has_enum = bool(sig.choices)
                enum_items = list(sig.choices.items()) if has_enum else []

                px = 12
                add_statictext(f"lbl_{msg_name}_{sig_name}", sig_name, loc=(px, y))
                px += 145
                if has_enum:
                    add_combo_bind_sysvar(f"cbo_{msg_name}_{sig_name}", sysvar, enum_items, loc=(px, y))
                else:
                    add_numeric_bind_sysvar(f"num_{msg_name}_{sig_name}", sysvar, loc=(px, y))
                y += dy_step
                if y > 720:
                    y = 12

        inner_objs = "\n".join(obj_list)
        xvp = f'''<?xml version="1.0"?>
<Panel Type="Vector.CANalyzer.Panels.PanelSerializer, Vector.CANalyzer.Panels.Serializer, Version=10.0.127.0, Culture=neutral, PublicKeyToken=null">
  <Object Type="Vector.CANalyzer.Panels.Runtime.Panel, Vector.CANalyzer.Panels.Common, Version=10.0.127.0, Culture=neutral, PublicKeyToken=null" Name="Panel" Children="Controls" ControlName="CCAN">
    <Object Type="Vector.CANalyzer.Panels.Design.VectorTabControl, Vector.CANalyzer.Panels.CommonControls, Version=10.0.127.0, Culture=neutral, PublicKeyToken=null" Name="VectorTabControl1" Children="Controls" ControlName="Tab Control">
      <Object Type="Vector.CANalyzer.Panels.Design.VectorTabPage, Vector.CANalyzer.Panels.CommonControls, Version=10.0.127.0, Culture=neutral, PublicKeyToken=null" Name="VectorTabPage1" Children="Controls" ControlName="Tab Control">
{inner_objs}
        <Property Name="Name">VectorTabPage1</Property>
        <Property Name="Size">940,760</Property>
        <Property Name="Location">3,20</Property>
        <Property Name="Text">Main</Property>
      </Object>
      <Object Type="Vector.CANalyzer.Panels.Design.VectorTabPage, Vector.CANalyzer.Panels.CommonControls, Version=10.0.127.0, Culture=neutral, PublicKeyToken=null" Name="VectorTabPage2" ControlName="Tab Control">
        <Property Name="Name">VectorTabPage2</Property>
        <Property Name="Size">940,760</Property>
        <Property Name="Location">3,20</Property>
        <Property Name="Text">Tab2</Property>
      </Object>
    </Object>
    <Property Name="Name">Panel</Property>
    <Property Name="Size">960,810</Property>
    <Property Name="BackColor">White</Property>
  </Object>
</Panel>'''
        return xvp

    def generate_all(self):
        self._read_table_to_cfg()
        if not self.msg_cfg:
            QMessageBox.warning(self, "提示", "先汇总报文配置！")
            return
        suffix = self.edt_suffix.text().strip()
        mode_phys = (self.cb_mode.currentText() == "物理值 Phys")
        self.channel_capl_text.clear()
        self.channel_xvp_text.clear()
        self.channel_vsysvar_text.clear()
        channels = sorted({k[0] for k in self.msg_cfg.keys()})
        for ch in channels:
            capl_txt = self.generate_one_channel_capl(ch, suffix, mode_phys)
            xvp_txt = self.generate_one_channel_xvp(ch, suffix)
            vsys_txt = self.generate_one_channel_vsysvar(ch)
            self.channel_capl_text[ch] = capl_txt
            self.channel_xvp_text[ch] = xvp_txt
            self.channel_vsysvar_text[ch] = vsys_txt
        if channels:
            self.preview.setPlainText(self.channel_capl_text[channels[0]])
        QMessageBox.information(self, "完成", f"已生成通道：{channels}")

    def show_capl_preview(self):
        if not self.channel_capl_text:
            QMessageBox.warning(self, "提示", "请先生成！")
            return
        chs = sorted(self.channel_capl_text.keys())
        self.preview.setPlainText(self.channel_capl_text[chs[0]])

    def show_xvp_preview(self):
        if not self.channel_xvp_text:
            QMessageBox.warning(self, "提示", "请先生成！")
            return
        chs = sorted(self.channel_xvp_text.keys())
        self.preview.setPlainText(self.channel_xvp_text[chs[0]])

    def show_vsys_preview(self):
        if not self.channel_vsysvar_text:
            QMessageBox.warning(self, "提示", "请先生成！")
            return
        chs = sorted(self.channel_vsysvar_text.keys())
        self.preview.setPlainText(self.channel_vsysvar_text[chs[0]])

    def save_all_files(self):
        if not self.channel_capl_text:
            QMessageBox.warning(self, "提示", "先生成！")
            return
        folder = QFileDialog.getExistingDirectory(self, "选择保存目录")
        if not folder:
            return
        import os
        for ch, capl_txt in self.channel_capl_text.items():
            capl_path = os.path.join(folder, f"CAN_Channel_{ch}.can")
            with open(capl_path, "w", encoding="utf-8") as f:
                f.write(capl_txt)
        for ch, xvp_txt in self.channel_xvp_text.items():
            xvp_path = os.path.join(folder, f"CAN_Channel_{ch}.xvp")
            with open(xvp_path, "w", encoding="utf-8") as f:
                f.write(xvp_txt)
        if self.chk_gen_sysvar.isChecked():
            for ch, vsys_txt in self.channel_vsysvar_text.items():
                vsys_path = os.path.join(folder, f"SystemVars_Ch{ch}.vsysvar")
                with open(vsys_path, "w", encoding="utf-8") as f:
                    f.write(vsys_txt)
        QMessageBox.information(self, "完成", "全部 .can / .xvp / .vsysvar 保存完毕")
