# ---------------------------------------------------------------- modern views
#
# The three windows below replace the first port's plain drawings:
#
#   DebugWindow       native panel drawn from the DEV definitions (default) or
#                     the original bitmap template, selectable per window;
#   WaveViewer        the recorder layout of the original scope window, shared
#                     by live capture, SCP files and FLT fault records;
#   FaultBrowser      the card's afe/fault and inu/fault folders over FTP with
#                     the fault names and remedies from the site manuals.

def make_swatch(color, size=12):
    area = Gtk.DrawingArea()
    area.set_size_request(size, size)
    area.set_valign(Gtk.Align.CENTER)

    def draw(widget, context):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        context.set_source_rgb(*color)
        context.arc(width / 2.0, height / 2.0, min(width, height) / 2.0 - 1, 0, 2 * math.pi)
        context.fill()
        return False

    area.connect("draw", draw)
    return area


class Led(Gtk.DrawingArea):
    """A small status lamp, drawn instead of using an image."""

    def __init__(self, size=12):
        Gtk.DrawingArea.__init__(self)
        self.set_size_request(size, size)
        self.set_valign(Gtk.Align.CENTER)
        self.active = False
        self.connect("draw", self._draw)

    def set_active(self, active):
        active = bool(active)
        if active != self.active:
            self.active = active
            self.queue_draw()

    def _draw(self, widget, context):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        radius = min(width, height) / 2.0 - 1.5
        context.arc(width / 2.0, height / 2.0, radius, 0, 2 * math.pi)
        if self.active:
            context.set_source_rgba(0.15, 0.75, 0.35, 0.25)
            context.arc(width / 2.0, height / 2.0, radius + 2.5, 0, 2 * math.pi)
            context.fill()
            context.set_source_rgb(0.16, 0.76, 0.36)
        else:
            context.set_source_rgb(0.80, 0.83, 0.87)
        context.arc(width / 2.0, height / 2.0, radius, 0, 2 * math.pi)
        context.fill()
        context.set_line_width(1)
        context.set_source_rgba(0.0, 0.0, 0.0, 0.18)
        context.arc(width / 2.0, height / 2.0, radius, 0, 2 * math.pi)
        context.stroke()
        return False


def card(title, subtitle=""):
    """A white rounded card with a small heading."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.get_style_context().add_class("card")
    box.set_border_width(12)
    head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    label = Gtk.Label(label=title, xalign=0)
    label.get_style_context().add_class("card-title")
    head.pack_start(label, False, False, 0)
    if subtitle:
        note = Gtk.Label(label=subtitle, xalign=0)
        note.get_style_context().add_class("hint")
        head.pack_start(note, False, False, 0)
    box.pack_start(head, False, False, 0)
    return box


def field_row(label, value, width=150):
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    name = Gtk.Label(label=label, xalign=0)
    name.set_size_request(width, -1)
    name.get_style_context().add_class("hint")
    text = Gtk.Label(label=value, xalign=0)
    text.set_selectable(True)
    row.pack_start(name, False, False, 0)
    row.pack_start(text, True, True, 0)
    return row, text


# ---------------------------------------------------------------- debug window

class DebugWindow(MdiChild):
    """Live debug screen: a drawn panel plus the original bitmap layout."""

    def __init__(self, app, gateway, description, layout_path):
        self.app = app
        self.gateway = gateway
        self.description = description
        self.layout_path = Path(layout_path)
        self.layout = load_debug(self.layout_path)
        self.image = None
        self.refresh_timer = None
        self.registrations = {}
        self.rows = []
        self.leds = []
        self.hints = {}
        self.device_titles = {}
        if self.layout.image and self.layout.image.is_file():
            try:
                self.image = GdkPixbuf.Pixbuf.new_from_file(str(self.layout.image))
            except GLib.Error:
                self.image = None
        self.schematic = SchematicView(self)
        self.panel = self.build_panel()
        stack = Gtk.Stack()
        stack.add_named(self.panel, "panel")
        stack.add_named(self.schematic, "schematic")
        stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack = stack

        title = "调试界面 : {}/{}".format(gateway, description)
        width = 1080 if self.image is None else min(self.image.get_width() + 30, 1180)
        height = 620 if self.image is None else min(self.image.get_height() + 80, 700)
        MdiChild.__init__(self, app.desktop, title, width, height)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.get_style_context().add_class("toolbar")
        self.view_buttons = []
        for label, name in (("面板视图", "panel"), ("电路图视图", "schematic")):
            button = Gtk.ToggleButton(label=label)
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.connect("toggled", self._switch_view, name)
            header.pack_start(button, False, False, 0)
            self.view_buttons.append((name, button))
        badge = Gtk.Label(label="只读")
        badge.get_style_context().add_class("pill")
        header.pack_end(badge, False, False, 6)
        self.clock = Gtk.Label(label="")
        self.clock.get_style_context().add_class("hint")
        header.pack_end(self.clock, False, False, 8)
        self.view_buttons[0][1].set_active(True)
        self.set_content(wrap_window(header, stack))

        self.refresh_timer = GLib.timeout_add(700, self.refresh)
        self.sync_sessions()

    # -- views -----------------------------------------------------------
    def _switch_view(self, button, name):
        if not button.get_active():
            return
        for other, widget in self.view_buttons:
            if other != name and widget.get_active():
                widget.set_active(False)
        self.stack.set_visible_child_name(name)
        if name == "schematic":
            self.schematic.queue_draw()

    def build_panel(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        outer.set_border_width(12)
        columns = {}
        order = []
        for item in self.layout.items:
            device = item["device"].lower()
            if device not in columns:
                columns[device] = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
                outer.pack_start(columns[device], True, True, 0)
                order.append(device)
        if len(order) == 1:
            outer.pack_start(Gtk.Box(), True, False, 0)
        for device in order:
            source = self.session_for(device)
            hint = self.description_for(device)
            box = card(hint, device)
            grid = Gtk.Grid(column_spacing=10, row_spacing=6)
            grid.set_hexpand(True)
            row = 0
            for item in self.layout.items:
                if item["device"].lower() != device:
                    continue
                kind = item["class"]
                if kind == "edit":
                    name, unit = self.label_for(device, item)
                    label = Gtk.Label(label=name, xalign=0)
                    label.set_ellipsize(Pango.EllipsizeMode.END)
                    label.set_tooltip_text(name)
                    value = Gtk.Label(label="—", xalign=1)
                    value.get_style_context().add_class("value")
                    value.set_size_request(96, -1)
                    suffix = Gtk.Label(label=unit, xalign=0)
                    suffix.get_style_context().add_class("hint")
                    grid.attach(label, 0, row, 1, 1)
                    grid.attach(value, 1, row, 1, 1)
                    grid.attach(suffix, 2, row, 1, 1)
                    self.rows.append((device, item, value))
                    row += 1
                elif kind == "lamp":
                    name, _unit = self.label_for(device, item)
                    led = Led()
                    label = Gtk.Label(label=name, xalign=0)
                    label.set_ellipsize(Pango.EllipsizeMode.END)
                    label.set_tooltip_text(name)
                    grid.attach(led, 0, row, 1, 1)
                    grid.attach(label, 1, row, 2, 1)
                    self.leds.append((device, item, led))
                    row += 1
            box.pack_start(grid, False, False, 0)
            columns[device].pack_start(box, False, False, 0)
            actions = [item for item in self.layout.items
                       if item["device"].lower() == device and item["class"] in ("button", "inputbutton")]
            if actions:
                buttons = card("手动操作", "只读版本不执行")
                flow = Gtk.FlowBox()
                flow.set_selection_mode(Gtk.SelectionMode.NONE)
                flow.set_max_children_per_line(3)
                flow.set_column_spacing(6)
                flow.set_row_spacing(6)
                for item in actions:
                    text = item.get("text") or item.get("name", "")
                    button = Gtk.Button(label=text)
                    button.set_sensitive(False)
                    button.set_tooltip_text("只读版本：不下发操作指令")
                    flow.add(button)
                buttons.pack_start(flow, False, False, 0)
                columns[device].pack_start(buttons, False, False, 0)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(outer)
        return scroller

    def description_for(self, device):
        titles = {"afe": "网侧 AFE", "inu": "机侧 INU"}
        return titles.get(device.split("_", 1)[0], device)

    def label_for(self, device, item):
        session = self.session_for(device)
        name = item.get("name", "")
        found = self._find_item(session, name)
        if found is not None:
            return (found.get("hint") or found.get("name") or name,
                    found.get("unit") or "")
        return (item.get("text") or name, "")

    @staticmethod
    def _find_item(session, name):
        if session is None:
            return None
        found = session.item_for(name)
        if found is not None:
            return found
        if name.lower().startswith("0x"):
            try:
                address = int(name, 16)
            except ValueError:
                return None
            for candidate in session.items:
                if candidate["address"] == address:
                    return candidate
        return None

    # -- data ------------------------------------------------------------
    def session_for(self, description):
        description = description.lower()
        session = self.app.sessions.get((self.gateway, description))
        if session is None:
            # the AFE and INU definitions of one gateway are shown together
            for device in self.app.devices:
                if device.gateway == self.gateway and device.description == description:
                    session = self.app.session_for(device)
                    break
        return session

    def sync_sessions(self):
        if self.removed:
            return False
        for description in sorted({item["device"].lower() for item in self.layout.items}):
            session = self.session_for(description)
            if session is None or description in self.registrations:
                continue
            key = "debug-{}".format(id(self))
            session.listen(key, lambda d=description: self.addresses_for(d),
                           lambda payload, error: self._values(payload, error))
            self.registrations[description] = (session, key)
        return True

    def addresses_for(self, description):
        session = self.session_for(description)
        if session is None:
            return ()
        result = []
        for item in self.layout.items:
            if item["class"] not in ("edit", "lamp") or item["device"].lower() != description:
                continue
            found = self._find_item(session, item["name"])
            if found is not None:
                result.append(found["address"])
        return result

    def _values(self, _payload, error):
        if self.removed:
            return
        self.refresh()
        if error:
            self.app.show_message(error)

    def refresh(self):
        if self.removed:
            return False
        for device, item, label in self.rows:
            session = self.session_for(device)
            found = self._find_item(session, item.get("name", ""))
            text = "—"
            if session is not None and found is not None:
                raw = session.values.get(found["address"])
                if raw is not None:
                    value = decode_value(raw, found, session.family)
                    if value is not None:
                        text = fmt_number(value * float(item.get("scale", 1) or 1))
            if label.get_text() != text:
                label.set_text(text)
                label.set_tooltip_text(text)
                size = 13 if len(text) <= 8 else 11 if len(text) <= 11 else 9
                label.set_markup('<span size="{}pt">{}</span>'.format(
                    size, GLib.markup_escape_text(text)))
        for device, item, led in self.leds:
            session = self.session_for(device)
            found = self._find_item(session, item.get("name", ""))
            on = False
            if session is not None and found is not None:
                raw = session.values.get(found["address"])
                if raw is not None:
                    on = bool(decode_value(raw, found, session.family))
            if item.get("reversed"):
                on = not on
            led.set_active(on)
        self.clock.set_text(time.strftime("%H:%M:%S"))
        if self.stack.get_visible_child_name() == "schematic":
            self.schematic.queue_draw()
        return True

    def close(self):
        if self.refresh_timer:
            GLib.source_remove(self.refresh_timer)
            self.refresh_timer = None
        for session, key in self.registrations.values():
            session.unlisten(key)
        self.registrations.clear()
        MdiChild.close(self)


class SchematicView(Gtk.ScrolledWindow):
    """The original bitmap template, with text fitted to each box."""

    def __init__(self, window):
        Gtk.ScrolledWindow.__init__(self)
        self.window = window
        self.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.canvas = Gtk.DrawingArea()
        image = window.image
        width = image.get_width() if image else 900
        height = image.get_height() if image else 520
        self.canvas.set_size_request(width, height)
        self.canvas.connect("draw", self.draw)
        self.stage = Gtk.Overlay()
        if image is not None:
            self.stage.add(Gtk.Image.new_from_pixbuf(image))
        self.stage.add_overlay(self.canvas)
        self.add(self.stage)

    def draw(self, widget, context):
        if self.window.image is None:
            context.set_source_rgb(0.94, 0.94, 0.94)
            context.rectangle(0, 0, widget.get_allocated_width(), widget.get_allocated_height())
            context.fill()
        for item in self.window.layout.items:
            self.draw_item(context, item)
        return False

    @staticmethod
    def fit_size(context, text, max_width, start=10.0, minimum=6.0):
        size = start
        while size > minimum:
            layout = PangoCairo.create_layout(context)
            layout.set_text(text, -1)
            layout.set_font_description(Pango.FontDescription("Sans {}".format(size)))
            if layout.get_pixel_size()[0] <= max_width:
                return size
            size -= 0.5
        return minimum

    def draw_item(self, context, item):
        left, top = item["left"], item["top"]
        width, height = item["width"], item["height"]
        kind = item["class"]
        session = self.window.session_for(item["device"].lower())
        found = self.window._find_item(session, item.get("name", ""))
        value = None
        if session is not None and found is not None:
            raw = session.values.get(found["address"])
            if raw is not None:
                value = decode_value(raw, found, session.family)
        if kind == "edit":
            context.set_source_rgb(1, 1, 1)
            self.round(context, left, top, width, height, 2)
            context.fill_preserve()
            context.set_source_rgb(0.55, 0.60, 0.66)
            context.set_line_width(1)
            context.stroke()
            text = "" if value is None else fmt_number(value * float(item.get("scale", 1) or 1))
            if text:
                size = self.fit_size(context, text, width - 5, 10.0, 6.0)
                context.save()
                context.rectangle(left + 1, top + 1, width - 2, height - 2)
                context.clip()
                context.set_source_rgb(0.05, 0.12, 0.22)
                draw_text(context, text, left + width - 3, top + height / 2.0, size, "right")
                context.restore()
        elif kind == "lamp":
            on = bool(value)
            if item.get("reversed"):
                on = not on
            context.set_source_rgb(0.30, 0.34, 0.38)
            self.round(context, left, top, width, height, 2)
            context.fill()
            if on:
                context.set_source_rgb(0.16, 0.78, 0.36)
            else:
                context.set_source_rgb(0.20, 0.23, 0.26)
            self.round(context, left + 1, top + 1, width - 2, height - 2, 2)
            context.fill()
        else:
            context.set_source_rgb(0.93, 0.95, 0.97)
            self.round(context, left, top, width, height, 3)
            context.fill_preserve()
            context.set_source_rgb(0.62, 0.68, 0.74)
            context.stroke()
            context.set_source_rgb(0.15, 0.20, 0.27)
            text = item.get("text", "")
            size = self.fit_size(context, text, width - 6, 10.0, 6.5)
            draw_text(context, text, left + width / 2.0, top + height / 2.0, size, "center")

    @staticmethod
    def round(context, x, y, width, height, radius):
        context.new_sub_path()
        context.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
        context.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
        context.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
        context.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
        context.close_path()


def wrap_window(header, content):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    box.pack_start(header, False, False, 0)
    box.pack_start(content, True, True, 0)
    return box


# ---------------------------------------------------------------- wave windows

class WaveViewer(MdiChild):
    """Recorder style window: plot at the left, channel list and ruler at right."""

    def __init__(self, app, title, wave, info=None, footer=None, width=1060, height=620):
        self.app = app
        self.wave = wave
        self.info = info or []
        self.info_values = {}
        self.plot = WavePlot()
        self.plot.set_data(wave)
        self.channel_lists = []
        self.ruler = {}
        self.drawing_button = None
        self.footer_text = footer
        MdiChild.__init__(self, app.desktop, title, width, height)
        self.set_content(self.build_body())
        self.plot.cursor_listeners.append(self.update_ruler)

    # -- layout ----------------------------------------------------------
    def build_body(self):
        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        left.pack_start(self.plot, True, True, 0)
        self.footer = Gtk.Label(xalign=0)
        self.footer.get_style_context().add_class("footer")
        self.footer.set_text(self.footer_text or self.default_footer())
        left.pack_start(self.footer, False, False, 0)
        body.pack_start(left, True, True, 0)
        body.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        panel.set_border_width(10)
        panel.set_size_request(258, -1)
        if self.info:
            block = card("记录", "录波文件")
            for label, value in self.info:
                row, text = field_row(label, value, 66)
                self.info_values[label] = text
                block.pack_start(row, False, False, 0)
            panel.pack_start(block, False, False, 0)
        panel.pack_start(self.channel_block("模拟通道", self.wave.analog()), False, False, 0)
        if self.wave.digital():
            panel.pack_start(self.channel_block("数字通道", self.wave.digital()), False, False, 0)
        panel.pack_start(self.ruler_block(), False, False, 0)
        options = card("显示", "")
        self.drawing_button = Gtk.CheckButton(label="绘图")
        self.drawing_button.set_active(True)
        self.drawing_button.connect("toggled", lambda b: self.plot.set_drawing(b.get_active()))
        options.pack_start(self.drawing_button, False, False, 0)
        axis = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        axis.pack_start(Gtk.Label(label="时间轴", xalign=0), False, False, 0)
        self.time_combo = Gtk.ComboBoxText()
        self.time_combo.append("point", "采样点")
        self.time_combo.append("ms", "时间 (ms)")
        self.time_combo.set_active(0)
        self.time_combo.connect("changed", self._time_changed)
        axis.pack_start(self.time_combo, True, True, 0)
        options.pack_start(axis, False, False, 0)
        panel.pack_start(options, False, False, 0)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add(panel)
        scroller.set_size_request(274, -1)
        body.pack_start(scroller, False, False, 0)
        return body

    def default_footer(self):
        count = len(self.wave.channels)
        return "{} 个项目　选中 1 个项目　　滚轮缩放 · 拖动平移 · 双击复位".format(count)

    def channel_block(self, title, channels):
        block = card(title, "{} 个".format(len(channels)))
        listing = Gtk.ListBox()
        listing.set_selection_mode(Gtk.SelectionMode.SINGLE)
        listing.get_style_context().add_class("channel-list")
        for index, channel in channels:
            row = Gtk.ListBoxRow()
            line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            line.set_border_width(3)
            check = Gtk.CheckButton()
            check.set_active(channel.visible)
            check.set_tooltip_text("显示此通道")
            check.connect("toggled", lambda widget, ch=channel: self._toggle(ch, widget))
            line.pack_start(check, False, False, 0)
            line.pack_start(make_swatch(channel.color), False, False, 0)
            name = Gtk.Label(label=channel.name, xalign=0)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            name.set_tooltip_text(channel.name)
            line.pack_start(name, True, True, 0)
            gain = Gtk.Label(label=self.gain_text(channel), xalign=1)
            gain.get_style_context().add_class("hint")
            line.pack_end(gain, False, False, 0)
            row.add(line)
            listing.add(row)
            row.channel_index = index
        listing.connect("row-selected", self._channel_selected)
        self.channel_lists.append(listing)
        block.pack_start(listing, False, False, 0)
        return block

    @staticmethod
    def gain_text(channel):
        if channel.digital:
            return ""
        return "{:g}/div".format(channel.division())

    def _toggle(self, channel, widget):
        channel.visible = widget.get_active()
        self.plot.queue_draw()

    def _channel_selected(self, _listing, row):
        if row is not None:
            self.plot.set_active(row.channel_index)

    def ruler_block(self):
        block = card("标尺", "游标读数")
        grid = Gtk.Grid(column_spacing=12, row_spacing=4)
        for index, key in enumerate(("X1", "Y1", "X2", "Y2", "ΔX", "ΔY")):
            label = Gtk.Label(label=key, xalign=0)
            label.get_style_context().add_class("hint")
            value = Gtk.Label(label="—", xalign=0)
            value.get_style_context().add_class("value")
            grid.attach(label, 0, index, 1, 1)
            grid.attach(value, 1, index, 1, 1)
            self.ruler[key] = value
        block.pack_start(grid, False, False, 0)
        return block

    def _time_changed(self, combo):
        self.plot.time_mode = combo.get_active_id() or "point"
        self.plot.queue_draw()

    # -- interaction -----------------------------------------------------
    def update_ruler(self):
        if not self.ruler:
            return
        total = max(self.wave.points - 1, 1)
        channel = self.plot.channel_at(self.plot.active)
        x1 = self.wave.trigger or 0
        x2 = self.plot.cursor if self.plot.cursor is not None else x1

        def sample(index):
            if channel is None or not channel.samples:
                return None
            index = max(0, min(len(channel.samples) - 1, index))
            return channel.samples[index]

        y1, y2 = sample(x1), sample(x2)
        self.ruler["X1"].set_text(str(x1))
        self.ruler["X2"].set_text(str(x2))
        self.ruler["Y1"].set_text(fmt_value(y1))
        self.ruler["Y2"].set_text(fmt_value(y2))
        self.ruler["ΔX"].set_text(str(abs(x2 - x1)))
        self.ruler["ΔY"].set_text(fmt_value(None if y1 is None or y2 is None else y2 - y1))
        self.footer.set_text(self.footer_text or "{} 个通道 · 游标 {}".format(len(self.wave.channels), x2))

    def close(self):
        self.plot.cursor_listeners = []
        MdiChild.close(self)


class ScopeWindow(WaveViewer):
    """Live capture of up to six device variables."""

    def __init__(self, app, gateway, description):
        self.app = app
        self.gateway = gateway
        self.description = description
        self.length = 600
        wave = WaveData("示波器 : {}/{}".format(gateway, description), [])
        WaveViewer.__init__(self, app, "示波器 : {}/{}".format(gateway, description), wave,
                            width=1000, height=580,
                            footer="示波器没有通道。在变量列表中双击变量即可添加。")
        self.registrations = {}

    def add_channel(self, session, item):
        if any(existing is item for _session, existing in getattr(self, "channels", [])):
            return
        if not hasattr(self, "channels"):
            self.channels = []
        if len(self.channels) >= 6:
            self.app.show_message("示波器最多显示 6 个通道。")
            return
        self.channels.append((session, item))
        channel = WaveChannel("{}/{}".format("网侧" if session.side == "afe" else "机侧", item["name"]),
                              [], CHANNEL_COLORS[len(self.wave.channels) % len(CHANNEL_COLORS)],
                              item.get("unit", ""))
        channel.address = item["address"]
        self.wave.channels.append(channel)
        self.plot.set_data(self.wave)
        self.rebuild_panel()
        self.footer_text = "{} 个通道　选中 1 个项目　滚轮缩放 · 拖动平移 · 双击复位".format(
            len(self.wave.channels))
        self.footer.set_text(self.footer_text)
        self.ensure(session)

    def rebuild_panel(self):
        # the viewer built its panel before any channel existed; rebuild it
        body = self.body.get_children()
        if not body:
            return
        old = self.body.get_children()[0]
        self.body.remove(old)
        self.channel_lists = []
        self.ruler = {}
        self.body.pack_start(self.build_body(), True, True, 0)
        self.body.show_all()

    def ensure(self, session):
        if id(session) in self.registrations:
            return
        key = "scope-{}".format(id(self))
        session.listen(key, lambda s=session: self.addresses_for(s),
                       lambda payload, error, s=session: self._values_for(s, payload, error))
        self.registrations[id(session)] = (session, key)

    def addresses_for(self, session):
        return [item["address"] for owner, item in self.channels if owner is session]

    def _values_for(self, session, payload, _error):
        if not payload or self.removed:
            return
        for owner, item in self.channels:
            if owner is not session:
                continue
            raw = payload.get(item["address"])
            if raw is None:
                continue
            value = decode_value(raw, item, session.family)
            if value is None:
                continue
            channel = None
            for candidate in self.wave.channels:
                if getattr(candidate, "address", None) == item["address"]:
                    channel = candidate
                    break
            if channel is None:
                continue
            channel.samples.append(value)
            if len(channel.samples) > self.length:
                del channel.samples[:len(channel.samples) - self.length]
        self.plot.queue_draw()
        self.update_ruler()

    def close(self):
        for session, key in getattr(self, "registrations", {}).values():
            session.unlisten(key)
        self.registrations.clear()
        WaveViewer.close(self)


class FaultWindow(WaveViewer):
    """One FLT record in the recorder layout, with its manual entry."""

    def __init__(self, app, path, fault, profile_key=None, browser=None, downloaded=False):
        self.app = app
        self.path = Path(path)
        self.fault = fault
        self.browser = browser
        self.profile_key = profile_key or self.guess_profile(fault.device)
        self.entry = self.lookup()
        wave = wave_from_fault(fault, title=self.path.name)
        title = "故障记录 : " + self.path.name
        info = [
            ("故障码", self.code_text()),
            ("采样长度", "{} 点".format(max((len(channel) for channel in fault.samples), default=0))),
            ("采样步骤", str(fault.sample_divider)),
            ("触发位置", str(fault.trigger_index)),
        ]
        WaveViewer.__init__(self, app, title, wave, info=info, width=1120, height=640)
        if self.entry:
            advice = card("故障说明", "{}".format(self.entry.get("manual", "")))
            name = Gtk.Label(xalign=0)
            name.set_markup('<b>{}</b>'.format(GLib.markup_escape_text(self.entry["name"])))
            name.set_line_wrap(True)
            advice.pack_start(name, False, False, 0)
            text = Gtk.Label(label=self.entry["advice"], xalign=0)
            text.set_line_wrap(True)
            text.set_max_width_chars(30)
            text.get_style_context().add_class("hint")
            advice.pack_start(text, False, False, 0)
            self.panel_extra = advice
            body = self.body.get_children()[0]
            panel = self._panel_box()
            if panel is not None:
                panel.pack_start(advice, False, False, 0)
                panel.show_all()
        self.update_ruler()

    def _panel_box(self):
        try:
            body = self.body.get_children()[0]
            scroller = body.get_children()[-1]
            return scroller.get_child()
        except (IndexError, AttributeError):
            return None

    def guess_profile(self, device):
        choices = profiles_for(device)
        if not choices:
            return None
        chosen = self.app.model_choice.get(device)
        if chosen:
            for profile in choices:
                if profile.key == chosen:
                    return profile.key
        return choices[0].key

    def lookup(self):
        if self.profile_key:
            entry = fault_codes.describe(self.profile_key, "inu" if self.fault.device.startswith("inu") else "afe",
                                         self.fault.code)
            if entry:
                return entry
        side = "inu" if self.fault.device.startswith("inu") else "afe"
        return fault_codes.describe_any(side, self.fault.code)

    def code_text(self):
        text = "0x{:04X}（{}）".format(self.fault.code, self.fault.code)
        if self.entry:
            text += " " + self.entry["name"]
        return text


class ScopeFileWindow(WaveViewer):
    """A saved SCP capture."""

    def __init__(self, app, path, scope):
        self.path = Path(path)
        self.scope = scope
        wave = wave_from_scope(scope)
        WaveViewer.__init__(self, app, "波形文件 : " + self.path.name, wave,
                            info=[("设备", scope.device), ("通道", str(len(scope.channels)))],
                            width=1000, height=600)
        self.update_ruler()


# ---------------------------------------------------------------- fault browser

class FaultBrowserWindow(MdiChild):
    """Card fault records over FTP: list, details, waveform."""

    def __init__(self, app, gateway, description=""):
        self.app = app
        self.host = gateway
        self.description = description or ""
        self.side = side_of(description) if description else "afe"
        self.records = []
        self.detail = None
        self.busy = False
        self.cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "observer-native" / "records"
        title = "故障记录 : {}".format(gateway)
        MdiChild.__init__(self, app.desktop, title, 1040, 560)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.get_style_context().add_class("toolbar")
        host = Gtk.Label(label=gateway)
        host.get_style_context().add_class("pill")
        toolbar.pack_start(host, False, False, 4)
        self.side_buttons = []
        group = None
        for side, label in (("afe", "网侧 AFE"), ("inu", "机侧 INU")):
            button = Gtk.RadioButton.new_with_label_from_widget(group, label)
            group = group or button
            button.set_tooltip_text("读取 {}/fault 目录".format(side))
            button.set_active(side == self.side)
            button.connect("toggled", self._side_changed, side)
            toolbar.pack_start(button, False, False, 0)
            self.side_buttons.append((side, button))
        refresh = Gtk.Button(label="刷新")
        refresh.connect("clicked", lambda _b: self.load())
        toolbar.pack_end(refresh, False, False, 2)
        settings = Gtk.Button(label="FTP 设置")
        settings.connect("clicked", lambda _b: self.configure())
        toolbar.pack_end(settings, False, False, 2)
        local = Gtk.Button(label="打开本地记录")
        local.connect("clicked", lambda _b: self.app.open_fault())
        toolbar.pack_end(local, False, False, 2)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_position(520)
        self.model = Gtk.ListStore(str, str, str, object)
        self.view = Gtk.TreeView(model=self.model)
        for index, (column, width) in enumerate((("时间", 150), ("故障码", 70), ("故障名称", 240))):
            renderer = Gtk.CellRendererText()
            column_widget = Gtk.TreeViewColumn(column, renderer, text=index)
            column_widget.set_min_width(width)
            self.view.append_column(column_widget)
        self.view.connect("row-activated", lambda *_: self.open_selected())
        self.view.get_selection().connect("changed", lambda _s: self.show_detail())
        scroller = Gtk.ScrolledWindow()
        scroller.add(self.view)
        paned.pack1(scroller, True, False)

        detail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        detail.set_border_width(10)
        self.detail_box = detail
        self.detail_labels = {}
        info = card("故障信息", "来自随机手册")
        for key in ("时间", "故障码", "故障名称", "手册"):
            row, value = field_row(key, "—", 66)
            self.detail_labels[key] = value
            info.pack_start(row, False, False, 0)
        detail.pack_start(info, False, False, 0)
        advice = card("处理建议", "")
        self.advice = Gtk.Label(label="选择左侧一条记录查看处理建议。", xalign=0)
        self.advice.set_line_wrap(True)
        self.advice.set_max_width_chars(34)
        self.advice.set_valign(Gtk.Align.START)
        self.advice.get_style_context().add_class("hint")
        advice.pack_start(self.advice, False, False, 0)
        detail.pack_start(advice, True, True, 0)
        self.open_button = Gtk.Button(label="查看波形")
        self.open_button.set_sensitive(False)
        self.open_button.connect("clicked", lambda _b: self.open_selected())
        detail.pack_end(self.open_button, False, False, 0)
        paned.pack2(detail, False, False)
        self.paned = paned

        self.status = Gtk.Label(label="准备读取 {}".format(gateway), xalign=0)
        self.status.get_style_context().add_class("footer")
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content.pack_start(toolbar, False, False, 0)
        content.pack_start(paned, True, True, 0)
        content.pack_start(self.status, False, False, 0)
        self.set_content(content)
        GLib.timeout_add(200, lambda: self.load() or False)

    # -- listing ---------------------------------------------------------
    def configure(self):
        dialog = FtpSettingsDialog(self.get_toplevel(), self.host)
        if dialog.run() == Gtk.ResponseType.OK:
            dialog.save()
            self.load()
        dialog.destroy()

    def _side_changed(self, button, side):
        if not button.get_active() or side == self.side:
            return
        self.side = side
        self.model.clear()
        self.load()

    def load(self):
        if self.busy:
            return
        self.busy = True
        self.status.set_text("正在连接 {} …".format(self.host))
        side = self.side
        settings = ftp_settings(self.host)

        def work():
            records, error = [], None
            client = FaultClient(self.host, **settings)
            try:
                records = client.list_faults(side)
            except (FaultError, OSError) as exc:
                error = str(exc)
            finally:
                client.close()
            GLib.idle_add(self._loaded, side, records, error)

        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, side, records, error):
        self.busy = False
        if self.removed or side != self.side:
            return False
        self.model.clear()
        self.records = records
        for record in records:
            entry = self.entry_for(record)
            self.model.append([record.when.strftime("%Y-%m-%d %H:%M:%S"),
                               "0x{:04X}".format(record.code),
                               entry["name"] if entry else "手册未收录",
                               record])
        if error:
            self.status.set_text(error)
            self.app.show_message(error)
        elif records:
            self.status.set_text("{} 条记录 · {}".format(len(records), self.side))
            self.view.get_selection().select_path(Gtk.TreePath.new_from_string("0"))
        else:
            self.status.set_text("{} 目录中没有故障记录。".format(self.side))
        return False

    # -- details ---------------------------------------------------------
    def profile_key(self):
        choices = profiles_for(self.description) if self.description else []
        if not choices:
            return None
        chosen = self.app.model_choice.get(self.description)
        for profile in choices:
            if profile.key == chosen:
                return profile.key
        return choices[0].key

    def entry_for(self, record):
        key = self.profile_key()
        if key:
            entry = fault_codes.describe(key, record.side, record.code)
            if entry:
                return entry
        return fault_codes.describe_any(record.side, record.code)

    def selected_record(self):
        model, row = self.view.get_selection().get_selected()
        if row is None:
            return None
        return model[row][3]

    def show_detail(self):
        record = self.selected_record()
        self.open_button.set_sensitive(record is not None)
        if record is None:
            return
        entry = self.entry_for(record)
        self.detail_labels["时间"].set_text(record.when.strftime("%Y-%m-%d %H:%M:%S"))
        self.detail_labels["故障码"].set_text("0x{:04X}（{}）".format(record.code, record.code))
        self.detail_labels["故障名称"].set_text(entry["name"] if entry else "手册未收录")
        manual = fault_codes.manual_info(entry["manual"]) if entry else {}
        self.detail_labels["手册"].set_text(manual.get("title", "—"))
        self.advice.set_text(entry["advice"] if entry else "三份故障排查手册中没有此故障码，请记录文件编号后联系厂家。")

    # -- waveform --------------------------------------------------------
    def definition(self):
        session = self.app.sessions.get((self.host, self.description))
        if session is not None:
            return session.definition
        choices = profiles_for(self.description) if self.description else list(PROFILES)
        profile = None
        chosen = self.app.model_choice.get(self.description) if self.description else None
        for candidate in choices:
            if candidate.key == chosen:
                profile = candidate
        profile = profile or (choices[0] if choices else PROFILES[0])
        try:
            return load_device(device_file(self.app.root, profile, self.side))
        except (OSError, ValueError, KeyError):
            return None

    def open_selected(self):
        record = self.selected_record()
        if record is None or self.busy:
            return
        self.busy = True
        self.status.set_text("正在下载 {} …".format(record.name))
        record = record._replace(side=self.side)
        settings = ftp_settings(self.host)
        folder = self.cache / self.host / self.side
        definition = self.definition()
        profile_key = self.profile_key()

        def work():
            error, path, fault = None, None, None
            client = FaultClient(self.host, **settings)
            try:
                path = client.download(record, folder)
                fault = load_fault(path, definition)
            except (FaultError, OSError, ValueError) as exc:
                error = str(exc)
            finally:
                client.close()
            GLib.idle_add(self._opened, record, path, fault, error, profile_key)

        threading.Thread(target=work, daemon=True).start()

    def _opened(self, record, path, fault, error, profile_key):
        self.busy = False
        if self.removed:
            return False
        if error or fault is None:
            self.status.set_text(error or "波形读取失败")
            self.app.show_message(error or "波形读取失败")
            return False
        self.status.set_text("已打开 {}".format(record.name))
        window = FaultWindow(self.app, path, fault, profile_key=profile_key, browser=self, downloaded=True)
        window.device_key = (self.host, self.description)
        self.app.desktop.add_child(window)
        return False

    def close(self):
        MdiChild.close(self)


class FtpSettingsDialog(Gtk.Dialog):
    """User name, password and port of the card's FTP server."""

    def __init__(self, parent, host):
        Gtk.Dialog.__init__(self, title="FTP 设置 · {}".format(host), parent=parent)
        self.host = host
        self.add_buttons("取消", Gtk.ResponseType.CANCEL, "保存", Gtk.ResponseType.OK)
        self.set_default_size(400, 200)
        current = ftp_settings(host)
        box = self.get_content_area()
        box.set_border_width(12)
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.user = Gtk.Entry()
        self.user.set_text(str(current.get("user", "anonymous")))
        self.password = Gtk.Entry()
        self.password.set_visibility(False)
        self.password.set_text(str(current.get("password", "")))
        self.port = Gtk.Entry()
        self.port.set_text(str(current.get("port", 21)))
        for row, (label, widget) in enumerate((("用户名", self.user),
                                               ("密码", self.password),
                                               ("端口", self.port))):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)
        hint = Gtk.Label(label="存储卡通常允许匿名只读访问；设置保存在本机，仅当前用户可读。",
                         xalign=0)
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        box.pack_start(grid, False, False, 0)
        box.pack_start(hint, False, False, 8)
        self.show_all()

    def save(self):
        try:
            port = int(self.port.get_text() or 21)
        except ValueError:
            port = 21
        remember_ftp(self.host, self.user.get_text().strip() or "anonymous",
                     self.password.get_text(), port)
