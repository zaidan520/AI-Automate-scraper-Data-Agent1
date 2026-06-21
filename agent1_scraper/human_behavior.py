import asyncio
import random


async def random_wait(min_sec=8, max_sec=20):
    """Wait a random number of seconds between actions, like a human would."""
    wait = random.uniform(min_sec, max_sec)
    print(f"  [Human delay: {wait:.1f}s]")
    await asyncio.sleep(wait)


async def slow_scroll(page, times=3):
    """Scroll the results feed slowly, like a human reading through listings."""
    for i in range(times):
        scroll_amount = random.randint(300, 600)
        await page.evaluate(f"""
            const feed = document.querySelector('[role="feed"]');
            if (feed) feed.scrollBy(0, {scroll_amount});
        """)
        await asyncio.sleep(random.uniform(1.5, 3.0))


async def human_mouse_move(page):
    """Move the mouse to a random point, like a human glancing around the page."""
    x = random.randint(100, 800)
    y = random.randint(100, 500)
    await page.mouse.move(x, y)
    await asyncio.sleep(random.uniform(0.3, 0.8))
