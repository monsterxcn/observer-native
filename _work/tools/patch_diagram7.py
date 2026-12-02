#!/usr/bin/env python3
"""Polish the diagram tags and block titles (one-off patch)."""

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent.parent / "observer_ui.py"

REPLACEMENTS = [
    ('''        self.text(context, 14, 112, "电网", 10, bold=True, anchor="center")''',
     '''        self.text(context, 14, 96, "电网", 10, bold=True, anchor="center")'''),

    ('''        self.text(context, 58, 86, "框架断路器", 9, bold=True)
        self.lamp_dot(context, 62, 146, breaker, radius=3.5)
        self.text(context, 71, 150, "—" if breaker is None else ("闭合" if breaker else "断开"),
                  8, color=self.MUTED)''',
     '''        self.text(context, 52, 78, "框架断路器", 9, bold=True)
        self.lamp_dot(context, 112, 86, breaker, radius=3.5)
        self.text(context, 120, 82, "—" if breaker is None else ("闭合" if breaker else "断开"),
                  8, color=self.MUTED)'''),

    ('''        self.text(context, 154, 52, "并网接触器", 9, bold=True)
        self.lamp_dot(context, 190, 72, closed, radius=3.5)
        self.text(context, 198, 76, "—" if closed is None else ("闭合" if closed else "断开"),
                  8, color=self.MUTED)''',
     '''        self.text(context, 154, 46, "并网接触器", 9, bold=True)
        self.lamp_dot(context, 190, 60, closed, radius=3.5)
        self.text(context, 198, 56, "—" if closed is None else ("闭合" if closed else "断开"),
                  8, color=self.MUTED)'''),

    ('''        self.text(context, 154, 178, "主接触器", 9, bold=True)
        self.lamp_dot(context, 190, 198, main, radius=3.5)
        self.text(context, 198, 202, "—" if main is None else ("闭合" if main else "断开"),
                  8, color=self.MUTED)''',
     '''        self.text(context, 154, 176, "主接触器", 9, bold=True)
        self.lamp_dot(context, 190, 190, main, radius=3.5)
        self.text(context, 198, 186, "—" if main is None else ("闭合" if main else "断开"),
                  8, color=self.MUTED)'''),

    ('''        self.text(context, 522, 74, "定子", 8, color=self.MUTED, anchor="end")
        self.text(context, 522, 186, "转子", 8, color=self.MUTED, anchor="end")
        self.text(context, 604, 150, "滑环", 7, color=self.MUTED)''',
     '''        self.text(context, 520, 72, "定子", 8, color=self.MUTED, anchor="end")
        self.text(context, 584, 160, "转子", 8, color=self.MUTED)
        self.text(context, 612, 144, "滑环", 7, color=self.MUTED)'''),

    ('''        self.chip(context, 12, 122, 86, "电网电压", self.brief(grid_u), grid_u_unit, height=38)
        self.chip(context, 12, 168, 86, "有功功率", self.brief(power), power_unit, height=38)
        self.chip(context, 12, 214, 86, "无功功率", self.brief(reactive), reactive_unit, height=38)''',
     '''        self.chip(context, 10, 136, 96, "电网电压", self.brief(grid_u), grid_u_unit, height=38)
        self.chip(context, 10, 180, 96, "有功", self.brief(power), power_unit, height=38)
        self.chip(context, 10, 224, 96, "无功", self.brief(reactive), reactive_unit, height=38)'''),

    ('''        self.text(context, x + 12, y + 9, title, 10, bold=True, color=(0.31, 0.37, 0.45))''',
     '''        size = self.fit_size(context, title, 10, width - 22, bold=True)
        self.text(context, x + 11, y + 9, title, size, bold=True, color=(0.31, 0.37, 0.45))'''),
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
