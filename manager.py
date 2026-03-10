import asyncio
import json
import os
import re
import time
from pathlib import Path
from collections import deque
from aiohttp import web
import httpx
from dotenv import load_dotenv

# Load params
load_dotenv()

# Load Config
CONFIG_PATH = Path("config.json")
if CONFIG_PATH.exists():
    with open(CONFIG_PATH, "r") as f:
        config = json.load(f)
else:
    config = {"instances": 1, "songs_per_genre": 300, "mute_audio": True, "headless": False}

SONGS_PER_GENRE = 5  # Suno's wheel shows 5 songs per genre
TOTAL_ALBUMS = 419
OUTPUT_DIR = Path(config.get("output_dir", "scraped_songs"))
OUTPUT_DIR.mkdir(exist_ok=True)
THUMBNAILS_DIR = OUTPUT_DIR / "thumbnails"
THUMBNAILS_DIR.mkdir(exist_ok=True)

# State Management
class Manager:
    def __init__(self):
        self.all_genres = []
        self.genre_queue = []
        self.active_workers = {}  # worker_id -> {genre, count, last_seen}
        self.completed_genres = set()
        self.downloaded_songs = set()  # (genre, song_name) for duplicate detection
        self.recent_downloads = deque(maxlen=50)  # Last 50 downloads
        self.download_history = []  # (timestamp, count) for rate calculation
        self.total_downloaded = 0
        self.start_time = time.time()
        self.lock = asyncio.Lock()
        
    async def load_genres(self):
        # Scan existing folders
        if OUTPUT_DIR.exists():
            for d in OUTPUT_DIR.iterdir():
                if d.is_dir():
                    if d.name not in self.all_genres:
                        self.all_genres.append(d.name)
                    # Load existing songs for duplicate detection
                    for f in d.glob("*.mp3"):
                        # Parse song name from filename
                        self.downloaded_songs.add((d.name, f.stem))
                        self.total_downloaded += 1
                    # Mark complete if >= 300
                    if len(list(d.glob("*.mp3"))) >= SONGS_PER_GENRE:
                        self.completed_genres.add(d.name)
            print(f"Manager: Loaded {len(self.all_genres)} genres, {self.total_downloaded} existing songs.")

        # Load cache
        cache_file = Path("genres_cache.json")
        if cache_file.exists():
            with open(cache_file, "r") as f:
                cached = json.load(f)
                if isinstance(cached, list):
                    for g in cached:
                        if g not in self.all_genres:
                            self.all_genres.append(g)
        
        self.genre_queue = [g for g in self.all_genres if g not in self.completed_genres]
        print(f"Manager: Queue has {len(self.genre_queue)} incomplete genres.")

    def get_stats(self):
        # Calculate download rate
        now = time.time()
        recent = [t for t, c in self.download_history if now - t < 60]
        downloads_per_min = len(recent)
        
        # ETA calculation
        remaining_songs = (TOTAL_ALBUMS * SONGS_PER_GENRE) - self.total_downloaded
        if downloads_per_min > 0:
            eta_minutes = remaining_songs / downloads_per_min
            eta_hours = eta_minutes / 60
        else:
            eta_hours = -1  # Unknown
        
        return {
            "total_downloaded": self.total_downloaded,
            "completed_albums": len(self.completed_genres),
            "active_workers": len(self.active_workers),
            "downloads_per_min": downloads_per_min,
            "eta_hours": round(eta_hours, 1) if eta_hours > 0 else "N/A",
            "uptime_hours": round((now - self.start_time) / 3600, 2)
        }

manager = Manager()

# --- API ENDPOINTS ---

async def get_next_genre(request):
    worker_id = request.query.get("worker_id", "unknown")
    async with manager.lock:
        if worker_id not in manager.active_workers:
            manager.active_workers[worker_id] = {
                "genre": "Initializing...",
                "count": 0,
                "last_seen": time.time()
            }
            print(f"Manager: NEW WORKER {worker_id}")
        
        manager.active_workers[worker_id]["last_seen"] = time.time()
        active = manager.active_workers[worker_id]
        return web.json_response({"genre": active["genre"], "current": active["count"]})

async def check_genre(request):
    """Check if a genre is already complete (has 5+ songs)"""
    genre = request.query.get("genre", "Unknown")
    safe_genre = re.sub(r'[<>:"/\\|?*]', '', genre).strip() or "Unknown"
    
    # Flat structure count
    song_count = len(list(OUTPUT_DIR.glob(f"{safe_genre}-*.mp3")))
    is_complete = song_count >= SONGS_PER_GENRE
    print(f"Manager: CHECK '{safe_genre}' -> {song_count}/{SONGS_PER_GENRE} {'(COMPLETE)' if is_complete else ''}")
    
    return web.json_response({
        "genre": safe_genre,
        "count": song_count,
        "complete": is_complete,
        "limit": SONGS_PER_GENRE
    })

async def report_song(request):
    data = await request.json()
    worker_id = data.get("worker_id", "unknown")
    genre = data.get("genre", "Unknown")
    song_url = data.get("url")
    song_name = data.get("name", "Unknown")
    song_duration = data.get("duration", "000")
    song_author = data.get("author", "Unknown")
    song_tags = data.get("tags", "")
    cover_url = data.get("cover_url", "")
    
    if not song_url:
        return web.json_response({"status": "error", "message": "Missing URL"}, status=400)

    # Sanitize
    safe_genre = re.sub(r'[<>:"/\\|?*]', '', genre).strip() or "Unknown"
    safe_name = re.sub(r'[<>:"/\\|?*]', '', song_name).strip() or "Unknown"
    safe_duration = re.sub(r'[<>:"/\\|?*]', '', str(song_duration)).strip()
    safe_author = re.sub(r'[<>:"/\\|?*]', '', song_author).strip() or "Unknown"

    async with manager.lock:
        # Update worker tracking
        if worker_id not in manager.active_workers:
            manager.active_workers[worker_id] = {"genre": safe_genre, "count": 0, "last_seen": time.time()}
        
        manager.active_workers[worker_id]["genre"] = safe_genre
        manager.active_workers[worker_id]["last_seen"] = time.time()

        # Duplicate check (Name + Author + Duration)
        song_key = (safe_name, safe_author, safe_duration)
        if song_key in manager.downloaded_songs:
             return web.json_response({"status": "exists", "current": manager.active_workers[worker_id]["count"]})
        
        manager.downloaded_songs.add(song_key)

    # Calculate Paths
    ext = ".mp3"
    if ".m4a" in song_url: ext = ".m4a"
    
    filename = f"{safe_genre}-{safe_name}-{safe_author}-{safe_duration}{ext}"
    filepath = OUTPUT_DIR / filename
    
    if filepath.exists():
         return web.json_response({"status": "exists", "current": manager.active_workers[worker_id]["count"]})

    # Thumbnail Handling
    thumb_path = ""
    if cover_url:
        ext = "jpg"
        if ".mp4" in cover_url: ext = "mp4"
        elif ".webp" in cover_url: ext = "webp"
        
        thumb_filename = f"{safe_name}-{safe_author}.{ext}"
        thumb_file = THUMBNAILS_DIR / thumb_filename
        asyncio.create_task(download_file(cover_url, thumb_file, worker_id, safe_genre, f"COVER:{safe_name}"))
        thumb_path = str(thumb_file)

    # Centralized Metadata
    metadata_file = OUTPUT_DIR / "metadata.json"
    metadata_entry = {
        "genre": safe_genre,
        "name": safe_name,
        "author": safe_author,
        "tags": song_tags,
        "duration": safe_duration,
        "filename": filename,
        "thumbnail_path": thumb_path,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
    }
    
    async with manager.lock:
        try:
            existing = []
            if metadata_file.exists():
                with open(metadata_file, "r", encoding="utf-8") as f:
                    try:
                        existing = json.load(f)
                    except json.JSONDecodeError:
                        existing = []
            existing.append(metadata_entry)
            with open(metadata_file, "w", encoding="utf-8") as f:
                json.dump(existing, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"Manager: Error saving metadata: {e}")

    # Download Song
    asyncio.create_task(download_file(song_url, filepath, worker_id, safe_genre, safe_name))
    
    async with manager.lock:
        manager.active_workers[worker_id]["count"] += 1
        count = manager.active_workers[worker_id]["count"]
        manager.total_downloaded += 1
        manager.download_history.append((time.time(), 1))
        manager.recent_downloads.appendleft({
            "time": time.strftime("%H:%M:%S"),
            "genre": safe_genre,
            "name": safe_name,
            "author": safe_author,
            "worker": worker_id
        })
        
        # Check for album completion
        genre_songs = len(list(OUTPUT_DIR.glob(f"{safe_genre}-*.mp3"))) + 1
        if genre_songs >= SONGS_PER_GENRE:
            manager.completed_genres.add(safe_genre)
            print(f"Manager: ALBUM COMPLETE [{safe_genre}]!")
    
    async with manager.lock:
        manager.active_workers[worker_id]["count"] += 1
        count = manager.active_workers[worker_id]["count"]
        manager.total_downloaded += 1
        manager.download_history.append((time.time(), 1))
        manager.recent_downloads.appendleft({
            "time": time.strftime("%H:%M:%S"),
            "genre": safe_genre,
            "name": safe_name,
            "author": safe_author,
            "worker": worker_id
        })
        
        # Check for album completion
        genre_songs = len(list((OUTPUT_DIR / safe_genre).glob("*.mp3"))) + 1
        if genre_songs >= SONGS_PER_GENRE:
            manager.completed_genres.add(safe_genre)
            print(f"Manager: ALBUM COMPLETE [{safe_genre}]!")

    print(f"Manager: {worker_id} -> {safe_name} by {safe_author} [{safe_genre}] ({count})")
    return web.json_response({"status": "ok", "current": count})

async def download_file(url, path, worker_id, genre, name):
    try:
        if ".m3u8" in url:
            url = url.replace(".m3u8", ".mp3").split("?")[0]
            
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            async with client.stream("GET", url) as response:
                if response.status_code == 200:
                    # Content-Type Validation
                    content_type = response.headers.get("content-type", "").lower()
                    
                    # If this is a SONG download (not a cover), strictly ban non-audio
                    if not name.startswith("COVER:"):
                        if any(x in content_type for x in ["video/", "image/", "text/html", "application/mp4"]):
                            print(f"Manager: BLOCKED non-audio stream for {name} ({content_type})")
                            return

                    # Stream to temp file first
                    temp_path = path if path.suffix != ".mp3" else path.with_suffix(".temp.m4a")
                    
                    with open(temp_path, "wb") as f:
                        async for chunk in response.aiter_bytes():
                            f.write(chunk)
                            
                    # Convert to MP3 if needed
                    if not name.startswith("COVER:") and path.suffix == ".mp3":
                         try:
                             process = await asyncio.create_subprocess_exec(
                                "ffmpeg.exe", "-y", "-i", str(temp_path), 
                                "-codec:a", "libmp3lame", "-qscale:a", "2", 
                                str(path),
                                stdout=asyncio.subprocess.DEVNULL,
                                stderr=asyncio.subprocess.DEVNULL
                             )
                             await process.wait()
                             
                             if temp_path != path:
                                 temp_path.unlink(missing_ok=True)
                         except Exception as exc:
                             print(f"Manager: FFmpeg conversion failed for {name}: {exc}")
                             # Fallback: rename temp to original path if not mp3
                             if temp_path != path:
                                 temp_path.rename(path)
                    elif temp_path != path:
                         temp_path.rename(path)
                else:
                    print(f"Manager: DOWNLOAD FAILED ({response.status_code}) {name}")
    except Exception as e:
        print(f"Manager: ERROR downloading {name}: {e}")

async def get_status_api(request):
    stats = manager.get_stats()
    workers = []
    for wid, data in manager.active_workers.items():
        workers.append({
            "id": wid,
            "genre": data["genre"],
            "count": data["count"],
            "last_seen": int(time.time() - data["last_seen"])
        })
    
    return web.json_response({
        "stats": stats,
        "workers": workers,
        "recent": list(manager.recent_downloads),
        "completed_albums": list(manager.completed_genres)[:20]
    })

async def get_dashboard(request):
    html = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Suno Manager v3.0</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { 
            font-family: 'Segoe UI', system-ui, sans-serif; 
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            color: #eee; 
            min-height: 100vh;
            padding: 20px;
        }
        h1 { 
            text-align: center; 
            color: #00ff88; 
            font-size: 2.5em; 
            margin-bottom: 30px;
            text-shadow: 0 0 20px rgba(0,255,136,0.5);
        }
        .grid { 
            display: grid; 
            grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); 
            gap: 20px;
            max-width: 1600px;
            margin: 0 auto;
        }
        .card {
            background: rgba(255,255,255,0.05);
            border-radius: 15px;
            padding: 20px;
            backdrop-filter: blur(10px);
            border: 1px solid rgba(255,255,255,0.1);
        }
        .card h2 { color: #00d4ff; margin-bottom: 15px; font-size: 1.2em; }
        .stat-big { font-size: 3em; color: #00ff88; font-weight: bold; }
        .stat-label { color: #888; font-size: 0.9em; }
        .worker-row { 
            padding: 10px; 
            border-bottom: 1px solid #333; 
            display: flex; 
            justify-content: space-between;
        }
        .worker-row:nth-child(even) { background: rgba(255,255,255,0.02); }
        .worker-id { color: #ff9f43; font-weight: bold; }
        .worker-genre { color: #00d4ff; }
        .worker-count { color: #00ff88; }
        .download-item {
            padding: 8px;
            border-left: 3px solid #00ff88;
            margin-bottom: 5px;
            background: rgba(0,255,136,0.05);
        }
        .download-time { color: #666; font-size: 0.8em; }
        .chart-container { height: 200px; }
        #eta { color: #ff6b6b; }
    </style>
</head>
<body>
    <h1>🎵 Suno Manager v3.0</h1>
    
    <div class="grid">
        <div class="card">
            <h2>📊 Statistics</h2>
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 20px; text-align: center;">
                <div>
                    <div class="stat-big" id="total">0</div>
                    <div class="stat-label">Total Songs</div>
                </div>
                <div>
                    <div class="stat-big" id="completed">0</div>
                    <div class="stat-label">Albums Complete</div>
                </div>
                <div>
                    <div class="stat-big" id="rate">0</div>
                    <div class="stat-label">Songs/Min</div>
                </div>
                <div>
                    <div class="stat-big" id="eta">--</div>
                    <div class="stat-label">ETA (Hours)</div>
                </div>
            </div>
        </div>
        
        <div class="card">
            <h2>👷 Active Workers</h2>
            <div id="workers" style="max-height: 300px; overflow-y: auto;"></div>
        </div>
        
        <div class="card">
            <h2>⬇️ Recent Downloads</h2>
            <div id="downloads" style="max-height: 300px; overflow-y: auto;"></div>
        </div>
        
        <div class="card">
            <h2>📈 Download Rate</h2>
            <div class="chart-container">
                <canvas id="rateChart"></canvas>
            </div>
        </div>
    </div>

    <script>
        let rateData = [];
        let chart;
        
        async function update() {
            try {
                const res = await fetch('/api/status');
                const data = await res.json();
                
                document.getElementById('total').textContent = data.stats.total_downloaded;
                document.getElementById('completed').textContent = data.stats.completed_albums + '/419';
                document.getElementById('rate').textContent = data.stats.downloads_per_min;
                document.getElementById('eta').textContent = data.stats.eta_hours;
                
                // Workers
                let whtml = '';
                for (const w of data.workers) {
                    whtml += `<div class="worker-row">
                        <span class="worker-id">${w.id}</span>
                        <span class="worker-genre">${w.genre}</span>
                        <span class="worker-count">${w.count}/300</span>
                    </div>`;
                }
                document.getElementById('workers').innerHTML = whtml || '<div style="color:#666">No workers</div>';
                
                // Downloads
                let dhtml = '';
                for (const d of data.recent.slice(0, 15)) {
                    dhtml += `<div class="download-item">
                        <span class="download-time">${d.time}</span> 
                        <strong>${d.name}</strong> 
                        <span style="color:#00d4ff">[${d.genre}]</span>
                    </div>`;
                }
                document.getElementById('downloads').innerHTML = dhtml || '<div style="color:#666">No downloads yet</div>';
                
                // Chart
                rateData.push(data.stats.downloads_per_min);
                if (rateData.length > 30) rateData.shift();
                chart.data.labels = rateData.map((_, i) => i);
                chart.data.datasets[0].data = rateData;
                chart.update('none');
                
            } catch(e) { console.error(e); }
        }
        
        // Init chart
        const ctx = document.getElementById('rateChart').getContext('2d');
        chart = new Chart(ctx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: 'Songs/Min',
                    data: [],
                    borderColor: '#00ff88',
                    backgroundColor: 'rgba(0,255,136,0.1)',
                    fill: true,
                    tension: 0.4
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: {
                    y: { beginAtZero: true, grid: { color: '#333' } },
                    x: { display: false }
                }
            }
        });
        
        update();
        setInterval(update, 2000);
    </script>
</body>
</html>
    """
    return web.Response(text=html, content_type='text/html')

async def get_favicon(request):
    return web.Response(status=204)

# --- APP SETUP ---
app = web.Application()

async def cors_middleware(app, handler):
    async def middleware(request):
        if request.method == "OPTIONS":
            resp = web.Response()
        else:
            try:
                resp = await handler(request)
            except Exception as e:
                print(f"Manager: Error {request.path}: {e}")
                resp = web.json_response({"error": str(e)}, status=500)
        resp.headers['Access-Control-Allow-Origin'] = '*'
        resp.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
        resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
        return resp
    return middleware

app.middlewares.append(cors_middleware)

app.router.add_get("/", get_dashboard)
app.router.add_get("/favicon.ico", get_favicon)
app.router.add_get("/next-genre", get_next_genre)
app.router.add_get("/check-genre", check_genre)
app.router.add_post("/report-song", report_song)
app.router.add_get("/api/status", get_status_api)

if __name__ == "__main__":
    async def start_server():
        await manager.load_genres()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, '127.0.0.1', 8000)
        await site.start()
        print("Manager: Dashboard running on http://127.0.0.1:8000")
        while True:
            await asyncio.sleep(3600)
            
    asyncio.run(start_server())
