"""Render the two aggregate, after-cost equity paths for the repository landing page."""

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports" / "mxfactor"


def read(name):
    with (REPORTS / (name + ".csv")).open(encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r["phase"] == "evaluation"]


def main():
    base, shadow = read("daily"), read("shadow")
    reference = read("summary")[0]
    if not base or len(base) != len(shadow):
        raise ValueError("run the full evaluation first")
    capital = float(reference["capital"])
    last = len(base) - 1

    def x(i):
        return 99 + 790 * i / last

    def y(v):
        return 113 - v * 6.05

    paths = [[100 * (float(r["liquid"]) / capital - 1) for r in rows] for rows in (base, shadow)]
    if min(map(min, paths)) < -41 or max(map(max, paths)) > 4:
        raise ValueError("figure scale requires review")
    stop = x(next(i for i, r in enumerate(base) if r["halted"] == "True"))
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 432" role="img" aria-labelledby="t d">',
        '<title id="t">Mexican equity reversal · cumulative returns</title>',
        '<desc id="d">The drawdown stop halted trading in January 2025. Continuing without it increased total losses.</desc>',
        '<rect width="1080" height="432" rx="14" fill="#102e39"/>',
        '<g font-family="system-ui, sans-serif" fill="#f3f7f7">',
        '<text x="37" y="46" font-size="25" font-weight="600">Cumulative return after costs</text>',
        '<text x="1039" y="44" text-anchor="end" font-size="15" fill="#bcd3d6">MXFACTOR   /   2024–2026</text>',
    ]
    for v in (0, -10, -20, -30, -40):
        svg.append(
            f'<path d="M99 {y(v)}H889" stroke="#456069"/><text x="80" y="{y(v) + 5}" text-anchor="end" fill="#bcd3d6" font-size="15">{v}%</text>'
        )
    for i in (0, 125, 250, 375, 500, 625, last):
        svg.append(
            f'<text x="{x(i):.2f}" y="389" fill="#bcd3d6" font-size="14" text-anchor="middle">{base[i]["date"][:7]}</text>'
        )
    svg.append(
        f'<path d="M{stop:.2f} 90V356" stroke="#98b2b9" stroke-dasharray="4 6"/><text x="{stop + 9:.2f}" y="89" font-size="15">Halt · {reference["halt"]}</text>'
    )
    for vals, color, label in [
        (paths[1], "#ffad88", "No drawdown stop"),
        (paths[0], "#76dfc9", "With stop"),
    ]:
        points = " ".join(f"{x(i):.2f},{y(v):.2f}" for i, v in enumerate(vals))
        svg.append(
            f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2.6" stroke-linejoin="round"/>'
        )
        svg.append(
            f'<circle cx="889" cy="{y(vals[-1])}" r="4" fill="{color}"/><text x="907" y="{y(vals[-1]) - 6}" font-size="14" fill="{color}">{label}</text><text x="907" y="{y(vals[-1]) + 19}" font-size="22" font-weight="600" fill="{color}">{vals[-1]:.2f}%</text>'
        )
    svg.append("</g></svg>")
    (ROOT / "reference" / "returns.svg").write_text("\n".join(svg) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
