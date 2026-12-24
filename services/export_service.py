"""生成原生 Excel 工作簿：总览对比、配件清单和逐项兼容性报告。"""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from config.settings import CATALOG_VERSION, PRICE_LABEL
from services.requirements import RESOLUTIONS, WORKLOADS

NAVY = '152845'
BLUE = '2865E5'
GREEN = 'E6F6EE'
GRAY = 'E9EFF8'
CURRENCY = '"¥"#,##0;[Red]-"¥"#,##0;"¥"0'


def format_header(sheet, row):
    for cell in sheet[row]:
        cell.fill = PatternFill('solid', fgColor=NAVY)
        cell.font = Font(name='Microsoft YaHei', color='FFFFFF', bold=True, size=11)
        cell.alignment = Alignment(vertical='center', wrap_text=True)
    sheet.row_dimensions[row].height = 28


def format_grid(sheet, start_row, money_columns=()):
    border = Border(bottom=Side(style='thin', color='E3E9F3'))
    for row in sheet.iter_rows(min_row=start_row):
        for cell in row:
            cell.font = Font(name='Microsoft YaHei', size=10, color=NAVY)
            cell.alignment = Alignment(vertical='center', wrap_text=True)
            cell.border = border
            if cell.column in money_columns and isinstance(cell.value, (int, float)):
                cell.number_format = CURRENCY
        sheet.row_dimensions[row[0].row].height = 24


def widths(sheet, sizes):
    for index, width in enumerate(sizes, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def export_xlsx(data, strategy=None):
    """data 是一次保存的推荐快照；strategy 可选，省略时输出整组三方案。"""
    plans = [plan for plan in data['plans'] if strategy is None or plan['strategy'] == strategy]
    if not plans:
        raise ValueError('当前没有可以导出的配置方案。')
    wb = Workbook()
    summary = wb.active
    summary.title = '装机方案总览'
    summary.merge_cells('A1:I1')
    summary['A1'] = 'AI 电脑装机顾问 V3.0 · ' + ('升级方案' if data.get('upgrade_mode') else '配置方案')
    summary['A1'].font = Font(name='Microsoft YaHei', size=20, bold=True, color=NAVY)
    summary.row_dimensions[1].height = 35
    demand = data.get('demand', {})
    summary.append(['新购预算', data['budget'], '分辨率', RESOLUTIONS.get(demand.get('resolution'), '未填写'),
                    '用途', WORKLOADS.get(demand.get('workload'), data.get('usage', ''))])
    summary['B2'].number_format = CURRENCY
    summary.append(['数据说明', data.get('catalog_version', CATALOG_VERSION), PRICE_LABEL + f" · 目录修订 {data.get('catalog_revision', 0)}"])
    summary.merge_cells('C3:I3')
    summary.append(['所有指标为课程相对评分，非实测帧率；实物选购请核对具体 SKU 与厂商规格。'])
    summary.merge_cells('A4:I4')
    if data.get('constraint_labels'):
        summary['A4'] = '限制：' + '；'.join(data['constraint_labels']) + '。评分为课程相对指数。'
    summary['A4'].alignment = Alignment(wrap_text=True, vertical='center')
    summary.row_dimensions[4].height = 33
    summary.append(['方案', '新购总额', '剩余预算', '游戏指数', '创作指数', '升级指数', '需求匹配', '性价比/千元', '基础兼容性'])
    format_header(summary, 5)
    for plan in plans:
        m = plan.get('metrics', {})
        summary.append([plan['title'], plan['pricing']['total'], plan['pricing']['remaining'], m.get('gaming'),
                        m.get('creator'), m.get('upgrade'), m.get('fit'), m.get('value'), plan['compatibility']['status']])
    format_grid(summary, 6, (2, 3))
    widths(summary, (23, 15, 15, 14, 14, 14, 14, 17, 20))
    summary.freeze_panes = 'B6'
    if len(plans) > 1:
        chart = BarChart()
        chart.title = '三套方案新购支出'
        chart.y_axis.title = '人民币（元）'
        chart.add_data(Reference(summary, min_col=2, min_row=5, max_row=5+len(plans)), titles_from_data=True)
        chart.set_categories(Reference(summary, min_col=1, min_row=6, max_row=5+len(plans)))
        chart.width, chart.height = 22, 9
        summary.add_chart(chart, 'A11')

    for i, plan in enumerate(plans, 1):
        sheet = wb.create_sheet(f'{i}-{plan["title"]}')
        sheet.merge_cells('A1:H1')
        sheet['A1'] = plan['title'] + ' · 配件清单'
        sheet['A1'].font = Font(name='Microsoft YaHei', size=17, bold=True, color=NAVY)
        sheet.row_dimensions[1].height = 32
        sheet.append(['ID', '配件类别', '型号', '参考单价（元）', '新购支出（元）', '采购状态', '价格来源', '采集日期'])
        format_header(sheet, 2)
        for item in plan['pricing']['items']:
            sheet.append([item['id'], item['category'], item['name'], item['reference_price'], item['cost'],
                          '已有' if item['owned'] else '新购', item.get('price_source'), item.get('price_date')])
            if item['owned']:
                for cell in sheet[sheet.max_row]:
                    cell.fill = PatternFill('solid', fgColor=GREEN)
        sheet.append(['', '确认总额', '', plan['pricing']['reference_total'], plan['pricing']['total'], ''])
        total_row = sheet.max_row
        sheet.append(['', '剩余预算', '', '', plan['pricing']['remaining'], ''])
        format_grid(sheet, 3, (4, 5))
        for cell in sheet[total_row]:
            cell.fill = PatternFill('solid', fgColor=GRAY)
            cell.font = Font(name='Microsoft YaHei', bold=True, color=NAVY, size=11)
        sheet.freeze_panes = 'C3'
        sheet.auto_filter.ref = f'A2:H{total_row-1}'
        widths(sheet, (13, 20, 39, 19, 19, 14, 28, 16))
        sheet.append(['推荐依据', plan['reason']])
        sheet.merge_cells(start_row=sheet.max_row, start_column=2, end_row=sheet.max_row, end_column=6)
        for warning in plan.get('warnings', []):
            sheet.append(['需求提示', warning])
            sheet.merge_cells(start_row=sheet.max_row, start_column=2, end_row=sheet.max_row, end_column=6)
        if plan.get('changes'):
            gain = plan.get('gains', {})
            sheet.append(['升级变化', f"游戏 {gain.get('gaming',0):+.1f} / 创作 {gain.get('creator',0):+.1f} / 升级 {gain.get('upgrade',0):+.1f}"])
            sheet.merge_cells(start_row=sheet.max_row, start_column=2, end_row=sheet.max_row, end_column=6)
            sheet.append(['类别','原型号','新型号','状态','新购支出（元）','原型号 ID'])
            format_header(sheet, sheet.max_row)
            for change in plan['changes']:
                sheet.append([change['category'], change['old_name'], change['new_name'], change['status'], change['cost'], change['old_id']])
                sheet.cell(sheet.max_row, 5).number_format = CURRENCY
                for cell in sheet[sheet.max_row]:
                    cell.alignment = Alignment(wrap_text=True, vertical='center')
                sheet.row_dimensions[sheet.max_row].height = 34
        check = wb.create_sheet(f'{i}-兼容性报告')
        check.append(['规则', '判定', '依据'])
        format_header(check, 1)
        for item in plan['compatibility']['checks']:
            check.append([item['rule'], item['status'], item['detail']])
            check.cell(check.max_row, 2).fill = PatternFill('solid', fgColor=GREEN if item['status'] == '通过' else 'FBE6E5')
        check.append(['结论', plan['compatibility']['status'], plan['compatibility']['note']])
        format_grid(check, 2)
        check.row_dimensions[check.max_row].height = 48
        widths(check, (31, 18, 75))
        check.freeze_panes = 'A2'

    # Imported reference sources and SKU names are literal data, not workbook formulas.
    for worksheet in wb.worksheets:
        for row in worksheet.iter_rows():
            for cell in row:
                if cell.data_type == 'f':
                    cell.data_type = 's'
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
