import os
import zipfile
import shutil
import urllib.request
from pathlib import Path

FFMPEG_URL = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
ZIP_NAME = "ffmpeg.zip"
EXTRACT_DIR = "ffmpeg_temp"

def install_ffmpeg():
    print("Downloading FFmpeg...")
    try:
        urllib.request.urlretrieve(FFMPEG_URL, ZIP_NAME)
        print("Download complete.")
    except Exception as e:
        print(f"Download failed: {e}")
        return

    print("Extracting...")
    with zipfile.ZipFile(ZIP_NAME, 'r') as zip_ref:
        zip_ref.extractall(EXTRACT_DIR)

    # Find ffmpeg.exe
    ffmpeg_bin = None
    for root, dirs, files in os.walk(EXTRACT_DIR):
        if "ffmpeg.exe" in files:
            ffmpeg_bin = Path(root) / "ffmpeg.exe"
            break
            
    if ffmpeg_bin:
        shutil.move(str(ffmpeg_bin), "ffmpeg.exe")
        print("Success! ffmpeg.exe moved to project root.")
    else:
        print("Could not find ffmpeg.exe in the downloaded archive.")

    # Cleanup
    try:
        os.remove(ZIP_NAME)
        shutil.rmtree(EXTRACT_DIR)
    except:
        pass

if __name__ == "__main__":
    install_ffmpeg()
