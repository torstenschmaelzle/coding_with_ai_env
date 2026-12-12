"""Regression test for CR-010 — the test of what this code ticket asked for."""

import pytest
import re


@pytest.mark.trace("TST-113")
def test_tst113_test_x_blue_o_red(client):
    """TST-113: reproduces CR-010."""
    r1 = client.post("/move", data={"player": "X", "form": "browser", "cell": "1"})
    assert r1.status_code == 200
    r2 = client.post("/move", data={"player": "O", "form": "browser", "cell": "2"})
    assert r2.status_code == 200
    page = r2.text

    vars = dict(re.findall(r'--([\w-]+)\s*:\s*([^;]+);', page))
    rules = re.findall(r'([^{}]+)\{([^}]*)\}', page)

    def resolve(value):
        m = re.match(r'var\(--([\w-]+)\)', value.strip())
        return vars.get(m.group(1), value) if m else value

    def color_of(mark):
        m = re.search(r'<(\w+)([^>]*)>\s*' + mark + r'\s*</\1>', page)
        if not m:
            return None
        attrs = m.group(2)
        style_m = re.search(r'style="([^"]*)"', attrs)
        if style_m:
            color_m = re.search(r'color\s*:\s*([^;]+)', style_m.group(1))
            if color_m:
                return resolve(color_m.group(1).strip())
        class_m = re.search(r'class="([^"]*)"', attrs)
        if class_m:
            for cls in class_m.group(1).split():
                for selector, body in rules:
                    if '.' + cls in selector or '#' + cls in selector or cls in selector:
                        color_m = re.search(r'color\s*:\s*([^;]+)', body)
                        if color_m:
                            return resolve(color_m.group(1).strip())
        return None

    x_color = color_of("X") or "black"
    o_color = color_of("O") or "black"

    def is_blue(c):
        c = c.lower()
        if c in ('blue', '#0000ff', 'rgb(0,0,255)', 'rgb(0, 0, 255)'): return True
        if c.startswith('#'):
            h = c[1:]
            if len(h) == 3: h = ''.join(x*2 for x in h)
            if len(h) == 6:
                r, g, b = int(h[0:2],16), int(h[2:4],16), int(h[4:6],16)
                return b > 150 and r < 100 and g < 100
        m = re.match(r'rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)', c)
        if m:
            r, g, b = map(int, m.groups())
            return b > 150 and r < 100 and g < 100
        return False

    def is_red(c):
        c = c.lower()
        if c in ('red', '#ff0000', 'rgb(255,0,0)', 'rgb(255, 0, 0)'): return True
        if c.startswith('#'):
            h = c[1:]
            if len(h) == 3: h = ''.join(x*2 for x in h)
            if len(h) == 6:
                r, g, b = int(h[0:2],16), int(h[2:4],16), int(h[4:6],16)
                return r > 150 and g < 100 and b < 100
        m = re.match(r'rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)', c)
        if m:
            r, g, b = map(int, m.groups())
            return r > 150 and g < 100 and b < 100
        return False

    assert is_blue(x_color) and is_red(o_color)  # bug check
