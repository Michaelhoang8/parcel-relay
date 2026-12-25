"""Hosted-only Chromium workflow, native download, screenshots and recording."""

import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading

if os.environ.get("CI") != "true":
    raise SystemExit("Browser automation is hosted-CI-only; local QA uses a browser.")

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from verify_transfer import verify_export


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def mobile_geometry(page, tab):
    page.get_by_role("tab", name=tab, exact=True).click()
    geometry = page.evaluate(
        """() => ({
            client: document.documentElement.clientWidth,
            scroll: document.documentElement.scrollWidth,
            font: getComputedStyle(document.body).fontFamily,
            fonts: document.fonts.status,
            children: [...document.querySelectorAll('.attempt > *, .attempt-summary, .trace, #detail-content > *')].map(node => {
                const box = node.getBoundingClientRect();
                return {className:node.className, left:box.left, right:box.right,
                        width:box.width, client:node.clientWidth, scroll:node.scrollWidth};
            })
        })"""
    )
    assert geometry["scroll"] <= geometry["client"] + 1, geometry
    assert "Text" in geometry["font"] and geometry["fonts"] == "loaded"
    assert all(
        child["left"] >= -1 and child["right"] <= geometry["client"] + 1
        for child in geometry["children"]
    ), geometry
    return geometry


def main():
    output = ROOT / ".runtime/browser-artifacts"
    output.mkdir(parents=True, exist_ok=True)
    workspace = ROOT / ".runtime/browser-workspace"
    subprocess.run(
        [sys.executable, "scripts/seed_demo.py", "--workspace", str(workspace)],
        cwd=ROOT,
        check=True,
        timeout=120,
    )
    log = (output / "server.log").open("wb")
    child = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "relay.server",
            "--workspace",
            str(workspace),
            "--port",
            "0",
        ],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=log,
    )
    errors, failed, network = [], [], []
    try:
        ready = queue.Queue()
        threading.Thread(
            target=lambda: ready.put(child.stdout.readline(4096)), daemon=True
        ).start()
        base = json.loads(ready.get(timeout=10))["url"]
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(
                viewport={"width": 1440, "height": 1000},
                record_video_dir=str(output / "video"),
                record_video_size={"width": 1440, "height": 1000},
                accept_downloads=True,
            )
            context.tracing.start(screenshots=True, snapshots=True, sources=True)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on(
                "console",
                lambda message: errors.append(message.text)
                if message.type in ("warning", "error")
                else None,
            )
            page.on(
                "requestfailed",
                lambda request: failed.append(
                    {"url": request.url, "failure": request.failure}
                ),
            )
            page.on(
                "response",
                lambda response: network.append(
                    {"url": response.url, "status": response.status}
                ),
            )
            try:
                page.goto(base, wait_until="networkidle")
                expect(page.locator("#run-state")).to_have_text("All here")
                expect(page.locator("#resume")).to_be_hidden()
                expect(page.locator("#cancel")).to_be_hidden()
                page.locator('.instance-row[data-slice="4"]').click()
                expect(page.locator("#center")).to_have_value("315")
                expect(page.locator("#width")).to_have_value("679")
                expect(page.locator(".attempt")).to_have_count(2)
                page.locator(".attempt details").first.locator("summary").click()
                page.wait_for_timeout(1900)
                expect(page.locator(".attempt details").first).to_have_attribute(
                    "open", ""
                )
                page.locator(".attempt details").first.locator("summary").click()
                page.screenshot(path=str(output / "lost-response.png"), full_page=True)
                page.get_by_role("button", name="Send the pictures", exact=True).click()
                page.get_by_label("Call it", exact=True).fill(
                    "Hosted browser / native lost response"
                )
                page.get_by_role(
                    "combobox", name="What goes wrong", exact=True
                ).select_option(
                    "lost-response"
                )
                page.get_by_role(
                    "combobox", name="Which picture", exact=True
                ).select_option(
                    "4"
                )
                page.get_by_role(
                    "button", name="Send them", exact=True
                ).click()
                expect(page.locator("#run-title")).to_have_text(
                    "Hosted browser / native lost response"
                )
                expect(page.locator("#run-state")).to_have_text(
                    "All here", timeout=60000
                )
                expect(page.locator("#run-summary")).to_contain_text(
                    "13 files arrived"
                )
                selected = page.locator("#history").input_value()
                page.get_by_role("button", name="Write a note", exact=True).click()
                page.get_by_role(
                    "combobox", name="Where it stands", exact=True
                ).select_option(
                    "explained"
                )
                page.get_by_label("What happened, and what’s next", exact=True).fill(
                    "Authored response suppression caused a retry. One valid duplicate and one accepted UID remain."
                )
                page.get_by_role("button", name="Save", exact=True).click()
                expect(page.locator("#review-dialog")).not_to_be_visible()
                page.get_by_role("tab", name="Final count", exact=True).click()
                expect(page.locator("#detail-content tbody tr")).to_have_count(12)
                page.screenshot(path=str(output / "reconciliation.png"), full_page=True)
                with page.expect_download() as info:
                    page.get_by_role("link", name="Download", exact=True).click()
                destination = output / "browser-study.json"
                info.value.save_as(destination)
                exported = json.loads(destination.read_bytes())
                assert exported["run"]["id"] == selected
                save(
                    output / "browser-oracle.json",
                    verify_export(
                        exported,
                        workspace / "runs" / selected / "receiver/incoming",
                        workspace / "relay.sqlite",
                    ),
                )
                page.get_by_role("button", name="About the pictures", exact=True).click()
                expect(
                    page.get_by_role(
                        "dialog", name="About the pictures", exact=True
                    )
                ).to_be_visible()
                page.screenshot(path=str(output / "source.png"))
                page.locator("#source-dialog .close").click()
                page.locator("#history").select_option(
                    label="A changed picture, same ID (Needs a person)"
                )
                expect(page.locator("#run-state")).to_have_text("Needs a person")
                page.get_by_role("button", name="Carry on", exact=True).click()
                expect(page.locator("#run-state")).to_have_text(
                    "All here", timeout=60000
                )
                expect(page.locator("#run-summary")).to_contain_text(
                    "13 files arrived"
                )
                page.locator('.instance-row[data-slice="4"]').click()
                page.get_by_role("tab", name="Each try", exact=True).click()
                expect(page.locator(".attempt")).to_have_count(2)
                expect(page.locator(".attempt-summary").first).to_contain_text(
                    "the picture was changed"
                )
                assert (
                    page.locator(".attempt .trace").first.locator(".trace-item").count()
                    >= 5
                )
                mobile_run = page.locator("#history").input_value()
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("window.scrollTo(0,0)")
                expect(page.locator("#phantom")).to_be_visible()
                geometry = mobile_geometry(page, "Each try")
                page.screenshot(path=str(output / "mobile.png"), full_page=True)
                mobile_tabs = {"Each try": geometry}
                for tab in ("Final count", "Set aside"):
                    mobile_tabs[tab] = mobile_geometry(page, tab)
                    page.screenshot(
                        path=str(output / f"mobile-{tab.lower().replace(" ", "-")}.png"), full_page=True
                    )
                page.set_viewport_size({"width": 1440, "height": 1000})
                page.get_by_role("link", name="Try to lose one", exact=True).click()
                page.get_by_role("button", name="Send it again", exact=True).click()
                page.get_by_role("button", name="Compare them", exact=True).click()
                page.get_by_role("button", name="Check all 12 IDs", exact=True).click()
                expect(page.locator("#sum")).to_contain_text("No other rules do better")
                page.screenshot(path=str(output / "light-box.png"), full_page=True)
                assert not errors and not failed, (errors, failed)
                assert all(row["status"] < 400 for row in network), network
                save(
                    output / "result.json",
                    {
                        "passed": True,
                        "run_id": selected,
                        "geometry": geometry,
                        "recovered_conflict_mobile_run": mobile_run,
                        "mobile_tabs": mobile_tabs,
                        "console_errors_or_warnings": errors,
                        "failed_requests": failed,
                        "network": network,
                        "scope": "Actual hosted Chromium/native DCMTK workflow. No local browser automation.",
                    },
                )
            except BaseException:
                page.screenshot(path=str(output / "failure.png"), full_page=True)
                save(
                    output / "failure-state.json",
                    {"errors": errors, "failed": failed, "network": network},
                )
                raise
            finally:
                context.tracing.stop(path=str(output / "trace.zip"))
                video = page.video
                context.close()
                if video:
                    video.save_as(str(output / "recording.webm"))
                browser.close()
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
        child.stdout.close()
        log.close()


if __name__ == "__main__":
    main()
