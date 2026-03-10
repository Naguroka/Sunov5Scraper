// ==UserScript==
// @name         Suno Distributed Worker
// @namespace    http://tampermonkey.net/
// @version      4.0
// @description  Genre Page Scraper with Pause/Resume and Metadata Extraction
// @author       Antigravity
// @match        *://suno.com/*
// @match        *://*.suno.com/*
// @grant        GM_xmlhttpRequest
// @grant        GM_log
// @connect      127.0.0.1
// @run-at       document-start
// ==/UserScript==

(function() {
    'use strict';

    console.log("%c[SUNO WORKER v4.0] GENRE PAGE SCRAPER", "background: #4b0082; color: #fff; font-size: 25px; font-weight: bold; padding: 10px;");

    const targetWindow = (typeof unsafeWindow !== 'undefined') ? unsafeWindow : window;

    const CONFIG = {
        managerUrl: 'http://127.0.0.1:8000',
        pollInterval: 4000,
        heartbeatInterval: 10000,
        workerId: 'worker_' + Math.random().toString(36).substr(2, 5),
        songsPerGenre: 5
    };

    let state = {
        currentGenre: "Unknown",
        songCount: 0,
        lastUrlCaptured: null,
        lastCaptureTime: 0,
        connected: false,
        totalReported: 0,
        isPaused: false,
        pageMode: "unknown", // "wheel" | "genre-list" | "song"
        songQueue: [],
        currentSongIndex: 0,
        isProcessing: false
    };

    const log = (msg, color = "lime") => {
        console.log(`%c[SUNO WORKER] ${msg}`, `color: ${color}; font-weight: bold;`);
    };

    // --- PAGE MODE DETECTION ---
    function detectPageMode() {
        const url = window.location.href;
        if (url.includes('/genre-wheel')) return "wheel";
        if (url.includes('/genre/')) return "genre-list";
        if (url.includes('/song/')) return "song";
        return "unknown";
    }

    // --- GENRE DISCOVERY ---
    function discoverGenre() {
        // 1. Genre list page: get from URL
        const url = window.location.href;
        const genreMatch = url.match(/\/genre\/([^/?]+)/);
        if (genreMatch) {
            return decodeURIComponent(genreMatch[1]).replace(/%20/g, ' ');
        }

        // 2. Wheel mode: Look for genre indicator container
        const genreContainer = document.querySelector('div[class*="max-w-[350px]"]');
        if (genreContainer) {
            const span = genreContainer.querySelector('span.text-white');
            if (span) {
                const text = span.textContent.trim();
                if (text && text.length > 2 && text.length < 60) {
                    return text;
                }
            }
        }

        // 3. Fallback
        return state.currentGenre || "Unknown";
    }

    // --- SONG ROW PARSER ---
    function parseSongRows() {
        const rows = document.querySelectorAll('div.flex.w-full.min-w-0.flex-row.items-center.gap-2');
        const songs = [];

        rows.forEach((row, index) => {
            try {
                // Song name and URL
                const songLink = row.querySelector('a[href^="/song/"]');
                const songName = songLink ? songLink.textContent.trim() : `Unknown_${index}`;
                const songUrl = songLink ? songLink.getAttribute('href') : null;
                const songId = songUrl ? songUrl.split('/song/')[1]?.split('?')[0] : null;

                // Author
                const authorLink = row.querySelector('a[href^="/@"]');
                const author = authorLink ? authorLink.textContent.trim() : "Unknown";

                // Tags (styles)
                const tagLinks = row.querySelectorAll('a[href^="/style/"]');
                const tags = Array.from(tagLinks).map(a => a.textContent.trim()).join(', ');

                // Cover art
                const coverImg = row.querySelector('img[alt]');
                const coverUrl = coverImg ? coverImg.getAttribute('src') : null;

                if (songId) {
                    songs.push({
                        id: songId,
                        name: songName,
                        author: author,
                        tags: tags,
                        coverUrl: coverUrl,
                        url: `https://suno.com/song/${songId}`
                    });
                }
            } catch (e) {
                log(`Error parsing row ${index}: ${e.message}`, "red");
            }
        });

        log(`Parsed ${songs.length} songs from page`, "cyan");
        return songs;
    }

    // --- INTERCEPTION ENGINE ---
    const handleCapture = (url, source) => {
        if (!url || state.isPaused) return;
        
        let urlStr = "";
        try {
            if (typeof url === 'string') urlStr = url;
            else if (url instanceof URL) urlStr = url.href;
            else if (url.url) urlStr = url.url;
            else urlStr = url.toString();
        } catch(e) { return; }

        // STRICT MEDIA FILTERING
        // Ignore video and image files for the main song capture
        if (urlStr.match(/\.(mp4|jpg|jpeg|png|webp)(\?|$)/i)) {
            return;
        }

        const isSunoCDN = urlStr.includes('cdn1.suno.ai') || urlStr.includes('cdn2.suno.ai');
        const isMP3 = urlStr.toLowerCase().includes('.mp3') || urlStr.includes('audiopipe');
        
        if ((isSunoCDN || isMP3) && !urlStr.includes('sil-100')) {
            if (urlStr !== state.lastUrlCaptured && (Date.now() - state.lastCaptureTime > 1000)) {
                state.lastUrlCaptured = urlStr;
                state.lastCaptureTime = Date.now();
                
                state.currentGenre = discoverGenre();
                
                console.log(`%c>>> [${source}] CAPTURED: ${urlStr.substring(0, 80)}...`, "background: #00ff88; color: #000; font-weight: bold; padding: 3px;");
                
                // Get current song metadata if processing queue
                let metadata = {};
                if (state.songQueue.length > 0 && state.currentSongIndex < state.songQueue.length) {
                    metadata = state.songQueue[state.currentSongIndex];
                }
                
                reportSong(urlStr, metadata);
            }
        }
    };

    // Hooks
    const originalFetch = targetWindow.fetch;
    targetWindow.fetch = function(...args) {
        handleCapture(args[0], "FETCH");
        return originalFetch.apply(this, args);
    };

    const originalXHROpen = targetWindow.XMLHttpRequest.prototype.open;
    targetWindow.XMLHttpRequest.prototype.open = function(method, url) {
        handleCapture(url, "XHR");
        return originalXHROpen.apply(this, arguments);
    };

    const originalSetAttribute = targetWindow.Element.prototype.setAttribute;
    targetWindow.Element.prototype.setAttribute = function(name, value) {
        if (name.toLowerCase() === 'src' && (this.tagName === 'AUDIO' || this.tagName === 'SOURCE')) {
            handleCapture(value, "SET_ATTR");
        }
        return originalSetAttribute.apply(this, arguments);
    };

    const originalSrcDescriptor = Object.getOwnPropertyDescriptor(targetWindow.HTMLMediaElement.prototype, 'src');
    if (originalSrcDescriptor) {
        Object.defineProperty(targetWindow.HTMLMediaElement.prototype, 'src', {
            set: function(val) {
                handleCapture(val, "PROP_SRC");
                if (originalSrcDescriptor.set) originalSrcDescriptor.set.call(this, val);
            },
            get: function() { return originalSrcDescriptor.get ? originalSrcDescriptor.get.call(this) : ""; },
            configurable: true
        });
    }

    const originalPlay = targetWindow.HTMLMediaElement.prototype.play;
    targetWindow.HTMLMediaElement.prototype.play = function() {
        if (this.src) handleCapture(this.src, "PLAY");
        else if (this.currentSrc) handleCapture(this.currentSrc, "PLAY_CUR");
        return originalPlay.apply(this, arguments);
    };

    // MutationObserver
    const observer = new MutationObserver((mutations) => {
        for (const mutation of mutations) {
            for (const node of mutation.addedNodes) {
                if (node.tagName === 'AUDIO' || node.tagName === 'SOURCE') {
                    if (node.src) handleCapture(node.src, "MUTATION");
                }
                if (node.querySelectorAll) {
                    node.querySelectorAll('audio, source').forEach(el => {
                        if (el.src) handleCapture(el.src, "MUTATION_Q");
                    });
                }
            }
        }
    });

    // DOM Sweep
    function domSweep() {
        document.querySelectorAll('audio, source').forEach(el => {
            if (el.src) handleCapture(el.src, "SWEEP");
            if (el.currentSrc) handleCapture(el.currentSrc, "SWEEP_CUR");
        });
    }

    // --- COMMUNICATION ---
    function apiRequest(method, endpoint, data = null) {
        return new Promise((resolve, reject) => {
            GM_xmlhttpRequest({
                method: method,
                url: `${CONFIG.managerUrl}${endpoint}`,
                data: data ? JSON.stringify(data) : null,
                headers: { "Content-Type": "application/json" },
                onload: (res) => {
                    try {
                        const parsed = JSON.parse(res.responseText);
                        state.connected = true;
                        resolve(parsed);
                    } catch (e) { state.connected = false; reject(e); }
                },
                onerror: (err) => { state.connected = false; reject(err); }
            });
        });
    }

    async function reportSong(url, metadata = {}) {
        let name = metadata.name || "Unknown_" + Date.now().toString(36);
        let duration = "000";
        let author = metadata.author || "Unknown";
        let tags = metadata.tags || "";
        let coverUrl = metadata.coverUrl || "";

        // Try to get duration from page
        const durEl = document.querySelector('div[class*="tabular-nums"]');
        if (durEl) {
            const txt = durEl.textContent.trim();
            if (txt.includes('/')) duration = txt.split('/').pop().trim();
            else duration = txt;
        }
        duration = duration.replace(/[:/]/g, '');

        try {
            const res = await apiRequest('POST', '/report-song', {
                worker_id: CONFIG.workerId,
                genre: state.currentGenre,
                url: url,
                name: name,
                duration: duration,
                author: author,
                tags: tags,
                cover_url: coverUrl
            });
            state.songCount = res.current || state.songCount;
            state.totalReported++;
            log(`SUCCESS: ${name} [${state.currentGenre}] (${state.songCount}/5)`, "lime");
            
            // Move to next song in queue if processing
            if (state.isProcessing && state.currentSongIndex < state.songQueue.length) {
                state.currentSongIndex++;
                setTimeout(processNextSong, 2000);
            }
            
            // Auto-randomize if wheel mode and limit reached
            if (state.pageMode === "wheel" && state.songCount >= CONFIG.songsPerGenre) {
                log(`GENRE COMPLETE - Randomizing...`, "orange");
                triggerRandomGenre();
            }
        } catch (e) {
            log(`REPORT ERROR: ${e.message}`, "red");
        }
    }

    async function checkGenreComplete(genre) {
        try {
            const res = await apiRequest('GET', `/check-genre?genre=${encodeURIComponent(genre)}`);
            return res;
        } catch (e) {
            return { complete: false, count: 0 };
        }
    }

    async function heartbeat() {
        try {
            const res = await apiRequest('GET', `/next-genre?worker_id=${CONFIG.workerId}`);
            state.songCount = res.current || state.songCount;
            state.connected = true;
        } catch (e) { state.connected = false; }
    }

    // --- SEQUENTIAL DOWNLOAD MODE ---
    function startGenreListScrape() {
        if (state.isProcessing) return;
        
        state.songQueue = parseSongRows();
        state.currentSongIndex = 0;
        state.isProcessing = true;
        
        log(`Starting sequential download of ${state.songQueue.length} songs`, "cyan");
        processNextSong();
    }

    function processNextSong() {
        if (state.isPaused || !state.isProcessing) return;
        
        if (state.currentSongIndex >= state.songQueue.length) {
            log("All songs processed!", "lime");
            state.isProcessing = false;
            return;
        }

        const song = state.songQueue[state.currentSongIndex];
        log(`Processing ${state.currentSongIndex + 1}/${state.songQueue.length}: ${song.name}`, "cyan");
        
        // Navigation Strategy:
        // Index 0: Must click the specific row play button to start the list context.
        // Index > 0: Prefer clicking "Playbar: Next Song button" to flow naturally.
        
        let handled = false;

        if (state.currentSongIndex > 0) {
            const nextBtn = document.querySelector('button[aria-label="Playbar: Next Song button"]');
            if (nextBtn && !nextBtn.disabled) {
                nextBtn.click();
                log(`Clicked Playbar Next for: ${song.name}`, "yellow");
                handled = true;
            } else {
                log("Playbar Next button not found or disabled, falling back to row click...", "orange");
            }
        }

        if (!handled) {
             // Fallback: Click on the song row directly
            const songLinks = document.querySelectorAll(`a[href="/song/${song.id}"]`);
            if (songLinks.length > 0) {
                const row = songLinks[0].closest('div.flex.w-full.min-w-0.flex-row.items-center.gap-2');
                if (row) {
                    const playBtn = row.querySelector('button[aria-label="Play"]');
                    if (playBtn) {
                        playBtn.click();
                        log(`Clicked Row Play for: ${song.name}`, "yellow");
                    }
                }
            }
        }
    }

    function triggerRandomGenre() {
        const randomBtn = document.querySelector('div[role="button"][aria-label="Random Genre"]');
        if (randomBtn) {
            randomBtn.click();
            state.songCount = 0;
            setTimeout(() => {
                const playBtn = document.querySelector('button[aria-label="Play"], button:has(svg path[d*="m9.398"])');
                if (playBtn) playBtn.click();
            }, 2000);
        }
    }

    // --- WHEEL MODE LOOP ---
    async function wheelLoop() {
        if (state.isPaused) return;
        
        state.currentGenre = discoverGenre();
        
        if (state.currentGenre && state.currentGenre !== "Unknown") {
            const status = await checkGenreComplete(state.currentGenre);
            if (status.complete) {
                log(`GENRE COMPLETE [${state.currentGenre}] has ${status.count}/5 - RANDOMIZING!`, "orange");
                triggerRandomGenre();
                return;
            }
            state.songCount = status.count;
        }

        domSweep();

        const nextBtn = document.querySelector('button[aria-label="next song"]');
        if (nextBtn) {
            log("Pulsing Next Track...");
            nextBtn.click();
        } else if (window.location.href.includes('genre-wheel')) {
            const randomBtn = document.querySelector('div[role="button"][aria-label="Random Genre"]');
            if (randomBtn) {
                log("Starting with Random Genre...");
                randomBtn.click();
            }
        }
    }

    // --- MAIN LOOP ---
    async function loop() {
        if (state.isPaused) return;
        
        state.pageMode = detectPageMode();
        state.currentGenre = discoverGenre();

        if (state.pageMode === "wheel") {
            await wheelLoop();
        } else if (state.pageMode === "genre-list" && !state.isProcessing) {
            // Auto-start scraping on genre list page
            setTimeout(startGenreListScrape, 2000);
        }
    }

    // --- UI ---
    function addUI() {
        if (document.getElementById('suno-worker-v40')) return;
        const div = document.createElement('div');
        div.id = 'suno-worker-v40';
        div.style = 'position: fixed; top: 10px; right: 10px; z-index: 2147483647; background: rgba(0,0,0,0.95); color: #fff; border: 2px solid #00ff88; padding: 15px; border-radius: 12px; font-family: monospace; font-size: 13px; box-shadow: 0 0 20px rgba(0,255,136,0.5); min-width: 220px; user-select: none; cursor: default;';
        document.documentElement.appendChild(div);

        // DRAG LOGIC
        let isDragging = false;
        let offsetX, offsetY;

        div.addEventListener('mousedown', (e) => {
            if (e.target.tagName !== 'BUTTON') {
                isDragging = true;
                offsetX = e.clientX - div.getBoundingClientRect().left;
                offsetY = e.clientY - div.getBoundingClientRect().top;
                div.style.cursor = 'move';
            }
        });

        window.addEventListener('mousemove', (e) => {
            if (isDragging) {
                div.style.left = `${e.clientX - offsetX}px`;
                div.style.top = `${e.clientY - offsetY}px`;
                div.style.right = 'auto'; // Disable 'right' once dragged
            }
        });

        window.addEventListener('mouseup', () => {
            isDragging = false;
            div.style.cursor = 'default';
        });

        // Update UI
        setInterval(() => {
            const pauseColor = state.isPaused ? '#ff6b6b' : '#00ff88';
            const pauseText = state.isPaused ? 'PAUSED' : 'RUNNING';
            const modeText = state.pageMode.toUpperCase();
            
            div.innerHTML = `
                <div style="border-bottom: 1px solid #333; margin-bottom: 10px; color:#00ff88; font-weight:bold; cursor: move;">SUNO v4.0 ${modeText} (DRAGGABLE)</div>
                <div>STATUS: <b style="color:${pauseColor}">${pauseText}</b></div>
                <div>DAEMON: <b style="color:${state.connected ? '#0f0' : '#f00'}">${state.connected ? 'ONLINE' : 'OFFLINE'}</b></div>
                <div>GENRE: <span style="color:cyan">${state.currentGenre}</span></div>
                <div>COUNT: <span style="color:yellow">${state.songCount}</span></div>
                <div>SESSION: <span style="color:#0f0">${state.totalReported}</span></div>
                ${state.isProcessing ? `<div>QUEUE: <span style="color:orange">${state.currentSongIndex}/${state.songQueue.length}</span></div>` : ''}
                <div style="margin-top: 10px; display: flex; gap: 5px;">
                    <button id="suno-pause-btn" style="flex:1; padding: 8px; border: none; border-radius: 6px; background: ${state.isPaused ? '#00ff88' : '#ff6b6b'}; color: #000; font-weight: bold; cursor: pointer;">${state.isPaused ? '▶ RESUME' : '⏸ PAUSE'}</button>
                </div>
                ${state.pageMode === 'genre-list' && !state.isProcessing ? `
                <div style="margin-top: 5px;">
                    <button id="suno-start-btn" style="width:100%; padding: 8px; border: none; border-radius: 6px; background: #00d4ff; color: #000; font-weight: bold; cursor: pointer;">🚀 START SCRAPE</button>
                </div>` : ''}
                <div style="font-size:10px; color:#555; margin-top:10px">${CONFIG.workerId} | ${new Date().toLocaleTimeString()}</div>
            `;


            // Attach event listeners
            const pauseBtn = document.getElementById('suno-pause-btn');
            if (pauseBtn) {
                pauseBtn.onclick = () => {
                    state.isPaused = !state.isPaused;
                    log(state.isPaused ? "PAUSED" : "RESUMED", state.isPaused ? "orange" : "lime");
                };
            }

            const startBtn = document.getElementById('suno-start-btn');
            if (startBtn) {
                startBtn.onclick = startGenreListScrape;
            }
        }, 500);
    }

    if (top === window) {
        const init = () => {
            if (!document.body) return;
            addUI();
            observer.observe(document.body, { childList: true, subtree: true });
        };
        
        setInterval(init, 1000);
        setInterval(loop, CONFIG.pollInterval);
        setInterval(heartbeat, CONFIG.heartbeatInterval);
        heartbeat();
    }

})();
