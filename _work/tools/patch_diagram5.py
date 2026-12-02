#!/usr/bin/env python3
"""Fix tag collisions in the diagram stage (one-off patch)."""

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent.parent / "observer_ui.py"

REPLACEMENTS = [
    ('''        ys_mid = (126, 136, 146)        # 电网进线
        ys_down = (198, 208, 218)       # 主接触器支路 (转子)
        split_x = 158''',
     '''        ys_mid = (112, 122, 132)        # 电网进线
        ys_down = (198, 208, 218)       # 主接触器支路 (转子)
        split_x = 104'''),

    ('''        for dx in (14, 22, 30):
            context.move_to(dx, 142)
            context.line_to(dx, 130)
        context.stroke()
        self.text(context, 22, 150, "电网", 10, bold=True, anchor="center")
        self.phase_bus(context, 34, 62, ys_mid)''',
     '''        for dx in (6, 14, 22):
            context.move_to(dx, 128)
            context.line_to(dx, 116)
        context.stroke()
        self.text(context, 14, 112, "电网", 10, bold=True, anchor="center")
        self.phase_bus(context, 26, 64, ys_mid)'''),

    ('''        self.pole_switch(context, 110, ys_mid, bool(breaker), breaker=True)
        self.text(context, 102, 96, "框架断路器", 9, bold=True)
        self.lamp_dot(context, 106, 160, breaker, radius=3.5)
        self.text(context, 115, 164, "—" if breaker is None else ("闭合" if breaker else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 136, split_x, ys_mid)''',
     '''        self.pole_switch(context, 64, ys_mid, bool(breaker), breaker=True)
        self.text(context, 58, 86, "框架断路器", 9, bold=True)
        self.lamp_dot(context, 62, 146, breaker, radius=3.5)
        self.text(context, 71, 150, "—" if breaker is None else ("闭合" if breaker else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 90, split_x, ys_mid)'''),

    ('''        self.phase_bus(context, split_x, 200, ys_up)
        self.phase_bus(context, split_x, 200, ys_down)''',
     '''        self.phase_bus(context, split_x, 156, ys_up)
        self.phase_bus(context, split_x, 156, ys_down)'''),

    ('''        self.pole_switch(context, 200, ys_up, bool(closed))
        self.text(context, 198, 52, "并网接触器", 9, bold=True)
        self.lamp_dot(context, 234, 72, closed, radius=3.5)
        self.text(context, 242, 76, "—" if closed is None else ("闭合" if closed else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 226, 470, ys_up)
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((470 + index * 6, ys_up[index]),
                                      (470 + index * 6, 108 + index * 6),
                                      (498, 108 + index * 6)), color)

        stator_u, stator_unit, _item = self.value("inu", ["mpr_ugqp_flt"], ("定子", "电压"))
        self.chip(context, 330, 34, 104, "定子电压", self.brief(stator_u), stator_unit, height=38)''',
     '''        self.pole_switch(context, 156, ys_up, bool(closed))
        self.text(context, 154, 52, "并网接触器", 9, bold=True)
        self.lamp_dot(context, 190, 72, closed, radius=3.5)
        self.text(context, 198, 76, "—" if closed is None else ("闭合" if closed else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 182, 478, ys_up)
        # the stator winding sits at the upper left of the machine
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((478, ys_up[index]),
                                      (478, 104 + index * 5),
                                      (518 - index * 3, 104 + index * 5),
                                      (518 - index * 3, 96 - index * 3)), color)

        stator_u, stator_unit, _item = self.value("inu", ["mpr_ugqp_flt"], ("定子", "电压"))
        self.chip(context, 336, 30, 108, "定子电压", self.brief(stator_u), stator_unit, height=38)'''),

    ('''        self.pole_switch(context, 200, ys_down, bool(main))
        self.text(context, 198, 178, "主接触器", 9, bold=True)
        self.lamp_dot(context, 234, 198, main, radius=3.5)
        self.text(context, 242, 202, "—" if main is None else ("闭合" if main else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 226, 254, ys_down)

        self.block(context, 254, 164, 96, 82, "网侧功率单元 AFE", "afe",
                   ["NPR_Fault_Word"], ("网侧", "故障"))
        self.block(context, 396, 164, 96, 82, "机侧功率单元 INU", "inu",
                   ["mpr_SystemFault"], ("机侧", "故障"))''',
     '''        self.pole_switch(context, 156, ys_down, bool(main))
        self.text(context, 154, 178, "主接触器", 9, bold=True)
        self.lamp_dot(context, 190, 198, main, radius=3.5)
        self.text(context, 198, 202, "—" if main is None else ("闭合" if main else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 182, 226, ys_down)

        self.block(context, 226, 164, 104, 82, "网侧功率单元 AFE", "afe",
                   ["NPR_Fault_Word"], ("网侧", "故障"))
        self.block(context, 386, 164, 104, 82, "机侧功率单元 INU", "inu",
                   ["mpr_SystemFault"], ("机侧", "故障"))'''),

    ('''        self.dc_bus(context, 362, 390, 172, 238)
        self.text(context, 376, 152, "直流母线", 9, bold=True, anchor="center")
        self.phase_line(context, ((350, 192), (362, 192)), self.PHASE[2], 2)
        self.phase_line(context, ((350, 216), (362, 216)), self.PHASE[2], 2)
        self.phase_line(context, ((390, 192), (396, 192)), self.PHASE[0], 2)
        self.phase_line(context, ((390, 216), (396, 216)), self.PHASE[0], 2)

        udc, udc_unit, _item = self.value("afe", ["npr_udc_sample"], ("母线", "电压"))
        self.chip(context, 340, 110, 112, "直流母线电压", self.brief(udc), udc_unit, height=38)''',
     '''        self.dc_bus(context, 338, 366, 172, 238)
        self.text(context, 352, 152, "直流母线", 9, bold=True, anchor="center")
        self.phase_line(context, ((330, 192), (338, 192)), self.PHASE[2], 2)
        self.phase_line(context, ((330, 216), (338, 216)), self.PHASE[2], 2)
        self.phase_line(context, ((366, 192), (386, 192)), self.PHASE[0], 2)
        self.phase_line(context, ((366, 216), (386, 216)), self.PHASE[0], 2)

        udc, udc_unit, _item = self.value("afe", ["npr_udc_sample"], ("母线", "电压"))
        self.chip(context, 330, 100, 112, "直流母线电压", self.brief(udc), udc_unit, height=38)'''),

    ('''        self.phase_bus(context, 492, 510, ys_down)
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((510 + index * 5, ys_down[index]),
                                      (510 + index * 5, 268 + index * 5),
                                      (626 + index * 5, 268 + index * 5),
                                      (626 + index * 5, 232 + index * 5),
                                      (592, 232 + index * 5),
                                      (592, 190)), color)''',
     '''        self.phase_bus(context, 490, 504, ys_down)
        # the rotor winding is fed from the lower left, through the slip rings
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((504, ys_down[index]),
                                      (504, 262 + index * 5),
                                      (612 + index * 5, 262 + index * 5),
                                      (612 + index * 5, 234 + index * 5),
                                      (592, 234 + index * 5),
                                      (592, 188),
                                      (562, 188),
                                      (534, 150 + index * 2)), color)'''),

    ('''        self.generator(context, 540, 118, 36)
        self.text(context, 540, 70, "定子", 8, color=self.MUTED, anchor="center")
        self.text(context, 530, 210, "转子", 8, color=self.MUTED, anchor="center")''',
     '''        self.generator(context, 540, 118, 36)
        self.text(context, 524, 74, "定子", 8, color=self.MUTED, anchor="end")
        self.text(context, 524, 186, "转子", 8, color=self.MUTED, anchor="end")'''),

    ('''        self.chip(context, 254, 254, 46, "Id", self.brief(afe_d), afe_d_unit, height=36)
        self.chip(context, 304, 254, 46, "Iq", self.brief(afe_q), afe_q_unit, height=36)
        self.chip(context, 396, 254, 46, "Id", self.brief(inu_d), inu_d_unit, height=36)
        self.chip(context, 446, 254, 46, "Iq", self.brief(inu_q), inu_q_unit, height=36)''',
     '''        self.chip(context, 226, 254, 48, "Id", self.brief(afe_d), afe_d_unit, height=36)
        self.chip(context, 282, 254, 48, "Iq", self.brief(afe_q), afe_q_unit, height=36)
        self.chip(context, 386, 254, 48, "Id", self.brief(inu_d), inu_d_unit, height=36)
        self.chip(context, 442, 254, 48, "Iq", self.brief(inu_q), inu_q_unit, height=36)'''),

    ('''        self.text(context, 330, 6, "双馈变流器调试界面", 15, bold=True, anchor="center")
        self.text(context, 330, 26, "网侧功率单元 AFE  ·  机侧功率单元 INU", 9,
                  color=self.MUTED, anchor="center")''',
     '''        self.text(context, 330, 6, "双馈变流器调试界面", 15, bold=True, anchor="center")'''),
]


def main():
    source = PATH.read_text(encoding="utf-8")
    for old, new in REPLACEMENTS:
        if old not in source:
            raise SystemExit("missing: " + old.strip().splitlines()[0])
        source = source.replace(old, new, 1)
    PATH.write_text(source, encoding="utf-8")
    print("patched", PATH)


if __name__ == "__main__":
    main()
