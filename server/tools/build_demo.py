#!/usr/bin/env python3
"""Bundle the web UI with an in-browser mock API into one self-contained HTML
file (no server, sample data only). Used for the interactive preview.

    python3 tools/build_demo.py preview/medvault-preview.html
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"


def main(out: str) -> None:
    css = (STATIC / "styles.css").read_text()
    app = (STATIC / "app.js").read_text()
    labs = (STATIC / "labs.js").read_text()
    dental = (STATIC / "dental.js").read_text()
    vaccines = (STATIC / "vaccines.js").read_text()
    vitals = (STATIC / "vitals.js").read_text()
    demo = (ROOT / "tools" / "demo" / "demo.js").read_text()
    icon = (STATIC / "icon.svg").read_text()
    import base64
    import json

    sys.path.insert(0, str(ROOT))
    from app import vaccinecodes as vc
    from app import vitalranges as vt

    # VacTrack's catalog and reminder rules, so the preview needs no copy of them.
    vax = json.dumps({
        "info": {"ocr": True, "groups": vc.group_list(), "vaccines": vc.catalog(), "sites": vc.SITES, "routes": vc.ROUTES,
                 "cvx": [{"code": k, "name": v, "groups": vc.groups_for_cvx(k)} for k, v in sorted(vc.CVX_NAMES.items(), key=lambda kv: kv[1])]},
        "rules": vc.RULES, "code_rules": vc.CODE_RULES, "cvx_groups": {k: vc.groups_for_cvx(k) for k in vc.CVX_NAMES},
    })

    favicon = "data:image/svg+xml;base64," + base64.b64encode(icon.encode()).decode()
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MedVault preview</title>
<link rel="icon" href="{favicon}">
<style>
{css}
</style>
</head>
<body>
<div id="app" aria-live="polite"></div>
<div id="toast" role="status"></div>
<script>
const VAX = {vax};
const VIT = {json.dumps(vt.info())};
{demo}
</script>
<script>
{app}
</script>
<script>
{labs}
</script>
<script>
{dental}
</script>
<script>
{vaccines}
</script>
<script>
{vitals}
</script>
</body>
</html>
"""
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(html)
    print(f"wrote {out} ({len(html):,} bytes)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "preview/medvault-preview.html")
