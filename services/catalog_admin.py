"""V3 catalog administration. Stable IDs, transactional updates, traceable reference prices."""
import json
import math
import re
from datetime import date, datetime
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from config.constants import CATEGORIES
from services import database as db

FIELDS = ('id', 'price', 'source', 'observed_on', 'category', 'name', 'game', 'creator', 'socket', 'memory', 'form',
          'watts', 'length', 'height', 'connectors', 'capacity', 'notes', 'board_limit', 'psu_minimum')
NUMERIC = ('game', 'creator', 'watts', 'length', 'height', 'connectors', 'capacity', 'board_limit', 'psu_minimum')
TEXT = ('socket', 'memory', 'form', 'notes')
PREFIXES = dict(zip(CATEGORIES, 'CMGRSPKH'))


def integer(value, label, minimum=0, maximum=1000000):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value != int(value) or not minimum <= value <= maximum:
        raise ValueError(f'{label} 必须是 {minimum} 至 {maximum} 的整数。')
    return int(value)


def price_record(row):
    code = str(row.get('id') or '').strip().upper()
    if not re.fullmatch(r'[A-Z][A-Z0-9_]{1,19}', code):
        raise ValueError('ID 需由 2–20 个大写字母、数字或下划线组成，首位为字母。')
    price = integer(row.get('price'), '参考价', 1)
    source = str(row.get('source') or '').strip()
    if not source or len(source) > 160:
        raise ValueError('请填写 1–160 字的真实价格来源或参考数据说明。')
    observed = row.get('observed_on')
    if isinstance(observed, datetime):
        observed = observed.date()
    try:
        observed = date.fromisoformat(str(observed)).isoformat()
    except ValueError as error:
        raise ValueError('价格日期格式为 YYYY-MM-DD。') from error
    return code, price, source, observed


def new_part(row, code):
    category = str(row.get('category') or '').strip()
    name = str(row.get('name') or '').strip()
    if category not in CATEGORIES or not code.startswith(PREFIXES[category]) or not name or len(name) > 120:
        raise ValueError('新增型号必须提供有效类别、对应类别的 ID 前缀和名称。')
    specs = {key: integer(row.get(key) if row.get(key) not in (None, '') else 0, key, maximum=100 if key in ('game','creator') else 1000000) for key in NUMERIC}
    specs.update({key: str(row.get(key) or '').strip() for key in TEXT})
    if any(len(value) > 700 for key, value in specs.items() if key in TEXT):
        raise ValueError('文本参数过长。')
    required = {'cpu': ('socket','watts','game','creator'), 'motherboard': ('socket','memory','form','capacity','board_limit'),
                'gpu': ('watts','length','connectors','game','creator','psu_minimum'), 'ram': ('memory','capacity'),
                'ssd': ('capacity',), 'psu': ('watts','connectors'), 'case': ('form','length','height'),
                'cooler': ('socket','watts','height')}
    missing = [key for key in required[category] if not specs[key] and not (category == 'gpu' and key == 'connectors')]
    if missing:
        raise ValueError('新增型号缺少关键兼容性参数：' + '、'.join(missing))
    if category in ('motherboard','ram') and specs['memory'] not in ('DDR4','DDR5'):
        raise ValueError('内存类型须为 DDR4 或 DDR5。')
    return category, name, specs


def apply_rows(rows):
    """Validate every row before committing; no partial imports or accidental ID reuse."""
    if not rows or len(rows) > 500:
        raise ValueError('每次需提供 1–500 条目录记录。')
    seen = set()
    inserted = changed = 0
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        for line, row in enumerate(rows, 2):
            try:
                code, price, source, observed = price_record(row)
                if code in seen:
                    raise ValueError(f'重复硬件 ID {code}')
                seen.add(code)
                existing = conn.execute('SELECT h.*,m.source,m.observed_on FROM hardware h JOIN hardware_metadata m ON h.id=m.id WHERE h.id=?', (code,)).fetchone()
                if existing:
                    # Existing hardware identity and specs are stable for saved configuration snapshots.
                    specs = json.loads(existing['specs'])
                    for key in ('category','name',*NUMERIC,*TEXT):
                        given = row.get(key)
                        expected = existing[key] if key in ('category','name') else specs[key]
                        if given not in (None, '') and given != expected:
                            raise ValueError(f'已有 ID {code} 的 {key} 不可覆盖；不同 SKU 请使用新 ID。')
                    if (existing['price'],existing['source'],existing['observed_on']) == (price,source,observed):
                        continue
                    conn.execute('UPDATE hardware SET price=? WHERE id=?', (price,code))
                    conn.execute('UPDATE hardware_metadata SET source=?,observed_on=? WHERE id=?', (source,observed,code))
                    changed += 1
                else:
                    category, name, specs = new_part(row, code)
                    conn.execute('INSERT INTO hardware VALUES (?,?,?,?,?)',(code,category,name,price,json.dumps(specs,ensure_ascii=False)))
                    conn.execute('INSERT INTO hardware_metadata VALUES (?,?,?)',(code,source,observed))
                    inserted += 1
                conn.execute('INSERT INTO price_history(hardware_id,price,source,observed_on,created) VALUES (?,?,?,?,?)',
                             (code,price,source,observed,db.now()))
            except ValueError as error:
                raise ValueError(f'第 {line} 行：{error}') from error
        if inserted or changed:
            db.bump_revision(conn, 'catalog')
    return {'new':inserted,'updated':changed,'unchanged':len(rows)-inserted-changed,'revision':db.revision('catalog')}


def template_xlsx():
    book=Workbook(); sheet=book.active; sheet.title='硬件目录'
    sheet.append(FIELDS)
    for p in db.catalog():
        row=p | {'source':p['price_source'],'observed_on':p['price_date']}
        sheet.append([row.get(key) for key in FIELDS])
    for cells in sheet.iter_rows():
        for cell in cells:
            if cell.data_type=='f':
                cell.data_type='s'
    for cell in sheet[1]:
        cell.font=Font(bold=True,color='FFFFFF'); cell.fill=PatternFill('solid',fgColor='152845')
    for col in sheet.columns:
        sheet.column_dimensions[col[0].column_letter].width=min(42,max(15,max(len(str(c.value or '')) for c in col)+3))
    sheet.freeze_panes='D2'; sheet.auto_filter.ref=sheet.dimensions
    guide=book.create_sheet('填写说明')
    for line in ('已有 ID 只允许修改 price、source、observed_on；型号及参数不得覆盖。',
                 '新增硬件请使用新 ID、英文分类及完整规格。ID 前缀 C/M/G/R/S/P/K/H。',
                 'price 为人民币整数参考价，source 必须说明来源，observed_on 为 YYYY-MM-DD。',
                 'game / creator 是 0–100 的课程相对指数，不是实测帧率。',
                 'watts、length、height 分别为 W、mm、mm；RAM/SSD capacity 为 GB，主板为 M.2 槽数。',
                 'board_limit 为主板演示供电上限、psu_minimum 为显卡建议电源功率。'):
        guide.append([line])
    guide.column_dimensions['A'].width=110
    out=BytesIO(); book.save(out); return out.getvalue()


def read_xlsx(content):
    if len(content)>2_000_000:
        raise ValueError('Excel 文件最大 2 MB。')
    try:
        book=load_workbook(BytesIO(content),read_only=True,data_only=False)
        sheet=book['硬件目录'] if '硬件目录' in book.sheetnames else book.active
        iterator=sheet.iter_rows()
        header=[str(cell.value or '').strip() for cell in next(iterator)]
        if len(header)!=len(set(header)) or not {'id','price','source','observed_on'}.issubset(header) or set(header)-set(FIELDS):
            raise ValueError('工作表表头不正确，请使用系统导出的目录模板。')
        result=[]
        for cells in iterator:
            if len(result)>=500:
                raise ValueError('最多 500 条记录。')
            if any(cell.data_type=='f' for cell in cells):
                raise ValueError('请将公式转换为数值后再导入。')
            values=[cell.value for cell in cells]
            if any(value not in (None,'') for value in values):
                result.append(dict(zip(header,values)))
        return result
    except (KeyError,StopIteration,OSError,TypeError) as error:
        raise ValueError('无法读取 Excel 目录，请使用有效的 .xlsx 文件。') from error
    finally:
        if 'book' in locals():
            book.close()


def price_history(code):
    with db.connect() as conn:
        return [dict(r) for r in conn.execute('SELECT price,source,observed_on,created FROM price_history WHERE hardware_id=? ORDER BY id DESC',(code,))]
