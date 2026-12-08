"""Build the concise planning/specification documents from their Markdown sources."""
from pathlib import Path
import re
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parent

def build(source, title, version):
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(1)
    sec.header_distance = sec.footer_distance = Inches(.45)
    for name in ['Normal', 'Title', 'Heading 1', 'Heading 2', 'Header', 'Footer']:
        st = doc.styles[name]
        st.font.name = 'Times New Roman'
        st.font.size = Pt(12)
        st.font.color.rgb = RGBColor(0, 0, 0)
        rf = st.element.get_or_add_rPr().get_or_add_rFonts()
        for key in list(rf.attrib):
            if 'theme' in key.lower(): del rf.attrib[key]
        for attr in ['ascii', 'hAnsi']: rf.set(qn('w:' + attr), 'Times New Roman')
        rf.set(qn('w:eastAsia'), 'Songti TC')
        pf = st.paragraph_format
        pf.space_before = Pt(0)
        pf.space_after = Pt(6)
        pf.line_spacing = Pt(17)
        pf.widow_control = True
        snap = OxmlElement('w:snapToGrid'); snap.set(qn('w:val'), '0')
        st.element.get_or_add_pPr().append(snap)
    doc.styles['Title'].font.size = Pt(19)
    doc.styles['Title'].font.bold = True
    doc.styles['Title'].paragraph_format.line_spacing = Pt(26)
    for border in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):
        border.set(qn('w:val'), 'nil')
    for name, size in [('Heading 1', 15), ('Heading 2', 12.5)]:
        st = doc.styles[name]; st.font.size = Pt(size); st.font.bold = True
        st.paragraph_format.space_before = Pt(12)
        st.paragraph_format.line_spacing = Pt(21)
        st.paragraph_format.keep_with_next = True
    for name in ['Header', 'Footer']: doc.styles[name].font.size = Pt(9)
    sec.header.paragraphs[0].text = '全球城市人工智慧治理研究系統　' + title
    f = sec.footer.paragraphs[0]; f.alignment = WD_ALIGN_PARAGRAPH.CENTER
    f.add_run('版本 ' + version + '　　')
    for instr in ['PAGE', 'NUMPAGES']:
        if instr == 'NUMPAGES': f.add_run(' / ')
        field = OxmlElement('w:fldSimple'); field.set(qn('w:instr'), instr); f._p.append(field)

    def table(lines):
        rows = [[x.strip() for x in l.strip().strip('|').split('|')] for l in lines]
        rows = [r for r in rows if not all(re.fullmatch('[-: ]+', x) for x in r)]
        count = len(rows[0])
        widths = {2:[1.5,5],3:[1.2,3.7,1.6],4:[1.65,1.5,1.6,1.75]}[count]
        if rows[0][0] == '角色': widths = [1.2,2.65,2.65]
        if rows[0][0] == '狀態': widths = [1.3,2.75,2.45]
        if rows[0][0] == '階段': widths = [1.2,4.0,1.3]
        tab = doc.add_table(rows=0, cols=count); tab.alignment = WD_TABLE_ALIGNMENT.CENTER; tab.autofit = False
        for col, w in zip(tab.columns, widths): col.width = Inches(w)
        borders = OxmlElement('w:tblBorders')
        for edge in ['top','left','bottom','right','insideH','insideV']:
            el = OxmlElement('w:' + edge)
            for attr, val in [('val','single'),('sz','4'),('color','D9D9D9')]: el.set(qn('w:' + attr), val)
            borders.append(el)
        tab._tbl.tblPr.append(borders)
        for i, row in enumerate(rows):
            rr = tab.add_row(); pr = rr._tr.get_or_add_trPr(); pr.append(OxmlElement('w:cantSplit'))
            if i == 0: pr.append(OxmlElement('w:tblHeader'))
            if i and all(not x.strip() for x in row[1:]):
                rr.height = Inches(.29); rr.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
            for c, text, width in zip(rr.cells, row, widths):
                c.width = Inches(width); c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
                cp = c._tc.get_or_add_tcPr(); mar = OxmlElement('w:tcMar')
                for edge in ['top','bottom','left','right']:
                    e = OxmlElement('w:' + edge); e.set(qn('w:w'),'65'); e.set(qn('w:type'),'dxa'); mar.append(e)
                cp.append(mar)
                if i == 0:
                    sh = OxmlElement('w:shd'); sh.set(qn('w:fill'),'EEEEEE'); cp.append(sh)
                p = c.paragraphs[0]; p.paragraph_format.space_after = Pt(2); p.paragraph_format.line_spacing = Pt(14)
                p.paragraph_format.keep_with_next = i == 0
                r = p.add_run(text); r.font.size = Pt(10.5); r.bold = i == 0
        spacer = doc.add_paragraph(); spacer.paragraph_format.space_after = Pt(0); spacer.paragraph_format.line_spacing = Pt(4)
        spacer.paragraph_format.space_before = Pt(0)

    lines = source.read_text().splitlines(); i = 0; pagebreak = False
    while i < len(lines):
        line = lines[i].strip()
        if not line: i += 1; continue
        if line == '<!-- pagebreak -->': i += 1; continue
        if line.startswith('|'):
            group = []
            while i < len(lines) and lines[i].strip().startswith('|'): group.append(lines[i]); i += 1
            table(group); continue
        if line.startswith('### '): p = doc.add_heading(line[4:], 2)
        elif line.startswith('## '): p = doc.add_heading(line[3:], 1)
        elif line.startswith('# '):
            p = doc.add_paragraph(line[2:], 'Title'); p.paragraph_format.space_after = Pt(4)
        else: p = doc.add_paragraph(line)
        if pagebreak:
            p.paragraph_format.page_break_before = True
            p.paragraph_format.space_before = Pt(0)
            pagebreak = False
        i += 1
    doc.core_properties.title = '全球城市人工智慧治理研究系統 ' + title
    doc.core_properties.author = ''
    doc.core_properties.subject = '依需求建議書 v4 與附件一 1013 編製'
    doc.core_properties.comments = '未確認契約、人員及交付／驗收日期留白。'
    out = source.with_name('全球城市人工智慧治理研究系統_' + title + '_v' + version + '.docx')
    doc.save(out); print(out)

if __name__ == '__main__':
    build(ROOT/'planning/專案工作計畫書_v1.1.md', '專案工作計畫書', '1.1')
    build(ROOT/'delivery/交付系統需求規格書_v1.2.md', '交付系統需求規格書', '1.2')
