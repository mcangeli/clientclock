"""Build a clean, shareable Windows distribution from an explicit file list."""
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    if sys.platform != 'win32':
        raise SystemExit('Build the Windows app on Windows.')
    dist = ROOT / 'dist'
    bundle = dist / 'ClientClock'
    if bundle.exists():
        raise SystemExit('dist/ClientClock already exists. Move it aside before building a fresh copy.')
    bundle.mkdir(parents=True)
    subprocess.run([sys.executable, str(ROOT/'scripts/build_phonebox_page.py')], check=True, cwd=ROOT)
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onefile', '--windowed',
                    '--name', 'ClientClock', '--icon', str(ROOT/'source/clientclock.ico'),
                    '--distpath', str(bundle), '--workpath', str(ROOT/'build/pyinstaller'),
                    '--specpath', str(ROOT/'build'), str(ROOT/'source/app.py')], check=True, cwd=ROOT)
    plugin = ROOT / 'streamdeck/com.local.clientclock.sdPlugin'
    subprocess.run(['node', str(ROOT/'node_modules/@elgato/cli/bin/streamdeck.mjs'), 'pack', str(plugin),
                    '--output', str(bundle), '--no-update-check', '--no-file-list', '--force'], check=True, cwd=ROOT)
    for name in ('phonebox', 'licenses'):
        shutil.copytree(ROOT/name, bundle/name)
    shutil.copy2(ROOT/'LICENSE', bundle/'LICENSE')
    (bundle/'source').mkdir()
    for source in (ROOT/'source').iterdir():
        if source.suffix in ('.py', '.ico'):
            shutil.copy2(source, bundle/'source'/source.name)
    for name in ('START HERE.pdf', 'ClientClock screenshot.png'):
        shutil.copy2(ROOT/'docs'/name, bundle/name)
    shutil.copy2(ROOT/'docs/Windows guide.txt', bundle/'Read me.txt')
    shutil.copy2(ROOT/'README.md', bundle/'Source and build information.md')
    archive = dist/'ClientClock-Windows.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zipped:
        for file in sorted(bundle.rglob('*')):
            if file.is_file():
                zipped.write(file, file.relative_to(dist))
    print(archive)


if __name__ == '__main__':
    main()
