import sys
from playwright.sync_api import sync_playwright
html, out, fps, n, w, h = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6])
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": w, "height": h})
    pg.goto("file://" + html); pg.evaluate("document.fonts.ready"); pg.wait_for_timeout(400)
    for i in range(n):
        pg.evaluate("t => window.seek(t)", i / fps)
        pg.screenshot(path=f"{out}/{i:05d}.png", omit_background=True)
    b.close()
