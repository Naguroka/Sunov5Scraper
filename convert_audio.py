import os
import subprocess
from pathlib import Path
import json

OUTPUT_DIR = Path("scraped_songs")
FFMPEG_BIN = "ffmpeg.exe"

def is_actually_mp3(path):
    try:
        with open(path, "rb") as f:
            header = f.read(10)
            # ID3 tag or Sync word (FF FB / FF F3)
            if header.startswith(b'ID3') or header.startswith(b'\xff\xfb') or header.startswith(b'\xff\xf3') or header.startswith(b'\xff\xf2'):
                return True
    except:
        pass
    return False

def convert_all():
    all_files = list(OUTPUT_DIR.glob("*"))
    print(f"Scanning {len(all_files)} files...")
    
    count = 0
    
    for file in all_files:
        # Skip folders, json, images, and script itself
        if file.is_dir() or file.suffix.lower() in ['.json', '.py', '.jpg', '.png', '.webp', '.txt']:
            continue
            
        # Check if already a valid MP3
        if file.suffix.lower() == ".mp3" and is_actually_mp3(file):
            continue
            
        print(f"Processing: {file.name}")
        
        # Temp output path
        temp_mp3 = file.with_suffix(".new.mp3")
        
        cmd = [
            FFMPEG_BIN, "-y", "-v", "error",
            "-i", str(file), 
            "-codec:a", "libmp3lame", 
            "-qscale:a", "2", 
            str(temp_mp3)
        ]
        
        try:
            subprocess.run(cmd, check=True)
            
            # If successful, replace original with new MP3
            final_name = file.with_suffix(".mp3")
            
            # Delete original (if different)
            if file != temp_mp3:
                file.unlink()
                
            # Rename temp to final
            if temp_mp3.exists():
                temp_mp3.rename(final_name)
                
            count += 1
            print(f" -> CONVERTED to MP3")
            
        except Exception as e:
            print(f" -> ERROR: {e}")
            if temp_mp3.exists():
                temp_mp3.unlink()

    print(f"\nDone! Converted/Fixed {count} files.")
    
    # Update metadata
    update_metadata()

def update_metadata():
    meta_path = OUTPUT_DIR / "metadata.json"
    if meta_path.exists():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            
            changes = 0
            for entry in data:
                fname = entry.get("filename", "")
                if fname.endswith(".m4a") or fname.endswith(".temp.m4a"):
                     new_name = Path(fname).with_suffix(".mp3").name
                     entry["filename"] = new_name
                     changes += 1
            
            if changes > 0:
                with open(meta_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
                print(f"Metadata updated for {changes} entries.")
        except Exception as e:
            print(f"Metadata error: {e}")

if __name__ == "__main__":
    convert_all()
