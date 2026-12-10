"""Generates out/questnav-bridge.html (845x480 inline SVG): Quest headset -> burning bridge -> robot controller."""
import math, os

W, H = 845, 480
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "questnav-bridge.html")
os.makedirs(os.path.dirname(OUT), exist_ok=True)

# bridge deck runs from headset (top-left) down to controller (bottom-right)
X0, Y0, X1, Y1 = 285, 205, 565, 318
RAIL = 26

def lerp(a, b, t):
    return a + (b - a) * t

def deck(t, up=0):
    return lerp(X0, X1, t), lerp(Y0, Y1, t) - up

parts = []

# --- bridge: arch underneath, hangers, deck, railing, posts, truss diagonals
arch = []
for i in range(41):
    t = i / 40
    x, y = deck(t)
    arch.append(f"{x:.1f},{y + 46 - 40 * math.sin(math.pi * t):.1f}")
parts.append(f'<polyline points="{" ".join(arch)}" fill="none" stroke="#8a6a4a" stroke-width="7" stroke-linecap="round"/>')
for i in range(1, 10):
    t = i / 10
    x, y = deck(t)
    parts.append(f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x:.1f}" y2="{y + 46 - 40 * math.sin(math.pi * t):.1f}" stroke="#6e5238" stroke-width="3"/>')
posts, diag = [], []
N = 10
for i in range(N + 1):
    x, y = deck(i / N)
    xu, yu = deck(i / N, RAIL)
    posts.append(f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{xu:.1f}" y2="{yu:.1f}"/>')
    if i < N:
        xn, yn = deck((i + 1) / N, RAIL)
        diag.append(f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{xn:.1f}" y2="{yn:.1f}"/>')
parts.append(f'<g stroke="#c9a26b" stroke-width="2.5" opacity=".85">{"".join(diag)}</g>')
parts.append(f'<g stroke="#e0b97c" stroke-width="3.5" stroke-linecap="round">{"".join(posts)}</g>')
xu0, yu0 = deck(0, RAIL); xu1, yu1 = deck(1, RAIL)
parts.append(f'<line x1="{xu0}" y1="{yu0}" x2="{xu1}" y2="{yu1}" stroke="#e0b97c" stroke-width="5" stroke-linecap="round"/>')
parts.append(f'<line x1="{X0}" y1="{Y0}" x2="{X1}" y2="{Y1}" stroke="#d9a35f" stroke-width="10" stroke-linecap="round"/>')

# --- data packets sliding down the deck
for t, c in [(0.18, "#4fd1ff"), (0.42, "#4fd1ff"), (0.66, "#7cf0a8"), (0.86, "#ffcf4a")]:
    x, y = deck(t, 14)
    parts.append(f'<rect x="{x - 8:.1f}" y="{y - 8:.1f}" width="16" height="16" rx="3" fill="{c}" '
                 f'transform="rotate(22 {x:.1f} {y:.1f})"/>')

svg_bridge = "\n".join(parts)

flame = lambda cx, base, w, h: (
    f"M{cx - w},{base} C{cx - w},{base - h * .45} {cx - w * .25},{base - h * .55} {cx},{base - h} "
    f"C{cx + w * .25},{base - h * .55} {cx + w},{base - h * .45} {cx + w},{base} Z")

# charred deck section under the fire
xa, ya = deck(0.22); xb, yb = deck(0.80)
flames = [f'<line x1="{xa:.1f}" y1="{ya:.1f}" x2="{xb:.1f}" y2="{yb:.1f}" stroke="#2a1d14" stroke-width="10" stroke-linecap="round"/>']
# fire sits on the middle of the bridge deck; each flame's base follows the slope
for color, layer in [
    ("#ff4a1c", [(0.24, 22, 70), (0.34, 26, 105), (0.45, 24, 88), (0.56, 28, 120), (0.67, 24, 92), (0.77, 20, 64)]),
    ("#ff9a1f", [(0.27, 15, 48), (0.36, 18, 76), (0.47, 16, 58), (0.57, 19, 86), (0.67, 16, 62), (0.76, 13, 42)]),
    ("#ffe066", [(0.36, 10, 40), (0.47, 9, 28), (0.57, 11, 46), (0.67, 9, 30)]),
]:
    for t, w, h in layer:
        x, y = deck(t)
        flames.append(f'<path d="{flame(x, y + 4, w, h)}" fill="{color}"/>')
svg_flames = "\n".join(flames)

html = f"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;background:#242424;overflow:hidden}}
</style></head><body>
<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
  <defs>
    <radialGradient id="glow" cx="50%" cy="60%" r="50%">
      <stop offset="0" stop-color="#ff7a1a" stop-opacity=".45"/>
      <stop offset="1" stop-color="#ff7a1a" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="visor" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#d6d9de"/>
    </linearGradient>
    <linearGradient id="box" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#2b2f36"/><stop offset="1" stop-color="#3d434c"/>
    </linearGradient>
  </defs>
  <rect width="{W}" height="{H}" fill="#242424"/>

  <!-- smoke -->
  <g fill="#5a5a5a" opacity=".55">
    <circle cx="400" cy="112" r="24"/><circle cx="432" cy="88" r="30"/><circle cx="470" cy="104" r="22"/>
    <circle cx="456" cy="58" r="20"/><circle cx="492" cy="70" r="16"/>
  </g>
  <ellipse cx="430" cy="235" rx="200" ry="120" fill="url(#glow)"/>

  <!-- Quest headset -->
  <g transform="translate(180 165)">
    <path d="M-120,-8 C-150,-8 -158,30 -128,34 L-92,34 L-92,-8 Z" fill="#6b6f77"/>
    <path d="M120,-8 C150,-8 158,30 128,34 L92,34 L92,-8 Z" fill="#6b6f77"/>
    <rect x="-112" y="-62" width="224" height="124" rx="46" fill="url(#visor)"/>
    <rect x="-112" y="34" width="224" height="28" rx="14" fill="#c4c8ce"/>
    <path d="M-34,63 Q0,30 34,63 Z" fill="#242424"/>
    <g fill="#1d1f23">
      <circle cx="-74" cy="-26" r="9"/><circle cx="74" cy="-26" r="9"/>
      <circle cx="-80" cy="22" r="9"/><circle cx="80" cy="22" r="9"/>
    </g>
    <g fill="#4a4f57"><circle cx="-74" cy="-26" r="3"/><circle cx="74" cy="-26" r="3"/>
      <circle cx="-80" cy="22" r="3"/><circle cx="80" cy="22" r="3"/></g>
  </g>

  {svg_bridge}

  <!-- robot controller -->
  <g>
    <path d="M560,300 L590,282 L790,282 L760,300 Z" fill="#4c525b"/>
    <rect x="560" y="300" width="200" height="104" rx="6" fill="url(#box)"/>
    <path d="M760,300 L790,282 L790,386 L760,404 Z" fill="#23262b"/>
    <g fill="#14161a">
      <rect x="576" y="340" width="22" height="14" rx="2"/><rect x="604" y="340" width="22" height="14" rx="2"/>
      <rect x="632" y="340" width="22" height="14" rx="2"/><rect x="660" y="340" width="22" height="14" rx="2"/>
      <rect x="576" y="366" width="64" height="22" rx="3"/><rect x="648" y="366" width="34" height="22" rx="3"/>
    </g>
    <circle cx="708" cy="347" r="6" fill="#34c759"/><circle cx="728" cy="347" r="6" fill="#34c759"/>
    <circle cx="708" cy="370" r="6" fill="#ffcc00"/><circle cx="728" cy="370" r="6" fill="#1f4d2b"/>
  </g>

  {svg_flames}

  <text x="{W / 2}" y="452" text-anchor="middle" fill="#ffffff"
        font-family="'Bahnschrift SemiCondensed','Oswald','Arial Narrow',sans-serif"
        font-size="40" letter-spacing="1.5">QUESTNAV BRIDGE</text>
</svg></body></html>"""

open(OUT, "w", encoding="utf-8").write(html)
print(OUT)
