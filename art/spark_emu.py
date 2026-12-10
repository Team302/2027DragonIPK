"""frc302-spark-emu icon: a dashed virtual CAN bus feeding three emulated motor controllers whose motors spin."""
from common import page

parts = ['<line x1="70" y1="120" x2="70" y2="380" stroke="#4fd1ff" stroke-width="6" stroke-dasharray="14 9" stroke-linecap="round"/>',
         '<text x="56" y="100" fill="#9fe6ff" font-family="Consolas,\'DejaVu Sans Mono\',monospace" font-size="20">can_s0</text>']
for i, y in enumerate((130, 240, 350)):
    cy = y - 2
    parts.append(f"""
  <line x1="70" y1="{cy}" x2="170" y2="{cy}" stroke="#4fd1ff" stroke-width="5" stroke-dasharray="10 7"/>
  <rect x="170" y="{cy - 34}" width="250" height="68" rx="10" fill="url(#box)" stroke="#5a616b" stroke-width="2"/>
  <rect x="186" y="{cy - 20}" width="70" height="40" rx="4" fill="#14161a"/>
  <text x="221" y="{cy + 8}" text-anchor="middle" fill="#4fd1ff" font-family="Consolas,monospace" font-size="22" font-weight="700">#{i}</text>
  <rect x="270" y="{cy - 12}" width="110" height="24" rx="4" fill="#14161a"/>
  <rect x="274" y="{cy - 8}" width="{[90, 55, 25][i]}" height="16" rx="3" fill="#34c759"/>
  <circle cx="404" cy="{cy}" r="7" fill="#34c759"/>
  <line x1="420" y1="{cy - 8}" x2="520" y2="{cy - 8}" stroke="#d4b35a" stroke-width="5"/>
  <line x1="420" y1="{cy + 8}" x2="520" y2="{cy + 8}" stroke="#8a6d2b" stroke-width="5"/>
  <rect x="520" y="{cy - 40}" width="150" height="80" rx="12" fill="#3a4049" stroke="#5a616b" stroke-width="2"/>
  <g fill="#2c3138">{''.join(f'<rect x="{532 + k * 22}" y="{cy - 36}" width="12" height="72" rx="3"/>' for k in range(6))}</g>
  <rect x="670" y="{cy - 8}" width="40" height="16" rx="4" fill="#c9ced6"/>
  <path d="M732,{cy - 26} A28,28 0 1,1 714,{cy + 22}" fill="none" stroke="#ffcc00" stroke-width="5" stroke-linecap="round"/>
  <path d="M706,{cy + 12} L714,{cy + 24} L727,{cy + 18}" fill="none" stroke="#ffcc00" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>""")
print(page("spark-emu", "EMULATED SPARK MAX ON VCAN", "".join(parts)))
