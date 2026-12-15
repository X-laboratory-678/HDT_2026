"""Resume-safe exact-equivalent tight-M revalidation of all 264 Figure 4 cases.

The 22 points already certified by exact endpoint solves plus nested-set
feasible witnesses are checkpointed as proof rows; all remaining scenarios are
re-solved with the mathematically equivalent M=24 formulation. Source inputs,
Goal 21 cases and original plotting data are read-only.
"""
from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
from pathlib import Path
import contextlib, json, sys, time, traceback
import pandas as pd
from pyomo.environ import Var, value

ROOT=Path(__file__).resolve().parents[3]
GOAL=ROOT/"revision"/"goal_21"
SUP=GOAL/"supplement"
OUT=SUP/"all_tightened_cases"
OUT.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(SUP))
import shixiao_goal21_tightened_equivalent as model
OLD_FACTORY=model.SolverFactory
UEC=ROOT/"py"/"UECstation"
prices=pd.read_csv(UEC/"price"/"prices.csv")
truck0=json.loads((UEC/"truck.json").read_text(encoding="utf-8"))
OPTIONS={"mip_rel_gap":1e-9,"mip_abs_gap":1e-9,"time_limit":900.0,"threads":2}
AUDIT=GOAL/"supplement"/"witness_inputs.csv"
proof_df=pd.read_csv(AUDIT,encoding="utf-8-sig")
cases=[]
for p in sorted((GOAL/"cases").glob("*.json")):
    rec=json.loads(p.read_text(encoding="utf-8"))
    rec["route_file"]=str(ROOT/rec["route_file"])
    cases.append(rec)
cases.sort(key=lambda r:(r["route_id"],r["mode_label"],int(r["grace_period_pct"])))
current={}

def atomic_json(path,data):
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    tmp.replace(path)

class Capture:
    def __init__(self,inner):self.inner=inner;self.options=inner.options
    def solve(self,m,tee=False):
        folder=current["folder"];folder.mkdir(parents=True,exist_ok=True)
        m.write(str(folder/"model.lp"),format="lp",io_options={"symbolic_solver_labels":True})
        m.write(str(folder/"model.mps"),format="mps",io_options={"symbolic_solver_labels":True})
        # Keep a per-case HiGHS log in addition to the process checkpoint log.
        try:
            self.inner.options["log_file"] = str(folder/"highs_solver.log")
            self.inner.options["output_flag"] = True
        except Exception:
            pass
        current["model"]=m
        start=time.perf_counter()
        print(f"=== BEGIN {current['key']} ===",flush=True)
        result=self.inner.solve(m,tee=True)
        print(f"=== END {current['key']} ===",flush=True)
        current["elapsed_s"]=time.perf_counter()-start
        return result

def factory(name,*args,**kwargs):return Capture(OLD_FACTORY(name,*args,**kwargs))
model.SolverFactory=factory

def row_from_result(rec,source):
    r=rec["result"]
    return {"case_key":rec["case_key"],"corridor_id":rec.get("route_id",rec.get("corridor_id")),
        "mode":rec.get("mode_label",rec.get("mode")),"grace_period_pct":int(rec["grace_period_pct"]),
        "source":source,"solver_status":r.get("solver_status"),"termination_condition":r.get("termination_condition"),
        "optimality_proven":bool(r.get("optimality_proven",False)),"objective_UEC_CNY_per_km":r.get("objective_UEC"),
        "lower_bound_CNY_per_km":r.get("objective_lower_bound"),"upper_bound_CNY_per_km":r.get("objective_upper_bound"),
        "relative_gap":r.get("relative_gap_from_bounds"),"transport_time_h":r.get("electric_time_h"),
        "station_charge_kWh":r.get("station_charged_kWh"),"station_charge_events_n":r.get("num_positive_station_charge_events"),
        "wireless_energy_kWh":r.get("wireless_energy_batt_kWh"),"wireless_segments_n":r.get("num_positive_wireless_segments"),
        "initial_SOC_kWh":r.get("initial_soc_kWh"),"terminal_SOC_kWh":r.get("terminal_soc_kWh"),
        "max_post_charge_SOC_kWh":r.get("maximum_immediate_post_station_charge_kWh"),
        "wall_time_interface_s":r.get("wall_time_seconds"),"wrapper_elapsed_s":rec.get("wrapper_elapsed_s"),
        "log_file":rec.get("solver_log"),"model_lp":rec.get("model_lp"),"model_mps":rec.get("model_mps"),
        "proof_note":rec.get("proof_note","")}

progress_path=SUP/"all_tightened_revalidation_progress.json"
result_path=SUP/"all_tightened_revalidation_results.csv"
rows=[]
if result_path.exists():
    rows=pd.read_csv(result_path,encoding="utf-8-sig").to_dict("records")
done={str(r["case_key"]) for r in rows}

for old in cases:
    key=old["case_key"]
    if key in done: continue
    proof=proof_df[(proof_df.corridor_id==old["route_id"]) & (proof_df["mode"]==old["mode_label"]) &
                   (proof_df.grace_period_pct==int(old["grace_period_pct"])) & proof_df.plot_eligible_as_proven_optimum.fillna(False)]
    if not proof.empty:
        pr=proof.iloc[0]
        r={"case_key":key,"route_id":old["route_id"],"mode_label":old["mode_label"],
            "grace_period_pct":int(old["grace_period_pct"]),"result":{"solver_status":"certified_by_nested_witness",
            "termination_condition":"optimal","optimality_proven":True,"objective_UEC":float(pr.corrected_UEC_CNY_per_km),
            "objective_lower_bound":float(pr.final_lower_bound_CNY_per_km),"objective_upper_bound":float(pr.final_upper_bound_CNY_per_km),
            "relative_gap_from_bounds":0.0,"electric_time_h":float(pr.final_actual_transport_time_h),
            "station_charged_kWh":float(pr.final_total_station_charge_battery_side_kWh),
            "num_positive_station_charge_events":int(pr.final_positive_station_charge_events_n),
            "wireless_energy_batt_kWh":float(pr.final_wireless_battery_energy_kWh),
            "num_positive_wireless_segments":int(pr.final_positive_wireless_segments_n),
            "initial_soc_kWh":float(pr.final_initial_SOC_kWh),"terminal_soc_kWh":float(pr.final_terminal_SOC_kWh),
            "maximum_immediate_post_station_charge_kWh":float(pr.final_max_post_charge_SOC_kWh),"wall_time_seconds":None},
            "proof_note":str(pr.mathematical_validation),"wrapper_elapsed_s":0.0,
            "solver_log":None,"model_lp":None,"model_mps":None}
        rows.append(row_from_result(r,"nested-set exact proof; no redundant solve"))
        done.add(key)
        pd.DataFrame(rows).to_csv(result_path,index=False,encoding="utf-8-sig",float_format="%.15g")
        atomic_json(progress_path,{"completed_case_count":len(done),"total_case_count":len(cases),"active_case":None,
            "last_checkpoint":key,"updated_epoch":time.time()})
        continue

    folder=OUT/key;folder.mkdir(parents=True,exist_ok=True)
    log_path=folder/"solver_console.log"
    atomic_json(progress_path,{"completed_case_count":len(done),"total_case_count":len(cases),"active_case":key,
        "last_checkpoint":rows[-1]["case_key"] if rows else None,"started_epoch":time.time()})
    route=pd.read_csv(old["route_file"]).sort_values("km_marker")
    distance=float(route["km_marker"].iloc[-1]-route["km_marker"].iloc[0])
    truck=truck0.copy()
    if old["mode_label"].startswith("Autonomous"):
        truck["rest_min_hours"]=0.0
        truck["max_drive_hours"]=distance/float(truck["v_kmh"])
    mode="wireless" if old["mode_label"].endswith("Wireless") else "station"
    current.clear();current.update({"key":key,"folder":folder})
    start=time.perf_counter()
    try:
        with log_path.open("w",encoding="utf-8") as log,contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
            result=model.optimize_route_toll_mode(old["route_file"],prices,truck,mode=mode,
                deadline_hours=float(old["delivery_window_duration_h"]),solver_options=OPTIONS)
        m=current.get("model");variables={}
        if m is not None:
            variables={v.name:(float(value(v)) if value(v,exception=False) is not None else None)
                for v in m.component_data_objects(Var,active=True,descend_into=True)}
            (folder/"solution_variables.json").write_text(json.dumps(variables,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
        rec={"case_key":key,"route_id":old["route_id"],"mode_label":old["mode_label"],"grace_period_pct":old["grace_period_pct"],
            "route_file":old["route_file"],"route_sha256":old["route_sha256"],"distance_km":distance,
            "deadline_duration_h":old["delivery_window_duration_h"],"absolute_deadline_hour":old["absolute_deadline_hour"],
            "solver_options":OPTIONS,"formulation":{"source":"independent exact-equivalent Goal21 clone",
            "time_of_day_M":24,"autonomous_max_drive_bound_h":truck.get("max_drive_hours"),
            "capacity_constraint":"SOC[i]+q[i] <= Cap"},"result":{k:v for k,v in result.items() if k!="plan"},
            "plan":result.get("plan",[]),"wrapper_elapsed_s":current.get("elapsed_s",time.perf_counter()-start),
            "solver_log":str(log_path),"model_lp":str(folder/"model.lp"),"model_mps":str(folder/"model.mps"),
            "solution_variables_file":str(folder/"solution_variables.json") if variables else None}
        atomic_json(folder/"result.json",rec)
    except Exception as exc:
        rec={"case_key":key,"route_id":old["route_id"],"mode_label":old["mode_label"],"grace_period_pct":old["grace_period_pct"],
            "solver_options":OPTIONS,"result":{"solver_status":"error","termination_condition":"exception",
            "optimality_proven":False,"objective_UEC":None,"exception":repr(exc),"traceback":traceback.format_exc()},
            "wrapper_elapsed_s":time.perf_counter()-start,"solver_log":str(log_path)}
        atomic_json(folder/"result.json",rec)
    rows.append(row_from_result(rec,"exact-equivalent tight-M re-solve"))
    done.add(key)
    pd.DataFrame(rows).to_csv(result_path,index=False,encoding="utf-8-sig",float_format="%.15g")
    atomic_json(progress_path,{"completed_case_count":len(done),"total_case_count":len(cases),"active_case":None,
        "last_checkpoint":key,"updated_epoch":time.time()})
    print(f"CHECKPOINT {len(done)}/{len(cases)} {key}: {rec['result'].get('termination_condition')}",flush=True)

pd.DataFrame(rows).to_csv(result_path,index=False,encoding="utf-8-sig",float_format="%.15g")
atomic_json(progress_path,{"completed_case_count":len(done),"total_case_count":len(cases),"active_case":None,
    "complete":len(done)==len(cases),"updated_epoch":time.time()})
print(pd.DataFrame(rows).termination_condition.value_counts(dropna=False).to_string(),flush=True)
