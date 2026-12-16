# Gera os cards de redes sociais a partir de card.html (rode com tests/render: ver card/render.sh)
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=1)
    pg.goto("file:///card/card.html", wait_until="networkidle")
    pg.wait_for_timeout(500)
    pg.screenshot(path="/out/card.png")
    pg.screenshot(path="/out/card.jpg", type="jpeg", quality=88)
    b.close()

# ícones em PNG (apple-touch-icon e favicon para quem não lê SVG)
with sync_playwright() as p:
    b = p.chromium.launch()
    for size, name in ((512, "icon-512.png"), (180, "apple-touch-icon.png"), (32, "favicon-32.png")):
        pg = b.new_page(viewport={"width": size, "height": size})
        pg.set_content('<html><body style="margin:0;background:transparent"><img src="file:///card/logo.svg" style="width:%dpx;height:%dpx;display:block"></body></html>' % (size, size))
        pg.wait_for_timeout(200)
        pg.screenshot(path="/out/" + name, omit_background=True)
    b.close()
