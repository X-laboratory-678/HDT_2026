from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
from pathlib import Path
import json, math, os
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
GOAL=ROOT/"revision"/"goal_15"
UEC=ROOT/"py"/"UECstation"
RUNS=GOAL/"vehicle_runs"
BASE=pd.read_csv(UEC/"reviewer3_comment1_full35_capacity"/"results"/"ocp_capacity_corrected"/"uec_final_result.csv")
CMP=pd.read_csv(UEC/"reviewer3_comment1_full35_capacity"/"results"/"35走廊完整经济性对照表_中文列名.csv",encoding="utf-8-sig")
TARIFFS=(0.8,1.0,1.2)
LIVES=(0.5,1.0,1.5)

def read_rec(mult, route_file):
    folder=f"tariff_{str(mult).replace('.','p')}"
    p=RUNS/folder/"route_records"/(Path(route_file).stem+".json")
    if not p.exists(): return None
    return json.loads(p.read_text(encoding="utf-8"))

def plan_summary(mult, route_file):
    folder=f"tariff_{str(mult).replace('.','p')}"
    p=RUNS/folder/"charging_plans"/f"charging_{Path(route_file).stem}.csv"
    if not p.exists(): return "", None
    d=pd.read_csv(p,encoding="utf-8-sig")
    if d.empty: return "", 0
    q=pd.to_numeric(d["charge_kWh"],errors="coerce").fillna(0.0)
    active=d[q>1e-6]
    text="; ".join(f"km{float(r['km_marker']):g}:{float(r['charge_kWh']):.6f}kWh" for _,r in active.iterrows())
    return text,int(len(active))

def main():
    diesel=dict(zip(CMP["route_file"],CMP["HDDT_diesel_benchmark_UEC_CNY_per_km"]))
    names=dict(zip(CMP["route_file"],CMP["route_name"]))
    base_by={r["route_file"]:r for r in BASE.to_dict(orient="records")}
    case_rows=[]
    diag_rows=[]
    for route_file in sorted(diesel,key=str.lower):
        for tm in TARIFFS:
            rec=read_rec(tm,route_file)
            if rec is None:
                rec={"route_file":route_file,"solver_status":"missing_record","termination_condition":"not_completed","UEC_yuan_per_km":None,"solver_source":"missing"}
            if tm==1.0 and rec.get("solver_source")!="reused_goal13":
                raise RuntimeError("Tariff 1.0 must be reused from Goal13 saved corrected OCP, no duplicate solve")
            if rec.get("route_file")!=route_file:
                raise RuntimeError(f"Route mismatch: expected {route_file}, record says {rec.get('route_file')}")
            solver_fields={
                "走廊编号":Path(route_file).stem,"route_file":route_file,"route_name":names[route_file],"电价整体乘数":tm,
                "求解来源":rec.get("solver_source"),"求解器状态":rec.get("solver_status"),"终止条件":rec.get("termination_condition"),
                "优化目标值_基准折旧_CNY每km":rec.get("optimization_objective_yuan_per_km"),
                "最优下界_基准折旧":rec.get("lower_bound"),"可行上界_基准折旧":rec.get("upper_bound"),"相对最优性间隙":rec.get("relative_gap"),
                "电价输入SHA签名":rec.get("model_input_signature"),"充电计划文件":str(RUNS/f"tariff_{str(tm).replace('.','p')}"/"charging_plans"/f"charging_{Path(route_file).stem}.csv"),
                "是否为单独新求解":"否（复用Goal13）" if tm==1.0 else "是",
            }
            diag_rows.append(solver_fields)
            for life in LIVES:
                dist=float(rec.get("total_dist_km") or base_by.get(route_file,{}).get("total_dist_km") or 0.0)
                energy=rec.get("energy_cost_yuan")
                grid=rec.get("grid_cost_yuan")
                base_batt=rec.get("batt_cost_yuan")
                cargo=rec.get("cargo_cost_yuan")
                if all(x is not None for x in (energy,grid,base_batt,cargo)) and dist>0:
                    batt=float(base_batt)/life
                    uec=(float(energy)+float(grid)+batt+float(cargo))/dist
                    d_uec=float(diesel[route_file])
                    diff=uec-d_uec
                else:
                    batt=uec=diff=None
                    d_uec=float(diesel[route_file])
                base_obj=rec.get("optimization_objective_yuan_per_km")
                base_lb=rec.get("lower_bound")
                base_ub=rec.get("upper_bound")
                objective_shift=((float(batt)-float(base_batt))/(dist+1e-6)) if uec is not None else None
                obj_adjusted=(float(base_obj)+objective_shift) if base_obj is not None and objective_shift is not None else None
                lb_adjusted=(float(base_lb)+objective_shift) if base_lb is not None and objective_shift is not None else None
                ub_adjusted=(float(base_ub)+objective_shift) if base_ub is not None and objective_shift is not None else None
                gap_adjusted=(abs(ub_adjusted-lb_adjusted)/max(1.0,abs(ub_adjusted))) if ub_adjusted is not None and lb_adjusted is not None else None
                plan,plan_n=plan_summary(tm,route_file)
                plan_path=RUNS/f"tariff_{str(tm).replace('.','p')}"/"charging_plans"/f"charging_{Path(route_file).stem}.csv"
                status=str(rec.get("termination_condition","missing"))
                capok=rec.get("post_charge_capacity_ok")
                case_rows.append({
                    "情景编号":f"tariff{tm:g}_lifeFactor{life:g}","route_file":route_file,"走廊编号":Path(route_file).stem,"route_name":names[route_file],
                    "路线里程_km":dist,"分时电价整体乘数":tm,"电网服务变量费乘数":1.0,
                    "电池寿命相对系数":life,"绝对寿命里程已确认":"否；truck.json声明100万km但代码未将其映射到0.72元/km",
                    "基准电池折旧成本率_CNY每km":0.72,"情景电池折旧成本率_CNY每km":0.72/life,
                    "HBET_UEC_CNY每km":uec,"HDDT_UEC_CNY每km":d_uec,"HBET减HDDT_CNY每km":diff,
                    "充电电费_CNY":energy,"电网服务变量费用_CNY":grid,"电池折旧成本_CNY":batt,"载荷机会成本_CNY":cargo,
                    "充电电费_CNY每km":float(energy)/dist if energy is not None and dist else None,
                    "电网服务变量费用_CNY每km":float(grid)/dist if grid is not None and dist else None,
                    "电池折旧成本_CNY每km":batt/dist if batt is not None and dist else None,
                    "载荷机会成本_CNY每km":float(cargo)/dist if cargo is not None and dist else None,
                    "优化充电位置与电量":plan,"实际正充电量停靠次数_按q大于1e-6":plan_n,
                    "总充电量_kWh":rec.get("charged_energy_kWh"),"总运输时间_h":rec.get("total_time_h"),
                    "初始SOC_kWh":rec.get("initial_SOC_kWh"),"实际终端SOC_kWh":rec.get("terminal_SOC_kWh"),
                    "最大充电后SOC_kWh":rec.get("max_post_charge_SOC_kWh"),"容量约束满足":capok,
                    "电池寿命情景求解状态":"复用对应电价解并后处理；未单独求解",
                    "求解来源":rec.get("solver_source"),"求解器状态":rec.get("solver_status"),"终止条件":status,
                    "优化目标值_CNY每km_基准折旧":rec.get("optimization_objective_yuan_per_km"),
                    "最优下界_基准折旧":rec.get("lower_bound"),"可行上界_基准折旧":rec.get("upper_bound"),"相对最优性间隙":rec.get("relative_gap"),
                    "寿命调整后优化目标值_CNY每km":obj_adjusted,"寿命调整后最优下界":lb_adjusted,"寿命调整后可行上界":ub_adjusted,
                    "寿命调整后相对间隙":gap_adjusted,
                    "寿命调整后间隙是否不高于HiGHS默认1e-4":("是" if gap_adjusted is not None and gap_adjusted<=1e-4+1e-12 else "否" if gap_adjusted is not None else "未知"),
                    "求解说明":"寿命维度不重新求解；电池成本为路线常数，调整目标值/上下界时统一加相同常数，并按原模型公式重新计算相对间隙。若平移后的归一化间隙略超默认阈值，单独标出。",
                    "充电计划文件":str(plan_path),"是否有完整UEC结果":"是" if uec is not None else "否",
                    "备注":"充电计划按不同电价求解；寿命变化只事后重算电池折旧。基准能源效率/电费口径保持原程序，不含时间与停靠惩罚、不含基础设施CAPEX。",
                })
                # Save one explicit parameter configuration per life/tariff pair.
                cfg={"tariff_multiplier":tm,"grid_variable_fee_multiplier":1.0,"battery_life_relative_factor":life,
                     "battery_cost_formula":"0.72 / life_relative_factor CNY/km; inverse-lifetime relative proxy",
                     "absolute_lifetime_claim":False,"vehicle_model":"Goal13 corrected OCP; SOC[i]+q[i]<=Cap",
                     "schedule_source":rec.get("solver_source"),"route_results_reoptimized_for_this_life_factor":False,
                     "source_plan":str(plan_path)}
                (GOAL/"scenario_parameters").mkdir(parents=True,exist_ok=True)
                (GOAL/"scenario_parameters"/f"tariff_{str(tm).replace('.','p')}_lifeFactor_{str(life).replace('.','p')}.json").write_text(json.dumps(cfg,ensure_ascii=False,indent=2),encoding="utf-8")
    cases=pd.DataFrame(case_rows)
    cases.to_csv(GOAL/"vehicle_sensitivity_315_cases.csv",index=False,encoding="utf-8-sig")
    pd.DataFrame(diag_rows).to_csv(GOAL/"solver_diagnostics.csv",index=False,encoding="utf-8-sig")

    summaries=[]
    for (tm,life),g in cases.groupby(["分时电价整体乘数","电池寿命相对系数"],sort=True):
        valid=g[g["HBET_UEC_CNY每km"].notna()]
        count=int((valid["HBET减HDDT_CNY每km"]<0).sum())
        sums={}
        for label,col in [("充电电费平均_CNY每km","充电电费_CNY每km"),("电网服务变量费用平均_CNY每km","电网服务变量费用_CNY每km"),("电池折旧平均_CNY每km","电池折旧成本_CNY每km"),("载荷机会成本平均_CNY每km","载荷机会成本_CNY每km")]:
            sums[label]=float(valid[col].mean()) if len(valid) else None
        summaries.append({
            "分时电价整体乘数":tm,"电池寿命相对系数":life,"走廊总数":35,"有效UEC走廊数":len(valid),
            "平均HBET_UEC_CNY每km":float(valid["HBET_UEC_CNY每km"].mean()) if len(valid) else None,
            "平均HDDT_UEC_CNY每km":float(g["HDDT_UEC_CNY每km"].mean()),
            "平均HBET减HDDT_CNY每km":float(valid["HBET减HDDT_CNY每km"].mean()) if len(valid) else None,
            "经济性走廊数":count,"经济性走廊占35条样本比例":count/35,
            **sums,"最小UEC差_CNY每km":float(valid["HBET减HDDT_CNY每km"].min()) if len(valid) else None,
            "最大UEC差_CNY每km":float(valid["HBET减HDDT_CNY每km"].max()) if len(valid) else None,
            "非最优或失败求解数":int((~g["终止条件"].eq("optimal")).sum()),
            "寿命后处理间隙超过HiGHS默认1e-4记录数":int((g["寿命调整后相对间隙"]>1e-4+1e-12).sum()),
            "缺失/失败结果数":int(g["HBET_UEC_CNY每km"].isna().sum()),
            "求解状态说明":"1.0x复用Goal13保存解；0.8/1.2重新求解；寿命系数仅事后成本重算。",
        })
    pd.DataFrame(summaries).sort_values(["分时电价整体乘数","电池寿命相对系数"]).to_csv(GOAL/"vehicle_sensitivity_scenario_summary.csv",index=False,encoding="utf-8-sig")

    classifications=[]
    for route_file,g in cases.groupby("route_file",sort=True):
        vals=g["HBET减HDDT_CNY每km"].dropna()
        count=len(vals)
        below=int((vals<0).sum())
        if count<9:
            cls="无法分类（情景结果不完整）"
        elif below==9:
            cls="稳定具备经济性"
        elif below==0:
            cls="稳定不具备经济性"
        else:
            cls="临界经济性"
        nonoptimal=int((~g["终止条件"].eq("optimal")).sum())
        classifications.append({
            "走廊编号":Path(route_file).stem,"route_file":route_file,"route_name":names[route_file],
            "柴油UEC_CNY每km":float(g["HDDT_UEC_CNY每km"].iloc[0]),"已完成情景数":count,"低于柴油UEC情景数":below,
            "UEC差值最小_CNY每km":float(vals.min()) if count else None,"UEC差值最大_CNY每km":float(vals.max()) if count else None,
            "9情景差值明细_CNY每km":"; ".join(f"{r['分时电价整体乘数']:g}x|life{r['电池寿命相对系数']:g}:{r['HBET减HDDT_CNY每km']:+.9f}" for _,r in g.sort_values(["分时电价整体乘数","电池寿命相对系数"]).iterrows() if pd.notna(r["HBET减HDDT_CNY每km"])),
            "经济性鲁棒分类":cls,"非最优/失败情景数":nonoptimal,
            "分类可靠性说明":"完整且9个均最优" if count==9 and nonoptimal==0 else "请结合缺失或非最优状态审慎解释",
        })
    class_df=pd.DataFrame(classifications)
    class_df.to_csv(GOAL/"corridor_robustness_classification.csv",index=False,encoding="utf-8-sig")

    # Strict baseline reproduction and 315 row integrity checks.
    base_case=cases[(cases["分时电价整体乘数"]==1.0)&(cases["电池寿命相对系数"]==1.0)]
    mean_base=float(base_case["HBET_UEC_CNY每km"].mean()) if len(base_case)==35 else None
    base_competitive=int((base_case["HBET减HDDT_CNY每km"]<0).sum()) if len(base_case)==35 else None
    goal13_mean=float(BASE["UEC_yuan_per_km"].mean())
    summary_validation={"case_rows":len(cases),"expected_case_rows":315,"solver_diagnostic_rows":len(diag_rows),"expected_solver_diagnostic_rows":105,
                        "base_case_mean_UEC":mean_base,"goal13_base_mean_UEC":goal13_mean,"base_case_mean_abs_diff":abs(mean_base-goal13_mean) if mean_base is not None else None,
                        "base_case_competitive_count":base_competitive,"goal13_competitive_count":int((CMP["capacity_corrected_OCP_UEC_CNY_per_km"]<CMP["HDDT_diesel_benchmark_UEC_CNY_per_km"]).sum()),
                        "base_rows_all_optimal":bool(base_case["终止条件"].eq("optimal").all()) if len(base_case) else False,
                        "classification_counts":class_df["经济性鲁棒分类"].value_counts().to_dict(),
                        "scenario_counts":pd.DataFrame(summaries)["经济性走廊数"].tolist(),
                        "any_nonoptimal_or_failure":bool((~cases["终止条件"].eq("optimal")).any()),
                        "any_missing_UEC":bool(cases["HBET_UEC_CNY每km"].isna().any())}
    (GOAL/"vehicle_validation.json").write_text(json.dumps(summary_validation,ensure_ascii=False,indent=2),encoding="utf-8")
    if len(cases)!=315:
        raise RuntimeError(f"Expected 315 evaluation rows, wrote {len(cases)}")
    if len(base_case)==35 and (abs(mean_base-goal13_mean)>1e-8 or base_competitive!=18):
        raise RuntimeError(f"Goal13 base validation failed: mean={mean_base}, comp={base_competitive}")
    print(json.dumps(summary_validation,ensure_ascii=False,indent=2))

if __name__=="__main__": main()



