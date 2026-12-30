"""
2.6.0: a photo or a picture of a statement is read, proved by its own running balance,
and the answer says where each word stands on the page (`places`), read or not.
"""

import io
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import app as bsp  # noqa: E402
import api_auth  # noqa: E402
from extractors import text_extractor as te  # noqa: E402
from synth_pdf import pdf_bytes, statement_pdf  # noqa: E402

ROWS = [('01/06/2025', 'NEFT CR ACME TRADERS', 'UTR4455', 0, 25000), ('04/06/2025', 'RTGS DR SUPPLIER', 'UTR4456', 18000, 0),
        ('05/06/2025', 'BANK CHARGES', '', 59, 0), ('30/06/2025', 'INT CREDIT', '', 0, 41.25)]

pytestmark = pytest.mark.skipif(not shutil.which('tesseract'), reason='tesseract is not installed here')


@pytest.fixture(autouse=True)
def _open_api(monkeypatch):
    monkeypatch.setitem(api_auth._api_keys, 'places-test', 'test')


def picture(rows=ROWS, tilt=0.0, fmt='PNG', orientation=None, pdf=None):
    import pypdfium2
    from PIL import Image
    data = pdf or statement_pdf(rows, opening=5000, layout='two_columns', header_lines=['Account No: XXXXXX7788'])[0]
    img = pypdfium2.PdfDocument(data)[0].render(scale=2.4).to_pil().convert('L')
    if tilt:
        img = img.rotate(tilt, expand=True, fillcolor=255, resample=Image.BICUBIC)
    out = io.BytesIO()
    if orientation == 6:       # held upright: the file lies on its side and its EXIF says turn it back
        exif = Image.Exif()
        exif[274] = 6
        img.rotate(90, expand=True).save(out, fmt, exif=exif)
    else:
        img.save(out, fmt)
    return out.getvalue(), img


def ask(data, name, **form):
    return bsp.app.test_client().post('/api/v1/parse', headers={'X-API-Key': 'places-test'},
                                      data={'file': (io.BytesIO(data), name), 'allow_ai': 'false', **form})


def words(page):
    return {w[0]: w for line in page['lines'] for w in line}


@pytest.mark.parametrize('tilt', [0.0, 0.6])
def test_a_picture_is_read_and_proved_by_its_balances(tilt):
    data, img = picture(tilt=tilt)
    res = ask(data, 'photo.png', places='true')
    body = res.get_json()
    assert res.status_code == 200, body
    assert body['read_by'] == 'ocr' and body['column_map']['reader'] == 'table'
    assert [(t['date'], t['withdrawal'], t['deposit']) for t in body['transactions']][1][1] == '18,000.00'
    assert len(body['transactions']) == 4
    page = body['places'][0]
    assert (page['page'], page['w'], page['h']) == (1, img.width, img.height)
    w = words(page)['18,000.00']
    # the box holds ink on the picture the caller sent
    box = [w[1] * img.width // 10000, w[2] * img.height // 10000, w[3] * img.width // 10000, w[4] * img.height // 10000]
    assert img.crop(box).getextrema()[0] < 120
    assert box[2] - box[0] < img.width / 6


def test_a_phone_photo_on_its_side_is_placed_as_browsers_show_it():
    data, img = picture(fmt='JPEG', orientation=6)
    body = ask(data, 'IMG_1.jpg', places='true').get_json()
    assert body['success'] and (body['places'][0]['w'], body['places'][0]['h']) == img.size


def test_an_unread_picture_still_says_where_its_words_are():
    data, _ = picture(pdf=pdf_bytes([[(60, 500 - 20 * i, f'line {i} of a letter about nothing, 12.00 and 13.50') for i in range(8)]]))
    res = ask(data, 'letter.png', places='true')
    body = res.get_json()
    assert res.status_code == 400 and body['code'] == 'PARSE_FAILED'
    assert '12.00' in words(body['places'][0])


def test_places_come_only_when_asked_and_never_for_a_text_pdf():
    data, _ = picture()
    assert 'places' not in ask(data, 'photo.png').get_json()
    pdf, _r = statement_pdf(ROWS, opening=5000, layout='two_columns')
    assert 'places' not in ask(pdf, 'text.pdf', places='true').get_json()


def test_a_broken_or_huge_picture_is_refused_in_words(monkeypatch):
    res = ask(b'not a picture', 'x.jpg')
    assert res.status_code == 400 and res.get_json()['code'] == 'EXTRACTION_FAILED'
    monkeypatch.setattr(te, '_MAX_PICTURE_PIXELS', 10)
    assert 'too large' in ask(picture()[0], 'x.png').get_json()['error']
