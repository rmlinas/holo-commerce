from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
API_SCRIPT = """async ({method, path, body, headers}) => {
  const requestHeaders = {Accept: 'application/json', ...(headers || {})};
  if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) requestHeaders['X-CSRF-Token'] = HoloSession.csrf || '';
  if (HoloSession.bearer) requestHeaders.Authorization = `Bearer ${HoloSession.bearer}`;
  let requestBody = body;
  if (body !== null && typeof body !== 'string') {
    requestHeaders['Content-Type'] = 'application/json';
    requestBody = JSON.stringify(body);
  } else if (typeof body === 'string') requestHeaders['Content-Type'] = 'application/json';
  const response = await fetch(path, {method, headers: requestHeaders, body: requestBody, credentials: 'same-origin'});
  const text = await response.text();
  let data;
  try { data = JSON.parse(text); } catch { data = text; }
  return {status: response.status, data};
}"""


@pytest.fixture
def live_server(tmp_path: Path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    environment = os.environ.copy()
    environment.update(
        {
            "HOLO_ENV": "test",
            "HOLO_DATA_DIR": str(tmp_path),
            "HOLO_DEMO_MODE": "true",
            "HOLO_SECRET_KEY": "browser-test-secret-with-at-least-32-characters",
            "HOLO_TELEGRAM_BOT_TOKEN": "123456:synthetic-browser-token",
            "HOLO_TELEGRAM_WEBHOOK_SECRET": "synthetic-browser-webhook-secret",
            "HOLO_PAYMENTS_TEST_SECRET": "synthetic-browser-payment-secret-32-characters",
        }
    )
    log = (tmp_path / "uvicorn.log").open("w")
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
            if process.poll() is not None:
                raise RuntimeError("Browser test server stopped during startup")
            try:
                with urllib.request.urlopen(base + "/api/health", timeout=0.2) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Browser test server did not become ready")
        yield base
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()


def browser_api(page, method, path, body=None, headers=None):
    return page.evaluate(
        API_SCRIPT, {"method": method, "path": path, "body": body, "headers": headers or {}}
    )


async def async_browser_api(page, method, path, body=None, headers=None):
    return await page.evaluate(
        API_SCRIPT, {"method": method, "path": path, "body": body, "headers": headers or {}}
    )


def buyer_login(page, base, email="buyer@holo.test", password="HoloBuyer!2026"):
    page.goto(base + "/#/account", wait_until="networkidle")
    page.get_by_role("button", name="Sign in or create account").click()
    page.locator("#login-form input[name=email]").fill(email)
    page.locator("#login-form input[name=password]").fill(password)
    page.locator("#login-form button[type=submit]").click()
    page.get_by_text("Optional AI personalization").wait_for()


def admin_login(page, base, email="owner@holo.test", password="HoloDemo!2026"):
    page.goto(base + "/admin", wait_until="networkidle")
    page.locator("#admin-login-form input[name=email]").fill(email)
    page.locator("#admin-login-form input[name=password]").fill(password)
    page.locator("#admin-login-form button[type=submit]").click()
    page.locator("#admin-app").wait_for()


async def async_buyer_login(page, base, email, password):
    await page.goto(base + "/#/account", wait_until="networkidle")
    await page.get_by_role("button", name="Sign in or create account").click()
    await page.locator("#login-form input[name=email]").fill(email)
    await page.locator("#login-form input[name=password]").fill(password)
    await page.locator("#login-form button[type=submit]").click()
    await page.get_by_text("Optional AI personalization").wait_for()


async def async_admin_login(page, base, email, password):
    await page.goto(base + "/admin", wait_until="networkidle")
    await page.locator("#admin-login-form input[name=email]").fill(email)
    await page.locator("#admin-login-form input[name=password]").fill(password)
    await page.locator("#admin-login-form button[type=submit]").click()
    await page.locator("#admin-app").wait_for()


def address():
    return {
        "name": "Synthetic Buyer",
        "line1": "1 Example Street",
        "line2": "",
        "city": "Vilnius",
        "postal_code": "LT-01000",
        "country": "LT",
    }


def test_browser_full_purchase_merchant_ai_and_account_switch(live_server):
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: errors.append(message.text) if message.type == "error" else None,
        )
        buyer_login(page, live_server)
        page.goto(live_server + "/#/product/1", wait_until="networkidle")
        page.get_by_role("button", name="Add to cart").click()
        page.get_by_text("added to your cart").wait_for()
        page.goto(live_server + "/#/cart", wait_until="networkidle")
        page.get_by_role("link", name="Continue to checkout").click()
        page.locator("#quote-form input[name=line1]").fill("1 Example Street")
        page.locator("#quote-form input[name=city]").fill("Vilnius")
        page.locator("#quote-form input[name=postal_code]").fill("LT-01000")
        page.get_by_role("button", name="Review server quote").click()
        page.locator("#place-order").wait_for()
        page.locator("#place-order").click()
        page.get_by_text("Order created atomically").wait_for()
        order_number = page.locator(".empty-state h1").inner_text()
        page.get_by_role("button", name="Simulate signed payment").click()
        page.wait_for_url("**/#/orders")
        page.get_by_text("paid", exact=True).first.wait_for()
        admin = browser.new_page(viewport={"width": 1440, "height": 1000})
        admin.on("pageerror", lambda error: errors.append(str(error)))
        admin.on(
            "console",
            lambda message: errors.append(message.text) if message.type == "error" else None,
        )
        admin_login(admin, live_server)
        admin.get_by_role("button", name="Orders", exact=True).click()
        admin.get_by_text(order_number, exact=True).wait_for()
        card = admin.locator(".order-card").filter(has_text=order_number)
        card.locator("select[name=status]").select_option("fulfilled")
        card.get_by_role("button", name="Apply transition").click()
        admin.get_by_text("Order transition applied.").wait_for()
        admin.get_by_role("button", name="AI approval").click()
        admin.get_by_role("button", name="Create reviewable plan").click()
        admin.get_by_role("button", name="Approve immutable plan").first.wait_for()
        admin.get_by_role("button", name="Approve immutable plan").first.click()
        admin.get_by_text("Plan approved.").wait_for()
        page.goto(live_server + "/#/account", wait_until="networkidle")
        page.get_by_role("button", name="Switch account").click()
        page.locator("#login-form input[name=email]").fill("other@holo.test")
        page.locator("#login-form input[name=password]").fill("HoloOther!2026")
        page.locator("#login-form button[type=submit]").click()
        page.get_by_text("Optional AI personalization").wait_for()
        page.goto(live_server + "/#/orders", wait_until="networkidle")
        page.get_by_role("heading", name="No orders yet").wait_for()
        mobile = browser.new_page(viewport={"width": 390, "height": 844})
        mobile.goto(live_server, wait_until="networkidle")
        assert mobile.locator(".product-card").count() == 6
        assert mobile.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )
        browser.close()
    assert errors == []


def test_browser_retries_quote_conflict_and_webhook_replay(live_server):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        buyer = browser.new_page()
        buyer_login(buyer, live_server)
        added = browser_api(buyer, "PUT", "/api/cart/items/1", {"quantity": 1})
        assert added["status"] == 200
        quote = browser_api(
            buyer,
            "POST",
            "/api/checkout/quote",
            {"address": address(), "shipping_method_id": 1, "payment_method": "test"},
        )["data"]
        payload = {
            "quote_id": quote["id"],
            "quote_hash": quote["quote_hash"],
            "idempotency_key": "browser-retry-0001",
        }
        first = browser_api(buyer, "POST", "/api/checkout/orders", payload)
        retry = browser_api(buyer, "POST", "/api/checkout/orders", payload)
        assert first["status"] == retry["status"] == 201
        assert first["data"]["id"] == retry["data"]["id"]
        assert retry["data"]["idempotent_replay"] is True
        order_id = first["data"]["id"]
        simulation = browser_api(
            buyer, "POST", "/api/payments/test/simulate", {"order_id": order_id, "outcome": "paid"}
        )["data"]
        webhook_headers = {"X-HOLO-Signature": simulation["signature"]}
        paid = browser_api(
            buyer, "POST", "/api/payments/test/webhook", simulation["raw_body"], webhook_headers
        )
        replay = browser_api(
            buyer, "POST", "/api/payments/test/webhook", simulation["raw_body"], webhook_headers
        )
        assert paid["status"] == 200
        assert replay["status"] == 200
        assert replay["data"]["duplicate"] is True
        browser_api(buyer, "PUT", "/api/cart/items/1", {"quantity": 1})
        second_quote = browser_api(
            buyer,
            "POST",
            "/api/checkout/quote",
            {"address": address(), "shipping_method_id": 1, "payment_method": "test"},
        )["data"]
        owner = browser.new_page()
        admin_login(owner, live_server)
        products = browser_api(owner, "GET", "/api/admin/products?q=Aurora")["data"]["items"]
        variant = products[0]["variants"][0]
        changed = browser_api(
            owner,
            "PATCH",
            f"/api/admin/variants/{variant['id']}",
            {
                "attributes": variant["attributes"],
                "price_cents": variant["price"]["cents"] + 100,
                "stock": variant["stock"],
                "low_stock_threshold": variant["low_stock_threshold"],
                "active": True,
                "expected_revision": variant["revision"],
            },
        )
        assert changed["status"] == 200
        conflict = browser_api(
            buyer,
            "POST",
            "/api/checkout/orders",
            {
                "quote_id": second_quote["id"],
                "quote_hash": second_quote["quote_hash"],
                "idempotency_key": "browser-conflict-0001",
            },
        )
        assert conflict["status"] == 409
        assert conflict["data"]["error"]["code"] == "quote_conflict"
        browser.close()


def test_browser_concurrent_inventory_and_role_revoke(live_server):
    async def scenario():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            first = await browser.new_page()
            second = await browser.new_page()
            owner = await browser.new_page()
            staff = await browser.new_page()
            await async_buyer_login(first, live_server, "buyer@holo.test", "HoloBuyer!2026")
            await async_buyer_login(second, live_server, "other@holo.test", "HoloOther!2026")
            await async_admin_login(owner, live_server, "owner@holo.test", "HoloDemo!2026")
            await async_admin_login(staff, live_server, "staff@holo.test", "HoloStaff!2026")
            changed = await async_browser_api(
                owner,
                "PATCH",
                "/api/admin/variants/1",
                {
                    "attributes": {"Option": "Black"},
                    "price_cents": 12900,
                    "stock": 1,
                    "low_stock_threshold": 5,
                    "active": True,
                    "expected_revision": 1,
                },
            )
            assert changed["status"] == 200
            quotes = []
            for page in (first, second):
                assert (await async_browser_api(page, "PUT", "/api/cart/items/1", {"quantity": 1}))[
                    "status"
                ] == 200
                quote = await async_browser_api(
                    page,
                    "POST",
                    "/api/checkout/quote",
                    {"address": address(), "shipping_method_id": 1, "payment_method": "test"},
                )
                assert quote["status"] == 201
                quotes.append(quote["data"])
            payloads = [
                {
                    "quote_id": quotes[0]["id"],
                    "quote_hash": quotes[0]["quote_hash"],
                    "idempotency_key": "browser-race-first-0001",
                },
                {
                    "quote_id": quotes[1]["id"],
                    "quote_hash": quotes[1]["quote_hash"],
                    "idempotency_key": "browser-race-second-0001",
                },
            ]
            responses = await asyncio.gather(
                async_browser_api(first, "POST", "/api/checkout/orders", payloads[0]),
                async_browser_api(second, "POST", "/api/checkout/orders", payloads[1]),
            )
            assert sorted(response["status"] for response in responses) == [201, 409]
            products = await async_browser_api(owner, "GET", "/api/admin/products?q=Aurora")
            assert products["data"]["items"][0]["variants"][0]["stock"] == 0
            staff_users = await async_browser_api(owner, "GET", "/api/admin/staff")
            staff_user = next(
                user for user in staff_users["data"]["items"] if user["email"] == "staff@holo.test"
            )
            revoked = await async_browser_api(
                owner,
                "PATCH",
                f"/api/admin/staff/{staff_user['id']}",
                {"active": False, "role": "staff", "expected_revision": staff_user["revision"]},
            )
            assert revoked["status"] == 200
            denied = await async_browser_api(staff, "GET", "/api/admin/dashboard")
            assert denied["status"] == 401
            await browser.close()

    asyncio.run(scenario())
