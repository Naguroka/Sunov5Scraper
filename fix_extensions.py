import os
from pathlib import Path

# Pure Python 'magic' check
def get_file_type(path):
    try:
        with open(path, "rb") as f:
            header = f.read(12)
            if header.startswith(b'ID3') or header.startswith(b'\xff\xfb') or header.startswith(b'\xff\xf3'):
                return ".mp3"
            if b'ftyp' in header:
                return ".m4a" # M4A/MP4 container
    except:
        pass
    return None

def fix_extensions():
    folder = Path("scraped_songs")
    count = 0
    for file in folder.glob("*.mp3"):
        actual_ext = get_file_type(file)
        if actual_ext and actual_ext != ".mp3":
            new_path = file.with_suffix(actual_ext)
            try:
                file.rename(new_path)
                print(f"Renamed: {file.name} -> {new_path.name}")
                count += 1
            except Exception as e:
                print(f"Error renaming {file.name}: {e}")
    
    print(f"Fixed {count} files.")

if __name__ == "__main__":
    fix_extensions()
