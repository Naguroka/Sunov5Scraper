import asyncio
from playwright.async_api import async_playwright

URL = "https://suno.com/genre-wheel"
COOKIES_STR = "%%__client_uat_Jnxw-muT=1769985043;__stripe_mid=9f7804ec-3fd7-4a02-b629-fa028a63f8030061d7;__client_uat=1769985043;__stripe_sid=a381bd75-666b-43e7-9ce3-77de7888435179b43c;_sp_id.e685=388144f6-8417-4931-b5f9-017511a26a35.1769985043.2.1770061599.1769991005.d7992516-9d3b-4b50-872e-674fe043217c.59a96dde-9923-4e1d-a44a-553164f09c21.64590cd6-b558-46b1-be88-9cac8dfc7957.1770061166916.13;_sp_ses.e685=*;IR_46384=1770061596924%7C0%7C1770061596924%7C%7C%%"

def parse_cookies(cookie_str):
    cookie_str = cookie_str.strip('%')
    cookies = []
    for item in cookie_str.split(';'):
        if '=' in item:
            parts = item.strip().split('=', 1)
            if len(parts) == 2:
                name, value = parts
                for domain in ['suno.com', '.suno.com']:
                    cookies.append({'name': name, 'value': value, 'domain': domain, 'path': '/'})
    return cookies

async def main():
    all_requests = []
    
    async with async_playwright() as p:
        # Use HEADED browser so we can see what's happening
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        cookies = parse_cookies(COOKIES_STR)
        await context.add_cookies(cookies)
        
        page = await context.new_page()
        
        # Log EVERY request
        def log_request(request):
            url = request.url
            all_requests.append(url)
            # Highlight potential audio URLs
            if any(x in url.lower() for x in ['.mp3', '.mp4', '.m4a', '.wav', 'audio', 'stream', 'media', 'cdn']):
                print(f"*** POTENTIAL AUDIO: {url}")
            else:
                print(f"REQ: {url[:120]}...")
        
        page.on("request", log_request)
        
        print("Navigating to genre wheel...")
        await page.goto(URL, wait_until="load")
        await asyncio.sleep(10)
        
        # Handle landing page
        if "Get Started" in await page.content():
            print("Clicking Get Started...")
            gs = await page.query_selector('button:has-text("Get Started")')
            if gs: await gs.click(); await asyncio.sleep(8)
        
        # Re-navigate if needed
        if "/genre-wheel" not in page.url:
            print(f"Re-navigating from {page.url}...")
            await page.goto(URL, wait_until="load")
            await asyncio.sleep(10)
        
        await page.wait_for_selector('div[style*="rotate"]', timeout=45000)
        
        # Click first genre
        genres = await page.query_selector_all('div[style*="rotate"][role="button"]')
        if genres:
            first_genre = genres[0]
            text = await first_genre.text_content()
            print(f"\n\n=== CLICKING GENRE: {text} ===\n")
            await page.evaluate('(el) => el.click()', first_genre)
            await asyncio.sleep(8)
            
            # Click Next Song button a few times
            for i in range(3):
                print(f"\n\n=== CLICKING NEXT SONG ({i+1}) ===\n")
                next_btn = await page.query_selector('button[aria-label*="Next Song"]')
                if next_btn:
                    await next_btn.click(force=True)
                else:
                    print("Next button not found, trying keyboard...")
                    await page.keyboard.press("ArrowRight")
                await asyncio.sleep(6)
        
        print("\n\n=== SAVING ALL REQUESTS ===")
        with open("all_requests.txt", "w", encoding="utf-8") as f:
            for req in all_requests:
                f.write(req + "\n")
        
        print(f"Saved {len(all_requests)} requests to all_requests.txt")
        
        # Filter for potential audio
        print("\n=== POTENTIAL AUDIO URLS ===")
        for req in all_requests:
            if any(x in req.lower() for x in ['.mp3', '.mp4', '.m4a', '.wav', 'audio', 'stream', 'media']):
                print(req)
        
        input("\nPress Enter to close browser...")
        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
