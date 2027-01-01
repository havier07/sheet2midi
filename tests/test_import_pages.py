from contextlib import closing
from io import BytesIO

import pytest
from fastapi import HTTPException

from backend.adapters.local.worker_tasks import select_pdf_pages
from backend.api.routes_jobs import page_indices


@pytest.mark.parametrize("value", ["0", "-1", "3-2", "1,1", "2,1", "1-9999999", "1,,2", "x"])
def test_invalid_pages(value):
    with pytest.raises(HTTPException):
        page_indices(value, 30)


def test_selected_pages():
    pdf = pytest.importorskip("pypdfium2")
    stream = BytesIO()
    with closing(pdf.PdfDocument.new()) as src:
        for i in range(6):
            src.new_page(100+i, 200).close()
        src.save(stream)
    indices = page_indices("1, 3-6", 5)
    assert indices == [0, 2, 3, 4, 5]
    with closing(pdf.PdfDocument(select_pdf_pages(stream.getvalue(), indices))) as result:
        assert [result.get_page_size(i)[0] for i in range(len(result))] == [100, 102, 103, 104, 105]
    with pytest.raises(ValueError, match="E105"):
        select_pdf_pages(stream.getvalue(), [6])
