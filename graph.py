"""График по измерениям из demo.py. Только стандартная библиотека."""
from datetime import datetime
import csv
from pathlib import Path
import sys

def render(path):
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) < 2:
        raise ValueError("Для графика нужно минимум два измерения")
    ts = [datetime.fromisoformat(r["time_msk"]) for r in rows]
    seconds = [(x-ts[0]).total_seconds() for x in ts]
    xs = [70+840*s/max(1,seconds[-1]) for s in seconds]
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="510" viewBox="0 0 960 510">',
           '<rect width="100%" height="100%" fill="white"/>',
           '<g font-family="DejaVu Sans,sans-serif" fill="#192f4c" font-size="15">',
           f'<text x="54" y="33" font-weight="bold" font-size="20">Очередь и обработчики · {ts[0]:%d.%m.%Y} · МСК</text>']
    indices = sorted({round(i*(len(rows)-1)/6) for i in range(7)})
    for i in indices:
        out.append(f'<path d="M{xs[i]} 80V455" stroke="#e0e7ef"/>')
        out.append(f'<text x="{xs[i]}" y="481" text-anchor="middle">{ts[i]:%H:%M:%S}</text>')
    for top, color, label, values in [
        (85,"#1562b8","Сообщения в очереди и в обработке", [int(r["ready"])+int(r["inflight"]) for r in rows]),
        (300,"#008369","Работающие ВМ", [int(r["running"]) for r in rows])]:
        cap = max(max(values),3)
        out.append(f'<text x="70" y="{top-12}" fill="{color}" font-weight="bold">{label}</text>')
        def y(v):
            return top+150-150*v/cap
        for v in sorted({round(i*cap/3) for i in range(4)}):
            out.append(f'<text x="50" y="{y(v)+5}" text-anchor="end">{v}</text>')
            out.append(f'<path d="M70 {y(v)}H910" stroke="#ccd7e4"/>')
        d = f"M{xs[0]} {y(values[0])}" + "".join(f"H{x}V{y(v)}" for x,v in zip(xs[1:],values[1:]))
        out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="3"/>')
    path.with_suffix(".svg").write_text("\n".join(out+["</g></svg>"]))


if __name__ == "__main__":
    for file in sys.argv[1:] or Path("evidence").glob("*/metrics.csv"):
        render(Path(file))
