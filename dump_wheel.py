import asyncio
from playwright.async_api import async_playwright
import os
from dotenv import load_dotenv

async def run():
    load_dotenv()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent="Mozilla/5.0")
        
        # Load cookies
        cookies_str = os.getenv("COOKIES_STR", "")
        if cookies_str:
            cookies_list = []
            for part in cookies_str.split(";"):
                if "=" in part:
                    k, v = part.strip().split("=", 1)
                    cookies_list.append({'name': k, 'value': v, 'domain': 'suno.com', 'path': '/'})
            await context.add_cookies(cookies_list)
            
        page = await context.new_page()
        print("Navigating to genre-wheel...")
        await page.goto("https://suno.com/genre-wheel", wait_until="networkidle")
        await asyncio.sleep(10) # Let it load
        
        url = page.url
        print(f"Current URL: {url}")
        
        content = await page.content()
        with open("wheel_dump.html", "w", encoding="utf-8") as f:
            f.write(content)
        
        await page.screenshot(path="wheel_dump.png")
        print("Dumped wheel_dump.html and wheel_dump.png")
        await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
