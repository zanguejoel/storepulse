"""Build the static demo site that Vercel serves from site/.

Runs the full demo (mock APIs -> warehouse -> reports -> checks) and copies the
dashboard and CSV exports into site/, with a small banner saying it is demo data.

    uv run python scripts/build_site.py
"""

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
REPO = "https://github.com/zanguejoel/storepulse"

BANNER = f"""
<div style="font:14px/1.5 system-ui,sans-serif;background:#111827;color:#e5e7eb;padding:10px 16px;display:flex;flex-wrap:wrap;gap:8px 18px;align-items:center;justify-content:center">
  <strong>StorePulse live demo</strong>
  <span>A fictional supplement store with a year of generated data and planted problems. No real customer data.</span>
  <a href="/reports/" style="color:#93c5fd">CSV exports</a>
  <a href="{REPO}" style="color:#93c5fd" target="_blank" rel="noreferrer">Source on GitHub</a>
</div>
"""


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "demo"
        subprocess.run(["uv", "run", "storepulse", "demo", "--out", str(out)], cwd=ROOT, check=True)
        if SITE.exists():
            shutil.rmtree(SITE)
        (SITE / "reports").mkdir(parents=True)
        html = (out / "dashboard.html").read_text(encoding="utf-8")
        html = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + BANNER, html, count=1)
        (SITE / "index.html").write_text(html, encoding="utf-8")
        csvs = sorted((out / "reports").glob("*.csv"))
        for csv in csvs:
            shutil.copy(csv, SITE / "reports" / csv.name)
        links = "\n".join(f'<li><a href="{c.name}">{c.name}</a></li>' for c in csvs)
        (SITE / "reports" / "index.html").write_text(
            "<!doctype html><meta charset=utf-8><title>StorePulse CSV exports</title>"
            '<body style="font:16px/1.6 system-ui,sans-serif;max-width:640px;margin:40px auto;padding:0 16px">'
            f'<h1>CSV exports</h1><ul>{links}</ul><p><a href="/">Back to the dashboard</a></p>',
            encoding="utf-8",
        )
    print(f"Site written to {SITE}")


if __name__ == "__main__":
    main()
