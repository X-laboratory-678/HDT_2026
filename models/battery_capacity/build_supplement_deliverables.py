from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
from pathlib import Path
import pandas as pd
import numpy as np

ROOT = Path(r"revision\goal_19")
OUT = ROOT / "supplement"
OUT.mkdir(parents=True, exist_ok=True)
CAP_CSV = ROOT / "corridor_minimum_battery_capacity.csv"
G30_CSV = ROOT / "g30_battery_capacity_comparison.csv"
DEADLINE_CSV = ROOT / "g30_common_deadline_comparison.csv"
PACK_CSV = ROOT / "commercial_pack_feasibility_35_corridors.csv"
G2G30_PACK_CSV = ROOT / "g2_g30_commercial_pack_comparison.csv"
DENSITY = 160.08  # Wh/kg, MIIT vehicle configuration NC014994
OEM_BATTERY_MASS_KG = 2676.0  # MIIT purchase-tax catalogue record for XGA4257BEVWC
DENSITY_FROM_OEM_MASS = 422.880 * 1000 / OEM_BATTERY_MASS_KG

URL_XCMG = "https://www.xcmg.com/product/pro-detail-125309.htm"
URL_MIIT_TRUCK = "https://wap.miit.gov.cn/cms_files/filemanager/1226211233/attach/202112/cab7cb1872024e4087e76d955bb9fb27.pdf"
URL_MIIT_TRAILER = "https://www.miit.gov.cn/datainfo/dljdclscqyjcpgg/xcpgs409dwdwe233/art/2026/art_bf261ab5eeda45d1878cf211b8015f1c.html"
URL_GB = "https://std.samr.gov.cn/gb/search/gbDetailed?id=tKK1Wzvk8vg%3D&mode=p"
URL_GB26 = "https://std.samr.gov.cn/gb/search/gbDetailed?id=5A13DAFA3A28AB2AE06397BE0A0ABC6B"
URL_MOT = "https://xxgk.mot.gov.cn/jigou/glj/202006/t20200623_3307801.html"

# Load only completed Goal 19 result tables. This script does not call any optimizer.
cap = pd.read_csv(CAP_CSV, encoding="utf-8-sig")
g30 = pd.read_csv(G30_CSV, encoding="utf-8-sig")
deadline = pd.read_csv(DEADLINE_CSV, encoding="utf-8-sig")
packs = pd.read_csv(PACK_CSV, encoding="utf-8-sig")
g2g30_packs = pd.read_csv(G2G30_PACK_CSV, encoding="utf-8-sig")

# Route-level findings: retain original measured/saved columns and append transparent derivations.
cap_cols = {
    "走廊编号及名称": "走廊编号及名称",
    "单程距离_km": "单程距离_km",
    "Goal13参考额定容量_kWh": "Goal13参考额定容量_kWh",
    "OCP实际正充电站点数_个": "OCP实际正充电站点数_个",
    "OCP实际正充电站点_km": "OCP实际正充电站点_km",
    "最大连续未补能距离_km": "最大连续未补能距离_km",
    "理论容量下界_kWh": "理论容量下界_kWh",
    "最低可行额定容量_kWh": "最低可行额定容量_kWh",
    "相对750kWh降幅_pct": "相对750kWh降幅_pct",
    "容量求解状态": "容量求解状态",
    "容量求解相对间隙": "容量求解相对间隙",
    "最低容量运行充电次数": "最低容量运行充电次数",
    "最低容量总电池侧充电量_kWh": "最低容量总电池侧充电量_kWh",
    "最低容量总充电时间_h": "最低容量总充电时间_h",
    "最低容量总运输时间_h": "最低容量总运输时间_h",
    "车辆级UEC_CNY_per_km": "车辆级UEC_CNY_per_km",
    "实际终端SOC_kWh": "实际终端SOC_kWh",
    "最大充电后电量_kWh": "最大充电后电量_kWh",
    "充电后容量约束通过": "充电后容量约束通过",
    "结果类别": "结果类别",
}
route = cap[list(cap_cols.values())].copy()
route.insert(0, "容量评估口径", "Goal19固定Goal13 OCP站网；允许调整站内充电量/时刻；固定模型能耗与运行约束")
for c in ["单程距离_km", "最大连续未补能距离_km", "理论容量下界_kWh", "最低可行额定容量_kWh", "相对750kWh降幅_pct", "容量求解相对间隙", "最低容量运行充电次数", "最低容量总电池侧充电量_kWh", "最低容量总充电时间_h", "最低容量总运输时间_h", "车辆级UEC_CNY_per_km", "实际终端SOC_kWh", "最大充电后电量_kWh"]:
    route[c] = pd.to_numeric(route[c], errors="coerce")
route["由容量与站间距反推的模型能耗_kWh_per_km"] = route["最低可行额定容量_kWh"] * 0.8 / route["最大连续未补能距离_km"]
route["按160.08Wh_per_kg估算的电池系统质量_kg"] = route["最低可行额定容量_kWh"] * 1000 / DENSITY
route["相对750kWh条件性潜在减重_kg"] = (750 - route["最低可行额定容量_kWh"]) * 1000 / DENSITY
route["工程质量解释"] = "条件性系统质量估算；同一系统级比能量及其他整车部件质量不变；不是Goal13/Goal19实测电池质量或真实载荷"
route["源结果文件"] = str(CAP_CSV)
route.to_csv(OUT / "corridor_capacity_findings.csv", index=False, encoding="utf-8-sig", float_format="%.9f")

# Conditional battery-system mass and payload space. Capacity values are read from Goal 19, except OEM reference.
mean_cap = float(pd.to_numeric(cap["最低可行额定容量_kWh"]).mean())
min_cap = float(pd.to_numeric(cap["最低可行额定容量_kWh"]).min())
g30_cap = float(pd.to_numeric(cap.loc[cap["走廊编号及名称"].str.lower().str.startswith("g30"), "最低可行额定容量_kWh"]).iloc[0])
capacity_cases = [
    ("Goal13参考容量", 750.0, "Goal13 truck.json 固定参考容量"),
    ("35走廊最低容量最小值_G12", min_cap, "Goal19 35走廊最低可行容量最小值"),
    ("35走廊最低容量平均值", mean_cap, "Goal19 35走廊平均最低可行容量；统计量，不是单一车型配置"),
    ("G30最低可行容量", g30_cap, "Goal19 G30固定站网最低可行容量"),
    ("XG1-EH610S MIIT公告配置", 422.880, "实际OEM公告配置，仅供系统密度来源交叉核算；不属于Goal19容量方案"),
]
reference_batt_mass = 750.0 * 1000 / DENSITY
# OEM curb mass selected as the highest approved listed variant; the mass is a complete tractor configuration.
oem_curb_kg = 13400.0
oem_pack_mass_kg = 422.880 * 1000 / DENSITY
non_battery_mass_ref = oem_curb_kg - oem_pack_mass_kg
mass_rows = []
for label, kwh, basis in capacity_cases:
    mass = kwh * 1000 / DENSITY
    alt_mass = kwh * 1000 / DENSITY_FROM_OEM_MASS
    delta = reference_batt_mass - mass if kwh != 422.880 else np.nan
    alt_delta = (750.0 * 1000 / DENSITY_FROM_OEM_MASS) - alt_mass if kwh != 422.880 else np.nan
    # This projected tractor curb-mass scenario assumes the XG1-identified non-battery mass and density remain unchanged.
    projected_curb = non_battery_mass_ref + mass
    mass_rows.append({
        "配置或统计量": label,
        "额定电池容量_kWh": kwh,
        "采用系统级比能量_Wh_per_kg": DENSITY,
        "条件性电池系统质量_kg": mass,
        "相对750kWh质量释放_kg": delta,
        "相对750kWh潜在载荷空间_t": delta / 1000 if pd.notna(delta) else np.nan,
        "按MIIT目录直接电池组质量反推的比能量_Wh_per_kg": DENSITY_FROM_OEM_MASS,
        "交叉核对条件性电池质量_kg": alt_mass,
        "交叉核对相对750kWh质量释放_kg": alt_delta,
        "交叉核对潜在载荷空间_t": alt_delta / 1000 if pd.notna(alt_delta) else np.nan,
        "XG1参考底盘非电池质量假设_kg": non_battery_mass_ref,
        "条件性牵引车整备质量估算_kg": projected_curb,
        "是否为OEM实际销售配置": "是（422.880kWh公告容量）" if kwh == 422.880 else "否，项目容量的条件性工程外推",
        "适用解释": basis,
        "计算条件": "质量=容量×1000/160.08；同一系统级比能量；其他车辆部件质量不变；相对750kWh的电池质量差可形成等质量的理论载荷空间",
        "载荷限制": "仅为质量平衡潜力；未验证实际列车匹配、牵引车轴荷、挂车轴荷、牵引销/鞍座载荷与具体路线许可；不可写作真实有效载荷",
        "源结果文件": str(CAP_CSV) if "Goal19" in basis or "Goal13" in basis else str(URL_MIIT_TRUCK),
    })
mass_df = pd.DataFrame(mass_rows)
mass_df.to_csv(OUT / "conditional_battery_mass_payload_analysis.csv", index=False, encoding="utf-8-sig", float_format="%.9f")

# Engineering source evidence rows. Independent component records are not conflated into an approved combination.
rows = []
def add(component, model, param, value, unit, evidence, date, location, url, relation, note):
    rows.append({"车辆/组件": component, "车型或配置ID": model, "参数": param, "数值": value, "单位": unit,
                 "证据性质": evidence, "发布日期": date, "原文位置": location, "来源URL": url,
                 "与牵引车/列车的匹配关系": relation, "解释与限制": note})

add("牵引车", "徐工 XG1-EH610S 充电版 / XGA4257BEVWC", "驱动形式", "6×4", "—", "整车厂官方产品页", "页面未列发布日期；核查日2026-11-29", "产品页参数配置表：产品型号/驱动形式", URL_XCMG, "具体车型一致", "厂商页面说明该车型面向短途运输、钢厂等应用；不能代表Goal13通用长途模型车辆。")
add("牵引车", "徐工 XG1-EH610S 充电版 / XGA4257BEVWC", "最高车速", 84, "km/h", "整车厂官方产品页及工信部车辆公告", "OEM页面未列发布日期；MIIT PDF附件目录路径含202112", "OEM参数配置表‘最高车速’行；MIIT PDF第37项配置NC014994同一字段", URL_XCMG + " ; " + URL_MIIT_TRUCK, "具体车型配置一致", "不是Goal13模型的80km/h设定值。")
add("牵引车", "徐工 XG1-EH610S 充电版 / XGA4257BEVWC", "厂商页所列总质量", 49000, "kg", "整车厂官方产品页", "页面未列发布日期；核查日2026-11-29", "产品页参数配置表‘总质量’行", URL_XCMG, "具体车型一致；质量口径需要谨慎解释", "MIIT公告同车型列牵引车自身总质量25000kg；产品页‘总质量49000kg’的边界未解释，故只原样记录，不据此直接求实际载荷。")
add("牵引车", "徐工 XG1-EH610S 充电版 / NC014994", "牵引车最大总质量", 25000, "kg", "工信部车辆公告配置", "PDF附件目录路径含202112；PDF未见可核实发布日期", "PDF第37项XGA4257BEVWC，配置ID NC014994，表格‘总质量’行", URL_MIIT_TRUCK, "具体车型配置一致；仅牵引车自身", "不可与汽车列车最大允许总质量混淆。")
add("牵引车", "徐工 XG1-EH610S 充电版 / NC014994", "牵引车整备质量选项", "12400 / 12800 / 13400", "kg", "工信部车辆公告配置；徐工页另列13400kg", "同上 / OEM页未列发布日期", "MIIT PDF第37项配置NC014994‘整备质量’行；OEM参数配置表‘整备质量’行", URL_MIIT_TRUCK + " ; " + URL_XCMG, "具体车型配置一致", "此为整车牵引车整备质量；公告未拆分电池质量。不要在该数值上再加422.88kWh电池的推算质量。")
add("牵引车", "徐工 XG1-EH610S 充电版 / NC014994", "电池额定总储电量", 422.880, "kWh", "工信部车辆公告配置；OEM页422.87kWh", "同上 / OEM页未列发布日期", "MIIT PDF第37项配置NC014994‘储能装置总储电量’行；OEM参数表‘电池电量’行", URL_MIIT_TRUCK + " ; " + URL_XCMG, "具体车型配置一致", "MIIT与OEM数值仅有0.01kWh显示精度差。属于产品公告配置，非Goal19的750kWh。")
add("牵引车电池系统", "徐工 XG1-EH610S 充电版 / NC014994", "电池系统级能量密度", 160.08, "Wh/kg", "工信部车辆公告配置", "PDF附件目录路径含202112；PDF未见可核实发布日期", "MIIT PDF第37项配置NC014994‘电池系统能量密度’行", URL_MIIT_TRUCK, "具体车型配置一致", "系统级数据，适用于本报告条件性质量换算；不是电芯级比能量。")
add("牵引车电池系统", "徐工 XG1-EH610S 充电版 / NC014994", "动力电池类型", "磷酸铁锂蓄电池", "—", "工信部车辆公告配置", "PDF附件目录路径含202112；PDF未见可核实发布日期", "MIIT PDF第37项配置NC014994‘储能装置种类’行", URL_MIIT_TRUCK, "具体车型配置一致", "车辆公告列示的电池系统类型。")
add("牵引车电池系统", "徐工 XG1-EH610S 充电版 / XGA4257BEVWC", "动力蓄电池组总质量", 2676, "kg", "MIIT第五十三批购置税目录附表（官方公告附件的可检索镜像）", "官方公告发布日期2022-04-08", "目录附件4第16项XGA4257BEVWC：整车整备质量13400/12400/12800kg；电池组总质量2676kg；总能量422.88kWh", "https://www.miit.gov.cn/zwgk/zcwj/wjfb/gg/art/2022/art_c55b9d0b1ba44a2a86a6db0669ca262a.html ; https://api.xch3.com/Resource/BPPfile/2022-04-14/20220414231516941.pdf", "车型一致；与NC014994配置密度字段来自不同公示表", "目录直接列电池组质量；用422.88kWh/2676kg反算约158.027Wh/kg，与NC014994公告160.08Wh/kg有约1.3%差异。本报告保留两条原始证据，主换算采用同配置公告直接给出的160.08Wh/kg，并把反算值作为交叉核对，不据此推断误差原因。")
add("牵引车电池系统", "徐工 XG1-EH610S 充电版 / NC014994", "系统质量（由422.880kWh及160.08Wh/kg推算）", round(422.880*1000/DENSITY, 6), "kg", "由公告参数计算，非公告直接列值", "计算于2026-11-29", "计算式：422.880×1000/160.08", URL_MIIT_TRUCK, "具体车型配置一致的推算", "是额定能量对应的系统质量估算；公告未直接申报电池包质量。另一个同车型购置税目录列直接电池组质量2676kg。")
add("牵引车", "徐工 XG1-EH610S 充电版 / XGA4257BEVWC", "前桥/后桥标注", "9.5 / 2×16", "t", "整车厂官方产品页", "页面未列发布日期；核查日2026-11-29", "产品页参数配置表‘前桥/后桥’行", URL_XCMG, "具体车型一致；未说明组合实测轴荷", "按页面原文记录，不能视为具体带货列车的轴荷分配结果。")
add("通用三轴集装箱半挂车", "超鲁牌 LDL9400TJZ", "半挂车总质量", 40000, "kg", "工信部企业申报车型公示", "公示页面未显示具体发布日期；页面路径年份2026", "工信部公示第8行‘总质量’", URL_MIIT_TRAILER, "与XG1未证明匹配；独立半挂车参数例证", "半挂车总质量，不是列车总质量。")
add("通用三轴集装箱半挂车", "超鲁牌 LDL9400TJZ", "半挂车整备质量选项", "5370 / 5500 / 5700 / 5900", "kg", "工信部企业申报车型公示", "同上", "工信部公示第10行‘整备质量’", URL_MIIT_TRAILER, "与XG1未证明匹配；独立半挂车参数例证", "不能与XG1数据拼成实际已批准的整车列车组合。")
add("通用三轴集装箱半挂车", "超鲁牌 LDL9400TJZ", "额定载质量选项", "34630 / 34500 / 34300 / 34100", "kg", "工信部企业申报车型公示", "同上", "工信部公示第9行‘额定载质量’", URL_MIIT_TRAILER, "与XG1未证明匹配；独立半挂车参数例证", "半挂车自身额定载质量，不等同于组合实际货运载荷。")
add("通用三轴集装箱半挂车", "超鲁牌 LDL9400TJZ", "轴数", 3, "轴", "工信部企业申报车型公示", "同上", "工信部公示第11行‘轴数’", URL_MIIT_TRAILER, "与XG1未证明匹配；独立半挂车参数例证", "公告没有给出本报告所需的完整列车轴荷分布。")
add("通用三轴集装箱半挂车", "超鲁牌 LDL9400TJZ", "半挂车鞍座最大允许承载质量", 16000, "kg", "工信部企业申报车型公示", "同上", "工信部公示第13行‘半挂车鞍座最大允许承载质量’", URL_MIIT_TRAILER, "与XG1未证明匹配；独立半挂车参数例证", "不能代替挂车及牵引车实际称重轴荷。")
add("非匹配组合的算术参考", "XG1牵引车 + LDL9400TJZ半挂车（未证明匹配）", "列车整备质量算术范围", "17770–19300", "kg", "由独立来源部件参数组合计算，不是公告列车值", "计算于2026-11-29", "牵引车整备质量12400–13400kg + 半挂车整备质量5370–5900kg", URL_XCMG + " ; " + URL_MIIT_TRUCK + " ; " + URL_MIIT_TRAILER, "未证明匹配；仅为参数区间的组合算术", "车辆配置选项并非同一组合配对，故此范围不可称为某个已认证列车的整备质量。")
add("非匹配组合的算术参考", "XG1牵引车 + LDL9400TJZ半挂车（未证明匹配）", "49t总质量假设下的质量平衡余量上界", "29700–31230", "kg", "由49t参考上限减去独立部件整备质量计算", "计算于2026-11-29", "49000 − (12400–13400) − (5370–5900)", URL_GB + " ; " + URL_XCMG + " ; " + URL_MIIT_TRAILER, "未证明匹配；不是实际核准最大载荷", "还须受牵引车25t自身总质量、鞍座/牵引销、挂车及牵引车轴荷、道路条件约束；实际有效载荷未确认。")
add("牵引式半挂列车", "XGA4257BEVWC 与任意特定半挂车的组合", "实际允许有效载荷", "未确认", "kg", "缺少配套公告与载荷/轴荷配对", "截至2026-11-29未找到", "需取得同一牵引车和挂车组合的车辆公告/配套证明、列车整备质量、轴荷及鞍座载荷", URL_MIIT_TRUCK + " ; " + URL_MIIT_TRAILER, "未确认", "不得以49t减牵引车整备质量，或以49t减两部件重量的算术结果，替代实际有效载荷。")
add("汽车列车", "6轴铰接列车（对应轴组布置）", "最大允许总质量参考限值", 49000, "kg", "国家强制性标准/交通运输部超限管理规定", "GB1589-2016发布日期2016-07-26；截至核查日仍现行；GB1589-2026实施日2027-07-01", "GB1589-2016质量限值；交通运输部规定六轴及以上列车超49000kg属超限；轴组布置须满足标准", URL_GB + " ; " + URL_MOT + " ; " + URL_GB26, "一般法规参考；不证明特定牵引车与半挂车已获配套批准", "49t不是所有六轴列车/轴组的统一通行保证；还受单轴/轴组质量、车辆公告/行驶证、鞍座荷载及路线限制。")

params = pd.DataFrame(rows)
params.to_csv(OUT / "representative_vehicle_engineering_parameters.csv", index=False, encoding="utf-8-sig")

# Overall quantitative metrics; all rows below are read from Goal 19 artifacts.
cap_values = pd.to_numeric(cap["最低可行額定容量_kWh"] if "最低可行額定容量_kWh" in cap.columns else cap["最低可行额定容量_kWh"], errors="coerce")
min_val, max_val, mean_val, median_val = float(cap_values.min()), float(cap_values.max()), float(cap_values.mean()), float(cap_values.median())
capacity_counts = cap_values.value_counts().sort_index()
reduction = pd.to_numeric(cap["相对750kWh降幅_pct"], errors="coerce")
route_gap = pd.to_numeric(cap["最大连续未补能距离_km"], errors="coerce")
correlation_pearson = float(pd.DataFrame({"gap": route_gap, "capacity": cap_values}).corr().iloc[0,1])
correlation_spearman = float(pd.DataFrame({"gap": route_gap.rank(), "capacity": cap_values.rank()}).corr().iloc[0,1])
minrow = cap.loc[cap_values.idxmin()]
maxroutes = cap.loc[cap_values == max_val, "走廊编号及名称"].astype(str).tolist()
maxdist = pd.to_numeric(cap["单程距离_km"], errors="coerce").max()
longest = cap.loc[pd.to_numeric(cap["单程距离_km"], errors="coerce").idxmax()]

# G30 comparisons by saved rows, no model runs.
g30_at750_base = g30.iloc[0]
g30_at750_ocp = g30.iloc[1]
g30_at729_base = g30.iloc[2]
g30_at729_ocp = g30.iloc[3]
d750 = float(g30_at750_base["UEC_yuan_per_km"] - g30_at750_ocp["UEC_yuan_per_km"])
p750 = d750 / float(g30_at750_base["UEC_yuan_per_km"]) * 100
d729 = float(g30_at729_base["UEC_yuan_per_km"] - g30_at729_ocp["UEC_yuan_per_km"])
p729 = d729 / float(g30_at729_base["UEC_yuan_per_km"]) * 100

dead_cap_col = "额定容量_kWh"
deadline_cap = pd.to_numeric(deadline[dead_cap_col], errors="coerce")
deadline_value = float(pd.to_numeric(deadline["共同交付时限_h"], errors="coerce").iloc[0])

# Standard pack selection/results; selected pack column is verified for all 35 rows.
selected_col = "选定最小标准容量_kWh"
selected_packs = pd.to_numeric(packs[selected_col], errors="coerce")
all_selected_750 = bool((selected_packs == 750).all())
pack_checks = g2g30_packs.copy()

source_md = f'''# 车辆参数来源证据与质量边界

核查日期：2026-11-29。下列来源仅用于说明车型参数及工程参考边界；Goal 19已有模型结果仍按其原始输入报告。

## 可直接确认的徐工牵引车型参数

徐工官方产品页将XG1-EH610S（充电版）标为物流牵引车，产品型号XGA4257BEVWC、驱动形式6×4。参数表列出总质量49,000 kg、整备质量13,400 kg、电池电量422.87 kWh、前桥/后桥9.5 t/2×16 t，并描述该车面向短途运输、钢厂等场景。[徐工官方产品页]({URL_XCMG})（参数表“参数配置”部分）。该页面未解释“总质量49,000 kg”的边界。

工信部公告同一产品型号XGA4257BEVWC、配置ID NC014994，列牵引车自身总质量25,000 kg，整备质量12,400/12,800/13,400 kg，电池总储电量422.880 kWh，电池系统能量密度160.08 Wh/kg，电池类型磷酸铁锂。[工信部车辆公告PDF]({URL_MIIT_TRUCK})（第37项、配置ID NC014994）。因此：

- **牵引车最大总质量25,000 kg**与**汽车列车最大允许总质量49,000 kg**是不同质量边界。
- OEM页的“总质量49,000 kg”原样保留，但没有用它推导实际有效载荷；如需精确解释，应取得徐工针对该公告车型的牵引质量/牵引座载荷配套文件。
- MIIT车辆公告中的“整备质量”是该完整电动牵引车的整车配置质量，不是未装电池的底盘质量；同型号购置税目录同时列“整车整备质量”和“动力蓄电池组总质量”作为两个描述字段。因此在载荷质量平衡中，电池已经属于整车配置，**不得把电池质量再次加到12,400–13,400 kg上**。购置税目录的同型号记录进一步给出电池组质量2,676 kg，见下段。
- 由公告值推算，422.880 kWh / 160.08 Wh/kg = **2,641.679 kg**。这是推算的系统质量，不是公告直接给出的电池包称重值。
- 工信部2022年第9号公告（发布日期2022-04-08）的第五十三批购置税目录附件对同一型号XGA4257BEVWC另列动力蓄电池组总质量**2,676 kg**、总能量422.88 kWh；可在[工信部公告及附件入口](https://www.miit.gov.cn/zwgk/zcwj/wjfb/gg/art/2022/art_c55b9d0b1ba44a2a86a6db0669ca262a.html)查看附件4（网页文件为DOC，网页抽取使用[附件镜像PDF](https://api.xch3.com/Resource/BPPfile/2022-04-14/20220414231516941.pdf)）。对应反算比能量约**158.027 Wh/kg**。这与NC014994配置行直接申报的160.08 Wh/kg相差约1.3%。本补充保留该来源差异；主情景采用同配置MIIT车辆公告明示的160.08 Wh/kg，目录申报质量形成独立交叉核对，不推测差异原因。

## 49 t列车总质量与轴荷

国家标准信息平台仍将GB 1589-2016列为现行标准，发布日期为2016-07-26；替代标准GB 1589-2026将于2027-07-01实施。[GB 1589状态页]({URL_GB})，[GB 1589-2026状态页]({URL_GB26})。交通运输部超限运输规定将六轴及六轴以上汽车列车车货总质量超过49,000 kg列为超限情形。[交通运输部规定]({URL_MOT})。49 t只能作为符合相应轴组布置、车辆公告及道路条件下的列车质量上限参考，不能替代轴荷核算。

徐工页面列出的9.5 t/2×16 t是该牵引车前桥/后桥参数；它不是某一装货组合的实测轴荷。工信部对另一款独立三轴集装箱半挂车LDL9400TJZ列出总质量40,000 kg、额定载质量34,100–34,630 kg、整备质量5,370–5,900 kg、三轴以及鞍座最大允许承载质量16,000 kg。[工信部半挂车公示]({URL_MIIT_TRAILER})。该半挂车**没有证据表明获准与XGA4257BEVWC配套**，只能作为通用半挂车工程参数例证，不能拼接成实际车型组合。

如果暂以49,000 kg列车总质量、上述牵引车与挂车皮重范围作简单质量平衡，合成整备质量算术范围为17.77–19.30 t，静态剩余质量约为29.70–31.23 t；这些端点由独立车型的不同选项组合而来，仅是算术区间，尚未施加牵引车25 t车辆总质量、鞍座、牵引销、挂车轴荷及实际轴荷分配限制，**不能称为最大有效载荷或实际载荷**。本项目仍缺：与XGA4257BEVWC型号直接匹配的半挂车型号/配套公告、列车整备质量、准拖挂车总质量/牵引座载荷配对、各轴实际载荷与允许轴荷组合、该组合下的核准载质量。

## 与Goal 19主模型的区分

Goal 13/19是通用HDT运行模型，具体车型未指定；750 kWh为固定参考容量，模型采用350 kW最大充电功率、95%效率、80 km/h等输入。它们不是徐工车型公告的配置。载荷损失按距离分档使用2/3.5/5 t代理，不是电池质量导致的真实有效载荷模型。160.08 Wh/kg只用于本补充的条件性系统质量换算，不回写或重算Goal 13/19 UEC。

完整参数字段与网址见`representative_vehicle_engineering_parameters.csv`。本报告下的电池质量结果另存为`conditional_battery_mass_payload_analysis.csv`。
'''
(OUT / "vehicle_parameter_source_evidence.md").write_text(source_md, encoding="utf-8")

# Report.
counts_text = "；".join(f"{float(k):.3f} kWh：{int(v)}条" for k,v in capacity_counts.items())
min_name = str(minrow["走廊编号及名称"])
min_dist = float(minrow["单程距离_km"])
min_gap = float(minrow["最大连续未补能距离_km"])
min_red = float(minrow["相对750kWh降幅_pct"])
max_names_text = "、".join(maxroutes)
mean_reduction = float(reduction.mean())
min_reduction = float(reduction.min())
max_reduction = float(reduction.max())

report = f'''# Goal 19 Supplement：代表性49吨重卡工程参数与容量研究发现

核查日期：2026-11-29  
范围：Goal 19既有结果后处理和公开工程参数核查。未运行优化器，未修改Goal 13/19模型及其原始数据。

## 一、核心结论

1. **车型数据可支撑牵引车与电池参数表，但不能支撑完整的真实49 t列车有效载荷。** 徐工XG1-EH610S充电版（XGA4257BEVWC，MIIT配置NC014994）有可追溯的牵引车整备质量12,400/12,800/13,400 kg、电池422.880 kWh和系统级能量密度160.08 Wh/kg。没有查到与该牵引车直接匹配的挂车配套公告、列车整备质量和实际轴荷分配。
2. Goal19固定Goal13 OCP站网下的35条走廊容量求解均为最优；最低可行容量为**{min_val:.3f}–{max_val:.3f} kWh**，均值**{mean_val:.3f} kWh**、中位数**{median_val:.3f} kWh**。其中相对750 kWh模型参考容量的降幅为**{min_reduction:.2f}%–{max_reduction:.2f}%**，均值**{mean_reduction:.2f}%**。该区间是固定站网和模型能耗/运行约束下的容量分析，不能改写为60%–70%降幅。
3. 采用徐工MIIT公告的系统级160.08 Wh/kg作条件性换算时，容量从750 kWh降低到35条走廊平均最低值约710.711 kWh，可少约**245.431 kg**电池系统质量；降至G30的729 kWh可少约**131.184 kg**；降至样本最小值655.901 kWh可少约**587.824 kg**。这是等质量的潜在载荷空间上限，不是实测有效载荷提升。
4. G30在750 kWh下，基准SOC阈值站网与OCP站网的总电池侧充电量、充电时间和运输时间完全一致（分别为6,011.693 kWh、18.080 h、75.096 h），OCP的UEC低**{d750:.6f} CNY/km（{p750:.2f}%）**。G30在729 kWh下，OCP站网与基准站网充电总量及充电时间相同，OCP运输时间少**1.000 h**，UEC低**{d729:.6f} CNY/km（{p729:.2f}%）**。
5. G30的相同交付时限取75.096431 h时，两固定站网的可行容量都回到约**750 kWh**（数值解749.999958 kWh），相较无独立截止时间下的729 kWh增加约**21 kWh / 2.88%**。这显示时限会约束可用容量配置。

## 二、49吨牵引式半挂车工程参数核查

徐工产品页列出的车型是牵引车XGA4257BEVWC、6×4，整备质量13,400 kg，电池422.87 kWh，前桥/后桥参数9.5 t/2×16 t；其产品页还列“总质量49,000 kg”。MIIT同型号配置NC014994列牵引车自身总质量25,000 kg，整备质量12,400/12,800/13,400 kg，电池总能量422.880 kWh和系统能量密度160.08 Wh/kg。报告按字段原样保留OEM的49,000 kg，同时避免把它等同于已核实的某一列车载荷；牵引车自身25,000 kg与列车参考上限49,000 kg分开列示。

49,000 kg作为六轴铰接列车特定轴组布置下的标准质量上限参考（GB 1589-2016仍现行；2026版将于2027-07-01实施）。它须与车轴数/轴组、车辆公告、轴荷、牵引座及道路限制一并核对。作为挂车部件例证，工信部LDL9400TJZ为三轴集装箱半挂车，整备质量5,370–5,900 kg、额定载质量34,100–34,630 kg、总质量40,000 kg、鞍座最大允许承载质量16,000 kg；没有证据证明它与徐工牵引车匹配。

简单质量平衡下，49,000 kg减去XG1牵引车整备质量和该通用挂车整备质量，算术余量约29.7–31.23 t，但这尚未满足牵引车自身总质量、鞍座、各轴荷和具体道路条件。因此，**当前不能报告真实“最大允许有效载荷”**。完整来源及原文位置见[vehicle_parameter_source_evidence.md](vehicle_parameter_source_evidence.md)及参数CSV。

## 三、Goal19 35走廊容量发现

### 3.1 分布和代表走廊

| 指标 | 结果 |
|---|---:|
| 走廊样本数 | 35 |
| 固定OCP正充电站网下最低可行容量范围 | {min_val:.3f}–{max_val:.3f} kWh |
| 均值 / 中位数 | {mean_val:.3f} / {median_val:.3f} kWh |
| 相对750 kWh降幅范围 / 均值 | {min_reduction:.2f}%–{max_reduction:.2f}% / {mean_reduction:.2f}% |
| 容量取值分布 | {counts_text} |
| 容量优化状态 | 35/35 optimal；最大容量求解间隙0 |
| 理论下界核验 | 35/35容量解等于理论下界 |

最低容量走廊为**{min_name}**，单程{min_dist:.3f} km，最大连续未补能距离{min_gap:.3f} km，固定站网3个正充电节点，最低容量{min_val:.3f} kWh。最高容量为729 kWh，共{int((cap_values == 729).sum())}条，名单：{max_names_text}。其中G30为样本最长走廊（{float(longest['单程距离_km']):.3f} km），固定OCP正充电站16个，最低容量729 kWh。

### 3.2 最大未补能距离和容量下界

SOC最低值为20%，以模型固定路段能耗`e`及最大连续未补能距离`L_gap`计算理论下界：

`C_min ≥ e × L_gap / (1 − 0.20)`。

35条结果的最优容量均等于此下界；容量求解均为最优、间隙为0。未补能距离在349.814–360.000 km之间，几乎不变，容量差异还受模型的路程分档能耗1.50/1.56/1.62 kWh/km影响。容量与间距的样本相关系数为Pearson r={correlation_pearson:.3f}、Spearman ρ={correlation_spearman:.3f}；因最大间距基本恒定且能耗是离散分档参数，该相关不能解释为单独的因果效应。逐走廊证据保存在`corridor_capacity_findings.csv`。

### 3.3 G30不同站网的定量比较

**750 kWh，无独立交付截止时间：**SOC阈值基准站网11个节点；OCP站网16个节点。两方案的电池侧总充电量均为6,011.693 kWh，充电时间均18.080 h，驾驶时间51.016 h，休息时间6 h，运输时间均75.096 h，终端SOC均150 kWh。UEC从3.274877降至3.005335 CNY/km，降幅{p750:.2f}%。电费从3,355.413降到2,255.335 CNY；电网变量费用、电池折旧和货运机会成本相同。基准11个站点是规则基线所实际使用的节点集合，不能描述为现实建成站网。

**729 kWh，无独立交付截止时间：**两网络都满足容量约束且求解最优。基准网络11次正充电、OCP网络15次正充电；总电池侧充电量同为6,028.493 kWh，充电时间同为18.131 h。OCP将总运输时间从76.147 h降至75.147 h（节约1 h），UEC从3.216534降至3.010637 CNY/km，低{p729:.2f}%。

**共同交付时限：**使用75.096431 h作为两种站网相同的截止时间，最新表中两方案的容量均为749.999958 kWh、运输时间75.096431 h；说明729 kWh的无截止时限方案无法在该较短截止时间下保持可行。容量增加约21 kWh（相对729为2.88%）。

## 四、标准电池容量适用性

35条固定OCP站网容量结果的最小值为655.901 kWh，因此423、513及600 kWh均低于每条走廊已求得的最低可行容量；750 kWh被35条逐走廊标准容量匹配结果选中。G2和G30的已存固定站网比较中，423/513/600 kWh求解为infeasible，750 kWh为feasible/optimal。这里的423、513、600是容量候选，不等于已验证可互换的同车型标准电池包：Goal5产品样本来自不同车型/技术配置；不应将其写成同一49吨车型的标准化可换装电池产品。

## 五、电池质量与载荷空间

本补充采用MIIT给出的**系统级**160.08 Wh/kg，而非电芯级能量密度。系统质量按`M_batt = C_kWh × 1000 / 160.08`计算。相对750 kWh的理想质量释放等于容量差对应的电池系统质量差，前提是系统比能量恒定、其他整车部件不变、且轴荷/鞍座/牵引能力等均不成为约束。计算结果见[conditional_battery_mass_payload_analysis.csv](conditional_battery_mass_payload_analysis.csv)。

对同型号的另一份工信部购置税目录记录，电池组质量为2,676 kg、能量422.88 kWh，反算比能量为158.027 Wh/kg。与160.08 Wh/kg公告参数相差约1.3%，因此CSV同时给出该来源的交叉核对质量估计。正文如需报告唯一情景，建议使用与NC014994车辆配置直接对应、由MIIT明确列出的160.08 Wh/kg，同时把电池质量公告差异作为参数来源限制说明。

按160.08 Wh/kg主情景，750→样本平均容量的潜在减重为245.431 kg，750→G30 729 kWh为131.184 kg，750→样本最低655.901 kWh为587.824 kg。若用购置税目录2676 kg/422.88 kWh反推的158.027 Wh/kg作交叉核对，三者分别为248.619、132.889及595.461 kg，变化不到8 kg；这表明质量空间估算对两份公告参数间约1.3%的密度差异不敏感。

该等质量空间不能直接称为真实有效载荷提升：Goal13/19没有采用电池质量与有效载荷的联动模型，也没有单独的真实车型整备质量、挂车皮重或列车轴荷。原模型的2/3.5/5 t载荷损失是距离分档代理，不随容量变化。本次没有用质量情景回算UEC。





**部分满足。**可以引用同一徐工车型的牵引车整备质量选项、电池容量、系统能量密度、最高车速和桥荷标注；应将它表述为公开工程案例，而不能说Goal13/19实际采用了该OEM车型。要给出完整49 t列车及真实最大有效载荷，还需与该牵引车型号匹配的挂车公告、列车整备质量、核准挂车质量/鞍座载荷和实际轴荷数据。主模型充电功率350 kW和固定750 kWh是模型参数，不是该OEM产品已核实的配置。



**可支持模型容量需求的走廊差异，但不能支持真实有效载荷增益。**35条走廊最低容量范围655.901–729.000 kWh，G30为729 kWh；固定OCP站网下423/513/600 kWh不满足全程约束，750 kWh在35条中均适用。商业产品来源和车型边界仍须与Goal5证据一起说明。



**不支持原摘要的60%–70%降幅。**Goal19对照是最低可行容量相对模型750 kWh参考值，范围2.8%–12.55%，平均5.24%；并非“无途中充电”的大容量基线，也没有可追溯原始60%–70%数据。本次没有扩展实验以追求特定降幅。

## 七、可用于正文的谨慎量化表述

> 在固定协调充电站网并重新优化站内充电量和充电时序后，35条样本走廊的模型最低可行电池容量为655.9–729.0 kWh（均值710.7 kWh），相较750 kWh参考容量低2.8%–12.5%。G30连霍高速的最低可行容量为729 kWh；在同一75.10 h交付时间约束下，基准站网和OCP站网均需要约750 kWh。采用徐工车型公告的160.08 Wh/kg系统级能量密度作条件换算时，容量降至样本均值对应约245 kg的潜在电池系统减重；该值是质量平衡情景，不是经车辆轴荷核验的有效载荷增量。

## 八、结果文件

- `representative_vehicle_engineering_parameters.csv`：车辆/半挂车独立来源参数、单位、发布日期状态、原文位置和匹配关系。
- `vehicle_parameter_source_evidence.md`：来源细节、质量口径与已知缺口。
- `conditional_battery_mass_payload_analysis.csv`：五种容量条件下的系统质量和相对750 kWh的理论质量空间。
- `corridor_capacity_findings.csv`：35条走廊容量、站点、SOC、运输时间、UEC、求解状态及派生质量估算。
- Goal19输入结果文件仅读取：`{CAP_CSV}`、`{G30_CSV}`、`{DEADLINE_CSV}`、`{PACK_CSV}`、`{G2G30_PACK_CSV}`。
'''
(OUT / "goal_19_supplement_report_中文.md").write_text(report, encoding="utf-8")

print(f"Wrote supplement deliverables under: {OUT}")
print(f"routes={len(route)}, capacity_min={min_val:.9f}, mean={mean_val:.9f}, median={median_val:.9f}, max={max_val:.9f}")
print(f"all_capacity_solutions_optimal={(cap['容量求解状态'].astype(str).str.lower() == 'optimal').all()}, max_capacity_gap={pd.to_numeric(cap['容量求解相对间隙'], errors='coerce').max()}")
print(f"g30_750_delta={d750:.9f} ({p750:.6f}%), g30_729_delta={d729:.9f} ({p729:.6f}%)")
print(f"selected_750_for_all_35={all_selected_750}, route_capacity_lower_bound_matches={bool(np.allclose(cap_values, pd.to_numeric(cap['理论容量下界_kWh']), atol=1e-5))}")
