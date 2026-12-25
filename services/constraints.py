"""V2.1 过滤硬性条件、评分软偏好，并解析明确的自然语言限制。"""
import re

from config.schemas import BuildConstraints

LABELS = {'min_ram_gb': '内存至少', 'min_ssd_gb': 'SSD 至少', 'reserve': '预留预算',
          'cpu_brand': 'CPU 限定品牌', 'gpu_brand': 'GPU 限定品牌', 'memory_type': '内存类型',
          'case_size': '机箱规格', 'preferred_cpu_brand': 'CPU 品牌偏好', 'preferred_gpu_brand': 'GPU 品牌偏好'}
CASE_LABELS = {'any': '不限', 'compact': '仅 mATX 小型机箱', 'ATX': '兼容 ATX 机箱'}


def constraints_dict(values=None):
    return BuildConstraints.model_validate(values or {}).model_dump()


def describe_constraints(values):
    values = constraints_dict(values)
    result = []
    for key, label in LABELS.items():
        value = values[key]
        if value in (0, 'any'):
            continue
        suffix = 'GB' if key in ('min_ram_gb', 'min_ssd_gb') else '元' if key == 'reserve' else ''
        result.append(f'{label} {CASE_LABELS.get(value, value)}{suffix}')
    return result


def hardware_brand(part):
    if part.get('chip_vendor') in ('AMD', 'Intel', 'NVIDIA'):
        return part['chip_vendor']
    return next((brand for brand in ('AMD', 'Intel', 'NVIDIA') if part['name'].lower().startswith(brand.lower())), '')


def meets_constraint(part, rules):
    category = part['category']
    if category == 'cpu':
        return rules['cpu_brand'] == 'any' or hardware_brand(part) == rules['cpu_brand']
    if category == 'gpu':
        return rules['gpu_brand'] == 'any' or hardware_brand(part) == rules['gpu_brand']
    if category == 'ram':
        return part['capacity'] >= rules['min_ram_gb'] and (rules['memory_type'] == 'any' or part['memory'] == rules['memory_type'])
    if category == 'ssd':
        return part['capacity'] >= rules['min_ssd_gb']
    if category == 'motherboard':
        return rules['memory_type'] == 'any' or part['memory'] == rules['memory_type']
    if category == 'case':
        return rules['case_size'] == 'any' or (part['form'] == 'mATX' if rules['case_size'] == 'compact' else 'ATX' in part['form'].split('|'))
    return True


def preference_bonus(cpu, gpu, rules):
    return 2.5 * sum(rules[f'preferred_{category}_brand'] == hardware_brand(part)
                     for category, part in (('cpu', cpu), ('gpu', gpu)))


def infer_constraints(text):
    """只自动读取明确约束，不把普通硬件咨询误当成偏好修改。"""
    result = {}
    for clause in re.split(r'[。；;，,！？!?\n]', (text or '').lower()):
        result.update(_infer_constraint_clause(clause))
    return result


def _infer_constraint_clause(text):
    result = {}
    cancel = r'(?:取消|解除|撤销|不再要求|不再限制|不限制|不限)'
    cancelled = r'(?:的)?(?:限制|要求|约束)(?:也|都|全部)?(?:取消|解除|撤销|不限)'
    for key, noun in (('min_ram_gb', '内存'), ('min_ssd_gb', '(?:ssd|固态(?:硬盘)?|硬盘)')):
        patterns = [rf'{noun}\s*(?:仍然?|继续)?\s*(?:必须|至少|不低于|最少|要求|要)\s*(\d+(?:\.\d+)?)\s*(tb|gb|t|g)',
                    rf'(?:必须|至少|不低于|最少|要求)\s*(\d+(?:\.\d+)?)\s*(tb|gb|t|g)\s*(?:的)?{noun}']
        match = next((m for pattern in patterns if (m := re.search(pattern, text))), None)
        if match:
            result[key] = int(float(match[1]) * (1000 if match[2] in ('tb', 't') else 1))
        capacity = rf'{noun}(?:的)?(?:最低|最小)?(?:容量|大小)?'
        if re.search(rf'{cancel}\s*(?:原来的|之前的)?{capacity}(?:的)?(?:限制|要求|约束)|{capacity}{cancelled}|{capacity}(?:不再限制|不限|不限制)', text):
            result[key] = 0
    reserve = re.search(r'(?:预留(?:预算)?|留出(?:预算)?|保留预算)\s*(\d+)\s*(?:元|块)', text)
    if reserve:
        result['reserve'] = int(reserve[1])
    if '取消预留' in text or '不用预留' in text:
        result['reserve'] = 0
    brands = {'amd': 'AMD', 'intel': 'Intel', '英特尔': 'Intel', 'nvidia': 'NVIDIA', '英伟达': 'NVIDIA'}
    for match in re.finditer(r'(只(?:要|用|选)|仅(?:用|选)?|必须(?:用|选)?|限定|偏好|更喜欢|优先(?:用|选)?)\s*(amd|intel|英特尔|nvidia|英伟达)\s*(?:的)?\s*(cpu|处理器|gpu|显卡)', text):
        category = 'cpu' if match[3] in ('cpu', '处理器') else 'gpu'
        brand = brands[match[2]]
        if category == 'cpu' and brand == 'NVIDIA' or category == 'gpu' and brand == 'Intel':
            continue
        key = f'{"preferred_" if match[1].startswith(("偏好", "更喜欢", "优先")) else ""}{category}_brand'
        result[key] = brand
    if match := re.search(r'(?:必须(?:使用|用|选择|选)?|只用|只选|限定|要求(?:使用|用)?)\s*(ddr[45])', text):
        result['memory_type'] = match[1].upper()
    memory_type = r'(?:ddr[45]|内存类型|内存代数)'
    if re.search(rf'{cancel}\s*(?:原来的|之前的)?{memory_type}(?:的)?(?:限制|要求|约束)?|{memory_type}{cancelled}|{memory_type}(?:不限|不限制)', text):
        result['memory_type'] = 'any'
    if re.search(r'(?:必须|只用|只选|要求)\s*(?:小型|紧凑|matx)\s*(?:的)?机箱', text):
        result['case_size'] = 'compact'
    return result
