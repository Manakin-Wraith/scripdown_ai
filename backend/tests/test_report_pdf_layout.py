"""The downloaded PDF is rendered by WeasyPrint, not a browser: check spacing."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import fitz
import pytest

from services.report_service import report_service, WEASYPRINT_AVAILABLE

pytestmark = pytest.mark.skipif(not WEASYPRINT_AVAILABLE, reason="weasyprint not installed")


def _words(body):
    from weasyprint import HTML, CSS
    pdf = HTML(string=f"<html><body>{body}</body></html>").write_pdf(
        stylesheets=[CSS(string=report_service._get_report_css())])
    return {w[4]: w for w in fitz.open(stream=pdf, filetype="pdf")[0].get_text("words")}


def test_header_fields_are_separated():
    words = _words('<div class="script-info"><p><b>Script:</b> Alpha</p>'
                   '<p><b>Writer:</b> Beta</p></div>')
    assert words["Writer:"][0] - words["Alpha"][2] > 8


def test_long_value_does_not_overlap_its_label():
    long_value = "Opening " + "words that wrap across the whole page " * 8
    words = _words('<div class="breakdown-grid"><div class="breakdown-item">'
                   '<span class="label">Description:</span> '
                   f'<span class="value">{long_value}</span></div></div>')
    assert words["Opening"][0] - words["Description:"][2] > 4
