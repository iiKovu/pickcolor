# pickcolor

Color picker for Hyprland and X11, with a zoom lens that follows the cursor.

Click copies the hex and shows a notification with the color. Esc or right click cancels.

## Install

You need Python 3, GTK 3 with PyGObject and pycairo, and `notify-send`, plus:

- Hyprland: `grim` and `wl-clipboard`
- X11: `maim`, `xclip` and a compositor (the window is transparent)

On Arch with Hyprland:

```sh
sudo pacman -S --needed python-gobject python-cairo gtk3 libnotify grim wl-clipboard
git clone https://github.com/iiKovu/pickcolor.git
./pickcolor/pickcolor.py
```

On Hyprland it also needs this rule. I use the Lua config, and `pickcolor` places its windows with Lua
dispatchers, so it won't work with the old `hyprland.conf`:

```lua
hl.window_rule({
    name  = "pickcolor",
    match = { class = "^pickcolor$" },
    float = true,
    pin   = true,
    border_size = 0,
    rounding    = 0,
    no_blur     = true,
    no_shadow   = true,
    no_dim      = true,
})
```

Other Wayland compositors aren't supported. I don't use X11 anymore, so that side isn't tested lately.

## License

GPL-2.0-or-later.
