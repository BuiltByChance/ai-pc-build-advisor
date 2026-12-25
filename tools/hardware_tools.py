"""参考老师 tools/order_tools.py：@tool 封装纯业务服务。"""
import json
from time import perf_counter
from threading import Lock
from uuid import uuid4

from langchain_core.tools import tool

from services import database, hardware_service, rag_service
from services.export_service import export_xlsx
from services.hardware_compare import compare_hardware as compare_hardware_service
from config.schemas import ConstraintsPatch


def make_tools(session_id, trace, on_event=None, origin='Agent 自主调用', rag_mode=None, adjustment=None,
               confirmed_owned_ids=None, protected_constraints=None, protected_profile=None, recommendation_reranker=None):
    confirmed = set(confirmed_owned_ids) if confirmed_owned_ids is not None else None

    def save_profile(args):
        if confirmed is not None and (set(args.get('owned_ids', [])) - confirmed or set(args.get('remove_owned_ids', [])) & confirmed):
            raise ValueError('已有配件的变更必须由用户明确确认；请使用当前已登记的型号。')
        if protected_profile is not None:
            expected = protected_profile | protected_profile['demand']
            for key in ('budget', 'usage', 'resolution', 'workload', 'games', 'upgrade_mode', 'replaceable_ids'):
                if args.get(key) is not None and args[key] != expected[key]:
                    raise ValueError('本轮需求已保存，请按当前画像推荐配置。')
        return database.save_profile(session_id, args)

    def record(name, args, func):
        start = perf_counter()
        event = {'id': uuid4().hex[:10], 'name': name, 'args': args, 'origin': origin, 'started_at': start}
        if on_event:
            on_event(event | {'phase': 'start', 'status': '运行中'})
        try:
            result = func()
            event['result'] = result
            event['status'] = '失败' if isinstance(result, dict) and result.get('error') else '成功'
        except Exception as error:
            result = {'error': str(error) if isinstance(error, ValueError) else f'工具遇到 {type(error).__name__}'}
            event.update(result=result, status='失败')
        event['ms'] = round((perf_counter() - start) * 1000)
        trace.append(event)
        if on_event:
            on_event(event | {'phase': 'finish'})
        return json.dumps(result, ensure_ascii=False)

    @tool
    def get_user_profile() -> str:
        """读取当前会话真实的持久化预算、分辨率、用途、游戏及已有配件 ID。"""
        return record('get_user_profile', {}, lambda: database.get_profile(session_id))

    @tool
    def search_hardware_knowledge(question: str) -> str:
        """从 RAG 硬件知识库检索规则、选购建议，返回原文及来源。"""
        return record('search_hardware_knowledge', {'question': question},
                      lambda: rag_service.retrieve_hardware_knowledge(question, rag_mode))

    @tool
    def query_hardware(query: str = '', category: str = '', max_price: int | None = None) -> str:
        """查询型号、料号或硬件 ID，返回匹配参数与价格（最多 40 项）；可缩小关键词继续查询。"""
        return record('query_hardware', {'query': query, 'category': category, 'max_price': max_price},
                      lambda: hardware_service.search_hardware(query, category, max_price)[:40])

    @tool
    def update_profile(budget: int | None = None, usage: str | None = None,
                       owned_ids: list[str] | None = None, remove_owned_ids: list[str] | None = None,
                       resolution: str | None = None, workload: str | None = None, games: list[str] | None = None) -> str:
        """保存用户明确给出的预算、用途、已有硬件 ID、游戏及分辨率（1080p/1440p/2160p）。workload 可为 gaming/esports/mixed/creator/office；未提及的维度不覆盖。"""
        args = {'budget': budget, 'usage': usage, 'owned_ids': owned_ids or [], 'remove_owned_ids': remove_owned_ids or [],
                'resolution': resolution, 'workload': workload, 'games': games}
        return record('update_profile', args, lambda: save_profile(args))

    @tool
    def set_build_constraints(constraints: ConstraintsPatch) -> str:
        """保存用户明确指定的强制容量、品牌、内存类型、机箱规格、预留预算及软品牌偏好。未给出的字段保持不变。"""
        args = ConstraintsPatch.model_validate(constraints).model_dump(exclude_none=True)
        def execute():
            if protected_constraints is not None and any(k in protected_constraints and v != protected_constraints[k] for k, v in args.items()):
                raise ValueError('本轮已明确保存的装机约束必须保留，请按当前画像重新推荐。')
            return save_profile({'constraints': args})
        return record('set_build_constraints', args, execute)

    @tool
    def configure_upgrade(owned_ids: list[str] | None = None, replaceable_ids: list[str] | None = None, enabled: bool = True) -> str:
        """保存旧电脑已有配件和明确允许更换的型号 ID。其余型号锁定；enabled=False 恢复新装模式。"""
        args = {'owned_ids': owned_ids or [], 'upgrade_mode': enabled, 'replaceable_ids': replaceable_ids}
        return record('configure_upgrade', args, lambda: save_profile(args))

    @tool
    def compare_hardware(ids: list[str]) -> str:
        """比较 2–4 款同类别硬件的价格、相对游戏/创作指数、功耗、参数和与已有配件兼容性。"""
        return record('compare_hardware', {'ids': ids}, lambda: compare_hardware_service(ids, database.get_profile(session_id)['owned_ids']))

    @tool
    def diagnose_pc(ids: list[str] | None = None, budget: int | None = None, replaceable_ids: list[str] | None = None,
                    resolution: str | None = None, workload: str | None = None) -> str:
        """诊断当前已有或指定配件的相对 CPU/GPU 匹配、容量、供电和兼容性；指定升级预算时返回预算内升级路径。"""
        from services.diagnosis import diagnose_build
        from services.requirements import RESOLUTIONS, WORKLOADS
        args = {'ids': ids, 'budget': budget, 'replaceable_ids': replaceable_ids, 'resolution': resolution, 'workload': workload}
        def execute():
            profile = database.get_profile(session_id)
            demand = profile['demand'].copy()
            if resolution is not None:
                if resolution not in RESOLUTIONS:
                    raise ValueError('未知分辨率。')
                demand['resolution'] = resolution
            if workload is not None:
                if workload not in WORKLOADS:
                    raise ValueError('未知用途。')
                demand['workload'] = workload
            chosen = ids if ids is not None else profile['owned_ids']
            return diagnose_build(chosen, demand, budget, replaceable_ids, profile['constraints'])
        return record('diagnose_pc', args, execute)

    @tool
    def recommend_builds() -> str:
        """读取当前持久化画像，生成并保存预算内的游戏优先、均衡与性价比方案。返回真实配件 ID、价格和兼容性摘要。"""
        def execute():
            profile = database.get_profile(session_id)
            if profile['budget'] is None:
                return {'error': '必须先确认本次新购预算'}
            args = (profile['budget'], profile['owned_ids'], profile['usage'], profile['demand'],
                    profile['constraints'], profile['upgrade_mode'], profile['replaceable_ids'])
            if recommendation_reranker is None:
                data = hardware_service.recommend_builds(*args)
                build_id = database.save_builds(session_id, data)
            else:
                previous = database.build_history(session_id)
                source = previous[0]['id'] if previous else None
                data = hardware_service.recommend_builds(*args, reranker=recommendation_reranker)
                expected = {key: profile[key] for key in ('budget', 'demand', 'owned_ids', 'constraints', 'upgrade_mode', 'replaceable_ids')}
                build_id = database.save_builds(session_id, data, expected_revision=data['catalog_revision'],
                                                source_build=source, expected_profile=expected)
            return {'build_id': build_id, 'budget': data['budget'], 'message': data['message'],
                    'minimum_budget': data['minimum_budget'], 'demand': data['demand'], 'owned_ids': data['owned_ids'],
                    'constraints': data['constraints'], 'constraint_labels': data['constraint_labels'], 'purchase_budget': data['purchase_budget'],
                    'upgrade_mode': data['upgrade_mode'], 'replaceable_ids': data['replaceable_ids'], 'baseline': data['baseline'], 'search_stats': data['search_stats'],
                    'rerank': {key: data['rerank'][key] for key in ('status', 'model', 'candidate_count', 'changed_count', 'ms', 'message')} if 'rerank' in data else None,
                    'plans': [
                        {'title': p['title'], 'strategy': p['strategy'], 'ids': p['ids'],
                         'items': [(r['name'], r['cost']) for r in p['pricing']['items']],
                         'total': p['pricing']['total'], 'remaining': p['pricing']['remaining'],
                         'compatibility': p['compatibility']['status'], 'reason': p['reason'],
                        'metrics': p['metrics'], 'warnings': p['warnings'], 'changes': p['changes'], 'gains': p['gains'],
                        'benchmark_evidence': p.get('benchmark_evidence', [])} for p in data['plans']]}
        return record('recommend_builds', {}, execute)

    @tool
    def calculate_price(ids: list[str]) -> str:
        """按硬件 ID 计算准确的参考价格，自动将持久化画像中的已有配件采购价计为零。"""
        def execute():
            profile = database.get_profile(session_id)
            return hardware_service.calculate_price(ids, profile['owned_ids'], profile['budget'])
        return record('calculate_price', {'ids': ids}, execute)

    @tool
    def check_compatibility(ids: list[str]) -> str:
        """按照硬件 ID 检测 CPU/主板/内存/供电/机箱/散热及 M.2 兼容性；不完整配置返回缺失项。"""
        return record('check_compatibility', {'ids': ids}, lambda: hardware_service.check_compatibility(ids))

    @tool
    def compare_builds() -> str:
        """比较最新方案及上一次保存的同策略方案，输出真实价格变化、相对指标和配件变动。"""
        def execute():
            builds = database.build_history(session_id)
            if not builds or not builds[0]['data']['plans']:
                return {'error': '需要先生成装机方案'}
            current = builds[0]['data']['plans']
            previous = {p['strategy']: p for p in builds[1]['data']['plans']} if len(builds) > 1 else {}
            results = []
            for p in current:
                prior = previous.get(p['strategy'])
                results.append({'strategy': p['strategy'], 'title': p['title'], 'cost': p['pricing']['total'],
                                'metrics': p.get('metrics', {}), 'previous_cost': prior['pricing']['total'] if prior else None,
                                'cost_change': p['pricing']['total'] - prior['pricing']['total'] if prior else None,
                                'changed_ids': [i for i in p['ids'] if i not in prior['ids']] if prior else []})
            return {'current_build': builds[0]['id'], 'comparison': results}
        return record('compare_builds', {}, execute)

    @tool
    def export_build(strategy: str = 'gaming', file_format: str = 'xlsx') -> str:
        """准备真实 Excel 工作簿（默认）、PDF 打印报告或 CSV。strategy 可为 gaming、balanced、value，或 all（全部方案）。"""
        def execute():
            builds = database.build_history(session_id)
            if not builds:
                return {'error': '当前会话还没有保存的方案'}
            data = builds[0]['data']
            selected = data['plans'][0]['strategy'] if len(data['plans'])==1 and strategy!='all' else strategy
            if file_format == 'xlsx':
                content = export_xlsx(data, None if selected == 'all' else selected)
                label = 'Excel 工作簿'
            elif file_format == 'pdf':
                from services.pdf_report import export_pdf
                content = export_pdf(data, None if selected == 'all' else selected)
                label = 'PDF 配置报告'
            elif file_format == 'csv' and selected != 'all':
                plan = next((p for p in data['plans'] if p['strategy'] == selected), None)
                if not plan:
                    return {'error': '最新配置中没有此方案'}
                content = hardware_service.export_csv(plan)
                label = 'CSV 清单'
            else:
                return {'error': '导出格式须为 xlsx、pdf 或单方案 csv'}
            return {'build_id': builds[0]['id'], 'strategy': 'all' if strategy=='all' else selected, 'filename': f'配置清单-{selected}.{file_format}',
                    'bytes': len(content), 'message': f'已准备 {label}，网页的配置方案区域可直接下载。'}
        return record('export_build', {'strategy': strategy, 'file_format': file_format}, execute)

    adjustment_lock = Lock()

    @tool
    def adjust_component_price() -> str:
        """按本轮已确认的指定配件类别、价格方向及当前方案自动选择候选。以最少其他配件变化为优先，检查预算、锁定项和兼容性，保存可行的新方案并返回实际价差。"""
        from services.configuration_editor import adjust_component_price as select_replacement
        with adjustment_lock:
            previous = next((event['result'] for event in reversed(trace) if event['name']=='adjust_component_price'),None)
            if previous is not None:
                # A second invocation in the same turn must reuse the first outcome.
                return json.dumps(previous,ensure_ascii=False)
            args = {key:adjustment[key] for key in ('build_id','strategy','category','direction','keep_others')}
            return record('adjust_component_price',args,lambda: select_replacement(session_id,**args))

    tools=[get_user_profile, search_hardware_knowledge, query_hardware, update_profile, set_build_constraints, configure_upgrade,
           recommend_builds, calculate_price, check_compatibility, compare_hardware, compare_builds, export_build, diagnose_pc]
    if adjustment is not None:
        tools.append(adjust_component_price)
    return tools
