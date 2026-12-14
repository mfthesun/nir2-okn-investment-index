import os
import time
import html
import subprocess
import shutil
import sys
from pathlib import Path

# При необходимости задайте PLAYWRIGHT_BROWSERS_PATH извне.
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
out = root / "demo-recordings"
out.mkdir(exist_ok=True)
checks = subprocess.run(
    [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
    cwd=root,
    capture_output=True,
    text=True,
)
files = subprocess.check_output(["git", "status", "--short"], cwd=root, text=True)
evidence = (
    '<html lang="ru"><meta charset="utf-8"><body style="font:19px/1.5 monospace;padding:40px;color:#203b36;background:#f3f3ec"><h1>Проверка репозитория</h1><p>Фактический вывод локального запуска unittest, 03.11.2026</p><pre>'
    + html.escape(checks.stderr)
    + "</pre><h2>Основные файлы</h2><pre>app.py — локальный сервер\napp/ — браузерный интерфейс\nsrc/scenarios.py — сценарии и перебор\nsrc/scoring.py, src/finance.py — неизмененное ядро НИР2\nexamples/ — база, два сценария, 1000 повторов\ntests/ — проверки расчетов\ndocs/ — метод, соответствие заданию, видео</pre></body></html>"
)
(out / "verification.html").write_text(evidence)
with sync_playwright() as pw:
    b = pw.chromium.launch(
        executable_path=os.environ.get("BROWSER_EXECUTABLE")
        or shutil.which("google-chrome"),
        headless=True,
        args=["--no-sandbox"],
    )
    c = b.new_context(
        viewport={"width": 1440, "height": 1000},
        record_video_dir=str(out),
        record_video_size={"width": 1440, "height": 1000},
    )
    p = c.new_page()
    p.goto("http://127.0.0.1:8765")
    p.wait_for_selector("#ranking tbody tr")
    start = time.monotonic()

    def step(name, seconds):
        """
        Logs the elapsed time since start, rounded to the nearest second, followed
                  by a step label, then waits for the specified duration.

                  Elapsed time is measured with time.monotonic(). Output is flushed
                  immediately so the progress message is visible before waiting. The wait
                  is performed by p.wait_for_timeout(), with seconds converted to milliseconds.

                  Args:
                      name: Label identifying the step, printed alongside the elapsed time.
                      seconds: Duration of the wait, in seconds.
        """
        print(round(time.monotonic() - start), name, flush=True)
        p.wait_for_timeout(seconds * 1000)

    p.locator("#reset").click()
    p.wait_for_function(
        'document.querySelector("#status").textContent.includes("Сохранено: База")'
    )
    p.evaluate("window.scrollTo(0,0)")
    step("Задача и пользователь", 20)
    p.locator("#ranking").scroll_into_view_if_needed()
    step("Базовый расчет", 20)
    p.locator("#card").scroll_into_view_if_needed()
    step("Вклад групп", 25)
    p.locator("#card details").click()
    p.locator("#card details").scroll_into_view_if_needed()
    step("Источники и исходные значения", 15)
    p.locator("#card details").click()
    p.locator("#scenarioA").click()
    step("Обоснование A до поиска", 10)
    p.locator("#run").click()
    p.wait_for_function(
        'document.querySelector("#status").textContent.includes("Сохранено: А")'
    )
    p.locator("#ranking").scroll_into_view_if_needed()
    step("Сценарий А", 20)
    p.locator("#scenarioB").click()
    step("Обоснование Б до поиска", 10)
    p.locator("#auto").click()
    p.wait_for_function(
        'document.querySelector("#status").textContent.includes("Сохранено: Б")'
    )
    p.locator("#ranking").scroll_into_view_if_needed()
    step("Автоматический рейтинг Б", 20)
    p.locator("#object").select_option("1574")
    p.locator("#manual").click()
    p.wait_for_function(
        'document.querySelector("#manualResult").textContent.includes("Совпадает")'
    )
    p.locator("#manualResult").scroll_into_view_if_needed()
    step("Ручной расчет совпадает", 15)
    boxes = p.locator("#saved input")
    n = boxes.count()
    for i in range(n):
        boxes.nth(i).set_checked(i >= n - 3)
    p.locator("#comparisonSection").scroll_into_view_if_needed()
    step("Сравнение трех запусков", 25)
    p.locator("#mapMode").select_option("delta")
    p.locator("#map").scroll_into_view_if_needed()
    step("Схема изменений", 15)
    p.locator("#stability").click()
    p.wait_for_selector("#stabilityResult table")
    p.locator("#stabilityResult").scroll_into_view_if_needed()
    step("Устойчивость ранжирования", 25)
    p.locator("#json").click()
    p.locator("#csv").click()
    p.locator("#reset").click()
    p.wait_for_function(
        'document.querySelector("#status").textContent.includes("Сохранено: База")'
    )
    p.locator("#ranking").scroll_into_view_if_needed()
    step("Экспорт и сброс", 15)
    p.goto((out / "verification.html").as_uri())
    step("Фактические тесты и структура", 25)
    p.goto("http://127.0.0.1:8765")
    p.wait_for_selector("#ranking tbody tr")
    p.locator("#provenance").evaluate('e=>e.closest("section").scrollIntoView()')
    step("Ограничения и задел НИР3", 20)
    video = p.video
    p.close()
    c.close()
    video.save_as(out / "practice3-draft.webm")
    b.close()
    print("DONE", out / "practice3-draft.webm", flush=True)
