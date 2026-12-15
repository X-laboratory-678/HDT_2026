from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
from pathlib import Path
import re
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
GOAL=ROOT/"revision"/"goal_15"
UEC=ROOT/"py"/"UECstation"
PLAN_DIR=UEC/"reviewer3_comment1_full35_capacity"/"results"/"ocp_capacity_corrected"
TRAFFIC=UEC/"traffic_params.csv"
CAPTURE_MULTIPLIERS=(0.5,1.0,2.0)
GRID_MULTIPLIERS=(0.8,1.0,1.2)
CNY_PER_10K=10000.0
CHARGER_PER_MW_10K=60.0
BESS_PER_MWH_10K=100.0
GRID_PER_MW_BASE_10K=25.0

def main():
    traffic=pd.read_csv(TRAFFIC,dtype={"Route_ID":str})
    traffic["route_key"]=traffic["Route_ID"].str.extract(r"(?i)(g\d+)",expand=False).str.lower()
    if len(traffic)!=35 or traffic["route_key"].nunique()!=35:
        raise RuntimeError("traffic_params.csv must have 35 unique corridor IDs")
    if traffic.isna().any().any():
        raise RuntimeError(f"Missing infrastructure inputs: {traffic.isna().sum().to_dict()}")
    factors=traffic["Capture_Rate"].astype(float)
    physical={m:float((factors*m).max()) for m in CAPTURE_MULTIPLIERS}
    if any((factors*m<0).any() or (factors*m>1).any() for m in CAPTURE_MULTIPLIERS):
        raise RuntimeError(f"Capture_Rate multiplier creates values outside [0,1]: max scenario values={physical}")
    available={}
    for p in PLAN_DIR.glob("charging_*.csv"):
        match=re.match(r"^charging_(g\d+)",p.stem.lower())
        if match: available[match.group(1)]=p
    if len(available)!=35:
        raise RuntimeError(f"Expected 35 uniquely keyed latest OCP charging plans, found {len(available)}")
    route_summaries=[]
    station_rows=[]
    missing=[]
    for _,tr in traffic.iterrows():
        key=tr["route_key"]
        plan_path=available.get(key)
        if plan_path is None:
            missing.append({"route_key":key,"reason":"no exact plan code match"})
            continue
        plan=pd.read_csv(plan_path,encoding="utf-8-sig")
        if plan.empty:
            missing.append({"route_key":key,"reason":"empty charge plan"})
            continue
        route_name=str(plan.iloc[0]["route"])
        route_csv=UEC/"route"/"kml"/(route_name+".csv")
        if not route_csv.exists():
            missing.append({"route_key":key,"reason":f"missing source route {route_csv}"})
            continue
        route_df=pd.read_csv(route_csv)
        distance=float(route_df["km_marker"].max()-route_df["km_marker"].min())
        base_capture=float(tr["Capture_Rate"])
        total_flow=float(tr["Total_Traffic"])
        truck_ratio=float(tr["Truck_Ratio"])
        penetration=float(tr["Penet_2025"])
        climate=float(tr["Climate_Factor"])
        land=float(tr["Land_Factor"])
        base_grid_factor=float(tr["Grid_Factor"])
        # Charging facilities.py only sizes a station when OCP q > 1 kWh.
        sites=plan[pd.to_numeric(plan["charge_kWh"],errors="coerce")>1.0].copy()
        for _,site in sites.iterrows():
            if str(site["route"])!=route_name:
                raise RuntimeError(f"Route name mismatch in {plan_path.name}")
        for cap_mult in CAPTURE_MULTIPLIERS:
            capture=base_capture*cap_mult
            daily_ev=total_flow*truck_ratio*penetration*capture
            for grid_mult in GRID_MULTIPLIERS:
                total_power=total_storage=charger_capex=storage_capex=grid_capex=0.0
                for _,site in sites.iterrows():
                    q=float(site["charge_kWh"])
                    km=float(site["km_marker"])
                    province=str(site["province"])
                    demand_mwh=(q*daily_ev*climate)/1000.0
                    power_mw=max(0.5,(demand_mwh/12.0)*1.2)
                    if daily_ev>1000:
                        storage_mwh=(power_mw*0.3)*2.0
                    elif daily_ev>200:
                        storage_mwh=(power_mw*0.2)*2.0
                    else:
                        storage_mwh=(power_mw*0.1)*2.0
                    difficulty=1.5 if daily_ev<200 else 1.0
                    charger_cost=power_mw*CHARGER_PER_MW_10K*land*CNY_PER_10K
                    storage_cost=storage_mwh*BESS_PER_MWH_10K*CNY_PER_10K
                    grid_cost=power_mw*GRID_PER_MW_BASE_10K*difficulty*(base_grid_factor*grid_mult)*CNY_PER_10K
                    total_power+=power_mw; total_storage+=storage_mwh
                    charger_capex+=charger_cost; storage_capex+=storage_cost; grid_capex+=grid_cost
                    station_rows.append({
                        "走廊编号":key,"路线名称":route_name,"收费站位置_km":km,"省份":province,
                        "单车充电量_电池侧kWh":q,"设施定容阈值说明":"沿用原程序，仅OCP充电量q大于1 kWh时配置站点",
                        "日均道路交通量_原文件未注明单位":total_flow,"货车比例":truck_ratio,"电动重卡渗透率_2025":penetration,
                        "Capture_Rate基准":base_capture,"Capture_Rate乘数":cap_mult,"Capture_Rate情景值":capture,
                        "电网接入建设成本乘数":grid_mult,"日均服务电动重卡数量_辆每日":daily_ev,
                        "Climate_Factor":climate,"Land_Factor":land,"Grid_Factor基准":base_grid_factor,"Grid_Factor情景值":base_grid_factor*grid_mult,
                        "日均充电需求_MWh每日":demand_mwh,"额定功率_MW":power_mw,"储能容量_MWh":storage_mwh,
                        "充电设施建设投资_CNY":charger_cost,"储能建设投资_CNY":storage_cost,"电网接入建设投资_CNY":grid_cost,
                        "站点总CAPEX_CNY":charger_cost+storage_cost+grid_cost,"单位装机功率建设成本_CNY每MW":(charger_cost+storage_cost+grid_cost)/power_mw,
                        "来源站点计划":str(plan_path),
                    })
                capex=charger_capex+storage_capex+grid_capex
                annual_vkm=daily_ev*365.0*distance
                route_summaries.append({
                    "走廊编号":key,"路线名称":route_name,"路线里程_km":distance,
                    "Capture_Rate基准":base_capture,"Capture_Rate乘数":cap_mult,"Capture_Rate情景值":capture,
                    "电网接入建设成本乘数":grid_mult,"Capture_Rate物理范围检查":"通过[0,1]" if 0<=capture<=1 else "超界",
                    "日均服务电动重卡数量_辆每日每站":daily_ev,"按模型站点数计算的日服务车辆次":daily_ev*len(sites),
                    "模型定容站点数":len(sites),"总装机充电功率_MW":total_power,"总储能容量_MWh":total_storage,
                    "充电设施建设投资_CNY":charger_capex,"储能建设投资_CNY":storage_capex,
                    "电网接入建设投资_CNY":grid_capex,"基础设施总CAPEX_CNY":capex,
                    "单位装机功率建设成本_CNY每MW":capex/total_power if total_power else None,
                    "单位装机功率建设成本_CNY每kW":capex/(total_power*1000) if total_power else None,
                    "年度服务车辆公里_假设每车每日一趟":annual_vkm,
                    "10年直线折旧CAPEX_CNY每服务车辆公里_仅旧Goal2假设":capex/(10.0*annual_vkm) if annual_vkm else None,
                    "年度服务车辆公里口径说明":"日服务车辆数×365×全程里程，假设每辆被服务车辆每日执行一个全程；Total_Traffic原文件未注明单位",
                    "折旧口径说明":"10年直线折旧是Goal2筛查假设，非Charging facilities.py或Goal13可确认的真实寿命",
                    "计价尺度说明":"CAPEX为一次性建设投资；未计运维和融资；不计入车辆级UEC",
                })
    if missing:
        (GOAL/"infrastructure_missing_inputs.json").write_text(pd.DataFrame(missing).to_json(orient="records",force_ascii=False,indent=2),encoding="utf-8")
        raise RuntimeError(f"Missing latest plan/traffic data for {len(missing)} routes; not silently filled")
    routes=pd.DataFrame(route_summaries)
    stations=pd.DataFrame(station_rows)
    routes.to_csv(GOAL/"infrastructure_sensitivity_results.csv",index=False,encoding="utf-8-sig")
    stations.to_csv(GOAL/"infrastructure_station_level_details.csv",index=False,encoding="utf-8-sig")
    summary=[]
    for (cm,gm),g in routes.groupby(["Capture_Rate乘数","电网接入建设成本乘数"]):
        annual_vkm=float(g["年度服务车辆公里_假设每车每日一趟"].sum())
        capex=float(g["基础设施总CAPEX_CNY"].sum())
        power=float(g["总装机充电功率_MW"].sum())
        storage=float(g["总储能容量_MWh"].sum())
        summary.append({
            "电网接入建设成本乘数":gm,"Capture_Rate服务流量捕获率乘数":cm,
            "Capture_Rate情景最小值":float((traffic["Capture_Rate"]*cm).min()),"Capture_Rate情景最大值":float((traffic["Capture_Rate"]*cm).max()),
            "走廊数":int(g["走廊编号"].nunique()),"汇总服务流量_逐走廊日均服务车数之和":float(g["日均服务电动重卡数量_辆每日每站"].sum()),
            "样本走廊装机功率之和_MW_未去重":power,"样本走廊储能容量之和_MWh_未去重":storage,
            "充电设施建设投资_CNY_走廊汇总未去重":float(g["充电设施建设投资_CNY"].sum()),
            "储能建设投资_CNY_走廊汇总未去重":float(g["储能建设投资_CNY"].sum()),
            "电网接入建设投资_CNY_走廊汇总未去重":float(g["电网接入建设投资_CNY"].sum()),
            "基础设施总CAPEX_CNY_走廊汇总未去重":capex,
            "单位装机功率建设成本_CNY每MW":capex/power if power else None,
            "单位装机功率建设成本_CNY每kW":capex/(power*1000) if power else None,
            "年服务车辆公里_假设每车每日一趟":annual_vkm,
            "10年直线折旧CAPEX_CNY每服务车辆公里_仅旧Goal2假设":capex/(10.0*annual_vkm) if annual_vkm else None,
            "汇总限制":"走廊级站点投资直接相加，未识别/去重不同走廊可能共用的物理站点；不含运维、融资，不计入车辆级UEC",
        })
    pd.DataFrame(summary).sort_values(["电网接入建设成本乘数","Capture_Rate服务流量捕获率乘数"]).to_csv(GOAL/"infrastructure_sensitivity_summary.csv",index=False,encoding="utf-8-sig")
    print(f"Wrote {len(routes)} corridor-scenario rows, {len(stations)} station-scenario rows, {len(summary)} aggregate scenarios")
    print("Capture_Rate values by multiplier:", {m:sorted((traffic["Capture_Rate"]*m).unique().tolist()) for m in CAPTURE_MULTIPLIERS})
    print(pd.DataFrame(summary)[["电网接入建设成本乘数","Capture_Rate服务流量捕获率乘数","走廊数","样本走廊装机功率之和_MW_未去重","样本走廊储能容量之和_MWh_未去重","基础设施总CAPEX_CNY_走廊汇总未去重"]].to_string(index=False))

if __name__=="__main__": main()
