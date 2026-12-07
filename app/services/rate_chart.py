from app.schemas.fx import RateHistory


def render_chart(history: RateHistory) -> str:
    """Standalone SVG; floats are used only for drawing coordinates."""
    points = history.points
    title = f"{history.base} / {history.quote}"
    header = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 460" role="img">'
    svg = [header, f'<title>{title} — historia kursów NBP</title>',
           '<rect width="960" height="460" rx="24" fill="#0c1426"/>',
           '<g font-family="system-ui,sans-serif" fill="#e7edf9">',
           f'<text x="40" y="55" font-size="27" font-weight="700">{title}</text>',
           '<text x="40" y="82" fill="#9cabc4" font-size="14">NBP · kurs średni · notowania dzienne</text>']
    if not points:
        return ''.join(svg + ['<text x="40" y="220">Brak notowań w wybranym okresie</text></g></svg>'])
    values = [float(p.rate) for p in points]
    low, high = min(values), max(values)
    margin = max((high - low) * .15, high * .001)
    low, high = low - margin, high + margin
    span = max((points[-1].date - points[0].date).days, 1)
    xy = [(85 + 800 * (p.date - points[0].date).days / span,
           350 - 220 * (float(p.rate) - low) / (high - low)) for p in points]
    for i in range(5):
        y = 130 + i * 55
        label = high - (high - low) * i / 4
        svg.append(f'<path d="M85 {y} H885" stroke="#243047"/><text x="18" y="{y+5}" font-size="12" fill="#9cabc4">{label:.4f}</text>')
    path = ' '.join(f'{x:.2f},{y:.2f}' for x, y in xy)
    svg.extend(['<defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#50dfc0" stop-opacity=".3"/><stop offset="1" stop-color="#50dfc0" stop-opacity="0"/></linearGradient></defs>',
                f'<polygon points="{xy[0][0]},350 {path} {xy[-1][0]},350" fill="url(#area)"/>',
                f'<polyline points="{path}" fill="none" stroke="#50dfc0" stroke-width="3" stroke-linejoin="round"/>'])
    for point, (x, y) in zip(points, xy):
        svg.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="#50dfc0"><title>{point.date}: {point.rate}</title></circle>')
    svg.extend([f'<text x="85" y="382" fill="#9cabc4" font-size="12">{points[0].date}</text>',
                f'<text x="885" y="382" text-anchor="end" fill="#9cabc4" font-size="12">{points[-1].date}</text>',
                f'<text x="40" y="430" font-size="14">Ostatni kurs: {points[-1].rate} · {len(points)} notowań</text>', '</g></svg>'])
    return ''.join(svg)
