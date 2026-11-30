"""Namespaced adapter for the preserved original two-store outbox exercise."""

import importlib.util
import re

from .contract import Conflict, Rejected
from .source import ROOT

spec = importlib.util.spec_from_file_location(
    "parcel_legacy_store", ROOT / "legacy" / "store.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Legacy:
    def __init__(self, root):
        self.engine = module.Relay(root)

    def mutate(self, path, body):
        try:
            if path == "/api/legacy/shipments":
                return self.engine.create(body)
            match = re.fullmatch(r"/api/legacy/events/([0-9a-f]{32})/deliver", path)
            if match:
                if not isinstance(body, dict) or set(body) != {"fault"}:
                    raise Rejected("Expected only fault")
                return self.engine.deliver(match[1], body["fault"])
            raise Rejected("Unknown legacy operation")
        except module.Conflict as exc:
            raise Conflict(str(exc)) from exc
        except (module.Missing, ValueError) as exc:
            raise Rejected(str(exc)) from exc

    @staticmethod
    def asset(path):
        if path == "/legacy/":
            text = (ROOT / "legacy" / "index.html").read_text(encoding="utf-8")
            text = text.replace(
                'href="/style.css"', 'href="/legacy/style.css"'
            ).replace('src="/app.js"', 'src="/legacy/app.js"')
            text = text.replace(
                "</head>", '<link rel="stylesheet" href="/legacy/dark.css" /></head>'
            )
            text = text.replace(
                "<body>",
                '<body><div class="legacy-banner"><a href="/">DICOM workbench</a><span>Preserved legacy exercise · fictional stationery shipments · no native network transfer</span></div>',
            )
            return text.encode(), "text/html"
        if path == "/legacy/app.js":
            return (ROOT / "legacy" / "app.js").read_bytes().replace(
                b"/api/", b"/api/legacy/"
            ), "text/javascript"
        if path == "/legacy/style.css":
            return (ROOT / "legacy" / "style.css").read_bytes(), "text/css"
        if path == "/legacy/dark.css":
            return (ROOT / "web" / "legacy-dark.css").read_bytes(), "text/css"
        return None
