"""frc302-power icon: a power symbol."""
from common import page

body = """
  <g fill="none" stroke="#ff5f57" stroke-width="30" stroke-linecap="round">
    <path d="M350,118 A130,130 0 1,0 495,118"/><path d="M422.5,62 L422.5,210"/>
  </g>
"""
print(page("power", "SHUTDOWN", body))
