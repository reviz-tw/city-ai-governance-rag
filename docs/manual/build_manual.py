"""Build the screenshot-based operating guide from manual-content.json."""
import json
from pathlib import Path
from PIL import Image
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parent
PAGES = json.loads((ROOT / 'manual-content.json').read_text())
BASE = '全球城市人工智慧治理研究系統_系統操作教學文件_v1.1'
doc = Document()
sec = doc.sections[0]
sec.orientation = WD_ORIENT.LANDSCAPE
sec.page_width, sec.page_height = Inches(11), Inches(8.5)
sec.top_margin = sec.bottom_margin = Inches(.55)
sec.left_margin = sec.right_margin = Inches(.65)
sec.header_distance = sec.footer_distance = Inches(.24)
for name in ['Normal', 'Title', 'Heading 1', 'Caption', 'Header', 'Footer']:
    s = doc.styles[name]
    s.font.name = 'Times New Roman'
    s.font.size = Pt(12)
    s.font.color.rgb = RGBColor(0, 0, 0)
    rf = s.element.get_or_add_rPr().get_or_add_rFonts()
    for key in list(rf.attrib):
        if 'theme' in key.lower(): del rf.attrib[key]
    for key in ['ascii', 'hAnsi']: rf.set(qn('w:' + key), 'Times New Roman')
    rf.set(qn('w:eastAsia'), 'Songti TC')
    pf = s.paragraph_format
    pf.space_before = Pt(0); pf.space_after = Pt(4)
    pf.line_spacing = Pt(16)
    pf.widow_control = True
    el = OxmlElement('w:snapToGrid'); el.set(qn('w:val'), '0')
    s.element.get_or_add_pPr().append(el)
for name in ['Title', 'Heading 1']:
    s = doc.styles[name]; s.font.size = Pt(18); s.font.bold = True
    s.paragraph_format.line_spacing = Pt(24)
    s.paragraph_format.space_after = Pt(7)
    s.paragraph_format.keep_with_next = True
for border in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):
    border.set(qn('w:val'), 'nil')
for name in ['Caption', 'Header', 'Footer']:
    doc.styles[name].font.size = Pt(9)
    doc.styles[name].paragraph_format.line_spacing = Pt(12)
    doc.styles[name].font.italic = False
sec.header.paragraphs[0].text = '全球城市人工智慧治理研究系統　系統操作教學文件'
f = sec.footer.paragraphs[0]; f.alignment = WD_ALIGN_PARAGRAPH.CENTER
f.add_run('v1.1　　')
for instr in ['PAGE', 'NUMPAGES']:
    if instr == 'NUMPAGES': f.add_run(' / ')
    el = OxmlElement('w:fldSimple'); el.set(qn('w:instr'), instr); f._p.append(el)
doc.core_properties.title = '全球城市人工智慧治理研究系統 系統操作教學文件'
doc.core_properties.subject = '新版前台登入、研究與管理操作'
doc.core_properties.author = ''
md = []

def paragraph(text, secondary=False):
    p = doc.add_paragraph()
    if text.startswith('操作入口：'):
        from docx.opc.constants import RELATIONSHIP_TYPE as RT
        prefix, url = text.split('：', 1)
        p.add_run(prefix + '：')
        link = OxmlElement('w:hyperlink')
        link.set(qn('r:id'), p.part.relate_to(url, RT.HYPERLINK, is_external=True))
        run = OxmlElement('w:r'); txt = OxmlElement('w:t'); txt.text = url
        run.append(txt); link.append(run); p._p.append(link)
    else:
        p.add_run(text)
    if secondary:
        p.paragraph_format.line_spacing = Pt(14)
        for r in p.runs: r.font.size = Pt(10.5)
    md.append(text + '\n')
    return p

def picture(filename, caption, width=9.2, maxheight=4.65):
    path = ROOT / 'screenshots' / filename
    with Image.open(path) as im: iw, ih = im.size
    width = min(width, maxheight * iw / ih)
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(3); p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1
    p.paragraph_format.keep_with_next = True
    inline = p.add_run().add_picture(str(path), width=Inches(width))
    inline._inline.docPr.set('descr', caption)
    cap = doc.add_paragraph(caption, 'Caption'); cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    md.append(f'![{caption}](screenshots/{filename})\n')

def table(spec):
    headers, rows = spec['headers'], spec['rows']
    widths = [2.1, 7.6] if len(headers) == 2 else [.48, 3.32, 5.2, .7]
    t = doc.add_table(rows=0, cols=len(headers)); t.autofit = False
    for col, w in zip(t.columns, widths): col.width = Inches(w)
    borders = OxmlElement('w:tblBorders')
    for edge in ['top','left','bottom','right','insideH','insideV']:
        el = OxmlElement('w:' + edge)
        for key,val in [('val','single'),('sz','4'),('color','D9D9D9')]: el.set(qn('w:' + key),val)
        borders.append(el)
    t._tbl.tblPr.append(borders)
    for i, vals in enumerate([headers] + rows):
        row = t.add_row(); pr = row._tr.get_or_add_trPr(); pr.append(OxmlElement('w:cantSplit'))
        if i == 0: pr.append(OxmlElement('w:tblHeader'))
        for c, val, width in zip(row.cells, vals, widths):
            c.width = Inches(width)
            tcp = c._tc.get_or_add_tcPr()
            mar = OxmlElement('w:tcMar')
            for edge in ['top','bottom','left','right']:
                el = OxmlElement('w:' + edge); el.set(qn('w:w'), '80'); el.set(qn('w:type'), 'dxa'); mar.append(el)
            tcp.append(mar)
            if i == 0:
                el = OxmlElement('w:shd'); el.set(qn('w:fill'), 'EEEEEE'); tcp.append(el)
            p = c.paragraphs[0]; p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = Pt(15)
            p.paragraph_format.keep_with_next = i == 0
            r = p.add_run(val); r.font.size = Pt(11); r.bold = i == 0
    doc.add_paragraph().paragraph_format.space_after = Pt(0)
    md.append('| ' + ' | '.join(headers) + ' |')
    md.append('| ' + ' | '.join(['---'] * len(headers)) + ' |')
    for vals in rows: md.append('| ' + ' | '.join(vals) + ' |')
    md.append('')

for idx, page in enumerate(PAGES):
    if idx: doc.add_page_break()
    doc.add_paragraph(page['title'], 'Title' if idx == 0 else 'Heading 1')
    md.append(('# ' if idx == 0 else '## ') + page['title'] + '\n')
    if page.get('subtitle'): paragraph(page['subtitle'].replace('｜', '　'))
    for text in page.get('paragraphs', []): paragraph(text)
    for n, text in enumerate(page.get('steps', []), 1):
        p = paragraph(f'{n}. {text}')
        p.paragraph_format.left_indent = Inches(.2)
        p.paragraph_format.first_line_indent = Inches(-.2)
    if page.get('table'): table(page['table'])
    if page.get('image'):
        picture(page['image'], page['caption'], page.get('image_width', 9.2), 4.55 if idx == 0 else 4.65)
    for im in page.get('images', []): picture(im['file'], im['caption'], im.get('width', 9.2))
    if page.get('note'): paragraph(page['note'], secondary=True)
    for text in page.get('paragraphs_after', []):
        if text.startswith('委託單位確認'): doc.add_paragraph().paragraph_format.space_after = Pt(32)
        paragraph(text)

doc.save(ROOT / (BASE + '.docx'))
(ROOT / '系統操作教學文件_v1.1.md').write_text('\n'.join(md) + '\n')
print(ROOT / (BASE + '.docx'))
