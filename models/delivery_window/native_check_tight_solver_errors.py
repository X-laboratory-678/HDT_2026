"""Resolve Pyomo no-solution loading errors by solving exported tight-M MPS directly."""
from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
from pathlib import Path
import json, math
import pandas as pd
import highspy

SUP=Path(__file__).resolve().parents[3] / "revision/goal_21/supplement"
folder=SUP/"all_tightened_cases"
result_csv=SUP/"all_tightened_revalidation_results.csv"
df=pd.read_csv(result_csv,encoding="utf-8-sig")
mask=df.termination_condition.astype(str).str.startswith("solver_error")
rows=[]
for idx,r in df[mask].iterrows():
    key=str(r.case_key); d=folder/key; mps=d/"model.mps"; log=d/"native_fallback.log"
    h=highspy.Highs()
    options={"mip_rel_gap":1e-9,"mip_abs_gap":1e-9,"time_limit":900.0,"threads":2,
        "log_file":str(log),"output_flag":True,"log_to_console":False}
    for name,val in options.items(): h.setOptionValue(name,val)
    read_status=h.readModel(str(mps)); run_status=None; model_status="not_run"
    objective=lb=ub=gap=None; valid=False
    if "Error" not in str(read_status):
        run_status=h.run(); model_status=str(h.getModelStatus())
        info=h.getInfo(); sol=h.getSolution(); valid=bool(getattr(sol,"value_valid",False))
        for target,attr in (("objective","objective_value"),("lb","mip_dual_bound"),("gap","mip_gap")):
            try:
                val=float(h.getObjectiveValue()) if target=="objective" else float(getattr(info,attr))
                if math.isfinite(val):
                    if target=="objective": objective=val
                    elif target=="lb": lb=val
                    else: gap=val
            except Exception: pass
        if objective is not None: ub=objective
    if "kInfeasible" in model_status:
        final="infeasible"
    elif "kOptimal" in model_status:
        final="optimal"
    elif "kTimeLimit" in model_status or "kInterrupt" in model_status:
        final="maxTimeLimit"
    else:
        final="solver_error_native_status_unresolved"
    drec={"case_key":key,"corridor_id":r.corridor_id,"mode":r["mode"],"grace_period_pct":int(r.grace_period_pct),
        "read_model_status":str(read_status),"run_status":str(run_status),"highs_model_status":model_status,
        "final_termination_condition":final,"solution_value_valid":valid,"objective_CNY_per_km":objective,
        "lower_bound_CNY_per_km":lb,"upper_bound_CNY_per_km":ub,"relative_gap":gap,
        "log_file":str(log),"mps_file":str(mps),"highspy_version":h.version()}
    rows.append(drec)
    df.loc[idx,"termination_condition"]=final
    df.loc[idx,"solver_status"]="highspy_native"
    if objective is not None: df.loc[idx,"objective_UEC_CNY_per_km"]=objective
    if lb is not None: df.loc[idx,"lower_bound_CNY_per_km"]=lb
    if ub is not None: df.loc[idx,"upper_bound_CNY_per_km"]=ub
    if gap is not None: df.loc[idx,"relative_gap"]=gap
    df.loc[idx,"source"]="exact-equivalent tight-M native HiGHS MPS fallback"
    df.loc[idx,"log_file"]=str(log)
    df.loc[idx,"proof_note"]=f"native HiGHS model status={model_status}; solution_valid={valid}"
    if final=="optimal": df.loc[idx,"optimality_proven"]=True
    if final!="optimal": df.loc[idx,"optimality_proven"]=False
    df.to_csv(result_csv,index=False,encoding="utf-8-sig",float_format="%.15g")
    print(f"{key}: {model_status} -> {final}",flush=True)
pd.DataFrame(rows).to_csv(SUP/"all_tight_native_fallback_diagnostics.csv",index=False,encoding="utf-8-sig",float_format="%.15g")
print(pd.DataFrame(rows).final_termination_condition.value_counts(dropna=False).to_string(),flush=True)
