"""Keep hit-test regions in the upright preview's coordinate system."""
import re
from itertools import pairwise

from PIL import Image

from ..ingestion import parse_musicxml
from ..text_ocr import ScriptAwareOCR


def preview_regions(page, raw, out, number, job_id=None):
    out.mkdir(exist_ok=True, parents=True)
    filename = "preview.png" if number == 1 else f"preview-{number}.png"
    with Image.fromarray(page.gray_clean) as raster:
        raster.save(out / filename)
    h, w = page.gray_clean.shape
    root = parse_musicxml(raw)
    parts = [part.findall("measure") for part in root.iterfind("part")]
    bars = max(parts, key=len)
    # Only request word boxes when the engine has supplied a lyric layer.
    tokens = (ScriptAwareOCR(job_id=job_id).read_page(page)
              if root.find(".//lyric/text") is not None else [])
    starts = sorted({0, len(bars)} | {i for part in parts for i, bar in enumerate(part)
                                     if bar.xpath("print[@new-system='yes' or @new-page='yes']")})
    result = []
    pad = (page.staffspace or 20) * 3
    for k, (start, end) in enumerate(pairwise(starts)):
        # If a page has no note coordinates, use the measured staff system
        # and the exported relative measure widths as an approximate region.
        n = len(page.staves)
        count = len(starts) - 1
        rows = page.staves[k*n//count:max(k*n//count+1, (k+1)*n//count)]
        left = min(s.source_bbox[0] for s in rows)
        right = max(s.source_bbox[2] for s in rows)
        weights = [max(1, float(bar.get("width", "1"))) for bar in bars[start:end]]
        total = sum(weights)
        x = left
        for bar, weight in zip(bars[start:end], weights, strict=True):
            next_x = min(right, x + (right-left) * weight/total)
            box = (x, max(0, rows[0].source_bbox[1]-pad/h),
                   next_x, min(1, rows[-1].source_bbox[3]+pad/h))
            points = [(int(m[1]), int(m[2])) for comment in bar.xpath(".//comment()")
                      if (m := re.search(r"imgpos: *(\d+), *(\d+)", comment.text or ""))
                      and int(m[1]) < w and int(m[2]) < h]
            if points:
                xs, ys = zip(*points)
                box = (max(0, (min(xs)-pad)/w), max(0, (min(ys)-pad)/h),
                       min(1, (max(xs)+pad)/w), min(1, (max(ys)+pad)/h))
            words = []
            for token in tokens:
                l, t, r, b = token.source_bbox
                if box[0] <= (l+r)/2 <= box[2] and box[1] <= (t+b)/2 <= box[3]+2*pad/h:
                    words.append(dict(text=token.text, source_bbox=token.source_bbox,
                                      text_warning=token.text_warning))
            result.append(dict(preview=filename, source_bbox=box, approximate=not points, words=words))
            x = next_x
    return result
