from bs4 import BeautifulSoup

def analyze():
    try:
        with open("debug_fail_song_2.html", "r", encoding="utf-8") as f:
            html = f.read()
    except FileNotFoundError:
        print("debug_fail_song_2.html not found.")
        return

    soup = BeautifulSoup(html, "html.parser")
    
    # 1. Look for Play/Pause buttons
    buttons = soup.find_all("button")
    
    with open("analysis_output.txt", "w", encoding="utf-8") as out:
        out.write(f"Found {len(buttons)} buttons.\n")
        out.write("\n--- Buttons ---\n")
        for btn in buttons:
            lbl = btn.get("aria-label", "")
            title = btn.get("title", "")
            svg = btn.find("svg")
            has_svg = "Yes" if svg else "No"
            out.write(f"Button: Label='{lbl}', Title='{title}', SVG={has_svg}, Classes={btn.get('class')}, Disabled={btn.has_attr('disabled')}\n")

        # 2. Look for Duration
        out.write("\n--- Duration Elements ---\n")
        # div[class*="tabular-nums"]
        tabulars = soup.select('div[class*="tabular-nums"]')
        for el in tabulars:
            out.write(f"Tabular Num: '{el.get_text()}' Class='{el.get('class')}'\n")
            
    with open("analysis_output.txt", "a", encoding="utf-8") as out:
        # 3. Look for Song Title in context
        out.write("\n--- Song Title Context ---\n")
        # Find the specific text node and traverse up
        target_text = "As melodias de cabo verde"
        found = soup.find(string=lambda t: t and target_text in t)
        if found:
            parent = found.parent
            out.write(f"Found '{target_text}' in tag: {parent.name} Class: {parent.get('class')}\n")
            
            # Traverse up to find the row
            row = parent
            for _ in range(5):
                if row:
                    out.write(f"  Parent: {row.name} Class: {row.get('class')} Role: {row.get('role')}\n")
                    row = row.parent
        else:
            out.write(f"'{target_text}' not found in HTML.\n")
            
        out.write("\n--- All Song Links ---\n")
        links = soup.select('a[href^="/song/"]')
        for i, el in enumerate(links):
            out.write(f"{i}: Text='{el.get_text(strip=True)}' Href='{el.get('href')}'\n")

if __name__ == "__main__":
    analyze()
