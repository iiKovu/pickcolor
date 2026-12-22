#!/usr/bin/env python3
# Color picker for X11 and Wayland, with a zoom lens.
# A transparent window per monitor (a floating window Hyprland places over each monitor, or an
# override-redirect popup on X11) tracks the cursor; the area around it is captured live (grim / maim) into the lens.
# Click copies the hex to the clipboard (wl-copy / xclip) and sends a notification with a
# swatch. Esc or right click cancels.
import json
import os
import subprocess
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

WAYLAND = bool(os.environ.get("WAYLAND_DISPLAY"))
GLib.set_prgname("pickcolor")  # Wayland app id, matched by the window rule in hyprland.lua

GRID = 15  # pixels shown across the lens (odd, so there's a center)
HALF = GRID // 2
CELL = 10  # on-screen size of each zoomed pixel
LENS = GRID * CELL
LABEL = 28
OFFSET = 24  # lens distance from the cursor; keeps the lens out of its own capture
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.local/cache")), "pickcolor")


def hyprland_monitors():
    """(name, logical geometry) of each Hyprland monitor."""
    out = subprocess.run(["hyprctl", "-j", "monitors"], check=True, capture_output=True).stdout
    monitors = []
    for m in json.loads(out):
        w, h = m["width"], m["height"]
        if m["transform"] % 2:  # rotated 90/270
            w, h = h, w
        g = Gdk.Rectangle()
        g.x, g.y = m["x"], m["y"]
        g.width, g.height = round(w / m["scale"]), round(h / m["scale"])
        monitors.append((m["name"], g))
    return monitors


def place(name, geom):
    window = f'"title:^pickcolor {name}$"'
    for call in (f"hl.dsp.window.resize({{ window = {window}, x = {geom.width}, y = {geom.height} }})",
                 f"hl.dsp.window.move({{ window = {window}, x = {geom.x}, y = {geom.y} }})"):
        subprocess.run(["hyprctl", "dispatch", call], capture_output=True)


def capture(x, y, w, h):
    """Pixbuf of a layout-coordinate area of the live screen."""
    if WAYLAND:
        cmd = ["grim", "-g", f"{x},{y} {w}x{h}", "-t", "ppm", "-"]
    else:
        cmd = ["maim", "-g", f"{w}x{h}+{x}+{y}", "-f", "png"]
    data = subprocess.run(cmd, check=True, capture_output=True).stdout
    loader = GdkPixbuf.PixbufLoader()
    loader.write(data)
    loader.close()
    return loader.get_pixbuf()


class Picker:
    def __init__(self):
        if WAYLAND:
            monitors = hyprland_monitors()
        else:
            display = Gdk.Display.get_default()
            monitors = [(None, display.get_monitor(i).get_geometry()) for i in range(display.get_n_monitors())]
        self.geoms = [g for _, g in monitors]
        self.cursor = None  # (x, y) in layout coords
        self.captured = None  # cursor position the grid belongs to
        self.grid = {}  # (col, row) -> (r, g, b)
        self.areas = [self.window(name, g) for name, g in monitors]
        GLib.timeout_add(16, self.refresh)

    def window(self, name, geom):
        if WAYLAND:
            # Clients can't place themselves on Wayland: the window rule floats/pins it,
            # then Hyprland moves it over its monitor (it's transparent, so the jump isn't seen)
            win = Gtk.Window(title=f"pickcolor {name}")
            win.set_decorated(False)
            win.set_default_size(geom.width, geom.height)
            win.connect("map-event", lambda *_: place(name, geom))
        else:
            win = Gtk.Window(type=Gtk.WindowType.POPUP)
            win.move(geom.x, geom.y)
            win.set_default_size(geom.width, geom.height)
        # Transparent, so the screen stays live underneath
        visual = win.get_screen().get_rgba_visual()
        if visual:
            win.set_visual(visual)
        win.set_app_paintable(True)

        area = Gtk.DrawingArea()
        area.geom = geom
        area.set_size_request(geom.width, geom.height)
        area.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.BUTTON_PRESS_MASK)
        area.connect("draw", self.draw)
        area.connect("motion-notify-event", self.motion)
        area.connect("button-press-event", self.click)
        win.connect("key-press-event", self.key)
        win.add(area)
        win.show_all()

        win.get_window().set_cursor(Gdk.Cursor.new_from_name(win.get_display(), "crosshair"))
        if not WAYLAND:  # popups get no keyboard by themselves
            seat = win.get_display().get_default_seat()
            seat.grab(win.get_window(), Gdk.SeatCapabilities.ALL, True, None, None, None)
        return area

    def monitor_of(self, x, y):
        for g in self.geoms:
            if g.x <= x < g.x + g.width and g.y <= y < g.y + g.height:
                return g
        return None

    def refresh(self):
        """Re-capture the area around the cursor (~60 times a second at most)."""
        if self.cursor and self.cursor != self.captured:
            cx, cy = self.cursor
            g = self.monitor_of(cx, cy)
            if g:
                # Clamp to the monitor; pixels outside stay black
                x0, y0 = max(cx - HALF, g.x), max(cy - HALF, g.y)
                x1, y1 = min(cx + HALF + 1, g.x + g.width), min(cy + HALF + 1, g.y + g.height)
                try:
                    pb = capture(x0, y0, x1 - x0, y1 - y0)
                except subprocess.CalledProcessError:
                    return True
                px, stride, n = pb.get_pixels(), pb.get_rowstride(), pb.get_n_channels()
                self.grid = {}
                for row in range(min(pb.get_height(), y1 - y0)):
                    for col in range(min(pb.get_width(), x1 - x0)):
                        i = row * stride + col * n
                        self.grid[(x0 + col - cx + HALF, y0 + row - cy + HALF)] = tuple(px[i:i + 3])
                self.captured = (cx, cy)
                for a in self.areas:
                    a.queue_draw()
        return True

    def draw(self, area, cr):
        cr.set_operator(0)  # CLEAR: fully transparent window
        cr.paint()
        cr.set_operator(2)  # OVER
        if not self.captured:
            return
        g = area.geom
        cx, cy = self.captured
        if not (g.x <= cx < g.x + g.width and g.y <= cy < g.y + g.height):
            return
        lx, ly = cx - g.x + OFFSET, cy - g.y + OFFSET
        # Keep the lens on this monitor
        if lx + LENS > g.width:
            lx = cx - g.x - OFFSET - LENS
        if ly + LENS + LABEL > g.height:
            ly = cy - g.y - OFFSET - LENS - LABEL

        for row in range(GRID):
            for col in range(GRID):
                rgb = self.grid.get((col, row), (0, 0, 0))
                cr.set_source_rgb(*(c / 255 for c in rgb))
                cr.rectangle(lx + col * CELL, ly + row * CELL, CELL, CELL)
                cr.fill()
        # Center pixel outline and lens border
        cr.set_line_width(1)
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(lx + HALF * CELL + 0.5, ly + HALF * CELL + 0.5, CELL - 1, CELL - 1)
        cr.stroke()
        cr.set_line_width(2)
        cr.set_source_rgb(0, 0, 0)
        cr.rectangle(lx, ly, LENS, LENS)
        cr.stroke()

        # Hex label under the lens
        rgb = self.grid.get((HALF, HALF))
        if rgb:
            cr.set_source_rgb(0.1, 0.1, 0.1)
            cr.rectangle(lx, ly + LENS, LENS, LABEL)
            cr.fill()
            cr.set_source_rgb(*(c / 255 for c in rgb))
            cr.rectangle(lx + 6, ly + LENS + 6, 16, 16)
            cr.fill()
            cr.set_source_rgb(0.92, 0.92, 0.92)
            cr.select_font_face("Iosevka", 0, 1)
            cr.set_font_size(15)
            cr.move_to(lx + 30, ly + LENS + 19)
            cr.show_text("#%02X%02X%02X" % rgb)

    def motion(self, area, event):
        self.cursor = (int(area.geom.x + event.x), int(area.geom.y + event.y))

    def click(self, area, event):
        if event.button == 1:
            x, y = int(area.geom.x + event.x), int(area.geom.y + event.y)
            try:
                pb = capture(x, y, 1, 1)
                rgb = tuple(pb.get_pixels()[:3])
            except subprocess.CalledProcessError:
                rgb = None
            if rgb:
                self.done("#%02X%02X%02X" % rgb)
        Gtk.main_quit()

    def key(self, win, event):
        if event.keyval == Gdk.KEY_Escape:
            Gtk.main_quit()

    def done(self, hexs):
        copy = ["wl-copy"] if WAYLAND else ["xclip", "-selection", "clipboard"]
        subprocess.run(copy, input=hexs.encode(), check=False)
        os.makedirs(CACHE, exist_ok=True)
        swatch = os.path.join(CACHE, "swatch.png")
        pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 64, 64)
        pb.fill(int(hexs[1:], 16) << 8 | 0xFF)
        pb.savev(swatch, "png", [], [])
        subprocess.Popen(["notify-send", "-a", "Color Picker", "-i", swatch,
                          "-h", "string:image-path:" + swatch, "Color copied", hexs])


def main():
    Picker()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
