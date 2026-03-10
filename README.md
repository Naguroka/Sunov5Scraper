# SunoV5Scraper

An automated generation and extraction pipeline designed to interface with the Suno AI music platform. It utilizes browser automation to bypass generic API constraints, manages session cookies, fetches generated audio streams, and locally transcodes them to standard MP3 using FFmpeg.

## Features

- Session management and cookie injection for authenticated endpoints
- Headless browser streaming extraction using Playwright/Selenium techniques
- Mass scraping pipeline for batch downloading generated clips
- Integrated FFmpeg processing for high quality audio transcoding
- File sorting and organization routines

## Tech Stack

- Python 3.10+
- `requests` / `beautifulsoup4`
- Optional JavaScript worker logic (Cloudflare)
- FFmpeg (for media conversion)

## Prerequisites

- Python 3.10 or higher
- FFmpeg installed in the project root or system PATH
- A valid Suno account to generate a session cookie string

## Installation

1. Clone this repository:
```bash
git clone https://github.com/Naguroka/Sunov5Scraper.git
cd Sunov5Scraper
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

3. Download the [FFmpeg executable](https://ffmpeg.org/download.html) and place `ffmpeg.exe` in the root folder, or ensure it's in your PATH.

4. Configuration:
   - Copy `.env.example` to `.env`
   - Grab your session cookies from the browser payload and drop them into `.env` under `COOKIES_STR`.

## Large Files / Stored Media

Due to repository limits, the `scraped_songs/` and `wheel_songs/` directories are ignored by Git. Audio results will be downloaded locally into these folders during execution.

## Usage

**WARNING**: Ensure you don't violate the platform's terms of service through aggressive rate limit breaking.

Run the main scraper:
```bash
python main.py
```
