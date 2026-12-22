"""Export the Custom HTML panel in PhoneBox's supported page-import format."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'source'))
from phonebox import page_settings


def main():
    html = (ROOT/'phonebox/ClientClock.html').read_text(encoding='utf-8-sig')
    payload = {'phonebox': 'pages', 'version': 1, 'pages': [page_settings(html)]}
    path = ROOT/'phonebox/ClientClock-page.json'
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(path)


if __name__ == '__main__':
    main()
