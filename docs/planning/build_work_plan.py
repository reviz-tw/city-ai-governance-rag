from pathlib import Path
import re
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parent
OUT = ROOT / '全球城市人工智慧治理研究系統_專案工作計畫書_v1.0.docx'
doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Inches(8.5), Inches(11)
sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(1)
sec.header_distance = sec.footer_distance = Inches(.45)
sec.different_first_page_header_footer = True

def fontstyle(style, size, bold=False):
    style.font.name = 'Times New Roman'
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = RGBColor.from_string('000000')
    rf = style.element.get_or_add_rPr().get_or_add_rFonts()
    for key in list(rf.attrib):
        if 'Theme' in key or 'theme' in key: del rf.attrib[key]
    rf.set(qn('w:ascii'), 'Times New Roman')
    rf.set(qn('w:hAnsi'), 'Times New Roman')
    rf.set(qn('w:eastAsia'), 'Songti TC')
    pf = style.paragraph_format
    pf.line_spacing = Pt(17)
    pf.space_after = Pt(6)
    pf.widow_control = True
    snap=OxmlElement('w:snapToGrid');snap.set(qn('w:val'),'0');style.element.get_or_add_pPr().append(snap)

for sn in ['Normal', 'Title', 'Subtitle', 'Heading 1', 'Heading 2', 'Heading 3', 'Header', 'Footer']:
    fontstyle(doc.styles[sn], 12)
fontstyle(doc.styles['Title'], 19, True)
fontstyle(doc.styles['Subtitle'], 14)
fontstyle(doc.styles['Heading 1'], 15, True)
fontstyle(doc.styles['Heading 2'], 12.5, True)
fontstyle(doc.styles['Heading 3'], 12, True)
fontstyle(doc.styles['Header'], 9)
fontstyle(doc.styles['Footer'], 9)
for sn in ['Heading 1','Heading 2','Heading 3']:
    doc.styles[sn].paragraph_format.keep_with_next = True
    doc.styles[sn].paragraph_format.space_before = Pt(12)
    doc.styles[sn].paragraph_format.line_spacing = Pt(21)
doc.styles['Title'].paragraph_format.line_spacing = Pt(26)
for border in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):
    border.set(qn('w:val'),'nil')

h = sec.header.paragraphs[0]
h.text = '全球城市人工智慧治理研究系統　專案工作計畫書'
f = sec.footer.paragraphs[0]
f.alignment = WD_ALIGN_PARAGRAPH.CENTER
f.add_run('版本 1.0　　')
field = OxmlElement('w:fldSimple'); field.set(qn('w:instr'),'PAGE'); f._p.append(field)
f.add_run(' / ')
field = OxmlElement('w:fldSimple'); field.set(qn('w:instr'),'NUMPAGES'); f._p.append(field)

def puttext(p, text):
    # Native bold requirement labels; do not insert chat citation markup.
    m=re.match(r'^((?:FR|NFR)-\d+)(　|\s)(.*)', text)
    if m:
        p.add_run(m[1]+'　').bold=True
        p.add_run(m[3])
    else: p.add_run(text)

def table(lines):
    rows = [[c.strip() for c in line.strip().strip('|').split('|')] for line in lines]
    rows = [r for r in rows if not all(re.fullmatch(r'[-: ]+', c) for c in r)]
    n=len(rows[0])
    tab=doc.add_table(rows=1, cols=n)
    tab.alignment=WD_TABLE_ALIGNMENT.CENTER
    tab.autofit=False
    if n==2: widths=[2.0,4.5]
    elif n==3:
        widths=[1.35,2.55,2.6]
        if rows[0][0]=='角色': widths=[1.4,3.3,1.8]
        if rows[0][0]=='項目': widths=[1.4,2.55,2.55]
        if rows[0][1]=='核定內容': widths=[2.0,2.8,1.7]
        if rows[0][1]=='第一份': widths=[2.0,2.25,2.25]
        if rows[0][0]=='需求位置': widths=[1.4,3.0,2.1]
    else:
        widths=[1.55,1.65,1.65,1.65]
        if rows[0][0]=='編號／工作包': widths=[1.15,2.0,2.3,1.05]
        if rows[0][0]=='里程碑': widths=[1.1,2.25,1.1,2.05]
        if rows[0][0]=='編號': widths=[.55,1.45,3.3,1.2]
        if rows[0][0]=='期別': widths=[.75,.6,3.9,1.25]
        if rows[0][0]=='需求位置': widths=[1.35,2.15,1.55,1.45]
    for c,w in zip(tab.columns,widths): c.width=Inches(w)
    borders=OxmlElement('w:tblBorders')
    for edge in ['top','left','bottom','right','insideH','insideV']:
        el=OxmlElement('w:'+edge); el.set(qn('w:val'),'single');el.set(qn('w:sz'),'4');el.set(qn('w:color'),'D9D9D9');borders.append(el)
    tab._tbl.tblPr.append(borders)
    for idx,row in enumerate(rows):
        rr=tab.rows[0] if idx==0 else tab.add_row()
        trpr=rr._tr.get_or_add_trPr()
        no=OxmlElement('w:cantSplit');trpr.append(no)
        if idx>0 and all(not c.strip() for c in row[1:]):
            from docx.enum.table import WD_ROW_HEIGHT_RULE
            rr.height=Inches(.30 if rows[0][1]!='第一份' else .55)
            rr.height_rule=WD_ROW_HEIGHT_RULE.AT_LEAST
        if idx==0:
            repeat=OxmlElement('w:tblHeader');trpr.append(repeat)
        for ci,(cell,text) in enumerate(zip(rr.cells,row)):
            cell.width=Inches(widths[ci]);cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.TOP
            tcpr=cell._tc.get_or_add_tcPr()
            mar=OxmlElement('w:tcMar')
            for edge in ['top','left','bottom','right']:
                el=OxmlElement('w:'+edge);el.set(qn('w:w'),'75');el.set(qn('w:type'),'dxa');mar.append(el)
            tcpr.append(mar)
            if idx==0:
                sh=OxmlElement('w:shd');sh.set(qn('w:fill'),'EEEEEE');tcpr.append(sh)
            p=cell.paragraphs[0];p.paragraph_format.space_after=Pt(2);p.paragraph_format.space_before=Pt(1);p.paragraph_format.line_spacing=Pt(14)
            p.paragraph_format.keep_with_next = idx==0
            run=p.add_run(text);run.font.size=Pt(10.5 if rows[0][0]!='編號' else 10)
            if rows[0][0]=='工具群組' and idx>0 and ci==1:
                run.font.size=Pt(9)
            run.bold=idx==0
    doc.add_paragraph().paragraph_format.space_after=Pt(0)

lines=(ROOT/'專案工作計畫書_v1.0.md').read_text().splitlines()
i=0; cover=True; titles=0; pending_break=False
while i<len(lines):
    line=lines[i].strip()
    if not line: i+=1;continue
    if line=='<!-- pagebreak -->':
        pending_break = cover
        cover=False;i+=1;continue
    if line.startswith('|'):
        group=[]
        while i<len(lines) and lines[i].strip().startswith('|'):
            group.append(lines[i]);i+=1
        table(group);continue
    if line.startswith('# '):
        p=doc.add_paragraph(line[2:], 'Title');titles+=1
        p.paragraph_format.space_before=Pt(60 if titles==1 else 8)
        p.paragraph_format.space_after=Pt(20 if titles==2 else 4)
    elif line.startswith('## '):
        p=doc.add_heading(line[3:], level=1)
        if pending_break or line.startswith('## 1. ') or line.startswith('## 附錄 '):
            p.paragraph_format.page_break_before=True
        p.paragraph_format.space_before=Pt(18)
        pending_break=False
    elif line.startswith('### '):
        p=doc.add_heading(line[4:], level=2)
        if line.startswith('### B.3') or line.startswith('### B.5'): p.paragraph_format.page_break_before=True
    else:
        p=doc.add_paragraph();puttext(p,line)
        if re.match(r'^\d+\. ',line) and not cover:
            p.paragraph_format.space_after=Pt(1)
        if cover:
            p.paragraph_format.space_after=Pt(12)
            if 'commit ' in line:
                for r in p.runs:r.font.size=Pt(10)
    i+=1

doc.core_properties.title='全球城市人工智慧治理研究系統 專案工作計畫書'
doc.core_properties.subject='依附件一 1013 與需求建議書 v4 編製之工作範圍、分工、時程、品質、交付及維運計畫'
doc.core_properties.author=''
doc.core_properties.keywords='台灣民主基金會, 城市人工智慧治理, 專案工作計畫書, 1013, v4'
doc.core_properties.comments='契約資料與實際日期留白供專案經理填寫；2026-12-03'
doc.save(OUT)
print(str(OUT))
