#!/usr/bin/env python3
"""Export the checked-in diagram source as accessible SVG and an offline tour."""

import argparse
import json
from html import escape
from pathlib import Path


HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 242, 88
STEP_X, STEP_Y = 274, 132
MARGIN = 18
ROLES = {
    "actor": ("Caller / observer", "#dceefd", "#2372a6"),
    "gate": ("Guard / boundary", "#fff0ce", "#8d5600"),
    "work": ("Operation / result", "#e0f6ee", "#20755e"),
    "data": ("Storage / data", "#eee7fa", "#6750a4"),
    "stop": ("Rejection / stop", "#ffe4e3", "#9d3e40"),
}
SVG_STYLE = """
    .canvas { fill: #f8fafc; }
    .box { stroke-width: 1.5; }
    text { font-family: system-ui, sans-serif; fill: #14283b; }
    .role { font-size: 11px; font-weight: 700; letter-spacing: 0.045em; }
    .label { font-size: 17px; font-weight: 700; }
    .note { font-size: 14px; }
    .link { fill: none; stroke: #344a60; stroke-width: 2; }
    .rejection { stroke-dasharray: 4 3; }
"""

TOUR_STYLE = """
    :root {
      color-scheme: light dark;
      --ink: #132d41;
      --paper: #f3f7fa;
      --surface: #fff;
      --muted: #3e566b;
      --line: #c4d2de;
      --link: #075d90;
      --banner: #132d41;
    }
    @media (prefers-color-scheme: dark) {
      :root {
        --ink: #edf4fa;
        --paper: #101c27;
        --surface: #172a39;
        --muted: #b9ccdb;
        --line: #42586b;
        --link: #a7dbff;
      }
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font: 1rem/1.6 system-ui, sans-serif;
    }
    .wrap { max-width: 62rem; margin-inline: auto; padding-inline: 1rem; }
    header { background: var(--banner); color: #f4f9ff; padding: 2rem 0; }
    header p { margin: .25rem 0; }
    h1 { font-size: clamp(2rem, 5vw, 3.25rem); line-height: 1.12; margin: .3rem 0; }
    h2 { font-size: 1.45rem; line-height: 1.2; margin-top: 0; }
    .eyebrow {
      font-size: .82rem;
      font-weight: 750;
      letter-spacing: .12em;
      text-transform: uppercase;
    }
    a { color: var(--link); text-underline-offset: .17em; }
    a:focus-visible { outline: .18rem solid currentColor; outline-offset: .22rem; }
    nav { padding-top: 1.5rem; }
    nav ol { display: flex; flex-wrap: wrap; gap: .55rem 1.8rem; padding-left: 1.4rem; }
    section {
      padding: clamp(1rem, 3vw, 2rem);
      margin-block: 1.2rem;
      border: 1px solid var(--line);
      border-radius: .75rem;
      background: var(--surface);
    }
    section:target { outline: .18rem solid var(--link); outline-offset: .14rem; }
    figure { margin: 1.25rem 0; }
    svg { display: block; width: 100%; height: auto; border-radius: .45rem; }
    figcaption { margin-top: .75rem; color: var(--muted); }
    .section-links { display: flex; flex-wrap: wrap; gap: .5rem 1.25rem; }
    footer { padding-bottom: 2rem; color: var(--muted); }
    .skip { position: absolute; transform: translateY(-200%); }
    .skip:focus {
      transform: none;
      padding: .5rem;
      background: var(--surface);
    }
    @media print {
      header { background: white; color: black; }
      nav, .section-links { display: none; }
      section, figure { break-inside: avoid; }
    }
"""


def coordinates(node):
    return MARGIN + node[1] * STEP_X, MARGIN + node[2] * STEP_Y


def arrow(source, target, marker):
    sx, sy = coordinates(source)
    tx, ty = coordinates(target)
    if source[2] == target[2]:
        turn = 1 if tx > sx else -1
        x1 = sx + (WIDTH if turn == 1 else 0)
        x2 = tx + (-3 if turn == 1 else WIDTH + 3)
        y1 = y2 = sy + HEIGHT // 2
    else:
        x1, x2 = sx + WIDTH // 2, tx + WIDTH // 2
        y1, y2 = sy + HEIGHT, ty - 3
    style = "link rejection" if target[3] == "stop" else "link"
    return (
        f'  <path class="{style}" d="M{x1} {y1} L{x2} {y2}" '
        f'marker-end="url(#{marker})"/>'
    )


def render_svg(diagram):
    key = diagram["id"]
    title = escape(diagram["title"])
    description = escape(diagram["summary"])
    nodes = {node[0]: node for node in diagram["nodes"]}
    width = MARGIN * 2 + STEP_X * max(node[1] for node in nodes.values()) + WIDTH
    height = MARGIN * 2 + STEP_Y * max(node[2] for node in nodes.values()) + HEIGHT
    marker = f"{key}-arrow"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}"',
        f'     viewBox="0 0 {width} {height}" role="img" aria-labelledby="{key}-title {key}-desc">',
        f'  <title id="{key}-title">{title}</title>',
        f'  <desc id="{key}-desc">{description}</desc>',
        f'  <style>{SVG_STYLE}  </style>',
        "  <defs>",
        f'    <marker id="{marker}" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">',
        '      <path d="M0 0 L7 3.5 L0 7 Z" fill="#344a60"/>',
        "    </marker>",
        "  </defs>",
        f'  <rect class="canvas" width="{width}" height="{height}" rx="14"/>',
    ]
    parts.extend(arrow(nodes[source], nodes[target], marker) for source, target in diagram["arrows"])
    for node in nodes.values():
        _, _, _, kind, label, *notes = node
        x, y = coordinates(node)
        role, fill, border = ROLES[kind]
        parts.extend(
            [
                f'  <g transform="translate({x} {y})">',
                f'    <rect class="box" width="{WIDTH}" height="{HEIGHT}" rx="9" fill="{fill}" stroke="{border}"/>',
                f'    <text class="role" x="13" y="18">{role.upper()}</text>',
                f'    <text class="label" x="13" y="41">{escape(label)}</text>',
            ]
        )
        for index, note in enumerate(notes):
            parts.append(f'    <text class="note" x="13" y="{61 + index * 16}">{escape(note)}</text>')
        parts.append("  </g>")
    return "\n".join([*parts, "</svg>", ""])


def render_tour(diagrams, svgs):
    nav = []
    sections = []
    for index, diagram in enumerate(diagrams, start=1):
        key = diagram["id"]
        title = escape(diagram["title"])
        nav.append(f'        <li><a href="#{key}">{title}</a></li>')
        sections.append(
            f"""    <section id="{key}" aria-labelledby="{key}-heading">
      <p class="eyebrow">Stop {index} of {len(diagrams)}</p>
      <h2 id="{key}-heading">{title}</h2>
      <p>{escape(diagram["summary"])}</p>
      <figure>
{svgs[key].rstrip()}
        <figcaption>{escape(diagram["takeaway"])}</figcaption>
      </figure>
      <p class="section-links">
        <a href="{escape(diagram["doc"], quote=True)}">Read more in the repository</a>
        <a href="#stops">Back to tour contents</a>
      </p>
    </section>"""
        )
    return f"""<!doctype html>
<!-- Generated from diagrams/diagrams.json by diagrams/render.py. -->
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Movies API · Offline architecture tour</title>
  <style>{TOUR_STYLE}  </style>
</head>
<body>
  <a class="skip" href="#content">Skip to tour content</a>
  <header>
    <div class="wrap">
      <p class="eyebrow">AWS serverless learning example</p>
      <h1>Movies API architecture tour</h1>
      <p>Follow a signed request through API Gateway and .NET Lambda, learn how
      DynamoDB writes and pages movie data, and trace the release gates.</p>
    </div>
  </header>
  <div class="wrap">
    <nav id="stops" aria-label="Tour contents">
      <h2>Explore nine stops</h2>
      <ol>
{chr(10).join(nav)}
      </ol>
    </nav>
  </div>
  <main class="wrap" id="content">
{chr(10).join(sections)}
  </main>
  <footer class="wrap">
    <p>This file contains the entire tour. Links to the guides work in a checkout
    but aren't needed for offline reading. The drawings describe the design,
    not observed performance or a verified AWS deployment.</p>
  </footer>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare generated bytes without writing")
    args = parser.parse_args()
    diagrams = json.loads((HERE / "diagrams.json").read_text(encoding="utf-8"))
    svgs = {diagram["id"]: render_svg(diagram) for diagram in diagrams}
    outputs = {HERE / f"{key}.svg": svg for key, svg in svgs.items()}
    outputs[HERE.parent / "tour.html"] = render_tour(diagrams, svgs)
    stale = []
    for path, text in outputs.items():
        data = text.encode("utf-8")
        if args.check:
            if not path.is_file() or data != path.read_bytes():
                stale.append(path.relative_to(HERE.parent))
        else:
            path.write_bytes(data)
    if stale:
        parser.exit(1, "Regenerate: " + ", ".join(map(str, stale)) + "\n")
    print(f"{'Checked' if args.check else 'Rendered'} {len(svgs)} SVGs and the offline tour.")


if __name__ == "__main__":
    main()
