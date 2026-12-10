"""frc302-hello icon: a happy controller saying hello."""
from common import page, controller

body = f"""
  <!-- signal arcs above the controller -->
  <g fill="none" stroke="#34c759" stroke-width="6" stroke-linecap="round">
    <path d="M300,220 A40,40 0 0,1 340,180" opacity=".9"/>
    <path d="M282,222 A60,60 0 0,1 342,160" opacity=".6"/>
    <path d="M264,224 A80,80 0 0,1 344,140" opacity=".35"/>
  </g>
  {controller(250, 270)}
  <!-- speech bubble -->
  <path d="M470,212 L432,262 L520,212 Z" fill="#f2f2f2"/>
  <rect x="440" y="80" width="320" height="136" rx="28" fill="#f2f2f2"/>
  <text x="600" y="163" text-anchor="middle" fill="#242424"
        font-family="'Bahnschrift','Segoe UI',sans-serif" font-weight="700" font-size="50">Hello, 302!</text>
"""
print(page("hello", "HELLO STATUS PAGE", body))
