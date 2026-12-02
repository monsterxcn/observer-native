#!/usr/bin/env python3
"""Write the final single-line diagram scene (one-off patch)."""

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent.parent / "observer_ui.py"

SCENE = r'''    def scene(self, context):
        # ---- geometry ---------------------------------------------------
        ys_up = (72, 82, 92)            # 并网支路 (定子)
        ys_mid = (112, 122, 132)        # 电网进线
        ys_down = (198, 208, 218)       # 主接触器支路 (转子)
        split_x = 104

        self.text(context, 330, 6, "双馈变流器调试界面", 15, bold=True, anchor="center")

        # ---- 电网 -------------------------------------------------------
        context.set_line_width(2)
        context.set_source_rgb(*self.LINE)
        for dx in (6, 14, 22):
            context.move_to(dx, 128)
            context.line_to(dx, 116)
        context.stroke()
        self.text(context, 14, 112, "电网", 10, bold=True, anchor="center")
        self.phase_bus(context, 26, 64, ys_mid)

        # ---- 框架断路器：电网进来的第一只断路器 -------------------------
        breaker = self.lamp_any(["框断状态位", "框断状态"], ("框断",))
        self.pole_switch(context, 64, ys_mid, bool(breaker), breaker=True)
        self.text(context, 58, 86, "框架断路器", 9, bold=True)
        self.lamp_dot(context, 62, 146, breaker, radius=3.5)
        self.text(context, 71, 150, "—" if breaker is None else ("闭合" if breaker else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 90, split_x, ys_mid)

        # ---- 母线分成两路 ------------------------------------------------
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((split_x, ys_mid[index]), (split_x, ys_up[index])), color)
            self.phase_line(context, ((split_x, ys_mid[index]), (split_x, ys_down[index])), color)
        self.phase_bus(context, split_x, 156, ys_up)
        self.phase_bus(context, split_x, 156, ys_down)

        # ---- 并网接触器 -> 定子 ------------------------------------------
        closed = self.lamp_any(["io_feedback", "StatorBrkOnFlag"], ("并网",))
        self.pole_switch(context, 156, ys_up, bool(closed))
        self.text(context, 154, 52, "并网接触器", 9, bold=True)
        self.lamp_dot(context, 190, 72, closed, radius=3.5)
        self.text(context, 198, 76, "—" if closed is None else ("闭合" if closed else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 182, 478, ys_up)
        # 定子绕组在发电机左上，三根相线从母线扇形汇入
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((478, ys_up[index]),
                                      (478, 104 + index * 5),
                                      (516 - index * 3, 104 + index * 5),
                                      (516 - index * 3, 98 - index * 3)), color)

        stator_u, stator_unit, _item = self.value("inu", ["mpr_ugqp_flt"], ("定子", "电压"))
        self.chip(context, 336, 30, 108, "定子电压", self.brief(stator_u), stator_unit, height=38)

        # ---- 主接触器 -> 网侧功率单元 ------------------------------------
        main = self.lamp_any(["主接触器状态位", "主接触器状态"], ("主接触器",))
        self.pole_switch(context, 156, ys_down, bool(main))
        self.text(context, 154, 178, "主接触器", 9, bold=True)
        self.lamp_dot(context, 190, 198, main, radius=3.5)
        self.text(context, 198, 202, "—" if main is None else ("闭合" if main else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 182, 226, ys_down)

        self.block(context, 226, 164, 104, 82, "网侧功率单元 AFE", "afe",
                   ["NPR_Fault_Word"], ("网侧", "故障"))
        self.block(context, 386, 164, 104, 82, "机侧功率单元 INU", "inu",
                   ["mpr_SystemFault"], ("机侧", "故障"))

        # ---- 直流母线：+ / − 两条母排和母线电容 --------------------------
        self.dc_bus(context, 338, 366, 172, 238)
        self.text(context, 352, 152, "直流母线", 9, bold=True, anchor="center")
        self.phase_line(context, ((330, 192), (338, 192)), self.PHASE[2], 2)
        self.phase_line(context, ((330, 216), (338, 216)), self.PHASE[2], 2)
        self.phase_line(context, ((366, 192), (386, 192)), self.PHASE[0], 2)
        self.phase_line(context, ((366, 216), (386, 216)), self.PHASE[0], 2)

        udc, udc_unit, _item = self.value("afe", ["npr_udc_sample"], ("母线", "电压"))
        self.chip(context, 330, 100, 112, "直流母线电压", self.brief(udc), udc_unit, height=38)

        # ---- 机侧功率单元 -> 滑环 -> 转子 --------------------------------
        self.phase_bus(context, 490, 504, ys_down)
        # 转子三根线从机侧单元下方绕到滑环，再进转子绕组
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((504, ys_down[index]),
                                      (504, 262 + index * 5),
                                      (612 + index * 5, 262 + index * 5),
                                      (612 + index * 5, 234 + index * 5),
                                      (592, 234 + index * 5),
                                      (592, 188),
                                      (562, 188),
                                      (534, 148 + index * 2)), color)

        # ---- 发电机 ------------------------------------------------------
        self.generator(context, 540, 118, 36)
        self.text(context, 522, 74, "定子", 8, color=self.MUTED, anchor="end")
        self.text(context, 522, 186, "转子", 8, color=self.MUTED, anchor="end")
        self.text(context, 604, 150, "滑环", 7, color=self.MUTED)
        speed, speed_unit, _item = self.value("inu", ["mpr_zhuansu"], ("转速",))
        self.chip(context, 548, 18, 84, "转速", self.brief(speed), speed_unit, height=38)

        # ---- 电网侧数值 --------------------------------------------------
        grid_u, grid_u_unit, _item = self.value("afe", ["npr_uglp_rms"], ("网侧", "电压"))
        power, power_unit, _item = self.value("inu", ["mpr_GridPower"], ("有功",))
        reactive, reactive_unit, _item = self.value("inu", ["mpr_GridRepower"], ("无功",))
        self.chip(context, 12, 122, 86, "电网电压", self.brief(grid_u), grid_u_unit, height=38)
        self.chip(context, 12, 168, 86, "有功功率", self.brief(power), power_unit, height=38)
        self.chip(context, 12, 214, 86, "无功功率", self.brief(reactive), reactive_unit, height=38)

        # ---- 两侧电流 ----------------------------------------------------
        afe_d, afe_d_unit, _item = self.value("afe", ["npr_ibdp_flt"], ("d轴",))
        afe_q, afe_q_unit, _item = self.value("afe", ["npr_ibqp_flt"], ("q轴",))
        inu_d, inu_d_unit, _item = self.value("inu", ["mpr_ibdp_flt"], ("d轴",))
        inu_q, inu_q_unit, _item = self.value("inu", ["mpr_ibqp_flt"], ("q轴",))
        self.chip(context, 226, 254, 48, "Id", self.brief(afe_d), afe_d_unit, height=36)
        self.chip(context, 282, 254, 48, "Iq", self.brief(afe_q), afe_q_unit, height=36)
        self.chip(context, 386, 254, 48, "Id", self.brief(inu_d), inu_d_unit, height=36)
        self.chip(context, 442, 254, 48, "Iq", self.brief(inu_q), inu_q_unit, height=36)

        # ---- 系统观测状态量 ----------------------------------------------
        self.card(context, 12, 316, 628, 178, "系统观测状态量", "每 0.7 秒刷新")
        sync = self.lamp_any(["tongbu_ok"], ("同步",))
        theta, theta_unit, _item = self.value("inu", ["mpr_errtheta"], ("相位差",))
        grid_state, _unit, _item = self.value("afe", ["npr_runstatus"], ("网侧", "状态"))
        machine_state, _unit, _item = self.value("inu", ["mpr_status"], ("机侧", "状态"))
        self.row(context, 28, 348, 274, "同步",
                 "—" if sync is None else ("已同步" if sync else "未同步"), lamp=sync)
        self.row(context, 28, 374, 274, "相位差", self.readout(theta, theta_unit))
        self.row(context, 28, 400, 274, "网侧状态", self.readout(grid_state))
        self.row(context, 28, 426, 274, "机侧状态", self.readout(machine_state))

        afe_hi, afe_unit, _item = self.value("afe", ["npr_temphigh"], ("网侧", "温度"))
        afe_lo, _unit, _item = self.value("afe", ["npr_templow"], ("网侧", "温度"))
        inu_hi, inu_unit, _item = self.value("inu", ["mpr_TempH"], ("机侧", "温度"))
        inu_lo, _unit, _item = self.value("inu", ["mpr_TempL"], ("机侧", "温度"))
        grid_f, grid_f_unit, _item = self.value("afe", ["npr_omegag"], ("网侧", "频率"))
        machine_f, machine_f_unit, _item = self.value("inu", ["mpr_omegag"], ("机侧", "频率"))
        self.row(context, 310, 348, 314, "网侧温度", self.pair(afe_hi, afe_lo, afe_unit))
        self.row(context, 310, 374, 314, "机侧温度", self.pair(inu_hi, inu_lo, inu_unit))
        self.row(context, 310, 400, 314, "网侧频率", self.readout(grid_f, grid_f_unit))
        self.row(context, 310, 426, 314, "机侧频率", self.readout(machine_f, machine_f_unit))
'''


def main():
    source = PATH.read_text(encoding="utf-8")
    start = source.index("    def scene(self, context):")
    end = source.index("class SchematicView(Gtk.ScrolledWindow):")
    PATH.write_text(source[:start] + SCENE + "\n\n" + source[end:], encoding="utf-8")
    print("patched", PATH)


if __name__ == "__main__":
    main()
