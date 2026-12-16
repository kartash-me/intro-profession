from os import getenv
from pathlib import Path
from shutil import copyfile

bind = f"0.0.0.0:{getenv('PORT', '8000')}"
workers = 1
threads = 4
timeout = 60

# Amvera's file picker also supports uploading the assets as individual files.
for name, folder in (("index.html", "templates"), ("style.css", "static")):
    source = Path(name)
    if source.is_file():
        target = Path(folder)
        target.mkdir(exist_ok=True)
        copyfile(source, target / name)
