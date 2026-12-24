"""可打印的 A4 中文装机／升级报告，价格与规则使用已保存快照。"""
import os
from functools import lru_cache
from html import escape
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, PageBreak

from config.settings import PRICE_LABEL
from config.constants import CATEGORIES
from services.requirements import RESOLUTIONS, WORKLOADS

NAVY = colors.HexColor('#142b55')
GRAY = colors.HexColor('#e3eaf5')
PALE = colors.HexColor('#f1f5fb')


@lru_cache(maxsize=1)
def chinese_font():
    configured = os.getenv('PC_ADVISOR_PDF_FONT')
    windows = Path(os.getenv('WINDIR', 'C:/Windows')) / 'Fonts'
    paths = [Path(configured)] if configured else []
    paths.extend([windows / 'msyh.ttc', windows / 'simsun.ttc', Path('/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc')])
    for path in paths:
        if path.is_file():
            try:
                pdfmetrics.registerFont(TTFont('AdvisorChinese', str(path), subfontIndex=0))
                return 'AdvisorChinese'
            except Exception:
                continue
    pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
    return 'STSong-Light'


def export_pdf(data, strategy=None):
    plans = [p for p in data.get('plans', []) if strategy is None or p['strategy'] == strategy]
    if not plans:
        raise ValueError('当前没有可导出的配置方案。')
    font = chinese_font()
    styles = {
        'title': ParagraphStyle('title', fontName=font, fontSize=21, leading=28, textColor=NAVY, spaceAfter=10),
        'heading': ParagraphStyle('heading', fontName=font, fontSize=13, leading=18, textColor=NAVY, spaceBefore=7, spaceAfter=5),
        'body': ParagraphStyle('body', fontName=font, fontSize=9, leading=13, textColor=colors.HexColor('#26364f'), wordWrap='CJK', spaceAfter=4),
        'cell': ParagraphStyle('cell', fontName=font, fontSize=8, leading=10, textColor=colors.HexColor('#26364f'), wordWrap='CJK'),
        'header': ParagraphStyle('header', fontName=font, fontSize=8, leading=10, textColor=colors.white, wordWrap='CJK'),
    }
    def paragraph(value, style='body'):
        return Paragraph(escape(str(value if value is not None else '—')), styles[style])

    def table(rows, widths):
        data_rows = [[paragraph(v, 'header' if i == 0 else 'cell') for v in row] for i, row in enumerate(rows)]
        result = Table(data_rows, colWidths=[w * mm for w in widths], repeatRows=1, hAlign='LEFT')
        result.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), NAVY), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                                    ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, PALE]),
                                    ('GRID', (0, 0), (-1, -1), .35, GRAY), ('LEFTPADDING', (0, 0), (-1, -1), 5),
                                    ('RIGHTPADDING', (0, 0), (-1, -1), 5), ('TOPPADDING', (0, 0), (-1, -1), 3),
                                    ('BOTTOMPADDING', (0, 0), (-1, -1), 3)]))
        return result

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=16*mm, bottomMargin=17*mm, leftMargin=15*mm, rightMargin=15*mm,
                            title='AI 电脑装机顾问 V3.0 配置报告', author='AI PC Build Advisor')
    demand = data.get('demand', {})
    story = [paragraph('AI 电脑装机顾问 V3.0', 'title'), paragraph('旧电脑升级报告' if data.get('upgrade_mode') else '多方案装机配置报告', 'heading'),
             paragraph(f"新购预算 ¥{data['budget']:,}    可用购买金额 ¥{data.get('purchase_budget',data['budget']):,}    {RESOLUTIONS.get(demand.get('resolution'),'未填写')} / {WORKLOADS.get(demand.get('workload'),'未填写')}"),
             paragraph('强制约束与偏好：' + ('；'.join(data.get('constraint_labels', [])) or '未设置附加限制')),
             paragraph(PRICE_LABEL + f"。目录修订 {data.get('catalog_revision',0)}。相对评分不是实测 FPS，购买前核对具体 SKU、BIOS、供电和安装空间。"),
             Spacer(1, 5*mm), paragraph('方案总览', 'heading')]
    overview = [['方案', '新购支出/元', '预算剩余/元', '游戏指数', '创作指数', '升级指数', '需求匹配']]
    for plan in plans:
        m = plan.get('metrics', {})
        overview.append([plan['title'], plan['pricing']['total'], plan['pricing']['remaining'], m.get('gaming'), m.get('creator'), m.get('upgrade'), m.get('fit')])
    story.append(table(overview, [41, 25, 25, 22, 22, 22, 23]))
    if data.get('baseline'):
        story.append(paragraph('原电脑基线（登记配件）', 'heading'))
        story.append(table([['类别', '旧型号']] + [[CATEGORIES.get(p['category'], p['category']), p['name']] for p in data['baseline']['parts']], [45,135]))
    for number, plan in enumerate(plans, 1):
        story.extend([PageBreak(), paragraph(f'{number}. {plan["title"]}', 'title'),
                      paragraph(f"本次新购 ¥{plan['pricing']['total']:,}    剩余预算 ¥{plan['pricing']['remaining']:,}    {plan['compatibility']['status']}"),
                      paragraph(plan['reason']), paragraph('配件清单', 'heading')])
        rows = [['配件', '型号', '参考价/元', '新购/元', '状态']]
        for line in plan['pricing']['items']:
            rows.append([line['category'], line['name'], line['reference_price'], line['cost'], '已有' if line['owned'] else '新购'])
        rows.append(['合计', '', plan['pricing']['reference_total'], plan['pricing']['total'], ''])
        story.append(table(rows, [30, 80, 25, 25, 20]))
        if plan.get('changes'):
            story.append(paragraph('升级配件变化', 'heading'))
            changes = [['类别','原型号','新型号','状态','新购/元']]
            changes.extend([[r['category'], r['old_name'], r['new_name'], r['status'], r['cost']] for r in plan['changes'] if r['status'] == '更换'])
            story.append(table(changes,[27,58,58,16,21]))
            gains = plan.get('gains', {})
            story.append(paragraph(f"相对指数变化：游戏 {gains.get('gaming',0):+.1f} / 创作 {gains.get('creator',0):+.1f} / 升级 {gains.get('upgrade',0):+.1f}"))
        story.append(paragraph('基础兼容性检查', 'heading'))
        story.append(table([['规则', '结果', '检查依据']] + [[r['rule'], r['status'], r['detail']] for r in plan['compatibility']['checks']], [54, 21, 105]))
        for warning in plan.get('warnings', []):
            story.append(paragraph('需求提示：' + warning))
    def footer(canvas, page_doc):
        canvas.setStrokeColor(GRAY)
        canvas.line(15*mm, 13*mm, 195*mm, 13*mm)
        canvas.setFont(font, 8)
        canvas.setFillColor(NAVY)
        canvas.drawString(15*mm, 8*mm, 'AI 装机顾问 · 课程演示配置报告')
        canvas.drawRightString(195*mm, 8*mm, f'第 {page_doc.page} 页')
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
