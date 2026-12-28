# Diagram sources and exports

[Architecture](../../ARCHITECTURE.md) · [Offline tour](../tour.html)

The original diagrams cover [hosted topology](hosted.svg),
[application structure](application.svg), [IAM access](access.svg),
[data layout](data.svg), [create](create.svg),
[conditional writes](conditional.svg), [pagination](pagination.svg),
[telemetry](telemetry.svg), and [release](release.svg). Every SVG has an
accessible title and description; the HTML also gives text equivalents and
context for the branches. Colors are accompanied by explicit role labels.

Edit [`diagrams.json`](diagrams.json) to change a diagram or tour text. Each
node lists its ID, grid column and row (zero-based), role, label, and up to two
short notes. Each arrow names two node IDs. The source also contains the
narrative summary, takeaway and companion guide for each stop. Check any
changed behavior against the contract, the application and the SAM definition
before updating the diagram.

From the repository root, using Python 3 and only its standard library:

```sh
python3 docs/diagrams/render.py
python3 docs/diagrams/render.py --check
```

Commit changed sources and generated files together. Open `docs/tour.html`
directly in a browser, including at a narrow viewport and with the network
disabled. The page has no script, external fonts, or fetched assets; all nine
SVGs and the text are embedded. Repository-guide links are optional while
offline. The generated SVGs can also be opened or downloaded on their own.
