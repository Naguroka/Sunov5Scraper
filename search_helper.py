import sys

def find_string(filename, query):
    with open(filename, 'r', encoding='utf-8') as f:
        content = f.read()
        pos = 0
        while True:
            pos = content.find(query, pos)
            if pos == -1:
                break
            # Print some context
            start = max(0, pos - 100)
            end = min(len(content), pos + 100)
            print(f"Found at {pos}: ...{content[start:end]}...")
            pos += len(query)

if __name__ == "__main__":
    find_string(sys.argv[1], sys.argv[2])
