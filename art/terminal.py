"""frc302-terminal icon: a terminal window logged into the robot."""
from common import page

MONO = "Consolas,'DejaVu Sans Mono',monospace"
X, Y, LH = 160, 128, 38
lines = [
    [("robot login: ", "#c9ced6"), ("systemcore", "#ffffff")],
    [("Password:", "#c9ced6")],
    [("systemcore@robot", "#34c759"), (":", "#c9ced6"), ("~", "#4fd1ff"), ("$ ", "#c9ced6"), ("ip -br link", "#ffffff")],
    [("can_s0     ", "#c9ced6"), ("UP", "#34c759")],
    [("systemcore@robot", "#34c759"), (":", "#c9ced6"), ("~", "#4fd1ff"), ("$ ", "#c9ced6")],
]
text = []
for i, segs in enumerate(lines):
    spans = "".join(f'<tspan fill="{c}">{t.replace(" ", "&#160;")}</tspan>' for t, c in segs)
    text.append(f'<text x="{X}" y="{Y + i * LH}" font-family="{MONO}" font-size="24">{spans}</text>')
# block cursor after the last prompt (19 chars at ~13.2px each)
cursor_x = X + 19 * 13.2 + 2

body = f"""
  <rect x="130" y="40" width="585" height="352" rx="14" fill="#15171a" stroke="#3a3f47" stroke-width="2"/>
  <path d="M130,54 A14,14 0 0,1 144,40 L701,40 A14,14 0 0,1 715,54 L715,80 L130,80 Z" fill="#2e3238"/>
  <circle cx="156" cy="60" r="7" fill="#ff5f57"/><circle cx="180" cy="60" r="7" fill="#febc2e"/>
  <circle cx="204" cy="60" r="7" fill="#28c840"/>
  <text x="422" y="66" text-anchor="middle" fill="#9aa0a8" font-family="'Segoe UI',sans-serif" font-size="17">systemcore@robot: ~</text>
  {"".join(text)}
  <rect x="{cursor_x:.1f}" y="{Y + 4 * LH - 22}" width="14" height="28" fill="#e6e6e6"/>
"""
print(page("terminal", "TERMINAL", body))
