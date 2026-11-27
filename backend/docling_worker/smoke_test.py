"""Run actual OCR and chunk/reference checks in the built worker, offline."""
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .converter import convert
from .quality import OCR_POLICY, normalized


def main():
    # These are raster-only PDFs: success cannot come from an embedded text layer.
    samples = [
        ('City governance requires human review.', 'governance', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
        ('城市治理需要人工審查', '人工審查', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'),
        ('城市治理需要人工审查', '人工审查', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'),
    ]
    with tempfile.TemporaryDirectory() as directory:
        for index, (text, expected, font_path) in enumerate(samples):
            page = Image.new('RGB', (1800, 900), 'white')
            ImageDraw.Draw(page).text((100, 200), text, fill='black', font=ImageFont.truetype(font_path, 64))
            source = Path(directory) / f'scan-{index}.pdf'
            # 64 px at 300 DPI is about 15 pt: a normal document text size.
            page.save(source, 'PDF', resolution=300)
            result = convert(source)
            assert result['ocr_policy'] == OCR_POLICY
            assert result['chunks'] and result['ocr_audit'], 'OCR did not produce audited chunks'
            assert normalized(expected) in normalized(' '.join(b['text'] for b in result['blocks'])), result['warnings']
            blocks = {b['id']: b for b in result['blocks']}
            for chunk in result['chunks']:
                assert chunk['refs']
                for ref in chunk['refs']:
                    assert ref['page'] == 1
                    assert 0 <= ref['start'] < ref['end'] <= len(blocks[ref['block_id']]['text'])
        source = Path(directory) / 'smoke.txt'
        source.write_text('City governance requires human review.')
        assert convert(source)['chunks']
        # Deterministic regression: headings without body paragraphs must not
        # disappear, regardless of how the layout model labels the scan fixtures.
        source = Path(directory) / 'heading-only.md'
        source.write_text('# City governance requires human review.\n')
        result = convert(source)
        assert result['chunks'] and result['blocks']
        assert 'governance' in result['chunks'][0]['content']
        blocks = {b['id']: b for b in result['blocks']}
        for chunk in result['chunks']:
            assert chunk['refs']
            for ref in chunk['refs']:
                assert 0 <= ref['start'] < ref['end'] <= len(blocks[ref['block_id']]['text'])
    print('Tesseract English, traditional/simplified Chinese, references, TXT and heading-only smoke tests passed')


if __name__ == '__main__':
    main()
