import asyncio
import json
import os
import re
import time
from pathlib import Path
from playwright.async_api import async_playwright
from tqdm.asyncio import tqdm
from dotenv import load_dotenv
import httpx

# Load params
load_dotenv()
COOKIES_STR = os.getenv("COOKIES_STR", "")

# Load Config
CONFIG_PATH = Path("config.json")
if CONFIG_PATH.exists():
    with open(CONFIG_PATH, "r") as f:
        config = json.load(f)
else:
    config = {"instances": 1, "songs_per_genre": 300, "mute_audio": True, "headless": False}

SONGS_PER_GENRE = config.get("songs_per_genre", 300)
INSTANCES = config.get("instances", 1)
MUTE_AUDIO = config.get("mute_audio", True)
HEADLESS = config.get("headless", False)
OUTPUT_DIR = Path(config.get("output_dir", "scraped_songs"))
OUTPUT_DIR.mkdir(exist_ok=True)

async def download_song(url, genre, name, duration, folder_path):
    safe_name = re.sub(r'[<>:"/\\|?*]', '', name).strip()
    safe_duration = re.sub(r'[<>:"/\\|?*]', '', duration).strip()
    mmss = safe_duration.replace(':', '')
    
    filename = f"{genre}-{safe_name}-{mmss}.mp3"
    filepath = folder_path / filename
    
    if filepath.exists():
        return True

    # Handle .m3u8 check
    if ".m3u8" in url:
        url = url.replace(".m3u8", ".mp3").split("?")[0]

    try:
        async with httpx.AsyncClient() as client:
            async with client.stream("GET", url) as response:
                if response.status_code == 200:
                    with open(filepath, "wb") as f:
                        async for chunk in response.aiter_bytes():
                            f.write(chunk)
                    return True
    except Exception as e:
        print(f"ERROR: Failed to download {filename}: {e}")
    return False

async def worker(worker_id, genre_queue, p):
    # Overhauled worker for reliability and better navigation
    browser = await p.chromium.launch(
        headless=HEADLESS,
        args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"] if MUTE_AUDIO else ["--autoplay-policy=no-user-gesture-required"]
    )
    
    # Pre-load cookies once
    cookies_list = []
    cookies_str = os.getenv("COOKIES_STR", "")
    if cookies_str:
        for part in cookies_str.split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                for domain in ['suno.com', '.suno.com']:
                    cookies_list.append({'name': k, 'value': v, 'domain': domain, 'path': '/'})

    while not genre_queue.empty():
        try:
            genre_name = genre_queue.get_nowait()
        except asyncio.QueueEmpty:
            break
            
        genre_path = OUTPUT_DIR / genre_name
        genre_path.mkdir(exist_ok=True)
        
        # Atomic check for completion
        existing_files = list(genre_path.glob("*.mp3"))
        if len(existing_files) >= SONGS_PER_GENRE:
            print(f"Worker {worker_id}: Skipping '{genre_name}' (Target met {len(existing_files)}/{SONGS_PER_GENRE})")
            genre_queue.task_done()
            continue

        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
            viewport={'width': 1920, 'height': 1080}
        )
        try:
            if cookies_list: await context.add_cookies(cookies_list)
            page = await context.new_page()
            
            # Intercept logic
            current_song_url = {}
            async def handle_response(response):
                u = response.url
                if (".mp3" in u or "audiopipe" in u) and "sil-100" not in u:
                    if response.status in [200, 206]:
                         current_song_url['url'] = u
            page.on("response", handle_response)
            
            print(f"Worker {worker_id}: Processing '{genre_name}'...")
            
            # Persistent Navigation to Genre Wheel
            for nav_idx in range(5):
                await page.goto("https://suno.com/genre-wheel", wait_until="domcontentloaded", timeout=60000)
                await asyncio.sleep(5)
                
                # Check for home page / landing page
                if "home" in page.url or await page.query_selector('button:has-text("Get Started")'):
                    print(f"Worker {worker_id}: On home page. Attempting bypass...")
                    get_started = await page.query_selector('button:has-text("Get Started")')
                    if get_started:
                        await get_started.click(force=True)
                        await asyncio.sleep(3)
                    else:
                        # Fallback: Just navigate again if no button found
                        pass
                
                if "genre-wheel" in page.url:
                    break
                
                print(f"Worker {worker_id}: Redirected to {page.url}. Retrying ({nav_idx+1}/5)...")
            
            # Check Login Status
            signin = await page.query_selector('button:has-text("Sign In")')
            if signin: print(f"Worker {worker_id}: [Note] Not signed in. Downloads might be limited.")

            # Robust Genre Selection
            success = False
            for attempt in range(2):
                # Try text matching on buttons/divs
                genre_el = await page.query_selector(f'div[role="button"]:has-text("{genre_name}")')
                if not genre_el: 
                    genre_el = await page.query_selector(f'div[style*="rotate"]:has-text("{genre_name}")')
                
                if genre_el:
                    await genre_el.scroll_into_view_if_needed()
                    await genre_el.click(force=True)
                    await asyncio.sleep(2)
                    
                    # Click Navigation Trigger
                    create_btn = await page.query_selector('button:has-text("Create with v5"), button:has-text("Create"), button:has-text("Play")')
                    if create_btn: 
                        await create_btn.click(force=True)
                    
                    # Wait for transition to playlist view
                    try:
                        await page.wait_for_function('() => window.location.href.indexOf("genre-wheel") === -1 || document.querySelector("div[role=\'row\']") !== null', timeout=12000)
                        success = True
                        break
                    except: pass
                else:
                    await asyncio.sleep(2) # Wait and retry finding
            
            if not success:
                # Check if already navigated or player bar active
                if "genre-wheel" not in page.url or await page.query_selector('div[role="row"]'):
                    success = True
            
            if not success:
                print(f"Worker {worker_id}: Failed to navigate for '{genre_name}'. Skipping.")
                await page.screenshot(path=f"debug_nav_fail_{worker_id}.png")
                continue

            # Main Collection Loop
            collected_count = len(existing_files)
            last_song_name = None
            stuck_count = 0
            pbar = tqdm(total=SONGS_PER_GENRE, initial=collected_count, desc=f"W{worker_id}: {genre_name}", leave=False)
            
            # Ensure something is playing
            if not 'url' in current_song_url:
                play_btns = await page.query_selector_all('button[aria-label="Play"], button[title="Play"]')
                for b in play_btns:
                    if await b.is_visible(): 
                        await b.click(force=True)
                        break

            while collected_count < SONGS_PER_GENRE:
                found = False
                for wait_idx in range(15):
                    if 'url' in current_song_url:
                        found = True
                        break
                    if wait_idx % 4 == 0 and wait_idx > 0:
                         await page.keyboard.press("Space")
                         # Fallback click first song row
                         song_play = await page.query_selector('div[role="row"] button[aria-label="Play"]')
                         if song_play: await song_play.click(force=True)
                    await asyncio.sleep(1)
                    
                if found:
                    url = current_song_url.pop('url')
                    
                    # Target active row for meta
                    active_row = await page.query_selector('div[role="row"]:has(button[aria-label="Pause"])')
                    if not active_row: active_row = await page.query_selector('div[role="row"]')
                    
                    if active_row:
                        name_el = await active_row.query_selector('a[href^="/song/"], div[class*="font-semibold"]')
                        dur_el = await active_row.query_selector('div[class*="tabular-nums"]')
                    else:
                        name_el = await page.query_selector('a[href^="/song/"], div[class*="text-[22px]"]')
                        dur_el = await page.query_selector('div[class*="tabular-nums"]')
                        
                    s_name = await name_el.text_content() if name_el else f"S_{int(time.time())}"
                    s_dur = await dur_el.text_content() if dur_el else "000"
                    if "/" in s_dur: s_dur = s_dur.split("/")[-1].strip()

                    if s_name == last_song_name: stuck_count += 1
                    else: stuck_count = 0; last_song_name = s_name
                    
                    if stuck_count >= 3:
                        print(f"Worker {worker_id}: Stuck on '{s_name}'. Skipping Genre.")
                        break
                    
                    if await download_song(url, genre_name, s_name, s_dur, genre_path):
                        collected_count += 1
                        pbar.update(1)
                else:
                    # stuck observation (no URL captured)
                    n_el = await page.query_selector('div[class*="text-[22px]"]')
                    if n_el:
                        c_n = await n_el.text_content()
                        if c_n == last_song_name: stuck_count += 1
                        else: stuck_count = 0; last_song_name = c_n
                    if stuck_count >= 3: break
                
                # Next Song Logic
                current_song_url.clear()
                next_btns = await page.query_selector_all('button[aria-label*="ext" i], button:has(svg path[d*="m9.398"])')
                clicked = False
                for b in next_btns:
                    if await b.is_visible() and await b.is_enabled():
                        await b.click(force=True)
                        clicked = True
                        break
                if not clicked:
                    print(f"Worker {worker_id}: End of playlist for '{genre_name}'.")
                    break
                await asyncio.sleep(2)
            
            pbar.close()
        except Exception as e:
            print(f"Worker {worker_id}: Error on '{genre_name}': {e}")
        finally:
            await context.close()
            genre_queue.task_done()
            
    await browser.close()
    print(f"Worker {worker_id}: Thread finished.")



async def main():
    async with async_playwright() as p:
        print("Main: Harvesting genres...")
        # Use simple browser to get list
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        try:
            # Ensure harvest starts on genre-wheel
            await page.goto("https://suno.com/genre-wheel", wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(5)
            await page.wait_for_selector('div[role="button"]', timeout=30000)
            els = await page.query_selector_all('div[style*="rotate"][role="button"]')
            all_genres = []
            for el in els:
                t = await el.text_content()
                if t: all_genres.append(t.strip())
            print(f"Main: Found {len(all_genres)} genres.")
        except Exception as e:
            print(f"Main: Error harvesting: {e}")
            all_genres = []
        finally:
            await browser.close()

        if not all_genres: return

        queue = asyncio.Queue()
        for g in all_genres: queue.put_nowait(g)

        print(f"Main: Spawning {INSTANCES} workers...")
        tasks = [asyncio.create_task(worker(i+1, queue, p)) for i in range(INSTANCES)]
        await asyncio.gather(*tasks)

if __name__ == "__main__":
    asyncio.run(main())
