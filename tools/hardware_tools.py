"""参考老师 tools/order_tools.py：@tool 封装纯业务服务。"""
import json
from time import perf_counter

from langchain_core.tools import tool

from services import database, hardware_service, rag_service


def make_tools(session_id, trace):
    def record(name, args, func):
        start = perf_counter()
        event = {'name': name, 'args': args}
        try:
            result = func()
            event['result'] = result
            event['status'] = '成功'
        except Exception as error:
            result = {'error': str(error)}
            event.update(result=result, status='失败')
        event['ms'] = round((perf_counter() - start) * 1000)
        trace.append(event)
        return json.dumps(result, ensure_ascii=False)

    @tool
    def search_hardware_knowledge(question: str) -> str:
        """从 RAG 硬件知识库检索规则、选购建议，返回原文及来源。"""
        return record('search_hardware_knowledge', {'question': question},
                      lambda: rag_service.retrieve_hardware_knowledge(question))

    @tool
    def query_hardware(query: str = '', category: str = '', max_price: int | None = None) -> str:
        """查询型号或硬件 ID，返回示例参数与价格。category 可为 cpu、motherboard、gpu、ram、ssd、psu、case、cooler 或空。"""
        return record('query_hardware', {'query': query, 'category': category, 'max_price': max_price},
                      lambda: hardware_service.search_hardware(query, category, max_price))

    @tool
    def update_profile(budget: int | None = None, usage: str | None = None,
                       owned_ids: list[str] | None = None, remove_owned_ids: list[str] | None = None) -> str:
        """持久化用户预算、用途或明确拥有的硬件 ID（按类别合并）。只在用户明确移除时传 remove_owned_ids。"""
        args = {'budget': budget, 'usage': usage, 'owned_ids': owned_ids or [], 'remove_owned_ids': remove_owned_ids or []}
        return record('update_profile', args, lambda: database.save_profile(session_id, args))

    @tool
    def recommend_builds() -> str:
        """读取当前持久化画像，生成并保存预算内的游戏优先、均衡与性价比方案。返回真实配件 ID、价格和兼容性摘要。"""
        def execute():
            profile = database.get_profile(session_id)
            if profile['budget'] is None:
                return {'error': '必须先确认本次新购预算'}
            data = hardware_service.recommend_builds(profile['budget'], profile['owned_ids'], profile['usage'])
            build_id = database.save_builds(session_id, data)
            return {'build_id': build_id, 'budget': data['budget'], 'message': data['message'],
                    'minimum_budget': data['minimum_budget'], 'plans': [
                        {'title': p['title'], 'strategy': p['strategy'], 'ids': p['ids'],
                         'items': [(r['name'], r['cost']) for r in p['pricing']['items']],
                         'total': p['pricing']['total'], 'remaining': p['pricing']['remaining'],
                         'compatibility': p['compatibility']['status'], 'reason': p['reason']} for p in data['plans']]}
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
    def export_build(strategy: str = 'gaming') -> str:
        """查找最新同会话方案并准备 CSV 下载。strategy 为 gaming、balanced 或 value。"""
        def execute():
            builds = database.build_history(session_id)
            if not builds:
                return {'error': '当前会话还没有保存的方案'}
            plan = next((p for p in builds[0]['data']['plans'] if p['strategy'] == strategy), None)
            if not plan:
                return {'error': '最新配置中没有此方案'}
            content = hardware_service.export_csv(plan)
            return {'build_id': builds[0]['id'], 'strategy': strategy, 'filename': f'配置清单-{strategy}.csv',
                    'bytes': len(content), 'message': '已准备 CSV，网页的方案卡片可直接下载。'}
        return record('export_build', {'strategy': strategy}, execute)

    return [search_hardware_knowledge, query_hardware, update_profile, recommend_builds,
            calculate_price, check_compatibility, export_build]
