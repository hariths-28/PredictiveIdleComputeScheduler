"""The dashboard in a real browser: it logs in, runs a job, and never shows anyone's text as HTML.

Needs MySQL, `pip install playwright` and `playwright install chromium`; skipped without them.
"""

import os
import re

import pytest

pytestmark = pytest.mark.mysql
playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect

ATTACK = '<img src=x onerror="window.hacked=1">'


@pytest.fixture
def page(server):
    """A browser tab that fails the test on any script error or request to another site."""
    problems = []
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("IDLEGRID_TEST_BROWSER"))
        tab = browser.new_page(viewport={"width": 1280, "height": 720})
        tab.set_default_timeout(15_000)
        expect.set_options(timeout=20_000)
        tab.on("pageerror", lambda error: problems.append(str(error)))
        tab.on(
            "request",
            lambda r: r.url.startswith(("http", "ws")) and server.url not in r.url and problems.append(r.url),
        )
        yield tab
        browser.close()
    assert not problems


def log_in(page, server, token):
    page.goto(server.url)
    page.get_by_label("Token").fill(token)
    page.get_by_role("button", name="Log in").click()


def test_a_wrong_token_is_refused(page, server):
    log_in(page, server, "wrong")
    expect(page.get_by_text("That token is not known")).to_be_visible()


def test_every_page_and_the_life_of_a_job(page, server, people, submit, fleet):
    server.grid.fleet = fleet(2)  # makes the "Owner comes back" button work
    log_in(page, server, people["admin"])
    expect(page.locator(".card")).to_have_count(2)

    job_id = submit(
        "import time\nfor i in range(80):\n    print('line', i, flush=True)\n    time.sleep(0.1)",
        job_name=ATTACK,
    )
    page.goto(f"{server.url}/#/jobs/{job_id}")
    expect(page.locator("#log")).to_contain_text("line 5")
    laptop = page.locator(".tile b", has_text="Simulated").inner_text()

    page.get_by_label("Pages").get_by_role("link", name="Laptops").click()
    card = page.locator(".card", has_text=laptop)
    card.get_by_role("button", name="Owner comes back").click()
    expect(card).to_contain_text("Paused for the owner")
    card.get_by_role("button", name="Owner leaves").click()

    page.goto(f"{server.url}/#/jobs/{job_id}")
    expect(page.locator(".title .badge")).to_contain_text("Completed")
    expect(page.locator("#log")).to_contain_text("line 79")
    log = page.locator("#log").inner_text()
    assert len(re.findall(r"^line 0$", log, re.M)) == 1, "text is missing or shown twice"
    with page.expect_download() as download:
        page.get_by_role("button", name="Download result").click()
    assert download.value.suggested_filename == f"result_{job_id}.zip"

    for name, text in (
        ("Jobs", ATTACK),
        ("Tuning", "No studies yet"),
        ("Experiments", "No runs yet"),
        ("Settings", "Admin (admin)"),
    ):
        page.get_by_label("Pages").get_by_role("link", name=name).click()
        expect(page.locator("#page")).to_contain_text(text)
    assert page.evaluate("window.hacked") is None

    page.get_by_label("Scheduling policy").select_option("predictive")
    expect(page.get_by_text("Policy is now predictive")).to_be_visible()
    assert server.grid.cfg.scheduler.policy == "predictive"
    page.get_by_role("button", name="Log out").click()
    expect(page.get_by_label("Token")).to_be_visible()
