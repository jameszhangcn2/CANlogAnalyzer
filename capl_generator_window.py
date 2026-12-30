from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QLabel, QSpinBox, QLineEdit,
    QTextEdit, QMessageBox, QFileDialog, QListWidget, QListWidgetItem,
    QGroupBox, QFormLayout, QComboBox
)
from PyQt5.QtCore import Qt
from cantools.database.namedsignalvalue import NamedSignalValue


class CaplGeneratorWindow(QDialog):
    def __init__(self, parent=None, db_map=None):
        super().__init__(parent)
        self.setWindowTitle("CAPL 生成器｜Ramp停止 + 指数渐变 + 发送计数")
        self.resize(1400, 950)
        self.db_map = db_map or {}
        self.all_sig_info = []
        self.msg_cfg = dict()

        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        top_row = QHBoxLayout()

        grp_sel = QGroupBox("DBC 信号列表（多选）")
        lay_sel = QVBoxLayout(grp_sel)
        self.list_sig = QListWidget()
        self.list_sig.setSelectionMode(QListWidget.ExtendedSelection)
        lay_sel.addWidget(self.list_sig)
        top_row.addWidget(grp_sel, stretch=2)

        grp_cfg = QGroupBox("生成配置")
        lay_cfg = QFormLayout(grp_cfg)

        self.cb_value_mode = QComboBox()
        self.cb_value_mode.addItems(["物理值 Phys", "原始 Raw 值"])
        lay_cfg.addRow("赋值模式：", self.cb_value_mode)

        self.edt_msg_suffix = QLineEdit()
        self.edt_msg_suffix.setText("_Sim")
        lay_cfg.addRow("报文变量后缀：", self.edt_msg_suffix)

        self.btn_load = QPushButton("从 DBC 加载全部信号")
        self.btn_load.clicked.connect(self.load_signals_from_dbc)
        lay_cfg.addRow("", self.btn_load)

        self.btn_build_msg_cfg = QPushButton("汇总报文配置")
        self.btn_build_msg_cfg.clicked.connect(self.build_message_config)
        lay_cfg.addRow("", self.btn_build_msg_cfg)

        self.btn_gen = QPushButton("生成 CAPL（分通道）")
        self.btn_gen.clicked.connect(self.generate_capl_by_channel)
        lay_cfg.addRow("", self.btn_gen)

        self.btn_save_separate = QPushButton("批量保存各通道 .can")
        self.btn_save_separate.clicked.connect(self.save_separate_files)
        lay_cfg.addRow("", self.btn_save_separate)
        top_row.addWidget(grp_cfg, stretch=1)
        layout.addLayout(top_row)

        layout.addWidget(QLabel(
            "报文配置：类型｜周期/默认延时(ms)｜启用｜信号范围校验｜DLC校验｜看门狗超时ms"
        ))
        self.tbl_msg_cfg = QTableWidget()
        self.tbl_msg_cfg.setColumnCount(7)
        self.tbl_msg_cfg.setHorizontalHeaderLabels([
            "通道+报文名", "发送类型", "周期/默认延时(ms)", "启用",
            "信号范围校验", "DLC校验", "看门狗超时ms"
        ])
        self.tbl_msg_cfg.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        layout.addWidget(self.tbl_msg_cfg)

        layout.addWidget(QLabel("CAPL 预览（当前选中通道）："))
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFontFamily("Consolas")
        layout.addWidget(self.preview, stretch=3)

        self.channel_capl_text = dict()

    def load_signals_from_dbc(self):
        self.all_sig_info.clear()
        self.list_sig.clear()
        for ch, (db, _) in self.db_map.items():
            for msg in db.messages:
                for sig in msg.signals:
                    self.all_sig_info.append({
                        "channel": ch,
                        "msg_name": msg.name,
                        "signal": sig,
                        "dlc": msg.length
                    })
                    QListWidgetItem(f"[CH{ch}] {msg.name}.{sig.name}", self.list_sig)
        QMessageBox.information(self, "加载完成", f"读取 {len(self.all_sig_info)} 条信号")

    def get_selected_signal_info(self):
        sel_texts = {i.text() for i in self.list_sig.selectedItems()}
        out = []
        for s in self.all_sig_info:
            disp = f"[CH{s['channel']}] {s['msg_name']}.{s['signal'].name}"
            if disp in sel_texts:
                out.append(s)
        return out

    def _get_numeric_val(self, raw_val):
        """处理 NamedSignalValue/None，返回数字"""
        if raw_val is None:
            return 0
        if isinstance(raw_val, NamedSignalValue):
            return raw_val.value
        return raw_val

    def build_message_config(self):
        sigs = self.get_selected_signal_info()
        if not sigs:
            QMessageBox.warning(self, "提示", "先选择信号！")
            return
        self.msg_cfg.clear()
        for s in sigs:
            key = (s["channel"], s["msg_name"])
            if key not in self.msg_cfg:
                self.msg_cfg[key] = {
                    "type": "periodic",
                    "period_or_delay": 100,
                    "enable": True,
                    "check_range": True,
                    "check_dlc": True,
                    "watchdog_timeout": 0,
                    "dlc": s["dlc"],
                    "signals": []
                }
            self.msg_cfg[key]["signals"].append(s)

        self.tbl_msg_cfg.setRowCount(0)
        for (ch, msg_name), cfg in self.msg_cfg.items():
            r = self.tbl_msg_cfg.rowCount()
            self.tbl_msg_cfg.insertRow(r)
            self.tbl_msg_cfg.setItem(r, 0, QTableWidgetItem(f"CH{ch} | {msg_name}"))

            cb_type = QComboBox()
            cb_type.addItems(["周期报文", "事件触发"])
            cb_type.setCurrentText("周期报文" if cfg["type"] == "periodic" else "事件触发")
            self.tbl_msg_cfg.setCellWidget(r, 1, cb_type)

            self.tbl_msg_cfg.setItem(r, 2, QTableWidgetItem(str(cfg["period_or_delay"])))

            cb_en = QComboBox()
            cb_en.addItems(["启用", "关闭"])
            cb_en.setCurrentText("启用" if cfg["enable"] else "关闭")
            self.tbl_msg_cfg.setCellWidget(r, 3, cb_en)

            cb_chk = QComboBox()
            cb_chk.addItems(["校验范围", "不校验"])
            cb_chk.setCurrentText("校验范围" if cfg["check_range"] else "不校验")
            self.tbl_msg_cfg.setCellWidget(r, 4, cb_chk)

            cb_dlc = QComboBox()
            cb_dlc.addItems(["校验DLC", "不校验"])
            cb_dlc.setCurrentText("校验DLC" if cfg["check_dlc"] else "不校验")
            self.tbl_msg_cfg.setCellWidget(r, 5, cb_dlc)

            self.tbl_msg_cfg.setItem(r, 6, QTableWidgetItem(str(cfg["watchdog_timeout"])))

        for r in range(self.tbl_msg_cfg.rowCount()):
            txt_key = self.tbl_msg_cfg.item(r, 0).text()
            ch = int(txt_key.split("CH")[1].split()[0])
            msg_name = txt_key.split(" | ")[1]
            k = (ch, msg_name)

            w_type = self.tbl_msg_cfg.cellWidget(r, 1)
            w_en = self.tbl_msg_cfg.cellWidget(r, 3)
            w_chk = self.tbl_msg_cfg.cellWidget(r, 4)
            w_dlc = self.tbl_msg_cfg.cellWidget(r, 5)

            typ = "periodic" if w_type.currentText() == "周期报文" else "event"
            en = w_en.currentText() == "启用"
            chk_range = w_chk.currentText() == "校验范围"
            chk_dlc = w_dlc.currentText() == "校验DLC"
            try:
                p = int(self.tbl_msg_cfg.item(r, 2).text())
            except:
                p = 100
            try:
                wd = int(self.tbl_msg_cfg.item(r, 6).text())
            except:
                wd = 0

            self.msg_cfg[k]["type"] = typ
            self.msg_cfg[k]["period_or_delay"] = p
            self.msg_cfg[k]["enable"] = en
            self.msg_cfg[k]["check_range"] = chk_range
            self.msg_cfg[k]["check_dlc"] = chk_dlc
            self.msg_cfg[k]["watchdog_timeout"] = wd

        QMessageBox.information(self, "汇总完成", f"{len(self.msg_cfg)} 条报文")

    def generate_one_channel_capl(self, target_ch, suffix, mode_raw):
        capl = []
        capl.append(f"/* CAPL for CAN Channel {target_ch} */")
        capl.append("/* Signal info: name | min | max | initial(default) */")

        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch != target_ch or not cfg["enable"]:
                continue
            for s in cfg["signals"]:
                sig = s["signal"]
                smin = self._get_numeric_val(sig.minimum)
                smax = self._get_numeric_val(sig.maximum)
                dflt = self._get_numeric_val(sig.initial)
                capl.append(f"/* {msg_name}.{sig.name} : min={smin:.6g}, max={smax:.6g}, initial={dflt:.6g} */")
        capl.append("")

        capl.append("variables")
        capl.append("{")

        var_map = dict()
        timer_map = dict()
        event_timer_map = dict()
        wd_timer_map = dict()
        ramp_timer_map = dict()
        msg_counter = dict()
        init_assign = []
        set_funcs = []
        ramp_funcs = []
        stop_ramp_funcs = []
        start_funcs = []
        stop_funcs = []
        reset_cnt_funcs = []
        event_send_funcs = []
        event_timer_cb = []
        timer_callbacks = []
        wd_callbacks = []
        ramp_callbacks = []

        for (ch, msg_name), cfg in self.msg_cfg.items():
            if ch != target_ch or not cfg["enable"]:
                continue
            var_name = f"{msg_name}{suffix}"
            var_map[(ch, msg_name)] = var_name
            dlc_def = cfg["dlc"]
            wd_timeout = cfg["watchdog_timeout"]
            cnt_var = f"cnt_{msg_name}{suffix}"
            msg_counter[(ch, msg_name)] = cnt_var
            capl.append(f"  dword {cnt_var} = 0;")

            if cfg["type"] == "periodic":
                tname = f"t_{msg_name}{suffix}"
                timer_map[(ch, msg_name)] = tname
                capl.append(f"  msTimer {tname};")
                if wd_timeout > 0:
                    twd = f"tWd_{msg_name}{suffix}"
                    wd_timer_map[(ch, msg_name)] = twd
                    capl.append(f"  msTimer {twd};")
            else:
                t_ev = f"tEv_{msg_name}{suffix}"
                event_timer_map[(ch, msg_name)] = t_ev
                capl.append(f"  msTimer {t_ev};")

            capl.append(f"  message {msg_name} {var_name};")

            reset_cnt_funcs.append(f"""void ResetCnt_{msg_name}{suffix}()
{{
  {cnt_var} = 0;
}}
""")

            for s in cfg["signals"]:
                sig = s["signal"]
                smin = self._get_numeric_val(sig.minimum)
                smax = self._get_numeric_val(sig.maximum)
                dflt = self._get_numeric_val(sig.initial)
                chk = cfg["check_range"]

                if mode_raw:
                    val_txt = str(int(dflt))
                    set_arg = "long rawVal"
                    assign_expr = f"{var_name}.{sig.name} = rawVal;"
                    ramp_type = "long"
                else:
                    val_txt = str(dflt)
                    set_arg = "float physVal"
                    assign_expr = f"{var_name}.{sig.name} = physVal;"
                    ramp_type = "float"

                init_assign.append(f"  {var_name}.{sig.name} = {val_txt};")

                chk_block = ""
                if chk:
                    if mode_raw:
                        chk_block = f"""
  if(rawVal < {smin:.6g} || rawVal > {smax:.6g})
  {{
    write("WARNING: {msg_name}.{sig.name} raw out of range!");
    return;
  }}
"""
                    else:
                        chk_block = f"""
  if(physVal < {smin:.6g} || physVal > {smax:.6g})
  {{
    write("WARNING: {msg_name}.{sig.name} phys out of range!");
    return;
  }}
"""
                set_funcs.append(f"""void Set_{msg_name}_{sig.name}({set_arg})
{{{chk_block}
  {assign_expr}
}}
""")

                tr_tmr = f"tRamp_{msg_name}_{sig.name}"
                ramp_timer_map[(ch, msg_name, sig.name)] = tr_tmr
                capl.append(f"  msTimer {tr_tmr};")
                ramp_funcs.append(f"""void Ramp_{msg_name}_{sig.name}({ramp_type} targetVal, float ratio, long stepMs)
{{
  {ramp_type} curr = {var_name}.{sig.name};
  {ramp_type} delta = targetVal - curr;
  if(abs(delta) < 1e-9f) return;

  curr = curr + delta * ratio;
  Set_{msg_name}_{sig.name}(curr);

  if(abs(targetVal - curr) > 1e-9f)
  {{
    setTimer({tr_tmr}, stepMs);
  }}
}}
""")
                stop_ramp_funcs.append(f"""void StopRamp_{msg_name}_{sig.name}()
{{
  cancelTimer({tr_tmr});
}}
""")
                ramp_callbacks.append(f"""onTimer {tr_tmr}
{{
  /* 调用者自行维护 targetVal, ratio, stepMs */
}}
""")

            send_code = f"  {cnt_var} = {cnt_var} + 1;\n"
            if cfg["check_dlc"]:
                send_code += f"""
  if({var_name}.dlc != {dlc_def})
  {{
    write("WARNING: {msg_name} DLC mismatch! expected {dlc_def}, actual = %%d", {var_name}.dlc);
  }}
"""
            send_code += f"  output({var_name}, {ch});\n"
            if wd_timeout > 0 and cfg["type"] == "periodic":
                send_code += f"  setTimer({wd_timer_map[(ch, msg_name)]}, {wd_timeout});\n"

            if cfg["type"] == "periodic":
                tn = timer_map[(ch, msg_name)]
                start_body = f"  setTimer({tn}, {cfg['period_or_delay']});\n"
                if wd_timeout > 0:
                    start_body += f"  setTimer({wd_timer_map[(ch, msg_name)]}, {wd_timeout});\n"
                start_funcs.append(f"""void Start_{msg_name}{suffix}()
{{
{start_body}}}
""")
                stop_body = f"  cancelTimer({tn});\n"
                if wd_timeout > 0:
                    stop_body += f"  cancelTimer({wd_timer_map[(ch, msg_name)]});\n"
                stop_funcs.append(f"""void Stop_{msg_name}{suffix}()
{{
{stop_body}}}
""")
                timer_callbacks.append(f"""onTimer {tn}
{{{send_code}
  setTimer({tn}, {cfg['period_or_delay']});
}}
""")
                if wd_timeout > 0:
                    twd = wd_timer_map[(ch, msg_name)]
                    wd_callbacks.append(f"""onTimer {twd}
{{
  write("WARNING: {msg_name} send watchdog timeout!");
}}
""")
            else:
                tev = event_timer_map[(ch, msg_name)]
                default_delay = cfg["period_or_delay"]
                event_send_funcs.append(f"""void SendEvent_{msg_name}{suffix}(long delayMs)
{{
  if(delayMs < 0) delayMs = {default_delay};
  setTimer({tev}, delayMs);
}}
""")
                event_timer_cb.append(f"""onTimer {tev}
{{{send_code}
}}
""")

        capl.append("}")
        capl.append("")

        capl.append("on start")
        capl.append("{")
        for line in init_assign:
            capl.append(line)
        capl.append("}")
        capl.append("")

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
        for tcb in event_timer_cb:
            capl.append(tcb)
        for s in reset_cnt_funcs:
            capl.append(s)
        for s in set_funcs:
            capl.append(s)
        for s in ramp_funcs:
            capl.append(s)
        for s in stop_ramp_funcs:
            capl.append(s)
        for tcb in ramp_callbacks:
            capl.append(tcb)
        for tcb in timer_callbacks:
            capl.append(tcb)
        for tcb in wd_callbacks:
            capl.append(tcb)

        capl.append("/* 使用示例")
        capl.append("  SimStartAllPeriodic();")
        capl.append("  Ramp_Msg_Sig(200, 0.08f, 50); // target, ratio, stepMs；ratio小=缓变指数曲线")
        capl.append("  StopRamp_Msg_Sig();          // 停止渐变")
        capl.append("  ResetCnt_Msg_Sim();          // 清空发送计数")
        capl.append("  SendEvent_Msg_Sim(500); // 延时发送事件报文")
        capl.append("  SimStopAllPeriodic();")
        capl.append("*/")
        return "\n".join(capl)

    def generate_capl_by_channel(self):
        if not self.msg_cfg:
            QMessageBox.warning(self, "提示", "先汇总报文配置！")
            return
        suffix = self.edt_msg_suffix.text().strip()
        mode_raw = self.cb_value_mode.currentText() == "原始 Raw 值"

        channels = sorted({k[0] for k in self.msg_cfg.keys() if self.msg_cfg[k]["enable"]})
        self.channel_capl_text.clear()
        for ch in channels:
            txt = self.generate_one_channel_capl(ch, suffix, mode_raw)
            self.channel_capl_text[ch] = txt

        if channels:
            first_ch = channels[0]
            self.preview.setPlainText(self.channel_capl_text[first_ch])
        QMessageBox.information(self, "生成完成", f"已生成通道：{channels}")

    def save_separate_files(self):
        if not self.channel_capl_text:
            QMessageBox.warning(self, "提示", "先执行生成 CAPL！")
            return
        folder = QFileDialog.getExistingDirectory(self, "选择保存文件夹")
        if not folder:
            return
        import os
        for ch, text in self.channel_capl_text.items():
            fn = os.path.join(folder, f"CAN_Channel_{ch}.can")
            with open(fn, "w", encoding="utf-8") as f:
                f.write(text)
        QMessageBox.information(self, "保存完成", "各通道独立 .can 已保存")
