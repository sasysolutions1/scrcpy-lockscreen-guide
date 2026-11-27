# scrcpy lock-screen guide

When you control an Android phone with [scrcpy](https://github.com/Genymobile/scrcpy), its lock screen shows up
**black**: Android marks the PIN pad and the pattern grid as secure, and secure windows are left out of every screen
capture. Your clicks still reach the phone, but you cannot see where the buttons are. That is a problem when the phone
is somewhere you cannot reach.

This tool draws the lock-screen buttons on top of the scrcpy window, so you can click your PIN or pattern in the right
places:

- it asks the phone where the buttons are, over the same adb connection scrcpy uses, so it works on any phone layout,
  not only one model;
- the guide is see-through and click-through: clicks go to scrcpy underneath;
- it follows the scrcpy window when you move or resize it, and disappears when the phone is unlocked;
- it never reads, stores or types your PIN. Android's layout lists button positions only, and never what was typed.

Windows and macOS. (On Linux, `--once` prints the layout; an overlay is not written yet.)

## Requirements

- USB debugging already turned on and this computer already allowed on the phone (scrcpy needs the same).
- Python 3.8 or newer.
- adb on `PATH`, or `ADB=/path/to/adb`. On Windows, the adb inside scrcpy's folder is found if `scrcpy` is on `PATH`.
- macOS only: the Xcode command line tools (`xcode-select --install`). The small Swift overlay is compiled on first run
  into `~/Library/Caches/scrcpy-lockscreen-guide/`.

No other packages.

## Use

Start scrcpy as usual, wake the phone and swipe up so the PIN pad or pattern appears (black in scrcpy), then:

```
python3 guide.py
```

Click the yellow guide, then the enter key. Typing on your keyboard while the scrcpy window has focus also works for
PINs and passwords; the guide helps with the enter key and with patterns, which you draw by dragging from dot to dot.

Options:

| Option | Meaning |
| --- | --- |
| `-s SERIAL` | the phone, if several are connected (`adb devices`) |
| `--title "TITLE"` | the scrcpy window, if several are open (match scrcpy's `--window-title`) |
| `--interval 2` | seconds between layout reads |
| `--once` | print the detected layout as JSON and exit (useful to check support for a phone) |

The guide closes by itself when the scrcpy window closes, or with Ctrl+C.

## How it works

1. Every couple of seconds, `adb exec-out uiautomator dump` returns the phone's current screen layout as XML (into the
   phone's temporary folder, deleted right away). The lock screen's buttons are in it with their positions, for
   example `text="5" bounds="[430,1275][651,1496]"`, even though the picture is secure.
2. The tool keeps the PIN keys (digits, delete, enter), the pattern view (split into its 3x3 dots) or a password field.
3. scrcpy shows the phone at the window's size, keeping its shape and centring it, so the positions are scaled and
   offset the same way and drawn in a transparent, click-through, always-on-top window over scrcpy.
   - Windows: a Tk window made layered and click-through with Win32 calls (`WS_EX_LAYERED | WS_EX_TRANSPARENT`).
   - macOS: a borderless Cocoa window with `ignoresMouseEvents`, placed with `CGWindowListCopyWindowInfo`
     (window positions need no Screen Recording permission).

## Troubleshooting

- `python3 guide.py --once` prints what the tool found on the phone (`"kind": "pin"`, `"pattern"`, `"password"`
  or `"none"`).
- macOS: run with `LSG_DEBUG=/tmp/guide.png` to print where the scrcpy window was found and save the guide's drawing
  to that file (no Screen Recording permission needed).

## Limits

- Phones whose lock screen is not drawn by `com.android.systemui` (some manufacturer skins) may not be recognised;
  run `--once` to see what is found.
- A pattern's dots are placed evenly inside the pattern view, which is how Android lays them out.
- Fingerprint or face unlock cannot be done remotely, by design.

## Tests

```
python3 -m unittest discover tests
```

## License

MIT, see [LICENSE](LICENSE). Not affiliated with scrcpy or Genymobile.
