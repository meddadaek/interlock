"""Inline web/ into a single self-contained demo.html.

The console normally fetches the contract JSON over HTTP. This bundles the
mock payload in as a literal so the file works from disk or over email --
which is how it reaches a clinician for review.
"""
from pathlib import Path

root = Path(__file__).parent
web = root / "web"

html = (web / "console.html").read_text(encoding="utf-8")
css = (web / "styles.css").read_text(encoding="utf-8")
js = (web / "app.js").read_text(encoding="utf-8")
data = (web / "mock" / "queue.json").read_text(encoding="utf-8")

# Serve the payload from a literal instead of fetch().
js = js.replace(
    "const SOURCE = 'mock/queue.json';",
    "const EMBEDDED = " + data.strip() + ";\nconst SOURCE = null;",
)
js = js.replace(
    """  let data;
  try {
    const res = await fetch(SOURCE, { cache: 'no-store' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    data = await res.json();
  } catch (err) {
    $('#detail').innerHTML =
      `<div class="empty"><div class="empty-mark"></div>
       <p>Could not load ${esc(SOURCE)} — ${esc(err.message)}.<br>
       Serve this directory over HTTP rather than opening the file directly.</p></div>`;
    return;
  }
""",
    "  const data = EMBEDDED;\n",
)

html = html.replace(
    '<link rel="stylesheet" href="styles.css">',
    "<style>\n" + css + "\n</style>",
)
html = html.replace(
    '<script src="app.js"></script>',
    "<script>\n" + js + "\n</script>",
)

out = root / "demo.html"
out.write_text(html, encoding="utf-8")
print(f"wrote {out}  ({out.stat().st_size / 1024:.1f} KB)")
