"""서버 없이도 '기존 계산서·내역서 불러오기'가 되도록 index.html에 넣는 자료.

화면(index.html)은 평소 Python 서버(/api/...)를 부르지만, 서버가 꺼졌거나 연결이 끊기면
("Failed to fetch") 브라우저 안에서 같은 인식 규칙으로 엑셀·Word·글을 읽는다.
규칙은 importer.py 하나만 고치고, 아래 명령으로 index.html의 사본을 다시 만든다:

    python -m drawmatch.web.offline

사본이 importer.py와 다르면 테스트(test_offline_bundle_in_sync)가 실패한다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import importer

INDEX = Path(__file__).parent / "static" / "index.html"
_BLOCK = re.compile(r'(<script type="application/json" id="offlineBundle">)(.*?)(</script>)', re.S)


def offline_bundle() -> dict:
    from .app import meta

    m = meta()
    m["ocr"] = False  # 서버 없이 OCR은 못 한다 (PC마다 다른 값이 사본에 들어가지 않게)
    rules = {
        "num": importer._NUM,
        "unit": importer._UNIT_RE.pattern,
        "input_patterns": [[list(k), rx, u] for k, rx, u in importer.INPUT_PATTERNS],
        "ranges": importer.RANGES,
        "result_patterns": [list(x) for x in importer.RESULT_PATTERNS],
        "result_ranges": importer.RESULT_RANGES,
        "kind_keywords": importer.KIND_KEYWORDS,
        "rail_rx": importer.RAIL_RX,
        "road_rx": importer.ROAD_RX,
    }
    return {"meta": m, "rules": rules}


def bundle_json() -> str:
    # </script> 가 JSON 안에 들어가도 블록이 끊기지 않게 '<' 를 이스케이프
    return json.dumps(offline_bundle(), ensure_ascii=False, separators=(",", ":"), default=str).replace("<", "\\u003c")


def embedded_json(html: str | None = None) -> str:
    html = INDEX.read_text("utf-8") if html is None else html
    m = _BLOCK.search(html)
    return m.group(2) if m else ""


def write_index() -> bool:
    html = INDEX.read_text("utf-8")
    if not _BLOCK.search(html):
        raise SystemExit("index.html에 offlineBundle 블록이 없습니다")
    new = _BLOCK.sub(lambda m: m.group(1) + bundle_json() + m.group(3), html, count=1)
    if new == html:
        return False
    INDEX.write_text(new, "utf-8")
    return True


if __name__ == "__main__":
    print("index.html 갱신됨" if write_index() else "이미 최신")
