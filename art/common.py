"""Shared pieces for package card icons (845x480, dark background, title along the bottom)."""
import os

W, H = 845, 480
BG = "#242424"
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")

def page(name, title, body, defs=""):
    """Write art/out/<name>.html containing the full icon; render.ps1 turns it into a PNG."""
    html = f"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;background:{BG};overflow:hidden}}
</style></head><body>
<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
  <defs>
    <linearGradient id="box" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#2b2f36"/><stop offset="1" stop-color="#3d434c"/>
    </linearGradient>
    {defs}
  </defs>
  <rect width="{W}" height="{H}" fill="{BG}"/>
  {body}
  <text x="{W / 2}" y="452" text-anchor="middle" fill="#ffffff"
        font-family="'Bahnschrift SemiCondensed','Oswald','Arial Narrow',sans-serif"
        font-size="40" letter-spacing="1.5">{title}</text>
</svg></body></html>"""
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, name + ".html")
    open(path, "w", encoding="utf-8").write(html)
    return path

def controller(x, y, w=200, h=104, leds=("#34c759", "#34c759", "#ffcc00", "#1f4d2b")):
    """Generic robot controller box (front + top + side faces) with ports and 4 status LEDs."""
    d = 30 * w / 200
    lx = x + w - 52 * w / 200
    return f"""<g>
    <path d="M{x},{y} L{x + d},{y - 18} L{x + w + d},{y - 18} L{x + w},{y} Z" fill="#4c525b"/>
    <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="url(#box)"/>
    <path d="M{x + w},{y} L{x + w + d},{y - 18} L{x + w + d},{y + h - 18} L{x + w},{y + h} Z" fill="#23262b"/>
    <g fill="#14161a">
      <rect x="{x + 16}" y="{y + 40}" width="22" height="14" rx="2"/><rect x="{x + 44}" y="{y + 40}" width="22" height="14" rx="2"/>
      <rect x="{x + 72}" y="{y + 40}" width="22" height="14" rx="2"/><rect x="{x + 100}" y="{y + 40}" width="22" height="14" rx="2"/>
      <rect x="{x + 16}" y="{y + 66}" width="64" height="22" rx="3"/><rect x="{x + 88}" y="{y + 66}" width="34" height="22" rx="3"/>
    </g>
    <circle cx="{lx}" cy="{y + 47}" r="6" fill="{leds[0]}"/><circle cx="{lx + 20}" cy="{y + 47}" r="6" fill="{leds[1]}"/>
    <circle cx="{lx}" cy="{y + 70}" r="6" fill="{leds[2]}"/><circle cx="{lx + 20}" cy="{y + 70}" r="6" fill="{leds[3]}"/>
  </g>"""
