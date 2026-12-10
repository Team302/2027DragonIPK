"""frc302-cv-tuner icon: camera view and its mask, with HSV sliders underneath."""
from common import page


def view(x, color, bg, box=False):
    target = f'<path d="M{x + 70},{150} l40,-60 l90,20 l-20,90 z" fill="{color}"/>'
    frame = f'<rect x="{x + 64}" y="84" width="142" height="122" fill="none" stroke="#ffd60a" stroke-width="4"/>' if box else ""
    return f'<rect x="{x}" y="40" width="270" height="210" rx="10" fill="{bg}" stroke="#4a505a" stroke-width="2"/>{target}{frame}'


def slider(y, color, a, b):
    return (f'<rect x="142" y="{y}" width="560" height="8" rx="4" fill="#3d434c"/>'
            f'<rect x="{a}" y="{y}" width="{b - a}" height="8" rx="4" fill="{color}"/>'
            f'<circle cx="{a}" cy="{y + 4}" r="13" fill="#ffffff"/><circle cx="{b}" cy="{y + 4}" r="13" fill="#ffffff"/>')


body = view(142, "#34c759", "#2b2f36", True) + view(432, "#ffffff", "#000000")
body += slider(285, "#34c759", 300, 400) + slider(330, "#4fd1ff", 280, 690) + slider(375, "#ffcc00", 260, 690)
print(page("cv-tuner", "CV TUNER", body))
