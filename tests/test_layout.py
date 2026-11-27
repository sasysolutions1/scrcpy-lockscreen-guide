"""Layout parsing tests with synthetic `uiautomator dump` output (python -m unittest discover tests)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from guide import parse_layout  # noqa: E402

HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><hierarchy rotation="0">'
ROOT = '<node index="0" text="" resource-id="" class="android.widget.FrameLayout" package="com.android.systemui" ' \
       'content-desc="" bounds="[0,0][1080,2400]">'


def node(text="", rid="", cls="android.widget.TextView", desc="", b=(0, 0, 10, 10)):
    return (f'<node index="0" text="{text}" resource-id="{rid}" class="{cls}" package="com.android.systemui" '
            f'content-desc="{desc}" bounds="[{b[0]},{b[1]}][{b[2]},{b[3]}]" />')


def pin_dump(dpad=None):
    xs, ys, size = (146, 430, 714), (1022, 1275, 1528, 1781), 221
    parts = []
    for i, d in enumerate("123456789"):
        x, y = xs[i % 3], ys[i // 3]
        parts.append(node(text=d, b=(x, y, x + size, y + size)))
    parts.append(node(text="0", b=(430, 1781, 651, 2002)))
    parts.append(node(rid="com.android.systemui:id/delete_button", cls="android.widget.ImageButton",
                      desc="Delete", b=(146, 1781, 367, 2002)))
    parts.append(node(rid="com.android.systemui:id/key_enter", cls="android.widget.ImageButton",
                      desc="Enter", b=(714, 1781, 935, 2002)))
    parts.append(node(text="Enter PIN", b=(0, 242, 1080, 315)))
    return HEAD + ROOT + "".join(parts) + "</node></hierarchy>"


class ParseTests(unittest.TestCase):
    def test_pin(self):
        lay = parse_layout(pin_dump())
        self.assertEqual(lay.kind, "pin")
        self.assertEqual((lay.width, lay.height), (1080, 2400))
        labels = {k.label: k for k in lay.keys}
        self.assertEqual(set(labels), set("0123456789") | {"DEL", "OK"})
        self.assertEqual((labels["5"].x, labels["5"].y, labels["5"].w), (430, 1275, 221))
        self.assertEqual(labels["DEL"].x, 146)

    def test_pin_digit_in_description(self):
        # Button carries the digit as its description; the text is a small child label.
        parts = []
        for i, d in enumerate("1234567890"):
            x, y = 156 + (i % 3) * 274, 1036 + (i // 3) * 253
            if d == "0":
                x, y = 430, 1795
            parts.append(node(rid=f"com.android.systemui:id/key{d}", cls="android.view.ViewGroup", desc=d,
                              b=(x, y, x + 221, y + 221)))
            parts.append(node(text=d, rid="com.android.systemui:id/digit_text", b=(x + 87, y + 54, x + 134, y + 166)))
        parts.append(node(rid="com.android.systemui:id/delete_button", desc="Delete", b=(156, 1795, 377, 2016)))
        parts.append(node(rid="com.android.systemui:id/key_enter", desc="Enter", b=(704, 1795, 925, 2016)))
        lay = parse_layout(HEAD + ROOT + "".join(parts) + "</node></hierarchy>")
        self.assertEqual(lay.kind, "pin")
        five = [k for k in lay.keys if k.label == "5"][0]
        self.assertEqual((five.x, five.w), (430, 221))

    def test_adb_noise_before_xml(self):
        lay = parse_layout("UI hierchary dumped to: /dev/tty\n" + pin_dump())
        self.assertEqual(lay.kind, "pin")

    def test_pattern(self):
        xml = HEAD + ROOT + node(rid="com.android.systemui:id/lockPatternView",
                                 cls="com.android.internal.widget.LockPatternView", b=(90, 1000, 990, 1900)) \
            + "</node></hierarchy>"
        lay = parse_layout(xml)
        self.assertEqual(lay.kind, "pattern")
        self.assertEqual(len(lay.keys), 9)
        self.assertEqual((lay.keys[0].x, lay.keys[0].y, lay.keys[0].w), (90, 1000, 300))
        self.assertEqual((lay.keys[8].x, lay.keys[8].y), (690, 1600))

    def test_password(self):
        xml = HEAD + ROOT + node(rid="com.android.systemui:id/passwordEntry", cls="android.widget.EditText",
                                 b=(100, 700, 980, 800)) + "</node></hierarchy>"
        self.assertEqual(parse_layout(xml).kind, "password")

    def test_unlocked_home_screen(self):
        xml = HEAD + '<node index="0" text="" resource-id="" class="android.widget.FrameLayout" ' \
            'package="com.google.android.apps.nexuslauncher" content-desc="" bounds="[0,0][1080,2400]">' \
            '<node index="0" text="1" resource-id="" class="android.widget.TextView" ' \
            'package="com.google.android.apps.nexuslauncher" content-desc="" bounds="[0,0][100,100]" />' \
            '</node></hierarchy>'
        self.assertEqual(parse_layout(xml).kind, "none")

    def test_garbage(self):
        self.assertEqual(parse_layout("error: device offline").kind, "none")
        self.assertEqual(parse_layout(HEAD + "<node").kind, "none")

    def test_landscape_size(self):
        xml = pin_dump().replace("[0,0][1080,2400]", "[0,0][2400,1080]")
        lay = parse_layout(xml)
        self.assertEqual((lay.width, lay.height), (2400, 1080))  # the top-level node's size


if __name__ == "__main__":
    unittest.main()
