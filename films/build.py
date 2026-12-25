"""Pack the page, the pictures and the recordings into one file that opens anywhere. python -m films.build"""

import base64
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def page():
    read = lambda name: (HERE / name).read_text(encoding="utf-8")  # noqa: E731
    font = lambda name: base64.b64encode((HERE / "page" / name).read_bytes()).decode()  # noqa: E731
    small = lambda name: json.dumps(json.loads(read(name)), separators=(",", ":"))  # noqa: E731
    code = re.sub(r"^export ", "", read("story.js") + read("page/page.js"), flags=re.M)
    out = read("page/source.html")
    parts = {"@@SHOW@@": font("Grandstander.woff2"), "@@TEXT@@": font("Figtree.woff2"), "@@DATA@@": small("recorded.json"), "@@FILMS@@": small("page/films.json"), "@@CODE@@": code}
    for name, value in parts.items():
        out = out.replace(name, value)
    return out


if __name__ == "__main__":
    (HERE / "index.html").write_text(page(), encoding="utf-8", newline="\n")
