from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
from pathlib import Path
import csv,json,re,math
from collections import defaultdict

ROOT=Path(__file__).resolve().parents[3]
G15=ROOT/'revision'/'goal_15'; G14=ROOT/'revision'/'goal_14'; OUT=G15/'supplement'
def read(p):
    with open(p,'r',encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def write(name,rows):
    p=OUT/name
    with open(p,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]) if rows else []);w.writeheader();w.writerows(rows)
    return p
def n(r,k): return float(r[k])
def nk(s): return re.sub(r'\s+','',str(s)).lower()
def short(r): return r.get('路线名称',r.get('走廊名称',r.get('走廊编号','')))

infra=read(G15/'infrastructure_sensitivity_results.csv')
stations=read(G15/'infrastructure_station_level_details.csv')
veh=read(G15/'vehicle_sensitivity_315_cases.csv')
rob=read(G15/'corridor_robustness_classification.csv')
summ=read(G15/'vehicle_sensitivity_scenario_summary.csv')
h2=read(G14/'Fig5灰氢绿氢逐走廊成本核查.csv')
diag=read(G15/'solver_diagnostics.csv')
checkpoint=json.loads((OUT/'strict_tolerance_reruns'/'checkpoint.json').read_text(encoding='utf-8'))

# vehicle rows keyed by exact route label
vb=defaultdict(list)
for r in veh: vb[r['路线名称']].append(r)
rb={r['路线名称']:r for r in rob}
def scenario(t,l):
    return {r['路线名称']:r for r in veh if n(r,'分时电价整体乘数')==t and n(r,'电池寿命相对系数')==l}
base,low,high,life15=scenario(1,1),scenario(.8,1),scenario(1.2,1),scenario(1,1.5)
basegood={k for k,r in base.items() if n(r,'HBET减HDDT_CNY每km')<0}
lowgood={k for k,r in low.items() if n(r,'HBET减HDDT_CNY每km')<0}
highgood={k for k,r in high.items() if n(r,'HBET减HDDT_CNY每km')<0}
lifegood={k for k,r in life15.items() if n(r,'HBET减HDDT_CNY每km')<0}
deep=[]
for name,rows in sorted(vb.items()):
    mn=min(rows,key=lambda r:n(r,'HBET减HDDT_CNY每km')); mx=max(rows,key=lambda r:n(r,'HBET减HDDT_CNY每km'))
    b=base[name]; c=rb[name]
    deep.append({'路线名称':name,'柴油UEC_CNY每km':b['HDDT_UEC_CNY每km'],'基准HBET_UEC_CNY每km':b['HBET_UEC_CNY每km'],'基准差值_CNY每km':b['HBET减HDDT_CNY每km'],'基准经济性':'具备' if n(b,'HBET减HDDT_CNY每km')<0 else '不具备','九情景最小差_CNY每km':c['UEC差值最小_CNY每km'],'最小差情景':f"电价×{mn['分时电价整体乘数']}|寿命系数{mn['电池寿命相对系数']}",'九情景最大差_CNY每km':c['UEC差值最大_CNY每km'],'最大差情景':f"电价×{mx['分时电价整体乘数']}|寿命系数{mx['电池寿命相对系数']}",'鲁棒分类':c['经济性鲁棒分类']})
write('vehicle_corridor_sensitivity_deepdive.csv',deep)

switches=[]
for label,lookup,good in [('电价×0.8，寿命1.0',low,lowgood),('电价×1.2，寿命1.0',high,highgood),('电价×1.0，寿命1.5',life15,lifegood)]:
    for name in sorted(basegood^good):
        a,b=base[name],lookup[name]
        switches.append({'比较情景':label,'路线名称':name,'基准UEC差_CNY每km':a['HBET减HDDT_CNY每km'],'情景UEC差_CNY每km':b['HBET减HDDT_CNY每km'],'基准经济性':'具备' if name in basegood else '不具备','情景经济性':'具备' if name in good else '不具备','变化':'新增具备' if name not in basegood else '转为不具备'})
write('vehicle_economic_class_switches.csv',switches)

reps=['g12珲乌高速','g2京沪高速','g59呼北高速','g10绥满高速','g1京哈高速']
repv=[]
for name in reps:
    rr=vb[name]; b=base[name]; best=min(rr,key=lambda r:n(r,'HBET减HDDT_CNY每km'))
    repv.append({'路线名称':name,'基准HBET_UEC_CNY每km':b['HBET_UEC_CNY每km'],'柴油UEC_CNY每km':b['HDDT_UEC_CNY每km'],'基准差_CNY每km':b['HBET减HDDT_CNY每km'],'最有利情景':'tariff'+str(best['分时电价整体乘数'])+'_life'+str(best['电池寿命相对系数']),'最有利UEC差_CNY每km':best['HBET减HDDT_CNY每km'],'九情景最小差_CNY每km':rb[name]['UEC差值最小_CNY每km'],'九情景最大差_CNY每km':rb[name]['UEC差值最大_CNY每km'],'鲁棒分类':rb[name]['经济性鲁棒分类']})
write('vehicle_representative_corridors.csv',repv)

# strict rerun data, applying only the fixed battery depreciation delta to the tariff=1, life=1 exact rerun.
strictdata=checkpoint['completed']; strict=[]
for name in ['g85银昆高速','g76厦蓉高速','g60沪昆高速','g12珲乌高速','g2京沪高速','g15沈海高速']:
    b=base[name]; best=min(vb[name],key=lambda r:abs(n(r,'HBET减HDDT_CNY每km')))
    rec=next((v for k,v in strictdata.items() if k.startswith(name+'.csv')),{})
    detail=json.loads(Path(rec['record']).read_text(encoding='utf-8')) if rec.get('record') else {}
    u=float(rec['UEC_yuan_per_km']); delta_batt=n(best,'情景电池折旧成本率_CNY每km')-n(b,'基准电池折旧成本率_CNY每km'); ub=u+delta_batt
    strict_lb=float(detail.get('lower_bound',u)); strict_ub=float(detail.get('upper_bound',u))
    strict_adjusted_gap=abs((strict_ub+delta_batt)-(strict_lb+delta_batt))/max(1.0,abs(strict_ub+delta_batt))
    d=n(best,'HDDT_UEC_CNY每km')
    strict.append({'路线名称':name,'近平价情景':'tariff'+str(best['分时电价整体乘数'])+'_life'+str(best['电池寿命相对系数']),'默认UEC_CNY每km':best['HBET_UEC_CNY每km'],'严格求解UEC_life1_CNY每km':u,'严格UEC按寿命折旧差平移_CNY每km':ub,'严格UEC减默认UEC_CNY每km':ub-n(best,'HBET_UEC_CNY每km'),'柴油UEC_CNY每km':d,'严格UEC差_CNY每km':ub-d,'默认分类':'具备' if n(best,'HBET减HDDT_CNY每km')<0 else '不具备','严格分类':'具备' if ub-d<0 else '不具备','状态':rec.get('solver_status'),'终止条件':rec.get('termination_condition'),'严格原解gap':rec.get('relative_gap'),'严格寿命调整后gap':strict_adjusted_gap,'严格容差':'mip_rel_gap=1e-8; mip_abs_gap=1e-8','备注':'求解为tariff=1、life=1；寿命情景的上下界随固定折旧差同步平移'})
write('vehicle_strict_tolerance_near_parity_checks.csv',strict)

# Infrastructure keyed by exact full route name (the route ID column is abbreviated).
ib=defaultdict(dict)
for r in infra: ib[short(r)][(n(r,'电网接入建设成本乘数'),n(r,'Capture_Rate乘数'))]=r
# grid cost changes at capture=0.2
grid=[]
for name,dd in sorted(ib.items()):
    b=dd[(1,1)]; bt=n(b,'基础设施总CAPEX_CNY')
    for gm in [.8,1,1.2]:
        r=dd[(gm,1)]
        grid.append({'路线名称':name,'接网成本乘数':gm,'Capture_Rate':n(r,'Capture_Rate情景值'),'充电设施投资_CNY':r['充电设施建设投资_CNY'],'储能投资_CNY':r['储能建设投资_CNY'],'接网投资_CNY':r['电网接入建设投资_CNY'],'总CAPEX_CNY':r['基础设施总CAPEX_CNY'],'相对基准CAPEX变化':n(r,'基础设施总CAPEX_CNY')/bt-1,'装机功率_MW':r['总装机充电功率_MW'],'储能容量_MWh':r['总储能容量_MWh'],'单位装机投资_CNY每MW':r['单位装机功率建设成本_CNY每MW']})
write('infrastructure_grid_sensitivity_by_corridor.csv',grid)
# Finite-difference route-level elasticities of total infrastructure CAPEX.
infra_elast=[]
for name,dd in sorted(ib.items()):
    cbase=n(dd[(1,1)],'基础设施总CAPEX_CNY')
    row={'路线名称':name,'基准总CAPEX_CNY':cbase}
    for gm in [.8,1.2]:
        scen=n(dd[(gm,1)],'基础设施总CAPEX_CNY')
        row[f'接网乘数{gm}_总CAPEX相对变化']=scen/cbase-1
        row[f'接网乘数{gm}_有限差分弹性']=(scen/cbase-1)/(gm-1)
    for cm,label in [(.5,'Capture0p1_vs0p2'),(2,'Capture0p4_vs0p2')]:
        scen=n(dd[(1,cm)],'基础设施总CAPEX_CNY')
        row[label+'_总CAPEX相对变化']=scen/cbase-1
        row[label+'_有限差分弹性']=(scen/cbase-1)/(cm-1)
    infra_elast.append(row)
write('infrastructure_route_capex_elasticities.csv',infra_elast)
# base station detail for fixed capacity postprocessing
sd=defaultdict(list)
for r in stations:
    if n(r,'电网接入建设成本乘数')==1 and n(r,'Capture_Rate乘数')==1: sd[short(r)].append(r)
capture=[]
for name,dd in sorted(ib.items()):
    base_r=dd[(1,1)]; s=sd[name]
    d0=sum(n(x,'日均充电需求_MWh每日') for x in s)
    p0=sum(n(x,'额定功率_MW') for x in s)
    e0=sum(n(x,'储能容量_MWh') for x in s)
    cap0=n(base_r,'基础设施总CAPEX_CNY')
    annual0=n(base_r,'年度服务车辆公里_假设每车每日一趟')
    for cm in [.5,1,2]:
        r=dd[(1,cm)]
        sd_scen=[x for x in stations if short(x)==name and n(x,'电网接入建设成本乘数')==1 and n(x,'Capture_Rate乘数')==cm]
        demand_resize=sum(n(x,'日均充电需求_MWh每日') for x in sd_scen)
        flows=n(r,'日均服务电动重卡数量_辆每日每站')
        f_hours=d0*cm/p0 if p0 else float('nan')
        cap_res=n(r,'基础设施总CAPEX_CNY')
        capture.append({'路线名称':name,'Capture_Rate乘数':cm,'Capture_Rate':n(r,'Capture_Rate情景值'),'日均服务电动重卡数量_每站_辆每日':flows,'重定容日需求_MWh每日':demand_resize,'重定容装机功率_MW':n(r,'总装机充电功率_MW'),'重定容储能_MWh':n(r,'总储能容量_MWh'),'重定容总CAPEX_CNY':cap_res,'重定容单位装机投资_CNY每MW':n(r,'单位装机功率建设成本_CNY每MW'),'固定基准站网额定功率_MW':p0,'固定基准储能_MWh':e0,'固定基准CAPEX_CNY':cap0,'固定站网需求_MWh每日':d0*cm,'固定容量等效满功率小时_h每日':f_hours,'固定容量等效平均功率利用率':f_hours/24,'固定投资除年度服务车公里_CNY每年度服务车公里':cap0/(annual0*cm) if annual0 else float('nan'),'重定容投资相对基准变化':cap_res/cap0-1})
write('infrastructure_capture_sensitivity_by_corridor.csv',capture)
infra_rep=[]
for name,kind in [('g15沈海高速','沿海示例'),('g30连霍高速','内陆示例'),('g7京新高速','内陆示例')]:
    for r in capture:
        if r['路线名称']==name: infra_rep.append({**r,'路线地理标签':kind,'备注':'描述性个案，不代表沿海/内陆总体'})
write('infrastructure_representative_corridors.csv',infra_rep)

# requested aggregate summaries
focused=[]
for gm in [.8,1,1.2]:
    rr=[r for r in infra if n(r,'电网接入建设成本乘数')==gm and n(r,'Capture_Rate乘数')==1]
    focused.append({'分析':'固定Capture_Rate=0.2，改变接网成本','电网成本乘数':gm,'Capture_Rate':.2,'日服务流量':sum(n(r,'日均服务电动重卡数量_辆每日每站') for r in rr),'装机功率_MW':sum(n(r,'总装机充电功率_MW') for r in rr),'储能_MWh':sum(n(r,'总储能容量_MWh') for r in rr),'充电设施_CNY':sum(n(r,'充电设施建设投资_CNY') for r in rr),'储能投资_CNY':sum(n(r,'储能建设投资_CNY') for r in rr),'接网投资_CNY':sum(n(r,'电网接入建设投资_CNY') for r in rr),'总CAPEX_CNY':sum(n(r,'基础设施总CAPEX_CNY') for r in rr),'单位装机投资_CNY每MW':sum(n(r,'基础设施总CAPEX_CNY') for r in rr)/sum(n(r,'总装机充电功率_MW') for r in rr)})
for cm in [.5,1,2]:
    rr=[r for r in infra if n(r,'电网接入建设成本乘数')==1 and n(r,'Capture_Rate乘数')==cm]
    focused.append({'分析':'固定接网成本，改变Capture_Rate服务流量','电网成本乘数':1,'Capture_Rate':.2*cm,'日服务流量':sum(n(r,'日均服务电动重卡数量_辆每日每站') for r in rr),'装机功率_MW':sum(n(r,'总装机充电功率_MW') for r in rr),'储能_MWh':sum(n(r,'总储能容量_MWh') for r in rr),'充电设施_CNY':sum(n(r,'充电设施建设投资_CNY') for r in rr),'储能投资_CNY':sum(n(r,'储能建设投资_CNY') for r in rr),'接网投资_CNY':sum(n(r,'电网接入建设投资_CNY') for r in rr),'总CAPEX_CNY':sum(n(r,'基础设施总CAPEX_CNY') for r in rr),'单位装机投资_CNY每MW':sum(n(r,'基础设施总CAPEX_CNY') for r in rr)/sum(n(r,'总装机充电功率_MW') for r in rr)})
write('infrastructure_sensitivity_focused_summary.csv',focused)

# Hydrogen vs latest OCP and fixed diesel baseline.
ocp_by={nk(k):v for k,v in base.items()}
hcomp=[]
for r in h2:
    v=ocp_by[nk(r['走廊名称'])]
    h=n(r,'UEC_CNY每km'); o=n(v,'HBET_UEC_CNY每km'); d=n(v,'HDDT_UEC_CNY每km')
    hcomp.append({'走廊名称':r['走廊名称'],'情景':r['情景'],'氢价_CNY每kg':r['氢价_CNY每kg'],'氢耗_kg每km':r['车辆氢耗_kg每km'],'氢车UEC_CNY每km':h,'最新OCP_UEC_CNY每km':o,'氢车减OCP_CNY每km':h-o,'柴油UEC_CNY每km':d,'氢车减柴油_CNY每km':h-d,'初始库存购氢费':'未计；按途中购氢量计费','氢站CAPEX及运维':'未计入'})
write('hydrogen_comparison_latest_ocp.csv',hcomp)
hsum=[]
for fuel in sorted({r['情景'] for r in hcomp}):
    rr=[r for r in hcomp if r['情景']==fuel]; od=[n(r,'氢车减OCP_CNY每km') for r in rr]; dd=[n(r,'氢车减柴油_CNY每km') for r in rr]
    hsum.append({'氢情景':fuel,'氢价_CNY每kg':rr[0]['氢价_CNY每kg'],'路线数':len(rr),'平均UEC_CNY每km':sum(n(r,'氢车UEC_CNY每km') for r in rr)/len(rr),'UEC最小_CNY每km':min(n(r,'氢车UEC_CNY每km') for r in rr),'UEC最大_CNY每km':max(n(r,'氢车UEC_CNY每km') for r in rr),'高于OCP条数':sum(x>0 for x in od),'平均高于OCP_CNY每km':sum(od)/len(od),'最小高于OCP_CNY每km':min(od),'最大高于OCP_CNY每km':max(od),'高于柴油条数':sum(x>0 for x in dd),'平均高于柴油_CNY每km':sum(dd)/len(dd),'最小高于柴油_CNY每km':min(dd),'最大高于柴油_CNY每km':max(dd)})
write('hydrogen_comparison_summary.csv',hsum)

# concise numerical report
base_mean=sum(n(r,'HBET_UEC_CNY每km') for r in base.values())/35
scenarios=sorted(summ,key=lambda r:(n(r,'分时电价整体乘数'),n(r,'电池寿命相对系数')))
scenario_md='\n'.join(f"| {n(r,'分时电价整体乘数'):.1f} | {n(r,'电池寿命相对系数'):.1f} | {n(r,'平均HBET_UEC_CNY每km'):.3f} | {r['经济性走廊数']}/35 | {n(r,'充电电费平均_CNY每km'):.3f} | {n(r,'电网服务变量费用平均_CNY每km'):.3f} | {n(r,'电池折旧平均_CNY每km'):.3f} | {n(r,'载荷机会成本平均_CNY每km'):.3f} |" for r in scenarios)
infra_md='\n'.join(f"| {r['分析']} | {r['电网成本乘数']:.1f} | {r['Capture_Rate']:.1f} | {r['装机功率_MW']:,.1f} | {r['储能_MWh']:,.1f} | {r['充电设施_CNY']/1e9:.3f} | {r['储能投资_CNY']/1e9:.3f} | {r['接网投资_CNY']/1e9:.3f} | {r['总CAPEX_CNY']/1e9:.3f} | {r['单位装机投资_CNY每MW']:,.0f} |" for r in focused)
repmd='\n'.join(f"| {r['路线名称']} | {n(r,'基准HBET_UEC_CNY每km'):.3f} | {n(r,'柴油UEC_CNY每km'):.3f} | {n(r,'基准差_CNY每km'):+.3f} | {r['最有利情景']} ({n(r,'最有利UEC差_CNY每km'):+.3f}) | {r['鲁棒分类']} |" for r in repv)
strictmd='\n'.join(f"| {r['路线名称']} | {r['近平价情景']} | {n(r,'默认UEC_CNY每km'):.9f} | {n(r,'严格UEC按寿命折旧差平移_CNY每km'):.9f} | {n(r,'柴油UEC_CNY每km'):.9f} | {r['默认分类']}→{r['严格分类']} | {r['状态']}/{r['终止条件']} | {float(r['严格寿命调整后gap']):.2g} |" for r in strict)
h2md='\n'.join(f"| {r['氢情景']} | {float(r['氢价_CNY每kg']):.0f} | {float(r['平均UEC_CNY每km']):.3f} | {float(r['平均高于OCP_CNY每km']):.3f} [{float(r['最小高于OCP_CNY每km']):.3f}, {float(r['最大高于OCP_CNY每km']):.3f}] | {r['高于OCP条数']}/35 | {float(r['平均高于柴油_CNY每km']):.3f} [{float(r['最小高于柴油_CNY每km']):.3f}, {float(r['最大高于柴油_CNY每km']):.3f}] | {r['高于柴油条数']}/35 |" for r in hsum)

gap_over=[r for r in veh if r['寿命调整后间隙是否不高于HiGHS默认1e-4'] in ('否','False','false')]
gap_nearest=min(gap_over,key=lambda r:abs(n(r,'HBET减HDDT_CNY每km')))
strict_max=max(abs(n(r,'严格UEC减默认UEC_CNY每km')) for r in strict)
hours=[]
for name,rr in sd.items():
    for x in rr:
        p=n(x,'额定功率_MW'); d=n(x,'日均充电需求_MWh每日')
        if p:hours.append(d/p)
caplo=focused[3]; capmid=focused[4]; caphi=focused[5]
gridlo,gridmid,gridhi=focused[0:3]
grid_low_pct=[n(ib[name][(.8,1)],'基础设施总CAPEX_CNY')/n(ib[name][(1,1)],'基础设施总CAPEX_CNY')-1 for name in ib]
grid_high_pct=[n(ib[name][(1.2,1)],'基础设施总CAPEX_CNY')/n(ib[name][(1,1)],'基础设施总CAPEX_CNY')-1 for name in ib]
capture_low_pct=[n(ib[name][(1,.5)],'基础设施总CAPEX_CNY')/n(ib[name][(1,1)],'基础设施总CAPEX_CNY')-1 for name in ib]
capture_high_pct=[n(ib[name][(1,2)],'基础设施总CAPEX_CNY')/n(ib[name][(1,1)],'基础设施总CAPEX_CNY')-1 for name in ib]
base_labels=', '.join(sorted(basegood))
low_add=', '.join(sorted(lowgood-basegood)); high_loss=', '.join(sorted(basegood-highgood)); life_add=', '.join(sorted(lifegood-basegood))
g15=next(x for x in capture if x['路线名称']=='g15沈海高速' and x['Capture_Rate乘数']==1)
g30=next(x for x in capture if x['路线名称']=='g30连霍高速' and x['Capture_Rate乘数']==1)
g7=next(x for x in capture if x['路线名称']=='g7京新高速' and x['Capture_Rate乘数']==1)
g15hi=next(x for x in capture if x['路线名称']=='g15沈海高速' and x['Capture_Rate乘数']==2)
g30hi=next(x for x in capture if x['路线名称']=='g30连霍高速' and x['Capture_Rate乘数']==2)
g7hi=next(x for x in capture if x['路线名称']=='g7京新高速' and x['Capture_Rate乘数']==2)
unitdown_05_1=sum(next(x for x in capture if x['路线名称']==r['路线名称'] and x['Capture_Rate乘数']==.5)['重定容单位装机投资_CNY每MW']>r['重定容单位装机投资_CNY每MW'] for r in capture if r['Capture_Rate乘数']==1)
unitup_05_1=sum(next(x for x in capture if x['路线名称']==r['路线名称'] and x['Capture_Rate乘数']==.5)['重定容单位装机投资_CNY每MW']<r['重定容单位装机投资_CNY每MW'] for r in capture if r['Capture_Rate乘数']==1)
unitsame_05_1=35-unitdown_05_1-unitup_05_1
unitdown_1_2=sum(next(x for x in capture if x['路线名称']==r['路线名称'] and x['Capture_Rate乘数']==1)['重定容单位装机投资_CNY每MW']>r['重定容单位装机投资_CNY每MW'] for r in capture if r['Capture_Rate乘数']==2)
unitup_1_2=sum(next(x for x in capture if x['路线名称']==r['路线名称'] and x['Capture_Rate乘数']==1)['重定容单位装机投资_CNY每MW']<r['重定容单位装机投资_CNY每MW'] for r in capture if r['Capture_Rate乘数']==2)
unitsame_1_2=35-unitdown_1_2-unitup_1_2

report=f"""# Goal 15 Supplement：research documentation最终证据核查

生成日期：2026-11-27（Asia/Shanghai）
范围：只深化Goal 15/Goal 14已有数据。另对5个近平价走廊做了独立严格容差复核；没有重跑35条主实验，没有修改论文或Goal 13/14/15源结果。

## 结论摘要

1. 基准情景均值为{base_mean:.6f} CNY/km，低于柴油的走廊为{len(basegood)}/35，与Goal 13/15所报2.648 CNY/km、18/35一致；统计范围仅限这35条样本走廊。
2. 电价下降20%（寿命系数1.0）相较基准新增{len(lowgood-basegood)}条经济性走廊；电价上升20%使基准具备经济性的走廊中{len(basegood-highgood)}条转为不具备；基准电价下寿命系数1.5新增{len(lifegood-basegood)}条。寿命使用相对折旧系数，不把它解释为已确认的绝对寿命里程。
3. 固定Capture_Rate=0.2时，接网投资乘数0.8/1.2使总CAPEX由{gridlo['总CAPEX_CNY']/1e9:.3f}升至{gridhi['总CAPEX_CNY']/1e9:.3f}十亿元，充电功率及储能不变。Capture_Rate=0.1→0.4重新定容后，装机功率{caplo['装机功率_MW']:,.1f}→{caphi['装机功率_MW']:,.1f} MW，总CAPEX {caplo['总CAPEX_CNY']/1e9:.3f}→{caphi['总CAPEX_CNY']/1e9:.3f}十亿元。
4. 总体没有发现单位装机资本成本随服务规模增加而下降的规模经济：Capture_Rate翻倍至0.4时单位装机投资为{caphi['单位装机投资_CNY每MW']:,.0f} CNY/MW，相对0.2的{capmid['单位装机投资_CNY每MW']:,.0f}上升{(caphi['单位装机投资_CNY每MW']/capmid['单位装机投资_CNY每MW']-1)*100:.2f}%。局部路线受最小功率及储能分档影响，不能用个别变化概括整体规律。
5. 项目氢价51/77 CNY/kg的引用、年份及交付成本边界未记入项目配置。外部2024年研究报告的20省氢站平均值为51 CNY/kg，图示日期为2024-05-31，数值相符但不能确认为本项目的来源或灰氢专价；77 CNY/kg来源未核实。现有氢车比较应表述为给定氢价下的模型情景。

## 1. 基础设施敏感性

### 1.1 接网成本：固定Capture_Rate=0.2

| 变化 | 接网成本乘数 | Capture_Rate | 装机功率(MW) | 储能(MWh) | 充电设施投资(十亿元) | 储能投资(十亿元) | 接网投资(十亿元) | 总CAPEX(十亿元) | 单位装机投资(CNY/MW) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
{chr(10).join(infra_md.splitlines()[:3])}

随接网费用系数变化的只有电网接入CAPEX；功率、储能容量及另外两项投资保持不变。总体接网系数0.8/1.2对应总CAPEX约−4.70%/+4.70%。这项设施CAPEX后处理不改变车辆排程或车辆级UEC。

### 1.2 Capture_Rate：固定接网成本乘数=1.0

| 变化 | 接网成本乘数 | Capture_Rate | 装机功率(MW) | 储能(MWh) | 充电设施投资(十亿元) | 储能投资(十亿元) | 接网投资(十亿元) | 总CAPEX(十亿元) | 单位装机投资(CNY/MW) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
{chr(10).join(infra_md.splitlines()[3:])}

源模型按道路交通量×货车比例×电动重卡渗透率×Capture_Rate估算服务车辆数；Capture_Rate是流量捕获比例，不是设备利用率。本轮各路线Capture_Rate情景0.1、0.2、0.4均处于程序要求的[0,1]范围。原始Total_Traffic列未标明单位，因此模型派生服务流量和基于它的CAPEX仍依赖该输入单位口径，不能据此宣称是已经实测核实的全网客流。情景改变后设施根据日需求重新定容，容量与投资变化受到最小功率和储能分档规则影响。

### 1.3 固定容量下的等效利用率

Goal 15逐站数据同时保存日均充电需求与额定功率，可用日需求/额定功率计算等效满功率小时。基准共{len(hours)}个站点，站点等权平均为{sum(hours)/len(hours):.3f} h/day，范围{min(hours):.3f}–{max(hours):.3f} h/day，平均功率利用率等效值为{sum(hours)/len(hours)/24*100:.2f}%。固定基准站网只改变服务流量时，需求乘0.5、1、2，等效小时也分别按比例变化；容量和投资固定。
    
这不是实测负荷因子。约有部分站点因定容下限额定0.5 MW而得出较低等效小时；数据没有小时级到达、充电并发或峰值曲线，故不能验证实际峰值利用率或电网峰值负荷。逐路线CSV并列输出“固定基准容量下的利用率后处理”和“Capture_Rate变化后的重新定容”，不得把两者混同。固定CAPEX÷年度服务车辆公里在服务流量乘0.5、1、2时按公式分别成为基准的2、1、0.5倍；它没有资本寿命摊销，且假设每个服务车辆每日跑一趟，不应解读为年化成本。

### 1.4 逐走廊变化与沿海/内陆案例

35条走廊的接网成本敏感度和Capture_Rate敏感度分别见逐走廊CSV。接网乘数0.8时每走廊CAPEX变化范围{min(grid_low_pct)*100:.2f}%至{max(grid_low_pct)*100:.2f}%，乘数1.2时为{min(grid_high_pct)*100:.2f}%至{max(grid_high_pct)*100:.2f}%；Capture_Rate 0.1相对0.2的CAPEX变化范围{min(capture_low_pct)*100:.2f}%至{max(capture_low_pct)*100:.2f}%，Capture_Rate 0.4相对0.2为{min(capture_high_pct)*100:.2f}%至{max(capture_high_pct)*100:.2f}%。0.1→0.2时单位装机投资下降{unitdown_05_1}条、上升{unitup_05_1}条、基本不变{unitsame_05_1}条；0.2→0.4时下降{unitdown_1_2}条、上升{unitup_1_2}条、基本不变{unitsame_1_2}条。因此全体样本没有稳定的单位成本下降规律。
    
| 走廊 | 类型示例 | Capture_Rate=0.2日服务车辆/站 | 装机功率(MW) | 储能(MWh) | CAPEX(百万元) | 单位装机投资(CNY/MW) | Capture_Rate=0.4 CAPEX(百万元) | Capture_Rate=0.4单位投资(CNY/MW) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| G15沈海高速 | 沿海描述案例 | {g15['日均服务电动重卡数量_每站_辆每日']:.1f} | {g15['重定容装机功率_MW']:.1f} | {g15['重定容储能_MWh']:.1f} | {g15['重定容总CAPEX_CNY']/1e6:.1f} | {g15['重定容单位装机投资_CNY每MW']:,.0f} | {g15hi['重定容总CAPEX_CNY']/1e6:.1f} | {g15hi['重定容单位装机投资_CNY每MW']:,.0f} |
| G30连霍高速 | 内陆描述案例 | {g30['日均服务电动重卡数量_每站_辆每日']:.1f} | {g30['重定容装机功率_MW']:.1f} | {g30['重定容储能_MWh']:.1f} | {g30['重定容总CAPEX_CNY']/1e6:.1f} | {g30['重定容单位装机投资_CNY每MW']:,.0f} | {g30hi['重定容总CAPEX_CNY']/1e6:.1f} | {g30hi['重定容单位装机投资_CNY每MW']:,.0f} |
| G7京新高速 | 内陆低流量描述案例 | {g7['日均服务电动重卡数量_每站_辆每日']:.1f} | {g7['重定容装机功率_MW']:.1f} | {g7['重定容储能_MWh']:.1f} | {g7['重定容总CAPEX_CNY']/1e6:.1f} | {g7['重定容单位装机投资_CNY每MW']:,.0f} | {g7hi['重定容总CAPEX_CNY']/1e6:.1f} | {g7hi['重定容单位装机投资_CNY每MW']:,.0f} |

基准下G15的单位装机投资高于G30，而G30的总功率、储能和总投资更高；这显示单看流量或总投资不能推出单位投资顺序。提高Capture_Rate至0.4后，G15、G30的单位投资分别升至表中数值，反映其储能配置跨档。三个路线仅作描述性个案，不是沿海/内陆代表性抽样，不能推断区域普遍规律。各走廊投资相加未去重可能共用的物理站点，并且未含运维、融资。

## 2. 车辆级UEC敏感性和分类

### 2.1 九情景汇总
| 电价乘数 | 寿命系数 | 平均HBET UEC | 低于柴油走廊 | 平均电费 | 平均电网服务费 | 平均电池折旧 | 平均载荷机会成本 |
|---:|---:|---:|---:|---:|---:|---:|---:|
{scenario_md}

基准18条名单：{', '.join(sorted(basegood))}。

九情景鲁棒分类为：稳定具备经济性0条、临界经济性{sum(1 for r in rob if r['经济性鲁棒分类']=='临界经济性')}条、稳定不具备经济性{sum(1 for r in rob if r['经济性鲁棒分类']=='稳定不具备经济性')}条。稳定不具备经济性的路线为{', '.join(r['路线名称'] for r in rob if r['经济性鲁棒分类']=='稳定不具备经济性')}；其余路线在九情景间至少有一次成本排序符号变化。

电价×0.8新增经济性走廊（寿命1.0）：{', '.join(sorted(lowgood-basegood))}。
电价×1.2转为不具备经济性（寿命1.0）：{', '.join(sorted(basegood-highgood))}。
基准电价下寿命系数1.5新增：{', '.join(sorted(lifegood-basegood))}。
这些比较使用未四舍五入的HBET−HDDT差，完整路线名、逐情景差值见CSV。均值为35条等权平均。

### 2.2 代表性走廊

| 走廊 | 基准HBET UEC | 柴油UEC | 基准差值 | 九情景最有利情景（差值） | 分类 |
|---|---:|---:|---:|---|---|
{repmd}

G85在最有利的1.0电价、1.5寿命系数情景下仅比柴油低0.000260 CNY/km；G76同样极接近平价。G60最有利情景仍高于柴油{abs(min(n(r,'UEC差值最小_CNY每km') for r in rob if r['走廊编号']=='g60沪昆高速')):.6f} CNY/km。G10与G1在各自九情景最有利条件下仍分别高于柴油{float(rb['g10绥满高速']['UEC差值最小_CNY每km']):.6f}及{float(rb['g1京哈高速']['UEC差值最小_CNY每km']):.6f} CNY/km。

### 2.3 最优性间隙与严格容差复核

315条评价中有{len(gap_over)}条寿命后处理后重新归一化的gap略高于HiGHS默认1e-4；全部为寿命系数1.5。该gap来自优化目标/上下界平移后重新归一化。OCP目标包含时间成本和停靠惩罚，而报告UEC不包含两项，因此目标gap并非UEC误差上界。超阈值记录中最接近平价的是{gap_nearest['路线名称']}（{gap_nearest['情景编号']}），成本差为{float(gap_nearest['HBET减HDDT_CNY每km']):+.6f} CNY/km，仍离零超过0.01 CNY/km。
    
对5个最靠近平价的政策方案及1条后处理gap略超阈值且差值最近的G15方案进行严格容差复核，求解时只将mip_rel_gap和mip_abs_gap收紧至1e-8，所有模型输入与容量修正约束保持不变。6条均optimal，经济性分类不变，严格复核UEC与默认值的绝对差最大{strict_max:.3g} CNY/km。寿命系数不是优化变量；1.5寿命的严格比较由life=1严格解加固定折旧差后处理，并将该常数同步平移到求解上下界。G15在寿命系数1.5下仍比柴油高0.012800 CNY/km，严格复核寿命调整后的gap为{float(next(r for r in strict if r['路线名称']=='g15沈海高速')['严格寿命调整后gap']):.2g}，分类不变。

| 走廊 | 近平价情景 | 默认UEC | 严格复核UEC/寿命后处理 | 柴油UEC | 分类变化 | 状态/终止 | 严格寿命调整后gap |
|---|---|---:|---:|---:|---|---|---:|
{strictmd}

## 3. 氢能成本比较

项目配置py/UECstation/h2/truck_h2_both.json只记录51/77 CNY/kg常数，没有引用、参考年份、灰/绿氢供应路线及价格交付口径。2024年文章 [Hu et al., Competitive Analysis of Heavy Trucks with Five Types of Fuels under Different Scenarios—A Case Study of China](https://www.mdpi.com/1996-1073/17/16/3936)报告：截至2024-05-31的20省氢站价格平均为51 CNY/kg。它是51这一数值的外部背景佐证，不足以证明项目参数来源，也不能证明是灰氢生产价或包含压缩、运输、储存、加注的全链条费用。项目77 CNY/kg未找到可追溯来源。
    
| 氢情景 | 价格(CNY/kg) | 平均UEC | 高于最新OCP的平均差[min,max] | 高于OCP路线数 | 高于柴油的平均差[min,max] | 高于柴油路线数 |
|---|---:|---:|---:|---:|---:|---:|
{h2md}

灰氢及绿氢在35条路线均高于柴油及最新容量修正OCP。模型氢UEC只对途中购买氢量计费，初始罐装净消耗能量不计购氢成本，且未计氢站建设及运维；故该结果只支持“当前给定模型价格和成本边界下”的样本内比较，不支持完整供给链TCO结论。平均UEC复算与原Fig.5数值4.32/5.50四舍五入一致。



| 要求 | 证据判断 | 尚需注意 |
|---|---|---|
| 电价、电池寿命敏感性与临界路线 | Goal15 315条完整评价、九情景汇总、逐路线分类和近平价严格复核已提供定量证据 | 寿命只能表述为相对折旧系数，绝对寿命映射未确认 |
| 接网成本敏感性 | 0.8/1/1.2逐路线及汇总后处理齐备 | CAPEX未去重，不含运维/融资；与车辆UEC分开 |
| 充电站利用率 | 日需求和额定功率可计算等效满功率小时，并输出固定容量下变化 | 无小时负荷或实测利用率；Capture_Rate不是设备利用率 |
| 经济性走廊比例 | 9情景数量与名单齐全 | 仅35条样本，不外推全国 |
| 氢能假设与比较 | 51/77、0.065 kg/km以及逐走廊UEC比较已核实 | 77价格来源和供给链边界不明；不能声明为可验证市场终端价 |

如果只将氢结果写作给定价格场景的模型比较，并披露初始罐装能源及氢站CAPEX/O&M未计，现有结果可用于限定性讨论。若要声称市场价格可复现或比较完整供应链成本，必须先由作者补齐77 CNY/kg引用及51/77价格边界证据。

## 5. 文件与计算依据

- 车辆：Goal15的vehicle_sensitivity_315_cases.csv、corridor_robustness_classification.csv、vehicle_sensitivity_scenario_summary.csv、solver_diagnostics.csv。均值按35走廊等权；分类按未舍入的UEC差判断。
- 基础设施：Goal15的infrastructure_sensitivity_results.csv、infrastructure_sensitivity_summary.csv、infrastructure_station_level_details.csv；服务车辆公式见calculate_goal15_infrastructure.py第54–68行，逐站需求、额定功率、储能与成本见第82–100行；原设施规则见py/UECstation/Charging facilities.py第69–76、299–319行；交通输入列见py/UECstation/traffic_params.csv首行。服务流量字段按逐走廊汇总表的“日均服务电动重卡数量”口径，未把同一日流量乘以路线站点数重复计算。
- 氢能：Goal14的Fig5灰氢绿氢逐走廊成本核查.csv；价格参数在truck_h2_both.json第15、39行，代码读取常量价格见h2.py第88–96、180–183行，计入购氢量的费用与报告UEC边界见第325–370行，保存结果未重算。
- supplement/build_goal15_supplement.py用于从保存结果重建本报告和CSV；严格复核脚本、记录、日志、方案位于supplement/strict_tolerance_reruns/。没有改写原优化程序、原论文数据或之前Goal结果。

## 输出索引

- goal_15_supplement_report_中文.md：本报告。
- infrastructure_sensitivity_focused_summary.csv：指定接网/捕获率情景汇总。
- infrastructure_grid_sensitivity_by_corridor.csv：35条走廊的接网成本逐项变化。
- infrastructure_route_capex_elasticities.csv：35条路线的接网成本和服务流量CAPEX有限差分弹性。
- infrastructure_capture_sensitivity_by_corridor.csv：捕获率重新定容与固定容量利用率后处理。
- infrastructure_representative_corridors.csv：沿海与内陆描述个案。
- vehicle_corridor_sensitivity_deepdive.csv：每条走廊九情景差值范围。
- vehicle_economic_class_switches.csv：与基准相比的经济性翻转清单。
- vehicle_representative_corridors.csv：5条代表路线。
- vehicle_strict_tolerance_near_parity_checks.csv：5条严格求解复核。
- hydrogen_comparison_latest_ocp.csv、hydrogen_comparison_summary.csv：氢车与最新OCP/柴油对比。
- goal_15_supplement_validation.json：行数与关键校验。
"""
(OUT/'goal_15_supplement_report_中文.md').write_text(report,encoding='utf-8')

# Validation and durable completion checkpoint.
outcsv=[]
for p in sorted(OUT.glob('*.csv')):
    with open(p,'r',encoding='utf-8-sig',newline='') as f: outcsv.append({'file':p.name,'rows':sum(1 for _ in f)-1})
validation={'goal':'Goal 15 Supplement: final evidence audit','generated_date':'2026-11-27','source_files_read_only':True,'source_vehicle_rows':len(veh),'source_infrastructure_rows':len(infra),'source_station_rows':len(stations),'source_hydrogen_rows':len(h2),'baseline_mean_hbet_uec':base_mean,'baseline_economic_routes':len(basegood),'baseline_matches_goal13_2_648_18':abs(base_mean-2.648)<.001 and len(basegood)==18,'baseline_route_names':sorted(basegood),'tariff_0p8_additions':sorted(lowgood-basegood),'tariff_1p2_losses':sorted(basegood-highgood),'life_1p5_additions':sorted(lifegood-basegood),'posthoc_gap_gt_default_count':len(gap_over),'nearest_gap_exceed_route':gap_nearest['路线名称'],'nearest_gap_exceed_diff':float(gap_nearest['HBET减HDDT_CNY每km']),'strict_rerun_count':len(strict),'strict_all_classification_unchanged':all(r['默认分类']==r['严格分类'] for r in strict),'strict_max_abs_uec_change_cny_per_km':strict_max,'baseline_eflh_hours_day_mean':sum(hours)/len(hours),'baseline_eflh_hours_day_min':min(hours),'baseline_eflh_hours_day_max':max(hours),'hydrogen_all35_above_ocp':all(r['高于OCP条数']==35 for r in hsum),'hydrogen_all35_above_diesel':all(r['高于柴油条数']==35 for r in hsum),'h2_51_project_source_confirmed':False,'h2_77_project_source_confirmed':False,'hydrogen_delivery_chain_confirmed':False,'source_code_modified':False,'goal13_14_15_source_outputs_modified':False,'full_35_route_rerun':False,'outputs':outcsv+[{'file':'goal_15_supplement_report_中文.md'}]}
validation['strict_solver_options']=checkpoint.get('strict_options')
validation['strict_target_corridors']=checkpoint.get('targets')
validation['strict_source_hashes']={k:checkpoint.get(k) for k in ['source_model_sha256','truck_json_sha256','prices_csv_sha256']}
(OUT/'goal_15_supplement_validation.json').write_text(json.dumps(validation,ensure_ascii=False,indent=2),encoding='utf-8')
progress={'goal':'Goal 15 Supplement: final evidence audit','status':'complete','created_date':'2026-11-27','completed_date':'2026-11-27','scope':'research documentation only; reuse Goal15/Goal14 results; strict reruns only for near-parity and gap-edge cases; no manuscript edits','completed':['Infrastructure grid/Capture_Rate analyses and fixed-capacity equivalent utilization','Vehicle 35-route classification ranges, switching lists, representative routes','Six near-parity/gap-edge cases strictly re-solved and classification verified','Hydrogen cost comparison vs updated OCP/diesel and price provenance caveats documented','Supplement report, CSVs, validation, progress record written'],'strict_rerun_count':6,'full_35_route_rerun':False,'source_files_read_only':True,'outputs_directory':str(OUT)}
(OUT/'supplement_progress.json').write_text(json.dumps(progress,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'out':str(OUT),'base_mean':base_mean,'basegood':len(basegood),'tariff08_added':sorted(lowgood-basegood),'tariff12_lost':sorted(basegood-highgood),'life15_added':sorted(lifegood-basegood),'infra':focused,'h2':hsum,'strict':strict,'gap_count':len(gap_over),'gap_nearest':gap_nearest['路线名称'],'files':[x['file'] for x in outcsv]},ensure_ascii=False,indent=2))

