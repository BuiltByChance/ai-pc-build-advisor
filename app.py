"""Streamlit 网页入口。数据由 SQLite 和 LangChain Agent 统一提供。"""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from queue import Empty, Queue

import pandas as pd
import streamlit as st
import altair as alt

from config.constants import CATEGORIES
from config.settings import CATALOG_VERSION, PRICE_LABEL, VERSION, REAL_CATALOG_DIR, USE_REAL_CATALOG, model_settings, provider_name
from services import database, hardware_service, rag_service
from services.advisor import answer
from services.export_service import export_xlsx
from services.pdf_report import export_pdf
from services.constraints import constraints_dict, describe_constraints, CASE_LABELS
from services.hardware_compare import compare_hardware
from services.rag_evaluation import evaluate_rag, sample_questions
from services.requirements import RESOLUTIONS, WORKLOADS
from rag.build_kb_index import load_chunks
from ui_v3 import catalog_page, diagnosis_page, knowledge_page, show_workflow, workflow_badges
from ui_v31 import editor_page, monitor_page

st.set_page_config(page_title='AI 装机与升级顾问 V3.1', page_icon='🖥️', layout='wide', initial_sidebar_state='auto')
st.markdown('''<style>
    .block-container {max-width: 1700px; padding-top: 1.2rem; padding-bottom: 3rem;}
    [data-testid="stSidebar"] {background: #111E33;}
    [data-testid="stSidebar"] p, [data-testid="stSidebar"] label, [data-testid="stSidebar"] h1,
    [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3, [data-testid="stSidebar"] small,
    [data-testid="stSidebar"] span {color:#E5EBF6;}
    [data-testid="stSidebar"] input, [data-testid="stSidebar"] [role="combobox"],
    [data-testid="stSidebar"] [role="combobox"] span {color:#14233C;}
    [data-testid="stSidebar"] button {background:#203653;color:#fff;border-color:#3B5272;}
    [data-testid="stSidebar"] button p {color:#fff;}
    [data-testid="stSidebar"] [data-baseweb="select"] span {color:#14233C;}
    .brand {font-size:1.5rem;color:white;font-weight:750;letter-spacing:0.03em;margin-top:.4rem;}
    .brand-sub {font-size:.78rem;color:#A7B7D0;margin-bottom:1.1rem;}
    .hero {background:linear-gradient(112deg,#132B58,#2353AD);color:#fff;border-radius:18px;
           padding:16px 25px;margin-bottom:13px;box-shadow:0 10px 24px #203C7920;}
    .hero h1 {font-size:1.75rem;margin:0 0 5px;color:#fff;letter-spacing:-.04em;}
    .hero p {color:#D5E2FF;font-size:.95rem;margin:0;}
    .eyebrow {font-size:.7rem;letter-spacing:.16em;color:#B9D0FF;font-weight:700;margin-bottom:.5rem;}
    [data-testid="stMetric"] {background:#fff;border:1px solid #E2E8F4;border-radius:13px;padding:9px 14px;}
    [data-testid="stMetricLabel"] {color:#556780;}
    [data-testid="stMetricValue"] {font-weight:700;letter-spacing:-.035em;}
    [data-testid="stVerticalBlockBorderWrapper"] {border-radius:14px!important;}
    [data-testid="stChatMessage"] {border-radius:12px;background:#fff;padding:12px;}
    .section {font-size:1.2rem;font-weight:700;color:#152845;margin-bottom:.4rem;}
    .muted {font-size:.83rem;color:#65748A;line-height:1.5;}
    .price {font-size:2rem;font-weight:800;color:#183D92;letter-spacing:-.035em;}
    .tiny {font-size:.72rem;font-weight:700;color:#637BA3;letter-spacing:.08em;}
    .workspace-note {color:#D4E5FF;font-size:.83rem;margin-top:12px;}
    .trace-line {padding:8px 10px;border-radius:8px;background:#EDF3FF;margin:5px 0;color:#183D92;}
    [data-testid="stProgress"] {margin-bottom:0.4rem;}
    .stButton button,.stDownloadButton button {border-radius:9px;font-weight:600;}
    .stTabs [data-baseweb="tab-list"] {gap:12px;}
    @media (max-width: 1100px) {
      [data-testid="stMain"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(4)) {flex-wrap:wrap;}
      [data-testid="stMain"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(4)) > [data-testid="stColumn"] {flex:1 1 calc(50% - 1rem)!important;min-width:calc(50% - 1rem)!important;}
      [data-testid="stMain"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .section) {flex-wrap:wrap;}
      [data-testid="stMain"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .section) > [data-testid="stColumn"] {flex:1 1 100%!important;min-width:100%!important;}
      [data-testid="stMetricValue"], [data-testid="stMetricValue"] > div {font-size:1.65rem;}
      .hero h1 {font-size:1.65rem;}
    }
</style>''', unsafe_allow_html=True)

database.initialize()
if not database.list_sessions():
    database.create_session('装机咨询', 'demo')
sessions = database.list_sessions()
ids = [s['id'] for s in sessions]
requested = st.query_params.get('session', ids[0])
if requested not in ids:
    requested = ids[0]

with st.sidebar:
    st.markdown('<div class="brand">▣ &nbsp;AI 装机顾问</div><div class="brand-sub">V3.1 · LangChain / LangGraph</div>', unsafe_allow_html=True)
    if st.button('＋ 新装机咨询', width='stretch'):
        st.query_params['session'] = database.create_session()
        st.session_state.pop('session_selector', None)
        st.rerun()
    titles = {s['id']: s['title'] for s in sessions}
    if st.session_state.get('session_selector') not in ids or st.session_state.get('active_url') != requested:
        st.session_state.session_selector = requested
    session_id = st.selectbox('历史会话', ids, format_func=lambda x: titles[x], key='session_selector')
    st.session_state.active_url = session_id
    if session_id != requested:
        st.query_params['session'] = session_id
        st.rerun()
    st.query_params['session'] = session_id
    ready = model_settings() is not None
    options = ['agent', 'offline'] if ready else ['offline', 'agent']
    mode = st.radio('运行模式', options, format_func=lambda x: '真实大模型 Agent' if x == 'agent' else '本地规则演示', key='run_mode')
    if mode == 'agent':
        st.caption(f'模型连接：{provider_name()} / {model_settings()["model"]}' if ready else '未检测到模型配置，请配置 .env。')
    else:
        st.caption('规则理解需求，实际调用 RAG、SQLite 和业务工具。')
    st.divider()
    st.markdown('### 持久化记忆')
    profile = database.get_profile(session_id)
    budget_label = f"¥{profile['budget']:,}" if profile['budget'] else '待确认'
    st.markdown(f'**预算** 　{budget_label}')
    st.caption(profile['usage'] or '用途待确认')
    demand = profile['demand']
    st.markdown(f'**分辨率**　{RESOLUTIONS[demand["resolution"]]}')
    st.markdown(f'**主要用途**　{WORKLOADS[demand["workload"]]}')
    st.markdown('**咨询模式**　' + ('旧机升级' if profile['upgrade_mode'] else '新装机'))
    for label in describe_constraints(profile['constraints']):
        st.caption('• ' + label)
    if demand['games']:
        st.caption('游戏：' + '、'.join(demand['games']))
    all_parts = database.catalog()
    owned_names = [p['name'] for p in all_parts if p['id'] in profile['owned_ids']]
    st.markdown('**已有配件**')
    if owned_names:
        for name in owned_names:
            st.caption('✓ ' + name)
    else:
        st.caption('尚未记录')
    with st.expander('编辑用户画像'):
        with st.form('profile_form_' + session_id):
            new_budget = st.number_input('新购预算 / 元', min_value=0, max_value=1000000, value=profile['budget'] or 0, step=100)
            new_usage = st.text_input('用途', value=profile['usage'])
            resolution = st.selectbox('目标分辨率', list(RESOLUTIONS), index=list(RESOLUTIONS).index(demand['resolution']), format_func=RESOLUTIONS.get)
            workload = st.selectbox('主要应用场景', list(WORKLOADS), index=list(WORKLOADS).index(demand['workload']), format_func=WORKLOADS.get)
            games = st.text_input('游戏名称（用逗号分隔）', value='，'.join(demand['games']))
            owned_options = {p['id']: p['name'] for p in all_parts}
            new_owned = st.multiselect('已拥有配件', list(owned_options), default=profile['owned_ids'], format_func=owned_options.get)
            if st.form_submit_button('保存画像'):
                try:
                    database.save_profile(session_id, {'budget': new_budget or None, 'usage': new_usage,
                                          'resolution': resolution, 'workload': workload,
                                          'games': [game.strip() for game in games.replace('，', ',').split(',') if game.strip()],
                                          'owned_ids': new_owned, 'remove_owned_ids': list(set(profile['owned_ids']) - set(new_owned))})
                    st.rerun()
                except ValueError as error:
                    st.error(str(error))
    st.divider()
    st.caption('数据保存在本机 SQLite，重新打开网页后仍可继续咨询。')

st.markdown('''<div class="hero"><div class="eyebrow">PC BUILD ADVISOR · V3.1</div>
<h1>从明确需求，到可信配置。</h1><p>主动澄清 · 事实校验 · 配件交互式替换 · Agent 监控</p></div>''', unsafe_allow_html=True)

builds = database.build_history(session_id)
latest = builds[0] if builds else None
plans = latest['data']['plans'] if latest else []
cols = st.columns(4)
cols[0].metric('新购预算', f"¥{profile['budget']:,}" if profile['budget'] else '待确认')
cols[1].metric('已拥有配件', f"{len(profile['owned_ids'])} 件")
cols[2].metric('已保存方案', f"{sum(len(b['data']['plans']) for b in builds)} 套")
cols[3].metric('硬件目录', f'{len(all_parts)} 款')


TOOL_LABELS = {'get_user_profile': '读取历史记忆', 'update_profile': '保存需求画像',
               'search_hardware_knowledge': '检索硬件知识库', 'query_hardware': '查询硬件目录',
               'set_build_constraints': '应用装机约束', 'configure_upgrade': '设置旧机与可换配件', 'compare_hardware': '对比硬件单品',
               'recommend_builds': '优化多套配置', 'calculate_price': '复核预算与价格',
               'check_compatibility': '执行兼容性检测', 'compare_builds': '对比历史与当前方案',
               'export_build': '生成配置清单', 'diagnose_pc': '整机瓶颈诊断'}


def show_sources(sources):
    if not sources:
        return
    st.caption('实际检索方式：' + sources[0].get('embedding', '向量检索') + ' + 关键词融合' + ('（语义接口不可用，已降级）' if sources[0].get('fallback') else ''))
    for doc in sources:
        st.markdown(f"**[{doc.get('citation', '参考')}] {doc['source']} · {doc.get('section', '')}**")
        st.caption(f"向量排名：{doc.get('vector_rank') or '—'} · 关键词排名：{doc.get('keyword_rank') or '—'} · 融合排序分 {doc.get('fusion_score', '—')}")
        st.write(doc['content'])


def run_with_progress(session, question, mode, target=None):
    events = Queue()
    current = {}
    with (target.container() if target is not None else nullcontext()), st.status('正在执行装机工作流…', expanded=True) as status:
        workflow_slot = st.empty()
        display = st.empty()
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(answer, session, question, mode, events.put,
                                     lambda event: events.put(event | {'kind': 'workflow'}))
            while not future.done() or not events.empty():
                try:
                    event = events.get(timeout=.15)
                except Empty:
                    continue
                current[event['id']] = event
                lines = []
                workflow_events = []
                for item in current.values():
                    marker = '✓' if item['status'] == '成功' else '✗' if item['status'] == '失败' else '⏳'
                    duration = f" · {item['ms']} ms" if 'ms' in item else ''
                    if item.get('kind') == 'workflow':
                        workflow_events.append(item)
                    else:
                        lines.append(f"{marker} **{TOOL_LABELS.get(item['name'], item['name'])}** · {item['origin']}{duration}")
                if workflow_events:
                    workflow_slot.markdown(workflow_badges(workflow_events), unsafe_allow_html=True)
                display.markdown('\n\n'.join(lines))
            text, trace, actual_mode = future.result()
        status.update(label=f'{actual_mode} · {sum(e["status"] == "成功" for e in trace)}/{len(trace)} 个工具成功', state='complete', expanded=False)
    return text, trace, actual_mode


@st.cache_data(max_entries=32, show_spinner=False)
def cached_pdf(data, strategy=None):
    return export_pdf(data, strategy)


def show_trace(trace, mode_label, key):
    if not trace:
        return
    with st.expander(f'执行流程 · {len(trace)} 次工具 · {mode_label}'):
        st.dataframe(pd.DataFrame([{'步骤': TOOL_LABELS.get(e['name'], e['name']), '状态': e['status'],
                                    '来源': e.get('origin', mode_label), '耗时/ms': e['ms']} for e in trace]),
                     hide_index=True, width='stretch')
        for i, event in enumerate(trace, 1):
            st.markdown(f"**{i}. `{event['name']}`**  · {event['status']} · {event['ms']} ms" + (f" · {event['origin']}" if event.get('origin') else ''))
            st.caption('输入参数')
            st.code(json.dumps(event['args'], ensure_ascii=False, indent=2), language='json')
            st.caption('实际返回结果')
            if event['name'] == 'search_hardware_knowledge' and isinstance(event['result'], list):
                show_sources(event['result'])
            st.json(event['result'], expanded=False)


def plan_view(plan, build_id, data):
    pricing = plan['pricing']
    st.markdown(f'<div class="tiny">本次新购金额</div><div class="price">¥{pricing["total"]:,}</div>', unsafe_allow_html=True)
    st.caption(f"预算剩余 ¥{pricing['remaining']:,} · {plan['reason']}")
    st.progress(min(1.0, pricing['total'] / max(1, pricing['budget'])), text=f"预算利用率 {pricing['total']/max(1, pricing['budget']):.0%}")
    if data.get('constraints', {}).get('reserve'):
        st.caption(f"保留预算要求 ¥{data['constraints']['reserve']:,} · 可购买上限 ¥{data['purchase_budget']:,}")
    if plan['compatibility']['status'] == '基础规则通过':
        st.success('✓ 基础兼容性规则通过')
    else:
        st.error(plan['compatibility']['status'])
    frame = pd.DataFrame([{'配件': r['category'], '型号': r['name'], '新购/元': r['cost'],
                           '状态': '已有' if r['owned'] else '新购'} for r in pricing['items']])
    st.dataframe(frame, hide_index=True, width='stretch', height=320,
                 column_config={'新购/元': st.column_config.NumberColumn(format='¥%d')})
    with st.expander('报价来源与日期'):
        st.dataframe(pd.DataFrame([{'型号':r['name'],'参考价/元':r['reference_price'],'来源':r.get('price_source') or '历史参考目录',
                                    '采集日期':r.get('price_date') or '未登记'} for r in pricing['items']]), hide_index=True, width='stretch')
    metrics = plan.get('metrics', {})
    if metrics:
        score_cols = st.columns(3)
        for column, key, label in zip(score_cols, ('gaming', 'creator', 'upgrade'), ('游戏指数', '创作指数', '升级指数')):
            column.markdown(f'**{label} · {metrics[key]:.1f}**')
            column.progress(metrics[key] / 100)
        st.caption('课堂相对指数（0–100），用于比较配置的性能取舍。')
    for warning in plan.get('warnings', []):
        st.warning(warning)
    if plan.get('changes'):
        st.markdown('#### 升级收益与配件变动')
        gains = plan['gains']
        gain_cols = st.columns(3)
        for column, label, key in zip(gain_cols, ('游戏', '创作', '扩展'), ('gaming', 'creator', 'upgrade')):
            column.metric(label+'指数变化', f"{gains[key]:+.1f}")
        changed = [row for row in plan['changes'] if row['status'] == '更换']
        st.dataframe(pd.DataFrame([{'配件': r['category'], '原型号': r['old_name'], '新型号': r['new_name'], '新购/元': r['cost']} for r in changed]), hide_index=True, width='stretch')
        st.caption(f"保留 {len(plan['changes'])-len(changed)} 件旧配件，本次更换 {len(changed)} 件。")
    with st.expander('兼容性检测明细'):
        for row in plan['compatibility']['checks']:
            st.write(('✅ ' if row['status'] == '通过' else '❌ ') + f"**{row['rule']}** — {row['detail']}")
        st.caption(plan['compatibility']['note'])
    export_cols = st.columns(3)
    export_cols[0].download_button('↓ 下载 Excel', export_xlsx(data, plan['strategy']),
                                  file_name=f"装机配置-{plan['strategy']}-{build_id}.xlsx",
                                  mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                                  key=f'xlsx-{build_id}-{plan["strategy"]}', width='stretch', type='primary', on_click='ignore')
    export_cols[1].download_button('↓ CSV', hardware_service.export_csv(plan),
                                  file_name=f"装机配置-{plan['strategy']}-{build_id}.csv", mime='text/csv',
                                  key=f'download-{build_id}-{plan["strategy"]}', width='stretch', on_click='ignore')
    export_cols[2].download_button('↓ PDF', cached_pdf(data, plan['strategy']),
                                  file_name=f"配置报告-{plan['strategy']}-{build_id}.pdf", mime='application/pdf',
                                  key=f'pdf-{build_id}-{plan["strategy"]}', width='stretch', on_click='ignore')


chat_tab, compare_tab, editor_tab, upgrade_tab, product_tab, diagnosis_tab, workflow_tab, monitor_tab, knowledge_tab, kb_admin_tab, catalog_tab, catalog_admin_tab, history_tab = st.tabs(['装机工作台', '方案对比', '配置编辑器', '升级与约束', '硬件单品对比', '整机诊断', 'LangGraph 工作流', 'Agent 监控', 'RAG 知识库与评估', '知识库管理', '硬件目录', '数据管理', '方案历史'])
with chat_tab:
    left, right, execution = st.columns([1.03, 1.16, .74], gap='medium')
    with left:
        st.markdown('<div class="section">装机咨询</div>', unsafe_allow_html=True)
        st.caption('说出预算、用途或已有的硬件，也可以直接检查一套配置。')
        waiting=database.clarification(session_id)
        if waiting:
            from services.clarification import QUESTIONS
            st.warning('待确认：'+'；'.join(QUESTIONS[key] for key in waiting['missing']))
        messages = database.history(session_id)
        if not messages:
            st.markdown('##### 你好，我可以帮你配电脑。')
            st.caption('从一个例子开始，或在下方输入自己的需求。')
        quick = st.columns(2)
        examples = ['我有5000元预算，主要打游戏，偶尔剪视频。', '我已经有一张 RTX 4060 显卡了。',
                    '预算提高到6000元，主要玩2K游戏。', '检查 Ryzen 5 7500F 和 B760 主板兼容吗？']
        labels = ['5000 元装机推荐', '补充已有 RTX 4060', '6000 元 / 2K 游戏', '检查不兼容配件']
        pending = None
        for i, (label, example) in enumerate(zip(labels, examples)):
            if quick[i % 2].button(label, key=f'example-{i}', width='stretch'):
                pending = example
        with st.container(height=510, border=True, autoscroll=True):
            if not messages:
                with st.chat_message('assistant', avatar='🖥️'):
                    st.markdown('我可以为你生成三套预算内的配置、核对配件兼容性，并记住你已经拥有的硬件。')
            for message in messages:
                with st.chat_message(message['role'], avatar='🖥️' if message['role'] == 'assistant' else '👤'):
                    if message['mode']:
                        st.caption(message['mode'] + ' · ' + message['created'].replace('T', ' '))
                    st.markdown(message['content'])
                    show_trace(message['trace'], message['mode'], message['id'])
        question = st.chat_input('例如：预算 5000 元，主要打游戏…', key='chat-' + session_id)
        if st.button('按当前升级 / 约束设置重新推荐', key='rebuild-current', width='stretch'):
            pending = '根据当前已保存的升级模式、装机约束和预算，重新推荐配置。' if profile['upgrade_mode'] else '根据当前已保存的装机约束和预算，重新推荐配置。'
        if st.button('诊断当前电脑的瓶颈', key='diagnose-current', width='stretch'):
            pending = '请诊断我的电脑瓶颈，并分析适合的升级路径。'
    with right:
        st.markdown('<div class="section">配置方案</div>', unsafe_allow_html=True)
        st.caption(PRICE_LABEL)
        if latest and not plans:
            st.warning(latest['data']['message'])
        elif plans:
            if latest['data'].get('catalog_revision', 0) != database.revision('catalog'):
                st.info('参考目录价格已更新。当前报告为历史快照，可重新推荐获取新价格。')
            if latest['data']['budget'] != profile['budget'] or sorted(latest['data']['owned_ids']) != sorted(profile['owned_ids']) or latest['data'].get('demand') != profile['demand'] or latest['data'].get('constraints') != profile['constraints'] or latest['data'].get('upgrade_mode', False) != profile['upgrade_mode'] or sorted(latest['data'].get('replaceable_ids', [])) != sorted(profile['replaceable_ids'] if profile['upgrade_mode'] else []):
                st.info('用户画像已更新，当前展示上一次保存的方案。可在聊天中要求重新推荐。')
            stats = latest['data'].get('search_stats', {})
            if stats and not latest['data'].get('edit'):
                st.caption(f"优化搜索：{stats['compatible_candidates']:,} 个兼容候选（含 Pareto 支撑组合），{stats['affordable_candidates']:,} 个预算内候选")
            if edit := latest['data'].get('edit'):
                st.caption(f"已确认替换：{edit['old']} → {edit['new']} · 新购价差 ¥{edit['cost_change']:+,}")
            excel_col, pdf_col = st.columns(2)
            excel_col.download_button('↓ 全部 Excel', export_xlsx(latest['data']), file_name=f"全部配置-{latest['id']}.xlsx",
                                      mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', type='primary', width='stretch', on_click='ignore')
            pdf_col.download_button('↓ 全部 PDF', cached_pdf(latest['data']), file_name=f"全部配置-{latest['id']}.pdf",
                                    mime='application/pdf', width='stretch', on_click='ignore')
            tabs = st.tabs([p['title'] for p in plans])
            for tab, plan in zip(tabs, plans):
                with tab:
                    plan_view(plan, latest['id'], latest['data'])
        else:
            with st.container(border=True):
                st.markdown('#### 等待生成第一套配置')
                st.write('输入预算和主要用途后，系统将查询硬件目录并生成最多三套通过基础兼容性检查的配置。')
                st.caption('生成后可查看逐项价格、目标评分与检查报告，并下载 Excel 或 PDF。')
    with execution:
        st.markdown('<div class="section">Agent 执行面板</div>', unsafe_allow_html=True)
        st.caption('实时调用状态、输入和实际工具输出。')
        flow_slot = st.empty()
        if not (pending or question):
            last_message = next((m for m in reversed(messages) if m['role'] == 'assistant' and (m['trace'] or m['workflow'])), None)
            with flow_slot.container(border=True):
                if not last_message:
                    st.info('等待用户发起任务')
                else:
                    trace = last_message['trace']
                    st.markdown(f"**{last_message['mode']}** · {len(trace)} 次调用")
                    show_workflow(last_message['workflow'], compact=True)
                    audit=next((n['detail'] for n in reversed(last_message['workflow']) if n['name']=='fact_check'),None)
                    if audit:
                        with st.expander('事实与引用校验 · '+('已修正' if audit.get('corrected') else '已核对')):
                            st.write(audit.get('method',''))
                            for issue in audit.get('issues',[]): st.write('• '+issue)
                            st.caption(audit.get('scope',''))
                    for event in trace:
                        marker = '✓' if event['status'] == '成功' else '✗'
                        st.markdown(f"{marker} **{TOOL_LABELS.get(event['name'],event['name'])}**")
                        st.caption(f"{event.get('origin',last_message['mode'])} · {event['ms']} ms")
                    if trace:
                        event_id = st.selectbox('查看单次工具结果', range(len(trace)), format_func=lambda i: TOOL_LABELS.get(trace[i]['name'],trace[i]['name']), key=f'event-{last_message["id"]}')
                        event = trace[event_id]
                        st.json({'输入':event['args'],'结果':event['result']}, expanded=False)
    if pending or question:
        run_with_progress(session_id, pending or question, mode, flow_slot)
        st.rerun()

with compare_tab:
    st.markdown('### 多方案对比')
    st.caption('统一比较游戏、创作、升级与需求指标；均为课程相对评分，性价比为每千元综合分。')
    if not plans:
        st.info('生成装机配置后即可查看对比图表。')
    else:
        overview = pd.DataFrame([{'方案': p['title'], '新购支出': p['pricing']['total'], '预算剩余': p['pricing']['remaining'],
                                  '游戏指数': p.get('metrics', {}).get('gaming'), '创作指数': p.get('metrics', {}).get('creator'),
                                  '升级指数': p.get('metrics', {}).get('upgrade'), '需求匹配': p.get('metrics', {}).get('fit'),
                                  '性价比/千元': p.get('metrics', {}).get('value')} for p in plans])
        st.dataframe(overview, hide_index=True, width='stretch', column_config={
            '新购支出': st.column_config.NumberColumn(format='¥%d'), '预算剩余': st.column_config.NumberColumn(format='¥%d')})
        budget_col, score_col = st.columns(2)
        with budget_col:
            st.markdown('#### 预算分配')
            budget_data = overview.melt(id_vars='方案', value_vars=['新购支出', '预算剩余'], var_name='金额类型', value_name='人民币元')
            budget_data['顺序'] = budget_data['金额类型'].map({'新购支出': 0, '预算剩余': 1})
            budget_chart = alt.Chart(budget_data).mark_bar(cornerRadiusEnd=3).encode(
                y=alt.Y('方案:N', sort=overview['方案'].tolist(), title=None), x=alt.X('人民币元:Q', title='人民币（元）', stack='zero'),
                color=alt.Color('金额类型:N', scale=alt.Scale(domain=['新购支出', '预算剩余'], range=['#2865E5', '#A8BAD6']), title=None),
                order=alt.Order('顺序:Q', sort='ascending'), tooltip=['方案', '金额类型', '人民币元']).properties(height=220)
            st.altair_chart(budget_chart, width='stretch')
        with score_col:
            st.markdown('#### 相对性能与升级空间')
            metric_labels = ['游戏指数', '创作指数', '升级指数', '需求匹配']
            score_data = overview.melt(id_vars='方案', value_vars=metric_labels, var_name='指标', value_name='相对指数')
            score_chart = alt.Chart(score_data).mark_bar(cornerRadiusEnd=2).encode(
                y=alt.Y('方案:N', sort=overview['方案'].tolist(), title=None), yOffset=alt.YOffset('指标:N', sort=metric_labels),
                x=alt.X('相对指数:Q', scale=alt.Scale(domain=[0, 100]), title='相对指数（0–100）'),
                color=alt.Color('指标:N', scale=alt.Scale(domain=metric_labels, range=['#2865E5', '#18A4A3', '#806AD7', '#E7A83E']), title=None),
                tooltip=['方案', '指标', alt.Tooltip('相对指数:Q', format='.1f')]).properties(height=240)
            st.altair_chart(score_chart, width='stretch')
        allocation_plans = {p['strategy']: p for p in plans}
        selected_strategy = st.selectbox('查看配件支出分布', list(allocation_plans),
                                         format_func=lambda strategy: allocation_plans[strategy]['title'],
                                         key=f'allocation-plan-{latest["id"]}')
        allocation_plan = allocation_plans[selected_strategy]
        allocations = pd.DataFrame(allocation_plan.get('allocation', []) or [{'name': p['category'], 'cost': p['cost']} for p in allocation_plan['pricing']['items']])
        st.bar_chart(allocations, x='name', y='cost', x_label='配件', y_label='新购支出 / 元', color='#2865E5', height=280, sort=False)
        if len(builds) > 1:
            st.markdown('#### 与上一次已保存方案比较')
            previous = {p['strategy']: p for p in builds[1]['data']['plans']}
            rows = [{'方案': p['title'], '上次新购/元': previous[p['strategy']]['pricing']['total'], '本次新购/元': p['pricing']['total'],
                     '差额/元': p['pricing']['total'] - previous[p['strategy']]['pricing']['total']} for p in plans if p['strategy'] in previous]
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
        if latest['data'].get('upgrade_mode'):
            st.markdown('#### 与旧电脑基线比较')
            baseline = latest['data'].get('baseline') or {}
            if baseline.get('compatibility', {}).get('status') == '不兼容':
                st.warning('登记的旧机存在基础规则冲突，升级前后指数只反映目录参数。请确认旧配件具体型号。')
            st.dataframe(pd.DataFrame([{'方案': p['title'], '游戏变化': p.get('gains',{}).get('gaming'),
                                       '创作变化': p.get('gains',{}).get('creator'), '升级变化': p.get('gains',{}).get('upgrade'),
                                       '更换件数': sum(r['status']=='更换' for r in p.get('changes',[]))} for p in plans]), hide_index=True, width='stretch')

with editor_tab:
    editor_page(session_id,latest)

with upgrade_tab:
    st.markdown('### 旧电脑升级顾问')
    st.caption('登记原机所有配件，选择允许更换的型号，其余配件锁定。系统只计算本次新购支出。')
    OLD_PC = ['C02','M02','G03','R01','S02','P03','K02','H01']
    preset = st.button('载入 2000 元旧机升级示例（覆盖当前设置）', type='primary')
    if preset:
        database.save_profile(session_id, {'budget': 2000, 'usage': '旧电脑升级，主要玩2K游戏', 'resolution': '1440p', 'workload': 'gaming',
                          'owned_ids': OLD_PC, 'remove_owned_ids': list(set(profile['owned_ids']) - set(OLD_PC)),
                          'upgrade_mode': True, 'replaceable_ids': ['C02','G03','R01'], 'constraints': constraints_dict()})
        st.rerun()
    names = {p['id']: f"{CATEGORIES[p['category']]} · {p['name']} ({p['id']})" for p in all_parts}
    setup_a, setup_b = st.columns([1,1])
    with setup_a:
        enabled = st.toggle('启用旧电脑升级模式', value=profile['upgrade_mode'], key=f'upgrade-mode-{session_id}-{profile["upgrade_mode"]}')
        budget_input = st.number_input('本次新购预算 / 元', min_value=0, max_value=1000000, value=profile['budget'] or 0, step=100, key=f'upgrade-budget-{session_id}-{profile["budget"]}')
        use_resolution = st.selectbox('升级目标分辨率', list(RESOLUTIONS), index=list(RESOLUTIONS).index(demand['resolution']), format_func=RESOLUTIONS.get, key=f'upgrade-res-{session_id}-{demand["resolution"]}')
        use_workload = st.selectbox('升级主要场景', list(WORKLOADS), index=list(WORKLOADS).index(demand['workload']), format_func=WORKLOADS.get, key=f'upgrade-use-{session_id}-{demand["workload"]}')
    with setup_b:
        inventory = st.multiselect('已有配件（每类一个目录型号）', list(names), default=profile['owned_ids'], format_func=names.get,
                                   key=f'upgrade-inventory-{session_id}-{",".join(profile["owned_ids"])}')
        replaceable = st.multiselect('允许更换的已有配件', inventory, default=[i for i in profile['replaceable_ids'] if i in inventory],
                                     format_func=names.get, key=f'upgrade-replace-{session_id}-{",".join(inventory)}-{",".join(profile["replaceable_ids"])}')
        known_categories = {p['category'] for p in all_parts if p['id'] in inventory}
        missing = [CATEGORIES[c] for c in CATEGORIES if c not in known_categories]
        if enabled and missing:
            st.warning('旧机还缺少：' + '、'.join(missing) + '。补齐后才能准确计算升级支出。')
        elif enabled:
            st.success(f'已登记 {len(inventory)} 件，允许更换 {len(replaceable)} 件，其余锁定。')
    buttons = st.columns(2)
    save_setup = buttons[0].button('保存旧机及升级设置', width='stretch')
    generate_upgrade = buttons[1].button('保存并生成升级 / 装机方案', width='stretch', type='primary')
    if save_setup or generate_upgrade:
        try:
            database.save_profile(session_id, {'budget': budget_input or None, 'resolution': use_resolution, 'workload': use_workload,
                                  'owned_ids': inventory, 'remove_owned_ids': list(set(profile['owned_ids']) - set(inventory)),
                                  'upgrade_mode': enabled, 'replaceable_ids': replaceable})
            if generate_upgrade:
                run_with_progress(session_id, '根据当前已保存的旧机升级设置和预算推荐三套升级方案。' if enabled else '根据当前已保存的装机约束和预算重新推荐配置。', mode)
            st.rerun()
        except ValueError as error:
            st.error(str(error))
    st.divider()
    st.markdown('### 装机强制约束与软偏好')
    st.caption('强制条件在评分之前过滤，软偏好仅影响排序。可预留部分预算而无需把钱全部花完。')
    rules = profile['constraints']
    revision = json.dumps(rules, sort_keys=True)
    with st.form(f'constraints-form-{session_id}-{revision}'):
        hard, soft = st.columns([1.3,1])
        with hard:
            st.markdown('#### 强制条件')
            min_ram = st.number_input('最低内存容量（GB）', 0, 256, rules['min_ram_gb'], step=8)
            min_ssd = st.number_input('最低 SSD 容量（GB）', 0, 16000, rules['min_ssd_gb'], step=500)
            reserve = st.number_input('必须预留预算（元）', 0, 1000000, rules['reserve'], step=100)
            cpu_brand = st.selectbox('CPU 限定品牌', ['any','AMD','Intel'], index=['any','AMD','Intel'].index(rules['cpu_brand']), format_func=lambda x:'不限' if x=='any' else x)
            gpu_brand = st.selectbox('显卡限定品牌', ['any','AMD','NVIDIA'], index=['any','AMD','NVIDIA'].index(rules['gpu_brand']), format_func=lambda x:'不限' if x=='any' else x)
            memory_type = st.selectbox('内存平台', ['any','DDR4','DDR5'], index=['any','DDR4','DDR5'].index(rules['memory_type']), format_func=lambda x:'不限' if x=='any' else x)
            case_size = st.selectbox('机箱规格', list(CASE_LABELS), index=list(CASE_LABELS).index(rules['case_size']), format_func=CASE_LABELS.get)
        with soft:
            st.markdown('#### 软偏好')
            pref_cpu = st.selectbox('优先 CPU 品牌', ['any','AMD','Intel'], index=['any','AMD','Intel'].index(rules['preferred_cpu_brand']), format_func=lambda x:'无偏好' if x=='any' else x)
            pref_gpu = st.selectbox('优先显卡品牌', ['any','AMD','NVIDIA'], index=['any','AMD','NVIDIA'].index(rules['preferred_gpu_brand']), format_func=lambda x:'无偏好' if x=='any' else x)
            st.caption('偏好命中增加少量排序分，匹配度更高的其他品牌仍可能入选。')
            st.write('**当前限制**')
            st.write('；'.join(describe_constraints(rules)) or '未设置附加限制。')
        if st.form_submit_button('保存装机约束', type='primary'):
            database.save_profile(session_id, {'constraints': {'min_ram_gb':min_ram,'min_ssd_gb':min_ssd,'reserve':reserve,
                                  'cpu_brand':cpu_brand,'gpu_brand':gpu_brand,'memory_type':memory_type,'case_size':case_size,
                                  'preferred_cpu_brand':pref_cpu,'preferred_gpu_brand':pref_gpu}})
            st.rerun()
    if st.button('清除全部附加约束'):
        database.save_profile(session_id, {'constraints': constraints_dict()})
        st.rerun()

with product_tab:
    st.markdown('### 同类别硬件智能对比')
    st.caption('比较价格、相对指数、目录参数以及对当前已有配件可判断的兼容性规则。')
    selected_category = st.selectbox('选择比较类别', list(CATEGORIES), index=list(CATEGORIES).index('gpu'), format_func=CATEGORIES.get)
    products = {p['id']: p['name'] for p in all_parts if p['category'] == selected_category}
    selected_ids = st.multiselect('选择 2–4 款型号', list(products), default=['G04','G05'] if selected_category == 'gpu' else list(products)[:2],
                                  format_func=products.get, max_selections=4, key=f'product-selection-{session_id}-{selected_category}')
    if st.button('对比所选硬件', type='primary', disabled=len(selected_ids)<2):
        result = compare_hardware(selected_ids, profile['owned_ids'])
        st.session_state['product_comparison'] = (session_id, tuple(selected_ids), result)
    stored = st.session_state.get('product_comparison')
    if stored and stored[0] == session_id and stored[1] == tuple(selected_ids):
        result = stored[2]
        rows = pd.DataFrame([{'型号': p['name'], '参考价/元': p['reference_price'], '游戏指数': p['game_index'], '创作指数': p['creator_index'],
                             '功耗/容量 W':p['power'], '容量': p['capacity'], '插槽':p['socket'], '内存类型':p['memory_type'],
                             '已有配件兼容性':p['compatibility']['status'] if p['compatibility'] else '待登记其他配件'} for p in result['parts']])
        st.dataframe(rows, hide_index=True, width='stretch')
        if any(p['game_index'] is not None for p in result['parts']):
            chart = rows.melt(id_vars='型号',value_vars=['游戏指数','创作指数'],var_name='指标',value_name='相对指数')
            st.bar_chart(chart, x='型号', y='相对指数', color='指标', stack=False, horizontal=True, height=250)
        for part in result['parts']:
            with st.expander(part['name']):
                st.write(part['notes'])
                if part['compatibility']:
                    for rule in part['compatibility']['checks']:
                        st.write(f"{rule['status']} · {rule['rule']}：{rule['detail']}")
                    st.caption('待补齐：' + '、'.join(part['compatibility']['missing']) if part['compatibility']['missing'] else '已提供完整目录配件。')
        st.caption(result['price_note'])

with diagnosis_tab:
    diagnosis_page(session_id, profile, builds, all_parts)

with workflow_tab:
    st.markdown('### LangGraph 状态图与执行记录')
    st.caption('绿色为已通过节点，黄色为降级，红色为失败，灰色为跳过或未经过。条件分支依照实际请求和校验结果执行。')
    workflow_messages = [m for m in reversed(database.history(session_id)) if m.get('workflow')]
    if workflow_messages:
        selected_run = st.selectbox('历史工作流', range(len(workflow_messages)), format_func=lambda i: workflow_messages[i]['created'].replace('T',' ')+' · '+workflow_messages[i]['mode']+' · '+str(workflow_messages[i]['id']))
        show_workflow(workflow_messages[selected_run]['workflow'])
    else:
        show_workflow([])

with monitor_tab:
    monitor_page(session_id)

with knowledge_tab:
    st.markdown('### 硬件知识库与混合检索')
    chunks = load_chunks()
    current_revision = database.revision('knowledge')
    if st.session_state.get('rag_revision') != current_revision:
        st.session_state.pop('rag_result', None)
        st.session_state.pop('rag_evaluation', None)
        st.session_state['rag_revision'] = current_revision
    sources = sorted({d.metadata['source'] for d in chunks})
    stats_cols = st.columns(3)
    stats_cols[0].metric('知识文档', f'{len(sources)} 篇')
    stats_cols[1].metric('可追溯知识块', f'{len(chunks)} 个')
    stats_cols[2].metric('检索召回', '最多 4 条')
    st.caption('向量相似度检索与中文关键词召回经 RRF 融合，返回小节、引用编号和实际搜索方式。')
    with st.form('rag-search'):
        search_query = st.text_input('搜索知识库', value='2K 游戏如何分配 CPU 和显卡预算？')
        selected_mode = st.radio('向量模式', ['auto', 'local'], format_func=lambda x: '自动 / 优先语义向量' if x == 'auto' else '本地向量', horizontal=True)
        submitted = st.form_submit_button('检索知识库', type='primary')
    if submitted and search_query.strip():
        with st.spinner('执行向量与关键词融合检索…'):
            st.session_state['rag_result'] = rag_service.retrieve_hardware_knowledge(search_query, None if selected_mode == 'auto' else 'local')
    if st.session_state.get('rag_result'):
        show_sources(st.session_state['rag_result'])
    st.divider()
    st.markdown('### RAG 检索质量评估')
    st.caption(f'{len(sample_questions())} 道人工标注题目，统一取 Top-4 知识块，比较真实关键词、向量和混合 RRF。')
    st.caption(f'当前知识修订 {current_revision}。评估标注基于内置文档来源，编辑、停用或新增文档会影响评估结果。')
    evaluation_mode = st.radio('评估向量模式', ['local','dashscope'], format_func=lambda x:'本地向量（无需 API）' if x=='local' else '真实语义 Embedding', horizontal=True)
    if st.button('运行 30 题检索评估', type='primary'):
        with st.spinner('正在实际召回全部问题并计算指标…'):
            st.session_state['rag_evaluation'] = evaluate_rag(evaluation_mode)
    evaluation = st.session_state.get('rag_evaluation')
    if evaluation:
        st.write(f"实际向量方式：**{evaluation['embedding']}** · {evaluation['questions']} 题 · {evaluation['duration_ms']} ms" + (' · 语义接口降级' if evaluation['fallback'] else ''))
        results = pd.DataFrame([{'方法':row['method'], '命中率':round(row['hit']*100,1), '召回率':round(row['recall']*100,1),
                                 '精确率':round(row['precision']*100,1),'MRR':round(row['mrr']*100,1)} for row in evaluation['metrics']])
        st.dataframe(results, hide_index=True, width='stretch', column_config={key:st.column_config.NumberColumn(format='%.1f%%') for key in ('命中率','召回率','精确率','MRR')})
        plot = results.melt(id_vars='方法', var_name='指标',value_name='百分比')
        chart = alt.Chart(plot).mark_bar(cornerRadiusEnd=2).encode(y=alt.Y('方法:N', title=None), yOffset='指标:N',
                x=alt.X('百分比:Q',scale=alt.Scale(domain=[0,100]),title='%'), color=alt.Color('指标:N',scale=alt.Scale(range=['#2865E5','#18A4A3','#806AD7','#E7A83E'])),tooltip=['方法','指标','百分比']).properties(height=235)
        st.altair_chart(chart,width='stretch')
        st.caption(evaluation['definition'] + '；各方法的分数来自实测，不预设混合一定最高。')
        inspected = st.selectbox('查看单题评估依据', [q['id'] for q in sample_questions()], format_func=lambda i: next(q['question'] for q in sample_questions() if q['id']==i))
        for row in (r for r in evaluation['details'] if r['id']==inspected):
            st.write(f"**{row['method']}** · 标注来源 {', '.join(row['expected_sources'])} · 召回引用 {', '.join(row['retrieved_citations']) or '无'} · 召回率 {row['recall']:.0%}")
    st.divider()
    selected_source = st.selectbox('浏览原始知识文档', sources)
    for chunk in chunks:
        if chunk.metadata['source'] == selected_source:
            st.markdown(f"**{chunk.metadata['section']} [{chunk.metadata['citation']}]**")
            st.write(chunk.page_content)

with kb_admin_tab:
    knowledge_page()

with catalog_tab:
    st.markdown('### 硬件参考目录')
    st.caption(CATALOG_VERSION + ' · ' + PRICE_LABEL + '。同型号不同 SKU 的尺寸、供电与价格可能变化。')
    c1, c2 = st.columns([1, 2])
    category = c1.selectbox('配件类型', [''] + list(CATEGORIES), format_func=lambda c: CATEGORIES.get(c, '全部类型'))
    keyword = c2.text_input('搜索型号或 ID', placeholder='RTX 4060、B650、C04…')
    max_price = st.slider('参考价格上限（元）', 100, 5000, 5000, 100)
    parts = hardware_service.search_hardware(keyword, category, max_price)
    frame = pd.DataFrame([{'ID': p['id'], '分类': CATEGORIES[p['category']], '型号': p['name'], '参考价/元': p['price'],
                           '价格来源': p['price_source'], '采集日期': p['price_date'], '插槽': p['socket'], '内存': p['memory'], '功耗/容量 W': p['watts'] or None, '说明': p['notes']} for p in parts])
    st.dataframe(frame, hide_index=True, width='stretch')

    if USE_REAL_CATALOG:
        st.markdown('### 真实市场硬件数据')
        st.caption('Pricify 开放数据 · 美国零售市场 2026-W41 至 W51 · 按 SKU 去重保留最近一周记录。'
                   '人民币列统一按 2026-12-18 中间价 6.7060 折算，空白表示该周无价格。下方目录用于查询参考。')
        market = pd.read_csv(REAL_CATALOG_DIR / 'market_latest.csv', dtype={'part_number': str, 'upc': str})
        labels = CATEGORIES | {'hdd': '机械硬盘 / 外置硬盘', 'ecc': '服务器 ECC 内存'}
        x1, x2 = st.columns([1, 2])
        mc = x1.selectbox('真实市场分类', [''] + sorted(market['category'].unique()),
                          format_func=lambda value: labels.get(value, '全部'))
        mk = x2.text_input('搜索真实型号 / 品牌 / SKU', placeholder='9800X3D、Samsung、DUAL-RTX5060')
        shown = market
        if mc:
            shown = shown[shown['category'] == mc]
        if mk.strip():
            from services.hardware_service import normalize
            query = normalize(mk)
            mask = shown[['name', 'maker', 'part_number']].fillna('').apply(
                lambda column: column.map(lambda value: query in normalize(str(value)))).any(axis=1)
            shown = shown[mask]
        st.caption(f'共 {len(market):,} 个市场条目 · 当前显示 {len(shown):,} 条 · 可通过来源链接核查')
        shown = shown.assign(category=shown['category'].map(labels))
        columns = {'category': '分类', 'name': '真实型号', 'maker': '品牌', 'part_number': 'SKU',
                   'observed_on': '记录日期', 'price_usd': '美元参考价', 'price_cny_ref': '人民币折算',
                   'lowest_store': '报价商家', 'source_url': '来源链接'}
        st.dataframe(shown[list(columns)].rename(columns=columns), hide_index=True, width='stretch',
                     column_config={'来源链接': st.column_config.LinkColumn('来源链接')})
        st.download_button('下载完整真实硬件数据 CSV', (REAL_CATALOG_DIR / 'market_latest.csv').read_bytes(),
                           file_name='真实硬件目录-2026W51.csv', mime='text/csv', on_click='ignore')
        with st.expander('详细规格数据（TechFuelHQ）'):
            spec = pd.read_csv(REAL_CATALOG_DIR / 'verified_specs.csv')
            st.dataframe(spec, hide_index=True, width='stretch',
                         column_config={'source_url': st.column_config.LinkColumn('规格来源')})

with catalog_admin_tab:
    catalog_page(all_parts)

with history_tab:
    st.markdown('### 当前会话的配置历史')
    if not builds:
        st.info('还没有保存的方案。回到装机工作台开始咨询。')
    else:
        for build in builds:
            data = build['data']
            with st.expander(f"{build['created'].replace('T', ' ')}  ·  ¥{data['budget']:,}  ·  {len(data['plans'])} 套方案"):
                st.caption(data['usage'] or '用途未填写')
                st.write(data['message'])
                if data['plans']:
                    st.download_button('↓ 下载该次全部方案 Excel', export_xlsx(data), file_name=f"配置历史-{build['id']}.xlsx",
                                       mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', key=f'history-xlsx-{build["id"]}', on_click='ignore')
                    st.download_button('↓ 下载该次 PDF 报告', cached_pdf(data), file_name=f"配置历史-{build['id']}.pdf",
                                       mime='application/pdf', key=f'history-pdf-{build["id"]}', on_click='ignore')
                for plan in data['plans']:
                    st.write(f"**{plan['title']}** 　¥{plan['pricing']['total']:,}　 ·　 {plan['compatibility']['status']}")
                    st.download_button('下载 ' + plan['title'], hardware_service.export_csv(plan),
                                       file_name=f"装机配置-{build['id']}-{plan['strategy']}.csv", mime='text/csv',
                                       key=f'history-{build["id"]}-{plan["strategy"]}')

