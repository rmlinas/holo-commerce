from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
ADDRESS = {
    "name": "Synthetic Buyer",
    "line1": "1 Example Street",
    "line2": "",
    "city": "Vilnius",
    "postal_code": "LT-01000",
    "country": "LT",
}


def api(client: httpx.Client, method: str, path: str, csrf: str = "", **kwargs):
    headers = dict(kwargs.pop("headers", {}))
    if csrf:
        headers["X-CSRF-Token"] = csrf
    response = client.request(method, path, headers=headers, **kwargs)
    response.raise_for_status()
    return response


def create_demo_order(base: str) -> None:
    with httpx.Client(base_url=base, timeout=10) as client:
        login = api(
            client,
            "POST",
            "/api/auth/login",
            json={"email": "buyer@holo.test", "password": "HoloBuyer!2026"},
        ).json()
        csrf = login["csrf_token"]
        api(client, "PUT", "/api/cart/items/1", csrf, json={"quantity": 1})
        quote = api(
            client,
            "POST",
            "/api/checkout/quote",
            csrf,
            json={"address": ADDRESS, "shipping_method_id": 1, "payment_method": "test"},
        ).json()
        order = api(
            client,
            "POST",
            "/api/checkout/orders",
            csrf,
            json={
                "quote_id": quote["id"],
                "quote_hash": quote["quote_hash"],
                "idempotency_key": "screenshot-synthetic-order-0001",
            },
        ).json()
        simulation = api(
            client,
            "POST",
            "/api/payments/test/simulate",
            csrf,
            json={"order_id": order["id"], "outcome": "paid"},
        ).json()
        api(
            client,
            "POST",
            "/api/payments/test/webhook",
            content=simulation["raw_body"],
            headers={
                "Content-Type": "application/json",
                "X-HOLO-Signature": simulation["signature"],
            },
        )
    with httpx.Client(base_url=base, timeout=10) as client:
        login = api(
            client,
            "POST",
            "/api/auth/login",
            json={"email": "owner@holo.test", "password": "HoloDemo!2026"},
        ).json()
        csrf = login["csrf_token"]
        api(
            client,
            "PATCH",
            f"/api/admin/orders/{order['id']}/status",
            csrf,
            json={"status": "paid", "expected_revision": 1},
        ) if order["payment_method"] == "manual" else None
        api(
            client,
            "PATCH",
            f"/api/admin/orders/{order['id']}/status",
            csrf,
            json={"status": "fulfilled", "expected_revision": 2},
        )


def capture(page, path: Path, ready_selector: str) -> None:
    page.locator(ready_selector).first.wait_for(state="visible")
    page.wait_for_function(
        """() => [...document.images].every((image) => image.complete && image.naturalWidth > 0)
          && ![...document.querySelectorAll('.loading')].some((element) => element.offsetParent !== null)"""
    )
    page.evaluate("document.fonts.ready")
    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    ), f"Horizontal overflow while capturing {path.name}"
    page.screenshot(path=path, full_page=True)


def main() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    with tempfile.TemporaryDirectory() as temporary:
        environment = os.environ.copy()
        environment.update(
            {
                "HOLO_ENV": "test",
                "HOLO_DEMO_MODE": "true",
                "HOLO_DATA_DIR": temporary,
                "HOLO_SECRET_KEY": "screenshot-secret-with-at-least-32-characters",
                "HOLO_PAYMENTS_TEST_SECRET": "screenshot-payment-secret-32-characters",
            }
        )
        log_path = Path(temporary) / "uvicorn.log"
        with log_path.open("w") as log:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ],
                cwd=ROOT,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            base = f"http://127.0.0.1:{port}"
            try:
                for _ in range(100):
                    try:
                        with urllib.request.urlopen(base + "/api/health", timeout=0.2) as response:
                            if response.status == 200:
                                break
                    except OSError:
                        time.sleep(0.1)
                else:
                    raise RuntimeError("Screenshot server did not become ready")
                create_demo_order(base)
                errors = []
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True)
                    page = browser.new_page(viewport={"width": 1440, "height": 1000})
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on(
                        "console",
                        lambda message: (
                            errors.append(message.text) if message.type == "error" else None
                        ),
                    )
                    page.goto(base, wait_until="networkidle")
                    capture(
                        page,
                        ROOT / "docs" / "screenshots" / "storefront-desktop.png",
                        ".product-card",
                    )
                    page.goto(base + "/#/product/1", wait_until="networkidle")
                    capture(
                        page,
                        ROOT / "docs" / "screenshots" / "product-desktop.png",
                        ".product-detail",
                    )
                    mobile = browser.new_page(viewport={"width": 390, "height": 844})
                    mobile.goto(base, wait_until="networkidle")
                    capture(
                        mobile,
                        ROOT / "docs" / "screenshots" / "storefront-mobile.png",
                        ".product-card",
                    )
                    admin = browser.new_page(viewport={"width": 1440, "height": 1000})
                    admin.on("pageerror", lambda error: errors.append(str(error)))
                    admin.on(
                        "console",
                        lambda message: (
                            errors.append(message.text) if message.type == "error" else None
                        ),
                    )
                    admin.goto(base + "/admin", wait_until="networkidle")
                    admin.locator("#admin-login-form input[name=email]").fill("owner@holo.test")
                    admin.locator("#admin-login-form input[name=password]").fill("HoloDemo!2026")
                    admin.locator("#admin-login-form button[type=submit]").click()
                    capture(
                        admin,
                        ROOT / "docs" / "screenshots" / "admin-desktop.png",
                        ".metric-grid",
                    )
                    browser.close()
                if errors:
                    raise RuntimeError("Browser errors: " + "; ".join(errors))
                print("Captured four screenshots from the running application with synthetic data")
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    main()
