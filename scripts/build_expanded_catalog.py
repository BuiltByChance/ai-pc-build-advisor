"""Build the sourced expansion from OpenDB and the existing Pricify snapshot."""
import argparse
import collections
import csv
import hashlib
import json
import math
import re
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data' / 'real_catalog'
OPENDb_COMMIT = 'c179cc38e279fef02162d75b94bd9630fc7e5cb0'
OPENDb_URL = 'https://github.com/buildcores/buildcores-open-db/blob/' + OPENDb_COMMIT + '/open-db/'
CATEGORIES = {'CPU':'cpu','GPU':'gpu','Motherboard':'motherboard','RAM':'ram','Storage':'ssd','PSU':'psu','PCCase':'case','CPUCooler':'cooler'}
PREFIX = dict(zip(('cpu','motherboard','gpu','ram','ssd','psu','case','cooler'), 'CMGRSPKH'))
SOCKETS = {'AM4','AM5','LGA1700','LGA1851'}
FORMS = {'ATX':'ATX', 'Micro ATX':'mATX','Mini-ITX':'ITX'}


def normalized(value):
    return re.sub(r'[^a-z0-9]', '', str(value or '').lower())


def barcode(value):
    return re.sub(r'[^0-9]', '', str(value or '')).lstrip('0')


def cpu_key(name):
    text = name.lower()
    match = re.search(r'ryzen\s*[3579]\s*\d{4,5}[a-z0-9]*|(?:core\s*)?i[3579][\s-]*\d{4,5}[a-z0-9]*|core\s*ultra\s*[3579]\s*\d{3}[a-z0-9]*', text)
    return normalized(match.group()) if match else None


def gpu_key(name):
    text = name.lower()
    match = re.search(r'(?:rtx|gtx|rx)\s*\d{3,4}(?:\s*(?:ti\s*super|xtx|xt|super|ti|gre))?|arc\s*[ab]\d{3}', text)
    return normalized(match.group()) if match else None


def load_opendb(path):
    if path.is_file():
        return json.loads(path.read_text(encoding='utf8'))
    commit = subprocess.check_output(['git','-C',str(path),'rev-parse','HEAD'], text=True).strip()
    if commit != OPENDb_COMMIT:
        raise ValueError('OpenDB checkout differs from the documented snapshot')
    docs = collections.defaultdict(list)
    with subprocess.Popen(['git','-C',str(path),'archive','--format=tar','HEAD',*[f'open-db/{cat}' for cat in CATEGORIES]],stdout=subprocess.PIPE) as process:
        with tarfile.open(fileobj=process.stdout,mode='r|') as archive:
            for member in archive:
                if member.isfile() and member.name.endswith('.json'):
                    docs[CATEGORIES[member.name.split('/')[1]]].append(json.load(archive.extractfile(member)))
        if process.wait(): raise RuntimeError('OpenDB archive failed')
    return docs


def load_benchmark(path, kind):
    rows = json.loads(path.read_text(encoding='utf8'))['rows']
    groups = collections.defaultdict(list)
    for name,median,samples in rows:
        if samples < 3 or median <= 0 or any(word in name.lower() for word in ('laptop','mobile','notebook','engineering sample')):
            continue
        key = cpu_key(name) if kind=='cpu' else gpu_key(name)
        if key: groups[key].append((name,median,samples))
    results = {}
    for key,values in groups.items():
        # Prefer the device listing with the most actual submissions; do not average incomparable names.
        name,score,count=max(values,key=lambda row:row[2])
        query='CPU' if kind=='cpu' else 'OPTIX&compute_type=CUDA&compute_type=HIP&compute_type=ONEAPI'
        results[key]={'suite':'Blender Open Data 4.5.0','device':name,'median_score':round(score,2),'samples':count,
                      'source_url':f'https://opendata.blender.org/benchmarks/query/?compute_type={query}&group_by=device_name&blender_version=4.5.0'}
    return results


def load_games(path):
    if not path: return {}
    results=collections.defaultdict(list)
    for row in json.loads(path.read_text(encoding='utf8'))['records']:
        if row.get('form_factor')!='Desktop' or row.get('benchmark_type')!='game' or row.get('frame_generation'):
            continue
        key=gpu_key(row.get('gpu_name',''))
        fps=(row.get('metrics') or {}).get('avg_fps')
        if not key or not fps: continue
        results[key].append({'device':row['gpu_name'],'game':row['game'],'resolution':row['resolution'],'preset':row['graphics_preset'],
                             'upscaling':row['upscaling'],'avg_fps':fps,'p1_low':row['metrics'].get('p1_low'),'test_cpu':row['cpu'],
                             'date':row['date'],'source_url':'https://opengpubenchmarks.com/api/v1/official.json'})
    # Retain a small, reproducible evidence sample. Never aggregate disparate settings into a game score.
    return {key:sorted(rows,key=lambda r:(r['upscaling']!='Native',r['resolution'],r['preset'],r['date']))[:6] for key,rows in results.items()}


def read_csv(path):
    with path.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))


def score(value): return max(1,min(100,round(value)))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--opendb',type=Path,required=True);parser.add_argument('--blender-cpu',type=Path,required=True);parser.add_argument('--blender-gpu',type=Path,required=True)
    parser.add_argument('--game-data',type=Path); parser.add_argument('--output',type=Path,default=DATA/'expanded_catalog.json')
    args=parser.parse_args();docs=load_opendb(args.opendb)
    benchmarks={'cpu':load_benchmark(args.blender_cpu,'cpu'),'gpu':load_benchmark(args.blender_gpu,'gpu')}; games=load_games(args.game_data)
    legacy=read_csv(ROOT/'data'/'hardware.csv'); supplemental=read_csv(DATA/'active_import.csv')
    sourced_legacy={r['id'] for r in supplemental if not r['category']}
    old={r['id']:r for r in legacy if r['id'] in sourced_legacy}
    old.update({r['id']:r for r in supplemental if r['category']})
    old_cpu={cpu_key(r['name']):r for r in old.values() if r['category']=='cpu' and cpu_key(r['name'])}; old_gpu={gpu_key(r['name']):r for r in old.values() if r['category']=='gpu' and gpu_key(r['name'])}
    existing_names={normalized(r['name']) for r in old.values()}; existing_price_urls={r['price_source_url'] for r in read_csv(DATA/'active_provenance.csv')}
    benchmark_updates={}
    for code,r in old.items():
        cat=r['category']; key=(cpu_key(r['name']) if cat=='cpu' else gpu_key(r['name']))
        if cat in benchmarks and key in benchmarks[cat]:
            benchmark_updates[code]={'benchmark':benchmarks[cat][key], 'game_measurements':games.get(key,[]) if cat=='gpu' else [],'score_basis':'旧版课堂相对指数；附真实 Blender 跑分供核验'}
        if cat=='cpu' and key:
            exact=[d for d in docs['cpu'] if cpu_key(d['metadata']['name'])==key and
                   normalized(d['metadata']['name'])==normalized(r['name'])]
            if exact:
                d=exact[0]; spec=d['specifications']; tdp=spec.get('tdp'); ppt=spec.get('ppt') or None
                if tdp and spec.get('memory',{}).get('types'):
                    details=benchmark_updates.setdefault(code,{})
                    details.update(specification_url=OPENDb_URL+'CPU/'+d['opendb_id']+'.json',
                                   memory_types=spec['memory']['types'],cores=d['cores']['total'],threads=d['cores']['threads'],
                                   tdp_w=tdp,ppt_w=ppt,watts=max(tdp,ppt or round(tdp*(1.35 if 'AMD' in r['name'] else 1.6))),
                                   power_basis='OpenDB PPT' if ppt else 'TDP 保守估算')
    index=collections.defaultdict(set); items={}
    for cat,rows in docs.items():
        for d in rows:
            uid=d['opendb_id'];items[uid]=(cat,d)
            for identity in (d.get('identifiers') or {}).get('identifiers',[]):
                value=identity['value'];kind=identity['type']
                if kind in ('upc','ean','gtin') and len(barcode(value))>=10:index[cat,'barcode',barcode(value)].add(uid)
                if kind=='mpn' and len(normalized(value))>=4:index[cat,'mpn',normalized(value)].add(uid)
    matches=collections.defaultdict(list)
    for p in read_csv(DATA/'market_latest.csv'):
        cat=p['category']
        if cat not in docs or not p['price_usd'] or not p['price_cny_ref']:continue
        a=index[cat,'barcode',barcode(p['upc'])] if p['upc'] else set();b=index[cat,'mpn',normalized(p['part_number'])] if p['part_number'] else set()
        hits=a&b if a and b else a or b
        if len(hits)==1:matches[next(iter(hits))].append(p)
    admitted=[]; rejected=collections.Counter(); seen_cpu=set(old_cpu); seen_ids=set(old); seen_sku=set(); counts=collections.Counter()
    for uid,prices in sorted(matches.items(),key=lambda item:(items[item[0]][0],item[0])):
        cat,d=items[uid];meta=d['metadata']; name=meta['name']; price=min(prices,key=lambda r:(-int(r['observed_on'].replace('-','')),float(r['price_usd'])))
        if normalized(name) in existing_names or price['source_url'] in existing_price_urls:continue
        identity=(cat,barcode(price['upc']) or normalized(price['part_number']) or uid)
        if identity in seen_sku:continue
        details={'opendb_id':uid,'manufacturer':meta.get('manufacturer'),'part_number':price['part_number'],'upc':price['upc'],
                 'specification_url':OPENDb_URL+next(k for k,v in CATEGORIES.items() if v==cat)+'/'+uid+'.json',
                 'manufacturer_url':(d.get('general_product_information') or {}).get('manufacturer_url'),
                 'price_source_url':price['source_url'],'price_usd':float(price['price_usd']),'price_currency':'USD','fx_cny':6.706,
                 'price_observed_on':price['observed_on'],'source_license':'CC BY-NC-SA 4.0 (OpenDB); CC BY 4.0 (Pricify)'}
        value={}
        try:
            if cat=='cpu':
                key=cpu_key(name); spec=d['specifications']; socket=normalized(d['socket']).upper(); bench=benchmarks['cpu'].get(key)
                if not key or key in seen_cpu or socket not in SOCKETS or not bench or not spec.get('tdp') or not spec.get('memory',{}).get('types'):raise ValueError('CPU benchmark/socket/power')
                watts=spec.get('ppt') or round(spec['tdp']*(1.35 if 'AMD' in name else 1.6)); watts=max(watts,spec['tdp'])
                if watts> (170 if socket=='LGA1851' else 250):raise ValueError('cooling capacity')
                cores=d['cores']['total']; raw=bench['median_score']; creator=score(51*(raw/149.9)**.45)
                gaming=score(58*(.65*((raw/max(1,cores))/(149.9/6))**.5+.35*(raw/149.9)**.4))
                value={'game':gaming,'creator':creator,'socket':socket,'watts':watts,'notes':'Blender 4.5 实测渲染中位数；游戏指数为课堂估算；PPT优先，缺失时采用保守功耗估算。'}
                details.update(benchmark=bench,score_basis='Blender 4.5 实测中位数归一化；游戏指数为渲染及每核代理模型',memory_types=spec['memory']['types'],cores=cores,threads=d['cores']['threads'],tdp_w=spec['tdp'],ppt_w=spec.get('ppt'),power_basis='OpenDB PPT' if spec.get('ppt') else 'TDP 保守估算',boost_ghz=(d.get('clocks',{}).get('performance') or {}).get('boost'))
            elif cat=='gpu':
                key=gpu_key(d['chipset']); bench=benchmarks['gpu'].get(key); p=d.get('power_connectors') or {}; watts=d.get('tdp') or 0;length=d.get('length') or 0
                eight=p.get('pcie_8_pin') or 0;six=p.get('pcie_6_pin') or 0;native=(p.get('pcie_12VHPWR') or 0)+(p.get('pcie_12V_2x6') or 0)
                if not key or not bench or watts<=0 or not length or (watts>75 and not (eight+six+native)) or (d.get('memory') or 0)<4:raise ValueError('GPU benchmark/power/dimensions')
                vendor=d['chipset_manufacturer'];raw=bench['median_score'];anchor={'AMD':(49,933.3),'NVIDIA':(67,3181.5),'Intel':(60,2226.4)}.get(vendor,(60,2226.4))
                gaming=int(old_gpu[key]['game']) if key in old_gpu else score(anchor[0]*(raw/anchor[1])**.35)
                creator=score(73*(raw/3181.5)**.35)
                value={'game':gaming,'creator':creator,'watts':watts,'length':math.ceil(length),'connectors':eight+six+native,'psu_minimum':max(350,50*((int((watts+150)*1.25)+49)//50)),
                       'notes':'OpenDB 具体 SKU 尺寸及供电；Blender 4.5 同芯片渲染实测；最低电源容量为保守模型值。'}
                details.update(chip_vendor=vendor,chipset=d['chipset'],vram_gb=d['memory'],gpu_6pin=six,gpu_8pin=eight,gpu_16pin=native,gpu_slots=d.get('total_slot_width'),actual_gpu_length_mm=length,benchmark=bench,game_measurements=games.get(key,[]),score_basis='Blender 4.5 同芯片中位数；游戏相对指数为同芯片课堂锚点或代理估算')
            elif cat=='motherboard':
                socket=normalized(d['socket']).upper();form=FORMS.get(d['form_factor']);mem=d['memory'];m2=sum(1 for slot in d.get('m2_slots',[]) if '2280' in str(slot.get('size')) and 'pcie' in str(slot.get('interface')).lower())
                if socket not in SOCKETS or not form or mem['ram_type'] not in ('DDR4','DDR5') or not mem.get('max') or not mem.get('slots') or not m2:raise ValueError('motherboard specs')
                chipset=d.get('chipset',''); board_limit=95 if re.search(r'A520|A620|H610|H810',chipset,re.I) else 200 if re.search(r'[XZ]\d{3}',chipset,re.I) else 155
                value={'socket':socket,'memory':mem['ram_type'],'form':form,'capacity':m2,'board_limit':board_limit,'notes':'OpenDB 插槽、内存及 M.2 2280 PCIe 数据；供电上限为按芯片组划分的保守教学模型参数。'}
                details.update(chipset=chipset,ram_max_gb=mem['max'],ram_slots=mem['slots'],board_power_basis='芯片组保守模型参数；非厂商实测')
            elif cat=='ram':
                if d['ram_type'] not in ('DDR4','DDR5') or 'SO-DIMM' in str(d['form_factor']) or 'DIMM' not in str(d['form_factor']) or d.get('ecc')!='Non-ECC' or d.get('registered')!='Unbuffered' or not d.get('capacity') or not d.get('modules',{}).get('quantity'):raise ValueError('desktop RAM specs')
                value={'memory':d['ram_type'],'capacity':d['capacity'],'notes':'OpenDB 台式机非 ECC 非缓冲内存套装。'}
                details.update(ram_modules=d['modules']['quantity'],ram_speed=d['speed'],cas_latency=d.get('cas_latency'))
            elif cat=='ssd':
                if d['storage_type']!='SSD' or not d['nvme'] or '2280' not in str(d['form_factor']) or not d['capacity']:raise ValueError('NVMe 2280 only')
                value={'capacity':d['capacity'],'notes':'OpenDB M.2 2280 NVMe SSD 参数；容量为标称 GB。'};details.update(storage_form=d['form_factor'],storage_interface=d['interface'])
            elif cat=='psu':
                c=d['connectors'];eight=c.get('pcie_6_plus_2_pin') or 0;native=(c.get('pcie_12vhpwr') or 0)+(c.get('pcie_12v_2x6') or 0)
                if d['form_factor']!='ATX' or (d['wattage'] or 0)<350 or (c.get('atx_24_pin') or 0)<1 or (c.get('eps_8_pin') or 0)<1 or not(eight+native) or not d.get('length'):raise ValueError('PSU connectors')
                value={'watts':d['wattage'],'connectors':eight+native,'notes':'OpenDB 真实额定功率和 PCIe 供电接口数量。'}
                details.update(psu_pcie_8=eight,psu_16pin=native,psu_length=d['length'],efficiency=d.get('efficiency_rating'),psu_form='ATX')
            elif cat=='case':
                forms=[FORMS[x] for x in d.get('supported_motherboard_form_factors',[]) if x in FORMS]
                if not forms or 'ATX' not in d.get('supported_power_supply_form_factors',[]) or not d.get('max_video_card_length') or not d.get('max_cpu_cooler_height') or not d.get('max_psu_length') or not d.get('expansion_slots'):raise ValueError('case clearances')
                value={'form':'|'.join(forms),'length':math.floor(d['max_video_card_length']),'height':math.floor(d['max_cpu_cooler_height']),'notes':'OpenDB 主板支持型号、显卡限长、散热器限高和电源尺寸。'}
                details.update(case_psu_max=d['max_psu_length'],case_slots=d['expansion_slots'],actual_gpu_clearance_mm=d['max_video_card_length'],actual_cooler_clearance_mm=d['max_cpu_cooler_height'])
            else:raise ValueError('no dated cooler price')
            code=PREFIX[cat]+'X'+uid.replace('-','').upper()[:12]
            if code in seen_ids or len(name)>120:raise ValueError('duplicate or long name')
            row={'id':code,'category':cat,'name':name,'price':int(price['price_cny_ref']),
                 'source':f"Pricify 美国市场 {price['site']} / {price['product_id']} · US${price['price_usd']} × 6.706",'observed_on':price['observed_on'],**value,'details':details}
            admitted.append(row);counts[cat]+=1;seen_ids.add(code);seen_sku.add(identity);existing_names.add(normalized(name))
            if cat=='cpu':seen_cpu.add(key)
        except (ValueError,KeyError,TypeError,ZeroDivisionError) as exc:rejected[(cat,str(exc))]+=1
    # Exact manufacturer listings; listed prices were marked sold out at observation.
    for code, name, sku, usd, watts, height, slug in (
        ('HREAL04', 'Thermaltake UX400 ARGB Sync', 'CL-P142-AL12SW-A', 24.99, 240, 152, 'ux400-argb-sync-cpu-cooler-cl-p142-al12sw-a'),
        ('HREAL05', 'Thermaltake UX200 SE ARGB', 'CL-P105-AL12SW-A', 29.99, 170, 157, 'ux200-se-argb-lighting-cpu-cooler-cl-p105-al12sw-a'),
        ('HREAL06', 'Thermaltake ASTRIA 400 ARGB White', 'CL-P138-CA12SW-A', 44.99, 230, 160, 'astria-400-argb-lighting-cpu-cooler-white-cl-p138-ca12sw-a'),
    ):
        url='https://thermaltakeusa.com/products/'+slug
        admitted.append({'id':code,'category':'cooler','name':name,'price':round(usd*6.706),
                         'source':f'Thermaltake USA 官网缺货标价 US${usd} × 6.706','observed_on':'2026-12-25',
                         'socket':'AM4|AM5|LGA1700|LGA1851','watts':watts,'height':height,
                         'notes':'厂商标称散热功率；限高向上取整；美国官网标价显示缺货。',
                         'details':{'manufacturer':'Thermaltake','part_number':sku,'price_usd':usd,'price_currency':'USD',
                                    'fx_cny':6.706,'price_source_url':url,'specification_url':url,'price_observed_on':'2026-12-25'}})
        counts['cooler']+=1
    # The current weekly feed has no priced RTX 4060; retain one identifiable SKU
    # using its observed individual retail listing for existing-hardware consultations.
    bench=benchmarks['gpu'].get('rtx4060')
    if bench:
        raw=bench['median_score']; usd=899.00
        admitted.append({'id':'GREAL4060V2','name':'ASUS Dual GeForce RTX 4060 V2 OC Edition 8GB GDDR6',
                         'category':'gpu','price':round(usd*6.706), 'source':'Newegg 第三方新卡列价 US$899 × 6.706',
                         'observed_on':'2026-12-25','game':score(67*(raw/3181.5)**.35),'creator':score(73*(raw/3181.5)**.35),
                         'watts':115,'length':203,'connectors':1,'psu_minimum':550,'capacity':8,
                         'notes':'旧型号第三方单品列价偏高；NVIDIA 芯片参考 TGP 115W，ASUS 标称 550W 电源建议。',
                         'details':{'manufacturer':'ASUS','part_number':'DUAL-RTX4060-O8G-V2','chip_vendor':'NVIDIA','chipset':'GeForce RTX 4060',
                                    'vram_gb':8,'gpu_6pin':0,'gpu_8pin':1,'gpu_16pin':0,'gpu_slots':2,'actual_gpu_length_mm':202.2,
                                    'benchmark':bench,'game_measurements':games.get('rtx4060',[]),'score_basis':'Blender 4.5 同芯片中位数；游戏指数为代理估算',
                                    'price_usd':usd,'price_currency':'USD','fx_cny':6.706,'price_observed_on':'2026-12-25',
                                    'specification_url':'https://www.asus.com/sg/motherboards-components/graphics-cards/dual/dual-rtx4060-o8g-v2/techspec/',
                                    'power_source_url':'https://gcp-cdnx.nvidia.com/en-us/geforce/graphics-cards/40-series/rtx-4060-4060ti/',
                                    'price_source_url':'https://www.newegg.com/asus-dual-rtx4060-o8g-v2-geforce-rtx-4060-8gb-graphics-card-double-fans/p/N82E16814126725'}})
        counts['gpu']+=1
    manifest={'source_commit':OPENDb_COMMIT,'benchmark_version':'Blender 4.5.0','price_snapshot':'Pricify 2026-W51','new_counts':dict(counts),'legacy_benchmark_count':sum('benchmark' in x for x in benchmark_updates.values()),'parts':admitted,'legacy_benchmarks':benchmark_updates}
    args.output.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    print('Imported actual products:',len(admitted),dict(counts),'legacy benchmark records:',len(benchmark_updates));print('Rejected:',rejected.most_common(12))


if __name__=='__main__':main()
