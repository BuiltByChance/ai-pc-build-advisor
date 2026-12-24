"""Streamlit 网页入口。数据由 SQLite 和 LangChain Agent 统一提供。"""
import json
from concurrent.futures import ThreadPoolExecutor
from queue import Empty, Queue

import pandas as pd
import streamlit as st
import altair as alt

from config.constants import CATEGORIES
from config.settings import CATALOG_VERSION, PRICE_LABEL, VERSION, model_settings, provider_name
from services import database, hardware_service, rag_service
from services.advisor import answer
from services.export_service import export_xlsx
from services.requirements import RESOLUTIONS, WORKLOADS
from rag.build_kb_index import load_chunks

st.set_page_config(page_title='AI 装机顾问 V2.0', page_icon='🖥️', layout='wide', initial_sidebar_state='auto')
st.markdown('''<style>
    .block-container {max-width: 1500px; padding-top: 1.5rem; padding-bottom: 3rem;}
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
    st.markdown('<div class="brand">▣ &nbsp;AI 装机顾问</div><div class="brand-sub">V2.0 · LangChain 智能装机工作台</div>', unsafe_allow_html=True)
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

st.markdown('''<div class="hero"><div class="eyebrow">PC BUILD ADVISOR · V2.0</div>
<h1>智能装机，精确分配每一份预算。</h1><p>需求画像 · 多目标推荐 · 语义知识检索 · Excel 配置报告</p></div>''', unsafe_allow_html=True)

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
               'recommend_builds': '优化多套配置', 'calculate_price': '复核预算与价格',
               'check_compatibility': '执行兼容性检测', 'compare_builds': '对比历史与当前方案',
               'export_build': '生成配置清单'}


def show_sources(sources):
    if not sources:
        return
    st.caption('实际检索方式：' + sources[0].get('embedding', '向量检索') + ' + 关键词融合' + ('（语义接口不可用，已降级）' if sources[0].get('fallback') else ''))
    for doc in sources:
        st.markdown(f"**[{doc.get('citation', '参考')}] {doc['source']} · {doc.get('section', '')}**")
        st.caption(f"向量排名：{doc.get('vector_rank') or '—'} · 关键词排名：{doc.get('keyword_rank') or '—'} · 融合排序分 {doc.get('fusion_score', '—')}")
        st.write(doc['content'])


def run_with_progress(session, question, mode):
    events = Queue()
    current = {}
    with st.status('正在执行装机工作流…', expanded=True) as status:
        display = st.empty()
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(answer, session, question, mode, events.put)
            while not future.done() or not events.empty():
                try:
                    event = events.get(timeout=.15)
                except Empty:
                    continue
                current[event['id']] = event
                lines = []
                for item in current.values():
                    marker = '✓' if item['status'] == '成功' else '✗' if item['status'] == '失败' else '⏳'
                    duration = f" · {item['ms']} ms" if 'ms' in item else ''
                    lines.append(f"{marker} **{TOOL_LABELS.get(item['name'], item['name'])}** · {item['origin']}{duration}")
                display.markdown('\n\n'.join(lines))
            text, trace, actual_mode = future.result()
        status.update(label=f'{actual_mode} · {sum(e["status"] == "成功" for e in trace)}/{len(trace)} 个工具成功', state='complete', expanded=False)
    return text, trace, actual_mode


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
    if plan['compatibility']['status'] == '基础规则通过':
        st.success('✓ 基础兼容性规则通过')
    else:
        st.error(plan['compatibility']['status'])
    frame = pd.DataFrame([{'配件': r['category'], '型号': r['name'], '新购/元': r['cost'],
                           '状态': '已有' if r['owned'] else '新购'} for r in pricing['items']])
    st.dataframe(frame, hide_index=True, width='stretch', height=320,
                 column_config={'新购/元': st.column_config.NumberColumn(format='¥%d')})
    metrics = plan.get('metrics', {})
    if metrics:
        score_cols = st.columns(3)
        for column, key, label in zip(score_cols, ('gaming', 'creator', 'upgrade'), ('游戏指数', '创作指数', '升级指数')):
            column.markdown(f'**{label} · {metrics[key]:.1f}**')
            column.progress(metrics[key] / 100)
        st.caption('课堂相对指数（0–100），用于比较配置的性能取舍。')
    for warning in plan.get('warnings', []):
        st.warning(warning)
    with st.expander('兼容性检测明细'):
        for row in plan['compatibility']['checks']:
            st.write(('✅ ' if row['status'] == '通过' else '❌ ') + f"**{row['rule']}** — {row['detail']}")
        st.caption(plan['compatibility']['note'])
    export_cols = st.columns(2)
    export_cols[0].download_button('↓ 下载 Excel', export_xlsx(data, plan['strategy']),
                                  file_name=f"装机配置-{plan['strategy']}-{build_id}.xlsx",
                                  mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                                  key=f'xlsx-{build_id}-{plan["strategy"]}', width='stretch', type='primary', on_click='ignore')
    export_cols[1].download_button('↓ CSV', hardware_service.export_csv(plan),
                                  file_name=f"装机配置-{plan['strategy']}-{build_id}.csv", mime='text/csv',
                                  key=f'download-{build_id}-{plan["strategy"]}', width='stretch', on_click='ignore')


chat_tab, compare_tab, knowledge_tab, catalog_tab, history_tab = st.tabs(['装机工作台', '方案对比', 'RAG 知识库', '硬件目录', '方案历史'])
with chat_tab:
    left, right = st.columns([1.08, 1], gap='large')
    with left:
        st.markdown('<div class="section">装机咨询</div>', unsafe_allow_html=True)
        st.caption('说出预算、用途或已有的硬件，也可以直接检查一套配置。')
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
        if pending or question:
            run_with_progress(session_id, pending or question, mode)
            st.rerun()
    with right:
        st.markdown('<div class="section">配置方案</div>', unsafe_allow_html=True)
        st.caption(PRICE_LABEL)
        if latest and not plans:
            st.warning(latest['data']['message'])
        elif plans:
            if latest['data']['budget'] != profile['budget'] or sorted(latest['data']['owned_ids']) != sorted(profile['owned_ids']) or latest['data'].get('demand') != profile['demand']:
                st.info('用户画像已更新，当前展示上一次保存的方案。可在聊天中要求重新推荐。')
            stats = latest['data'].get('search_stats', {})
            if stats:
                st.caption(f"优化搜索：{stats['compatible_candidates']:,} 个兼容候选（含 Pareto 支撑组合），{stats['affordable_candidates']:,} 个预算内候选")
            st.download_button('↓ 下载全部方案 Excel 工作簿', export_xlsx(latest['data']), file_name=f"全部配置-{latest['id']}.xlsx",
                               mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', type='primary', width='stretch', on_click='ignore')
            tabs = st.tabs([p['title'] for p in plans])
            for tab, plan in zip(tabs, plans):
                with tab:
                    plan_view(plan, latest['id'], latest['data'])
        else:
            with st.container(border=True):
                st.markdown('#### 等待生成第一套配置')
                st.write('输入预算和主要用途后，系统将查询硬件目录并生成最多三套通过基础兼容性检查的配置。')
                st.caption('生成后可查看逐项价格、目标评分与检查报告，并下载 Excel。')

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

with knowledge_tab:
    st.markdown('### 硬件知识库与混合检索')
    chunks = load_chunks()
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
    selected_source = st.selectbox('浏览原始知识文档', sources)
    for chunk in chunks:
        if chunk.metadata['source'] == selected_source:
            st.markdown(f"**{chunk.metadata['section']} [{chunk.metadata['citation']}]**")
            st.write(chunk.page_content)

with catalog_tab:
    st.markdown('### 硬件参考目录')
    st.caption(CATALOG_VERSION + ' · ' + PRICE_LABEL + '。同型号不同 SKU 的尺寸、供电与价格可能变化。')
    c1, c2 = st.columns([1, 2])
    category = c1.selectbox('配件类型', [''] + list(CATEGORIES), format_func=lambda c: CATEGORIES.get(c, '全部类型'))
    keyword = c2.text_input('搜索型号或 ID', placeholder='RTX 4060、B650、C04…')
    max_price = st.slider('参考价格上限（元）', 100, 5000, 5000, 100)
    parts = hardware_service.search_hardware(keyword, category, max_price)
    frame = pd.DataFrame([{'ID': p['id'], '分类': CATEGORIES[p['category']], '型号': p['name'], '参考价/元': p['price'],
                           '插槽': p['socket'], '内存': p['memory'], '功耗/容量 W': p['watts'] or None, '说明': p['notes']} for p in parts])
    st.dataframe(frame, hide_index=True, width='stretch')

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
                for plan in data['plans']:
                    st.write(f"**{plan['title']}** 　¥{plan['pricing']['total']:,}　 ·　 {plan['compatibility']['status']}")
                    st.download_button('下载 ' + plan['title'], hardware_service.export_csv(plan),
                                       file_name=f"装机配置-{build['id']}-{plan['strategy']}.csv", mime='text/csv',
                                       key=f'history-{build["id"]}-{plan["strategy"]}')

