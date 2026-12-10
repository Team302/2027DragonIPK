"""frc302-pi5-vcan icon: a Pi 5 style board with five virtual (dashed, looping back) CAN buses."""
from common import page

# board
pins = "".join(f'<rect x="{150 + i * 10}" y="142" width="6" height="6" fill="#d4b35a"/>'
               f'<rect x="{150 + i * 10}" y="152" width="6" height="6" fill="#d4b35a"/>' for i in range(18))
holes = "".join(f'<circle cx="{cx}" cy="{cy}" r="9" fill="#242424" stroke="#d4b35a" stroke-width="3"/>'
                for cx, cy in [(112, 152), (112, 318), (348, 152), (348, 318)])
board = f"""
  <rect x="92" y="132" width="276" height="206" rx="14" fill="#1f7a4a"/>
  <rect x="92" y="132" width="276" height="206" rx="14" fill="none" stroke="#2a9a60" stroke-width="3"/>
  {holes}{pins}
  <rect x="150" y="198" width="76" height="76" rx="6" fill="#202326"/>
  <rect x="160" y="208" width="56" height="56" rx="3" fill="#2c3035"/>
  <rect x="246" y="206" width="54" height="34" rx="3" fill="#202326"/>
  <rect x="246" y="248" width="54" height="22" rx="3" fill="#202326"/>
  <g fill="#c9ced6">
    <rect x="356" y="176" width="34" height="34" rx="3"/><rect x="356" y="222" width="34" height="34" rx="3"/>
    <rect x="356" y="268" width="34" height="44" rx="3"/>
  </g>
  <text x="182" y="318" fill="#e8f5ec" font-family="'Bahnschrift','Segoe UI',sans-serif"
        font-weight="700" font-size="30">Pi 5</text>
"""

# five dashed buses that loop back on themselves (vcan = local loopback)
buses = []
for i in range(5):
    y = 150 + i * 44
    buses.append(f"""
  <line x1="398" y1="{y}" x2="640" y2="{y}" stroke="#4fd1ff" stroke-width="5" stroke-dasharray="14 9" stroke-linecap="round"/>
  <path d="M640,{y} A16,16 0 1,1 656,{y + 16}" fill="none" stroke="#4fd1ff" stroke-width="5" stroke-linecap="round"/>
  <path d="M648,{y + 22} L660,{y + 17} L652,{y + 7}" fill="none" stroke="#4fd1ff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
  <text x="420" y="{y - 10}" fill="#9fe6ff" font-family="Consolas,'DejaVu Sans Mono',monospace" font-size="18">can_s{i}</text>""")

body = board + "".join(buses)
print(page("pi5-vcan", "VIRTUAL CAN FOR PI 5", body))
