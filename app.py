"""Streamlit 网页入口。数据由 SQLite 和 LangChain Agent 统一提供。"""
import json

import pandas as pd
import streamlit as st

from config.constants import CATEGORIES
from config.settings import PRICE_LABEL, model_settings, provider_name
from services import database, hardware_service
from services.advisor import answer

st.set_page_config(page_title='AI 装机顾问', page_icon='🖥️', layout='wide', initial_sidebar_state='auto')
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
           padding:22px 27px;margin-bottom:20px;box-shadow:0 10px 24px #203C7920;}
    .hero h1 {font-size:2rem;margin:0 0 6px;color:#fff;letter-spacing:-.04em;}
    .hero p {color:#D5E2FF;font-size:.95rem;margin:0;}
    .eyebrow {font-size:.7rem;letter-spacing:.16em;color:#B9D0FF;font-weight:700;margin-bottom:.5rem;}
    [data-testid="stMetric"] {background:#fff;border:1px solid #E2E8F4;border-radius:13px;padding:13px 16px;}
    [data-testid="stMetricLabel"] {color:#556780;}
    [data-testid="stMetricValue"] {font-weight:700;letter-spacing:-.035em;}
    [data-testid="stVerticalBlockBorderWrapper"] {border-radius:14px!important;}
    [data-testid="stChatMessage"] {border-radius:12px;background:#fff;padding:12px;}
    .section {font-size:1.2rem;font-weight:700;color:#152845;margin-bottom:.4rem;}
    .muted {font-size:.83rem;color:#65748A;line-height:1.5;}
    .price {font-size:2rem;font-weight:800;color:#183D92;letter-spacing:-.035em;}
    .tiny {font-size:.72rem;font-weight:700;color:#637BA3;letter-spacing:.08em;}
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
    st.markdown('<div class="brand">▣ &nbsp;AI 装机顾问</div><div class="brand-sub">基于 LangChain 的硬件推荐系统</div>', unsafe_allow_html=True)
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
        st.caption(f'模型连接：{provider_name()}' if ready else '未检测到模型配置，请配置 .env。')
    else:
        st.caption('规则理解需求，实际调用 RAG、SQLite 和业务工具。')
    st.divider()
    st.markdown('### 持久化记忆')
    profile = database.get_profile(session_id)
    budget_label = f"¥{profile['budget']:,}" if profile['budget'] else '待确认'
    st.markdown(f'**预算** 　{budget_label}')
    st.caption(profile['usage'] or '用途待确认')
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
            owned_options = {p['id']: p['name'] for p in all_parts}
            new_owned = st.multiselect('已拥有配件', list(owned_options), default=profile['owned_ids'], format_func=owned_options.get)
            if st.form_submit_button('保存画像'):
                database.save_profile(session_id, {'budget': new_budget or None, 'usage': new_usage,
                                      'owned_ids': new_owned, 'remove_owned_ids': list(set(profile['owned_ids']) - set(new_owned))})
                st.rerun()
    st.divider()
    st.caption('数据保存在本机 SQLite，重新打开网页后仍可继续咨询。')

st.markdown('''<div class="hero"><div class="eyebrow">PC BUILD ADVISOR</div>
<h1>装机，从你的需求开始。</h1><p>预算分析 · 多方案推荐 · 兼容性检查 · 配置清单</p></div>''', unsafe_allow_html=True)

builds = database.build_history(session_id)
latest = builds[0] if builds else None
plans = latest['data']['plans'] if latest else []
cols = st.columns(4)
cols[0].metric('新购预算', f"¥{profile['budget']:,}" if profile['budget'] else '待确认')
cols[1].metric('已拥有配件', f"{len(profile['owned_ids'])} 件")
cols[2].metric('已保存方案', f"{sum(len(b['data']['plans']) for b in builds)} 套")
cols[3].metric('硬件目录', f'{len(all_parts)} 款')


def show_trace(trace, mode_label, key):
    if not trace:
        return
    with st.expander(f'工具调用 · {len(trace)} 次 · {mode_label}'):
        for i, event in enumerate(trace, 1):
            st.markdown(f"**{i}. `{event['name']}`**  · {event['status']} · {event['ms']} ms" + (f" · {event['origin']}" if event.get('origin') else ''))
            st.caption('输入参数')
            st.code(json.dumps(event['args'], ensure_ascii=False, indent=2), language='json')
            st.caption('实际返回结果')
            st.json(event['result'], expanded=False)


def plan_view(plan, build_id):
    pricing = plan['pricing']
    st.markdown(f'<div class="tiny">本次新购金额</div><div class="price">¥{pricing["total"]:,}</div>', unsafe_allow_html=True)
    st.caption(f"预算剩余 ¥{pricing['remaining']:,} · {plan['reason']}")
    if plan['compatibility']['status'] == '基础规则通过':
        st.success('✓ 基础兼容性规则通过')
    else:
        st.error(plan['compatibility']['status'])
    frame = pd.DataFrame([{'配件': r['category'], '型号': r['name'], '新购/元': r['cost'],
                           '状态': '已有' if r['owned'] else '新购'} for r in pricing['items']])
    st.dataframe(frame, hide_index=True, width='stretch', height=320,
                 column_config={'新购/元': st.column_config.NumberColumn(format='¥%d')})
    with st.expander('兼容性检测明细'):
        for row in plan['compatibility']['checks']:
            st.write(('✅ ' if row['status'] == '通过' else '❌ ') + f"**{row['rule']}** — {row['detail']}")
        st.caption(plan['compatibility']['note'])
    st.download_button('↓ 下载配置清单 CSV', hardware_service.export_csv(plan),
                       file_name=f"装机配置-{plan['strategy']}-{build_id}.csv", mime='text/csv',
                       key=f'download-{build_id}-{plan["strategy"]}', width='stretch')


chat_tab, catalog_tab, history_tab = st.tabs(['装机工作台', '硬件目录', '方案历史'])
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
                    '预算提高到6000元，主要打游戏。', '检查 Ryzen 5 7500F 和 B760 主板兼容吗？']
        labels = ['5000 元装机推荐', '补充已有 RTX 4060', '预算调整到 6000 元', '检查不兼容配件']
        pending = None
        for i, (label, example) in enumerate(zip(labels, examples)):
            if quick[i % 2].button(label, key=f'example-{i}', width='stretch'):
                pending = example
        with st.container(height=470, border=True):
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
            with st.spinner('正在理解需求、检索硬件并执行工具…'):
                answer(session_id, pending or question, mode)
            st.rerun()
    with right:
        st.markdown('<div class="section">配置方案</div>', unsafe_allow_html=True)
        st.caption(PRICE_LABEL)
        if latest and not plans:
            st.warning(latest['data']['message'])
        elif plans:
            if latest['data']['budget'] != profile['budget'] or sorted(latest['data']['owned_ids']) != sorted(profile['owned_ids']):
                st.info('用户画像已更新，当前展示上一次保存的方案。可在聊天中要求重新推荐。')
            tabs = st.tabs([p['title'] for p in plans])
            for tab, plan in zip(tabs, plans):
                with tab:
                    plan_view(plan, latest['id'])
        else:
            with st.container(border=True):
                st.markdown('#### 等待生成第一套配置')
                st.write('输入预算和主要用途后，系统将查询硬件目录并生成最多三套通过基础兼容性检查的配置。')
                st.caption('生成后可查看逐项价格和检查报告，并下载清单。')

with catalog_tab:
    st.markdown('### 硬件参考目录')
    st.caption(PRICE_LABEL + '。同型号不同 SKU 的尺寸、供电与价格可能变化。')
    c1, c2 = st.columns([1, 2])
    category = c1.selectbox('配件类型', [''] + list(CATEGORIES), format_func=lambda c: CATEGORIES.get(c, '全部类型'))
    keyword = c2.text_input('搜索型号或 ID', placeholder='RTX 4060、B650、C04…')
    parts = hardware_service.search_hardware(keyword, category)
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
                for plan in data['plans']:
                    st.write(f"**{plan['title']}** 　¥{plan['pricing']['total']:,}　 ·　 {plan['compatibility']['status']}")
                    st.download_button('下载 ' + plan['title'], hardware_service.export_csv(plan),
                                       file_name=f"装机配置-{build['id']}-{plan['strategy']}.csv", mime='text/csv',
                                       key=f'history-{build["id"]}-{plan["strategy"]}')

