"""Optional online availability maintenance; unit tests do not invoke it."""
from __future__ import annotations
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.source_registry import SourceRegistry


def check_url(url: str, timeout: float = 10.0) -> tuple[bool, str]:
    try:
        request = Request(url, headers={"User-Agent": "official-source-maintenance/1.0"})
        with urlopen(request, timeout=timeout) as response:
            return 200 <= response.status < 400, str(response.status)
    except HTTPError as exc:
        return False, str(exc.code)
    except (URLError, TimeoutError) as exc:
        return False, str(exc)


def main() -> int:
    failed = 0
    for source in SourceRegistry().all(verified_only=False):
        ok, detail = check_url(source["url"])
        print(f"{'OK' if ok else 'BROKEN'} {source['source_id']} {detail} {source['url']}")
        failed += int(not ok)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
