from __future__ import annotations
from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import argparse, json, math, os, hashlib, tempfile, time, traceback
from pathlib import Path
import pandas as pd
from pyomo.environ import (ConcreteModel, RangeSet, Var, NonNegativeReals, Binary,
    NonNegativeIntegers, Objective, Constraint, SolverFactory, value, minimize)

GOAL_DIR=Path(__file__).resolve().parent
ROOT=GOAL_DIR.parents[1]
BASE=ROOT/'py'/'UECstation'
ROUTE_DIR=BASE/'route'/'kml'
PRICE_FILE=BASE/'price'/'prices.csv'
TRUCK_FILE=BASE/'truck.json'
OCP_DIR=BASE/'reviewer3_comment1_full35_capacity'/'results'/'ocp_capacity_corrected'
OCP_RESULTS=OCP_DIR/'uec_final_result.csv'
UNOPT_DIR=BASE/'unoptimized'
OUT=GOAL_DIR/'experiments'
CAP_UB=2000.0
TIME_LIMIT=600
THREADS=2
MIP_REL_GAP=1e-6
M_BIG=1e4
EPS=1e-3
SEG_INFO=[(0,0,0.,7.),(1,0,23.,24.),(2,1,7.,10.),(3,1,15.,17.),(4,1,21.,23.),(5,2,10.,15.),(6,2,17.,21.)]
SEG_BAND={x[0]:x[1] for x in SEG_INFO}
SEG_LOW={x[0]:x[2] for x in SEG_INFO}
SEG_UP={x[0]:x[3] for x in SEG_INFO}

def sha(path:Path)->str:
 h=hashlib.sha256()
 with path.open('rb') as f:
  for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
 return h.hexdigest()

def atomic_json(path:Path,obj):
 path.parent.mkdir(parents=True,exist_ok=True)
 tmp=path.with_suffix(path.suffix+'.tmp')
 tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
 os.replace(tmp,path)

def pfv(hour:int)->int:
 h=int(hour)
 if h in [0,1,2,3,4,5,6,23]: return 0
 if h in [7,8,9,15,16,21,22]: return 1
 return 2

TRUCK=json.loads(TRUCK_FILE.read_text(encoding='utf-8-sig'))
PRICE_DF=pd.read_csv(PRICE_FILE,encoding='utf-8-sig')
PRICE_COL=next(c for c in PRICE_DF.columns if 'price' in c.lower())
PRICE_DF['band']=PRICE_DF['hour'].astype(int).apply(pfv)
PRICE_GROUP=PRICE_DF.groupby(['province','band'],as_index=False)[PRICE_COL].mean()
PRICES={(str(r['province']),int(r['band'])):float(r[PRICE_COL]) for _,r in PRICE_GROUP.iterrows()}

CHECKPOINT=OUT/'goal19_checkpoint.json'
checkpoint={'goal':'Goal 19 capacity experiments','status':'running','input_hashes':{},'cases':{},'updated_at':None}
if CHECKPOINT.exists():
 checkpoint=json.loads(CHECKPOINT.read_text(encoding='utf-8-sig'))
for p in [TRUCK_FILE,PRICE_FILE,OCP_RESULTS]: checkpoint['input_hashes'][str(p)]=sha(p)

def save_checkpoint():
 from datetime import datetime,timezone,timedelta
 checkpoint['updated_at']=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')
 atomic_json(CHECKPOINT,checkpoint)

# Route energy is held at the exact Goal13 distance-class value, independent of Cap.
def route_inputs(route_csv:Path):
 df=pd.read_csv(route_csv,encoding='utf-8-sig').sort_values('km_marker').reset_index(drop=True)
 if len(df)<2: raise ValueError(f'Route too short: {route_csv}')
 km=df.km_marker.astype(float).tolist(); prov=df.province.astype(str).tolist()
 dist=[km[i+1]-km[i] for i in range(len(km)-1)]+[0.0]
 total=sum(dist[:-1])
 ebase=float(TRUCK['e_per_km_kWh'])
 if total<1000: loss_tons=2.; e=ebase
 elif total<2000: loss_tons=3.5; e=ebase+(3.5-2.0)*0.04
 else: loss_tons=5.; e=ebase+(5.0-2.0)*0.04
 return {'df':df,'km':km,'prov':prov,'dist':dist,'total_dist':total,'energy_kwh_km':e,'loss_tons':loss_tons,
         'leg_energy':[e*x for x in dist], 'drive_time':[x/float(TRUCK['v_kmh']) for x in dist]}

def route_file_for(name:str):
 files=list(ROUTE_DIR.glob('g*.csv'))
 found=[p for p in files if p.stem.lower()==name.lower()]
 if len(found)!=1: raise FileNotFoundError(f'Route CSV not unique for {name}: {found}')
 return found[0]

def plan_for(route_csv:Path, plan_dir=OCP_DIR):
 return plan_dir/f'charging_{route_csv.stem}.csv'

def markers_from_plan(plan_path:Path):
 d=pd.read_csv(plan_path,encoding='utf-8-sig')
 if 'is_stop' in d:
  use=d[(d['is_stop'].astype(float)>0.5)|(d['is_charge'].astype(float)>0.5)]
 else: use=d[d['is_charge'].astype(float)>0.5]
 return sorted(set(float(x) for x in use['km_marker'].tolist()))

def positive_charge_sites_from_plan(plan_path:Path):
 """Only locations with positive saved Goal13 battery-side charge are fixed stations."""
 d=pd.read_csv(plan_path,encoding='utf-8-sig')
 if 'charge_kWh' not in d:
  raise ValueError(f'Goal13 plan has no charge_kWh column: {plan_path}')
 use=d[d['charge_kWh'].astype(float)>1e-6]
 return sorted(set(float(x) for x in use['km_marker'].tolist()))

def node_indices(data,markers):
 km=data['km']; ix=[]
 for mark in markers:
  candidates=[i for i,x in enumerate(km) if abs(x-mark)<1e-5]
  if not candidates: raise ValueError(f'Fixed charging site {mark}km absent from main route candidate nodes')
  ix.append(candidates[0])
 return sorted(set(ix))

def make_model(data, station_markers, cap_fixed=None, deadline_h=None, objective_mode='uec'):
 n=len(data['km']); ix=range(n); bidx=range(3); sids=[s[0] for s in SEG_INFO]
 allowed=set(node_indices(data,station_markers))
 Cap0=float(cap_fixed if cap_fixed is not None else TRUCK['Cap_kWh'])
 cap_lb=1.0
 m=ConcreteModel(name='Goal19_fixed_station_battery_capacity')
 m.I=RangeSet(0,n-1); m.B=RangeSet(0,2); m.S=RangeSet(0,len(sids)-1)
 m.Cap=Var(bounds=(cap_lb,CAP_UB),within=NonNegativeReals)
 if cap_fixed is not None: m.Cap.fix(float(cap_fixed))
 m.y=Var(m.I,within=Binary); m.r=Var(m.I,within=Binary); m.z=Var(m.I,m.B,within=Binary); m.s=Var(m.I,m.S,within=Binary)
 m.q=Var(m.I,bounds=(0,CAP_UB),within=NonNegativeReals); m.qb=Var(m.I,m.B,bounds=(0,CAP_UB),within=NonNegativeReals)
 m.SOC=Var(m.I,bounds=(0,CAP_UB),within=NonNegativeReals); m.t=Var(m.I,within=NonNegativeReals)
 m.kday=Var(m.I,within=NonNegativeIntegers); m.tday=Var(m.I,bounds=(0,24),within=NonNegativeReals)
 m.drive_acc=Var(m.I,within=NonNegativeReals); m.rest_time=Var(m.I,within=NonNegativeReals); m.cost_i=Var(m.I,within=NonNegativeReals)
 for i in ix:
  if i not in allowed:
   m.q[i].fix(0)
   for b in bidx: m.qb[i,b].fix(0)
  # y is a vehicle-stop variable in Goal13, not a station-build variable.
  # Stops/rests may occur at route candidates; only charging is fixed to the saved network.
 eta=float(TRUCK['eta_ch']); pmax=float(TRUCK['P_max_kW']); soc0=float(TRUCK['SOC0']); socmin=float(TRUCK['SOCmin'])
 v=float(TRUCK['v_kmh']); maxdrive=float(TRUCK.get('max_drive_hours',4.)); restmin=float(TRUCK.get('rest_min_hours',.5))
 depart=float(TRUCK.get('depart_hour0',6.)); total=data['total_dist']; e=data['energy_kwh_km']; d=data['dist']; drive=data['drive_time']; prov=data['prov']
 m.start_soc=Constraint(expr=m.SOC[0]==soc0*m.Cap)
 m.start_drive=Constraint(expr=m.drive_acc[0]==0)
 m.start_time=Constraint(expr=m.t[0]==depart)
 m.start_day=Constraint(expr=m.tday[0]==depart%24)
 m.start_kday=Constraint(expr=m.kday[0]==0)
 m.start_rest=Constraint(expr=m.rest_time[0]==0)
 m.start_r=Constraint(expr=m.r[0]==0)
 m.soc_min=Constraint(m.I,rule=lambda mm,i:mm.SOC[i]>=socmin*mm.Cap)
 m.soc_max=Constraint(m.I,rule=lambda mm,i:mm.SOC[i]<=mm.Cap)
 m.post_charge_cap=Constraint(m.I,rule=lambda mm,i:mm.SOC[i]+mm.q[i]<=mm.Cap)
 m.soc_dyn=Constraint(m.I,rule=lambda mm,i:Constraint.Skip if i==0 else mm.SOC[i]==mm.SOC[i-1]-data['leg_energy'][i-1]+mm.q[i-1])
 m.q_sum=Constraint(m.I,rule=lambda mm,i:mm.q[i]==sum(mm.qb[i,b] for b in mm.B))
 m.q_at_stop=Constraint(m.I,rule=lambda mm,i:mm.q[i]<=CAP_UB*mm.y[i])
 m.qb_band=Constraint(m.I,m.B,rule=lambda mm,i,b:mm.qb[i,b]<=CAP_UB*mm.z[i,b])
 m.z_sum=Constraint(m.I,rule=lambda mm,i:sum(mm.z[i,b] for b in mm.B)==mm.y[i])
 def seg_sum(mm,i,s): return sum(mm.s[i,j] for j in sids if SEG_BAND[j]==int(s))==mm.z[i,int(s)]
 m.seg_sel=Constraint(m.I,m.B,rule=seg_sum)
 def seg_lo(mm,i,s):
  sid=sids[int(s)]
  return mm.tday[i]>=SEG_LOW[sid]-M_BIG*(1-mm.s[i,int(s)])
 def seg_hi(mm,i,s):
  sid=sids[int(s)]
  return mm.tday[i]<=SEG_UP[sid]-EPS+M_BIG*(1-mm.s[i,int(s)])
 m.seg_lo=Constraint(m.I,m.S,rule=seg_lo); m.seg_hi=Constraint(m.I,m.S,rule=seg_hi)
 m.r_logic=Constraint(m.I,rule=lambda mm,i:mm.r[i]<=mm.y[i])
 def rest_eq(mm,i):
  if i==0: return mm.rest_time[i]==0
  return mm.rest_time[i]==mm.q[i]/(eta*pmax)+restmin*mm.r[i]
 m.rest_eq=Constraint(m.I,rule=rest_eq)
 m.time_dyn=Constraint(m.I,rule=lambda mm,i:Constraint.Skip if i==0 else mm.t[i]==mm.t[i-1]+drive[i-1]+mm.rest_time[i-1])
 m.day_link=Constraint(m.I,rule=lambda mm,i:mm.t[i]==24*mm.kday[i]+mm.tday[i])
 m.drive_dyn=Constraint(m.I,rule=lambda mm,i:Constraint.Skip if i==0 else mm.drive_acc[i]>=mm.drive_acc[i-1]+drive[i-1]-maxdrive*mm.r[i])
 m.drive_lim=Constraint(m.I,rule=lambda mm,i:mm.drive_acc[i]<=maxdrive)
 def cost_def(mm,i):
  return mm.cost_i[i]==sum(mm.qb[i,b]*PRICES.get((prov[i],int(b)),0.) for b in mm.B)
 m.cost_def=Constraint(m.I,rule=cost_def)
 if deadline_h is not None:
  m.deadline=Constraint(expr=m.t[n-1]-depart<=float(deadline_h)+1e-7)
 freight_rate=.3
 cargo_cost=data['loss_tons']*freight_rate*total
 batt=float(TRUCK.get('batt_cost_per_km',0.)); grid=float(TRUCK.get('grid_cost_per_kWh',0.)); stop=float(TRUCK.get('stop_cost_per_stop',20.)); timecost=float(TRUCK.get('time_cost_per_hour',80.))
 def uec_expr(mm):
  return (sum(mm.cost_i[i] for i in mm.I)+grid*sum(mm.q[i] for i in mm.I)+batt*total+cargo_cost)/(total+1e-6)
 m.uec_expr=uec_expr
 m.generalized_expr=lambda mm: uec_expr(mm)+(stop*sum(mm.y[i] for i in mm.I)+timecost*(mm.t[n-1]-depart))/(total+1e-6)
 if objective_mode=='capacity': m.obj=Objective(expr=m.Cap,sense=minimize)
 else: m.obj=Objective(expr=m.generalized_expr(m),sense=minimize)
 m._goal19_meta={'allowed':allowed,'eta':eta,'pmax':pmax,'depart':depart,'cargo_cost':cargo_cost,'total':total,'e':e,'station_markers':station_markers,'deadline_h':deadline_h}
 return m

def solver_run(m, tag):
 solver=SolverFactory('highs')
 solver.options['time_limit']=TIME_LIMIT; solver.options['threads']=THREADS; solver.options['mip_rel_gap']=MIP_REL_GAP
 start=time.monotonic(); res=solver.solve(m,tee=False,load_solutions=False); elapsed=time.monotonic()-start
 has_solution=bool(len(res.solution))
 if has_solution: m.solutions.load_from(res)
 def as_num(x):
  try:
   y=float(x)
   return y if math.isfinite(y) else None
  except Exception: return None
 lb=as_num(getattr(res.problem,'lower_bound',None)); ub=as_num(getattr(res.problem,'upper_bound',None))
 rel=abs(ub-lb)/max(1.,abs(ub)) if lb is not None and ub is not None else None
 return {'status':str(res.solver.status),'termination_condition':str(res.solver.termination_condition),'lower_bound':lb,'upper_bound':ub,'relative_gap':rel,'elapsed_seconds':elapsed,'configured_time_limit_s':TIME_LIMIT,'configured_mip_rel_gap':MIP_REL_GAP,'threads':THREADS,'tag':tag,'has_solution':has_solution,'solver_message':str(res.solver.message)}

def extract(m,data,case_id,phase,solverinfo,capacity_result=None):
 meta=m._goal19_meta; eta=meta['eta']; pmax=meta['pmax']; depart=meta['depart']; n=len(data['km']); rows=[]
 for i in range(n):
  soc=float(value(m.SOC[i])); q=float(value(m.q[i])); rest=float(value(m.rest_time[i])); y=float(value(m.y[i])); r=float(value(m.r[i]))
  rows.append({'case_id':case_id,'phase':phase,'node_index':i,'km_marker':data['km'][i],'province':data['prov'][i],
   'fixed_station_site':int(i in meta['allowed']),'station_stop_y':int(y>.5),'rest_indicator_r':int(r>.5),
   'arrival_SOC_kWh':soc,'charge_battery_side_kWh':q,'departure_SOC_kWh':soc+q,
   'next_leg_energy_kWh':data['leg_energy'][i],'next_node_SOC_kWh':float(value(m.SOC[i+1])) if i<n-1 else None,
   'arrival_elapsed_h':float(value(m.t[i]))-depart,'rest_time_variable_h':rest,
   'charge_duration_h':q/(eta*pmax),'tariff_cost_yuan':float(value(m.cost_i[i]))})
 trace=pd.DataFrame(rows)
 cap=float(value(m.Cap)); totalq=float(trace['charge_battery_side_kWh'].sum()); dur=float(trace['charge_duration_h'].sum())
 boundaries=sorted(set([data['km'][0],data['km'][-1]]+list(meta['station_markers'])))
 max_gap=max((boundaries[i+1]-boundaries[i] for i in range(len(boundaries)-1)),default=data['total_dist'])
 usable=max(1e-12,float(TRUCK['SOC0'])-float(TRUCK['SOCmin']))
 cap_lb_theory=data['energy_kwh_km']*max_gap/usable
 transport=float(value(m.t[n-1]))-depart; drive=data['total_dist']/float(TRUCK['v_kmh'])
 resttotal=float(trace['rest_time_variable_h'].sum()); extra_rest=resttotal-dur
 energy=float(trace['tariff_cost_yuan'].sum()); grid=float(TRUCK.get('grid_cost_per_kWh',0.))*totalq
 batt=float(TRUCK.get('batt_cost_per_km',0.))*data['total_dist']; cargo=meta['cargo_cost']
 uec=(energy+grid+batt+cargo)/(data['total_dist']+1e-9)
 gap_cap=None
 if capacity_result:
  lo=capacity_result.get('lower_bound'); hi=capacity_result.get('upper_bound')
  if lo is not None and hi is not None: gap_cap=hi-lo
 summary={'case_id':case_id,'phase':phase,'route':str(data['df'].loc[0,'route']),'route_distance_km':data['total_dist'],
  'battery_capacity_kWh':cap,'soc_initial_kWh':float(value(m.SOC[0])),'soc_terminal_kWh':float(value(m.SOC[n-1])),
  'soc_terminal_minimum_kWh':float(TRUCK['SOCmin'])*cap,'max_post_charge_SOC_kWh':float(trace['departure_SOC_kWh'].max()),
  'post_charge_capacity_ok':bool((trace['departure_SOC_kWh']<=cap+1e-5).all()),
  'fixed_station_count':len(meta['allowed']),'fixed_station_markers_km':';'.join(f'{x:.3f}' for x in meta['station_markers']),
  'max_continuous_no_charge_distance_km':max_gap,'theoretical_capacity_lower_bound_kWh':cap_lb_theory,
  'positive_charge_stops':int((trace['charge_battery_side_kWh']>1e-5).sum()),'station_stops':int((trace['station_stop_y']==1).sum()),
  'total_battery_side_charge_kWh':totalq,'total_grid_purchase_kWh':totalq/eta,'charge_time_h':dur,
  'driving_time_h':drive,'rest_time_extra_h':extra_rest,'transport_time_h':transport,
  'electricity_cost_yuan':energy,'grid_variable_cost_yuan':grid,'battery_cost_yuan':batt,'cargo_loss_cost_yuan':cargo,
  'vehicle_UEC_yuan_per_km':uec,'optimization_objective_yuan_per_km':float(value(m.obj)),
  'deadline_h':meta['deadline_h'],'solver':solverinfo,'capacity_min_stage':capacity_result}
 return summary,trace

def solve_min_capacity(case_id,route_csv,station_markers,deadline_h=None):
 ckey=case_id
 state=checkpoint['cases'].get(ckey,{})
 data=route_inputs(route_csv)
 if not state.get('capacity_stage'):
  model=make_model(data,station_markers,deadline_h=deadline_h,objective_mode='capacity')
  si=solver_run(model,case_id+':minimum_capacity')
  cap_value=float(value(model.Cap)) if si['has_solution'] else None
  if si['upper_bound'] is None: si['upper_bound']=cap_value
  state={'case_id':case_id,'route_csv':str(route_csv),'station_markers_km':station_markers,'deadline_h':deadline_h,
         'capacity_kWh':cap_value,'capacity_stage':si,'stage':'capacity_optimized' if si['has_solution'] else 'no_feasible_solution_loaded','updated_epoch':time.time()}
  checkpoint['cases'][ckey]=state; save_checkpoint()
  if not si['has_solution']:
   failed={'case_id':case_id,'route':route_csv.stem,'route_distance_km':route_inputs(route_csv)['total_dist'],'deadline_h':deadline_h,
    'feasible':False,'battery_capacity_kWh':None,'solver':si,'failure_note':'No feasible incumbent was returned for this fixed station network and time constraint.'}
   outcase=OUT/'cases'/case_id; outcase.mkdir(parents=True,exist_ok=True); atomic_json(outcase/'summary.json',failed)
   state.update({'stage':'complete_no_feasible_solution','summary_file':str(outcase/'summary.json')}); checkpoint['cases'][ckey]=state; save_checkpoint()
   return failed
 if state.get('stage')=='capacity_optimized':
  cap=state['capacity_kWh']
  if cap is None: raise RuntimeError(f'No feasible capacity incumbent in {case_id}')
  model=make_model(data,station_markers,cap_fixed=cap,deadline_h=deadline_h,objective_mode='uec')
  si2=solver_run(model,case_id+':operation_at_min_capacity')
  outcase=OUT/'cases'/case_id; outcase.mkdir(parents=True,exist_ok=True)
  if si2['has_solution']:
   summ,trace=extract(model,data,case_id,'minimum_capacity_operation',si2,state['capacity_stage'])
   trace.to_csv(outcase/'soc_trace.csv',index=False,encoding='utf-8-sig'); atomic_json(outcase/'summary.json',summ)
   state.update({'stage':'complete','operation_stage':si2,'summary_file':str(outcase/'summary.json'),'trace_file':str(outcase/'soc_trace.csv'),'updated_epoch':time.time()})
  else:
   summ={'case_id':case_id,'route':route_csv.stem,'route_distance_km':data['total_dist'],'deadline_h':deadline_h,'feasible':False,'battery_capacity_kWh':cap,'capacity_stage':state['capacity_stage'],'operation_stage':si2,'failure_note':'No feasible operating schedule at the minimum-capacity incumbent.'}
   atomic_json(outcase/'summary.json',summ); state.update({'stage':'operation_infeasible','operation_stage':si2,'summary_file':str(outcase/'summary.json')})
  checkpoint['cases'][ckey]=state; save_checkpoint()
 return json.loads((OUT/'cases'/case_id/'summary.json').read_text(encoding='utf-8-sig'))

def solve_fixed_capacity(case_id,route_csv,station_markers,capacity,deadline_h=None):
 ckey=case_id
 if checkpoint['cases'].get(ckey,{}).get('stage') in ['complete','complete_no_feasible_solution','operation_infeasible']:
  return json.loads((OUT/'cases'/case_id/'summary.json').read_text(encoding='utf-8-sig'))
 data=route_inputs(route_csv); model=make_model(data,station_markers,cap_fixed=capacity,deadline_h=deadline_h,objective_mode='uec')
 si=solver_run(model,case_id+':fixed_capacity')
 outcase=OUT/'cases'/case_id; outcase.mkdir(parents=True,exist_ok=True)
 if si['has_solution']:
  summ,trace=extract(model,data,case_id,'fixed_capacity',si)
  trace.to_csv(outcase/'soc_trace.csv',index=False,encoding='utf-8-sig'); atomic_json(outcase/'summary.json',summ)
  cstage='complete'
 else:
  summ={'case_id':case_id,'route':route_csv.stem,'route_distance_km':data['total_dist'],'battery_capacity_kWh':capacity,'deadline_h':deadline_h,'feasible':False,'solver':si,'failure_note':'No feasible solution found for this fixed pack and network.'}
  atomic_json(outcase/'summary.json',summ); cstage='complete_no_feasible_solution'
 checkpoint['cases'][ckey]={'case_id':case_id,'stage':cstage,'capacity_kWh':capacity,'deadline_h':deadline_h,'operation_stage':si,
  'summary_file':str(outcase/'summary.json'),'trace_file':str(outcase/'soc_trace.csv') if si['has_solution'] else None,'updated_epoch':time.time()}; save_checkpoint()
 return summ

def rule_simulate(case_id,route_csv,station_markers,capacity):
 data=route_inputs(route_csv); allowed=set(station_markers); n=len(data['km']); eta=float(TRUCK['eta_ch']); pmax=float(TRUCK['P_max_kW'])
 soc=float(TRUCK['SOC0'])*capacity; socmin=float(TRUCK['SOCmin'])*capacity; driveacc=0.; timeh=0.; totalq=0.; energcost=0.; stops=0; traces=[]; feasible=True; reason=''
 for i in range(n):
  km=data['km'][i]; q=0.; isstop=False; rest=0.; arrive=soc
  if i==n-1:
   traces.append({'case_id':case_id,'node_index':i,'km_marker':km,'province':data['prov'][i],'station_available':int(km in allowed),'arrival_SOC_kWh':soc,'charge_battery_side_kWh':0.,'departure_SOC_kWh':soc,'next_leg_energy_kWh':0.,'next_node_SOC_kWh':None,'arrival_elapsed_h':timeh,'charge_duration_h':0.,'rest_time_h':0.})
   break
  drive=data['drive_time'][i]; en=data['leg_energy'][i]
  mustrest=driveacc+drive>float(TRUCK.get('max_drive_hours',4.))+1e-9
  mustcharge=soc-en<socmin-1e-8
  if mustcharge and km not in allowed:
   feasible=False; reason=f'required charge at unavailable fixed station {km} km'; break
  if mustcharge or mustrest:
   isstop=True
   if mustcharge: stops+=1
  if mustcharge:
   q=max(0.,capacity*float(TRUCK['SOC0'])-soc)
   q=min(q,capacity-soc)
  charge_h=q/(eta*pmax)
  rest=(charge_h+float(TRUCK.get('rest_min_hours',.5))) if mustrest else charge_h
  if isstop: driveacc=0.
  else: driveacc+=drive
  soc=soc+q-en
  if soc<socmin-1e-6: feasible=False; reason=f'SOC violation after leg at {data["km"][i+1]} km'; break
  hour=6.+timeh
  band=pfv(hour%24)
  energcost+=q*PRICES.get((data['prov'][i],band),0.)
  totalq+=q; timeh+=drive+rest
  traces.append({'case_id':case_id,'node_index':i,'km_marker':km,'province':data['prov'][i],'station_available':int(km in allowed),
   'arrival_SOC_kWh':arrive,'charge_battery_side_kWh':q,'departure_SOC_kWh':arrive+q,'next_leg_energy_kWh':en,
   'next_node_SOC_kWh':soc,'arrival_elapsed_h':timeh-drive-rest,'charge_duration_h':charge_h,'rest_time_h':rest})
 if feasible:
  energy=energcost; grid=float(TRUCK.get('grid_cost_per_kWh',0.))*totalq; batt=float(TRUCK.get('batt_cost_per_km',0.))*data['total_dist']
  cargo=data['loss_tons']*.3*data['total_dist']; uec=(energy+grid+batt+cargo)/(data['total_dist']+1e-9)
 else: energy=grid=batt=cargo=uec=None
 obj={'case_id':case_id,'route':str(data['df'].loc[0,'route']),'route_distance_km':data['total_dist'],'battery_capacity_kWh':capacity,
  'fixed_station_count':sum(x['charge_battery_side_kWh']>1e-5 for x in traces),'fixed_station_markers_km':';'.join(f"{x['km_marker']:.3f}" for x in traces if x['charge_battery_side_kWh']>1e-5),
  'positive_charge_markers_km':[x['km_marker'] for x in traces if x['charge_battery_side_kWh']>1e-5],
  'available_route_candidate_count':len(allowed),'positive_charge_stops':sum(x['charge_battery_side_kWh']>1e-5 for x in traces),'station_stops':stops,'rest_events':sum(1 for x in traces if x.get('rest_time_h',0)>x.get('charge_duration_h',0)+1e-9),'total_battery_side_charge_kWh':totalq,
  'total_grid_purchase_kWh':totalq/eta,'charge_time_h':sum(x['charge_duration_h'] for x in traces),'transport_time_h':timeh,
  'electricity_cost_yuan':energy,'grid_variable_cost_yuan':grid,'battery_cost_yuan':batt,'cargo_loss_cost_yuan':cargo,'vehicle_UEC_yuan_per_km':uec,
  'feasible':feasible,'reason':reason,'method':'SOC-threshold charge-to-full; no tariff-time optimization','deadline_h':None}
 outcase=OUT/'cases'/case_id; outcase.mkdir(parents=True,exist_ok=True)
 pd.DataFrame(traces).to_csv(outcase/'soc_trace.csv',index=False,encoding='utf-8-sig'); atomic_json(outcase/'summary.json',obj)
 checkpoint['cases'][case_id]={'case_id':case_id,'stage':'complete','method':'rule_simulation','summary_file':str(outcase/'summary.json'),'trace_file':str(outcase/'soc_trace.csv')}; save_checkpoint()
 return obj

def main():
 ap=argparse.ArgumentParser(); ap.add_argument('--stage',choices=['pilot','corridors','packs','all','corridors_charge_sites','packs_charge_sites'],default='pilot'); args=ap.parse_args()
 OUT.mkdir(parents=True,exist_ok=True); save_checkpoint()
 # G30 representative pilot and deadline cases
 g30=route_file_for('g30连霍高速'); g30ocp=markers_from_plan(plan_for(g30)); unoptplan=UNOPT_DIR/'charging_unoptimized_g30连霍高速.csv'
 g30_candidates=pd.read_csv(g30,encoding='utf-8-sig')['km_marker'].astype(float).tolist()
 if args.stage in ['pilot','all']:
  A=rule_simulate('G30_A_unoptimized_network_750kWh',g30,g30_candidates,750.)
  g30base=A['positive_charge_markers_km']
  atomic_json(OUT/'g30_station_networks.json',{'route':'G30连霍高速','route_length_km':route_inputs(g30)['total_dist'],'candidate_grid_km':g30_candidates,'reconstructed_latest_rule_charge_sites_km':g30base,'historical_saved_unoptimized_charge_sites_km':sorted(set(float(x) for x in pd.read_csv(unoptplan,encoding='utf-8-sig').loc[lambda d:d['is_charge'].astype(float)>0.5,'km_marker'])),'ocp_charge_sites_km':g30ocp,'source_caveat':'历史unoptimized计划参数与当前truck.json不一致；Goal19规则网络按最新版参数重建。'})
  solve_fixed_capacity('G30_B_OCP_network_750kWh_reproduction_v2',g30,g30ocp,750.)
  solve_min_capacity('G30_C_min_capacity_latest_rule_network_v2',g30,g30base)
  solve_min_capacity('G30_D_min_capacity_OCP_network_latest_model_v2',g30,g30ocp)
  A=json.loads((OUT/'cases'/'G30_A_unoptimized_network_750kWh'/'summary.json').read_text(encoding='utf-8-sig'))
  deadline=A['transport_time_h'] if A['feasible'] else None
  if deadline is None: raise RuntimeError('Cannot define common deadline: G30 A rule scenario is infeasible')
  checkpoint['g30_common_deadline_h']=deadline; checkpoint['g30_common_deadline_source']='Goal19 latest-parameter rule simulation A; historical Goal18 saved time is not used as an unaudited model input'; save_checkpoint()
  solve_min_capacity('G30_C_min_capacity_latest_rule_network_common_deadline_v2',g30,g30base,deadline)
  solve_min_capacity('G30_D_min_capacity_OCP_network_latest_model_common_deadline_v2',g30,g30ocp,deadline)
 if args.stage in ['corridors','all']:
  ocp_res=pd.read_csv(OCP_RESULTS,encoding='utf-8-sig')
  repro=[]
  for _,row in ocp_res.iterrows():
   rf=ROUTE_DIR/str(row['route_file']);
   if not rf.exists(): rf=route_file_for(Path(str(row['route_file'])).stem)
   markers=markers_from_plan(plan_for(rf))
   s750=solve_fixed_capacity('corridor_'+rf.stem+'_fixed750_reproduction',rf,markers,750.)
   smin=solve_min_capacity('corridor_'+rf.stem,rf,markers)
   repro.append({'route_file':rf.name,'Goal13_UEC_yuan_per_km':float(row['UEC_yuan_per_km']),'Goal19_frozen_site_750_UEC_yuan_per_km':s750.get('vehicle_UEC_yuan_per_km'),
    'UEC_difference_yuan_per_km':(s750.get('vehicle_UEC_yuan_per_km')-float(row['UEC_yuan_per_km'])) if s750.get('vehicle_UEC_yuan_per_km') is not None else None,
    'Goal13_time_h':float(row['total_time_h']),'Goal19_time_h':s750.get('transport_time_h'),'time_difference_h':(s750.get('transport_time_h')-float(row['total_time_h'])) if s750.get('transport_time_h') is not None else None,
    'Goal13_charge_kWh':float(row['charged_energy_kWh']),'Goal19_charge_kWh':s750.get('total_battery_side_charge_kWh'),
    'Goal13_solver':row['termination_condition'],'Goal19_solver':s750.get('solver',{}).get('termination_condition'),
    'minimum_capacity_kWh':smin.get('battery_capacity_kWh'),'minimum_capacity_solver':smin.get('capacity_min_stage',{}).get('termination_condition')})
  pd.DataFrame(repro).to_csv(OUT/'corridor_750kWh_reproduction_comparison.csv',index=False,encoding='utf-8-sig')
 if args.stage=='corridors_charge_sites':
  # Strict fixed network: include only saved nodes with a positive Goal13 charge.
  ocp_res=pd.read_csv(OCP_RESULTS,encoding='utf-8-sig')
  repro=[]
  for _,row in ocp_res.iterrows():
   rf=ROUTE_DIR/str(row['route_file'])
   if not rf.exists(): rf=route_file_for(Path(str(row['route_file'])).stem)
   sites=positive_charge_sites_from_plan(plan_for(rf))
   s750=solve_fixed_capacity('corridor_'+rf.stem+'_qsites_fixed750',rf,sites,750.)
   smin=solve_min_capacity('corridor_'+rf.stem+'_qsites_min',rf,sites)
   repro.append({'route_file':rf.name,'actual_positive_charge_sites_km':';'.join(f'{x:.6f}' for x in sites),
    'actual_positive_charge_site_count':len(sites),
    'Goal13_UEC_yuan_per_km':float(row['UEC_yuan_per_km']),
    'Goal19_qsites_fixed750_UEC_yuan_per_km':s750.get('vehicle_UEC_yuan_per_km'),
    'UEC_difference_yuan_per_km':(s750.get('vehicle_UEC_yuan_per_km')-float(row['UEC_yuan_per_km'])) if s750.get('vehicle_UEC_yuan_per_km') is not None else None,
    'Goal13_time_h':float(row['total_time_h']),'Goal19_time_h':s750.get('transport_time_h'),
    'time_difference_h':(s750.get('transport_time_h')-float(row['total_time_h'])) if s750.get('transport_time_h') is not None else None,
    'minimum_capacity_kWh':smin.get('battery_capacity_kWh'),
    'minimum_capacity_solver':smin.get('capacity_min_stage',{}).get('termination_condition'),
    'minimum_capacity_gap':smin.get('capacity_min_stage',{}).get('relative_gap'),
    'fixed750_solver':s750.get('solver',{}).get('termination_condition')})
   checkpoint['charge_site_35_last_completed']=rf.stem; checkpoint['charge_site_35_rows']=repro; save_checkpoint()
  pd.DataFrame(repro).to_csv(OUT/'corridor_charge_site_capacity_comparison.csv',index=False,encoding='utf-8-sig')
 if args.stage in ['packs','all']:
  # G2 and G30 commercial fixed capacities on current OCP station networks
  g2=route_file_for('g2京沪高速')
  for label,rf in [('G2',g2),('G30',g30)]:
   sites=markers_from_plan(plan_for(rf))
   for cap in [423.,513.,600.,750.]: solve_fixed_capacity(f'{label}_commercial_{int(cap)}kWh',rf,sites,cap)
  # 35 corridors: smallest candidate pack >= proven continuous minimum, then verify full route model
  results=[]
  for rf in sorted(ROUTE_DIR.glob('g*.csv')):
   min_key='corridor_'+rf.stem
   min_path=OUT/'cases'/min_key/'summary.json'
   if not min_path.exists(): raise RuntimeError(f'Run --stage corridors first; missing {min_path}')
   mins=json.loads(min_path.read_text(encoding='utf-8-sig'))
   capmin=float(mins['battery_capacity_kWh'])
   candidate=next((c for c in [423,513,600,750] if c+1e-6>=capmin),None)
   if candidate is None: results.append({'corridor':rf.stem,'minimum_capacity_kWh':capmin,'selected_standard_kWh':None,'feasible':False,'reason':'No available standard capacity at or above min capacity'}); continue
   s=solve_fixed_capacity(f'corridor_{rf.stem}_standard_{candidate}kWh',rf,markers_from_plan(plan_for(rf)),candidate)
   results.append({'corridor':rf.stem,'minimum_capacity_kWh':capmin,'selected_standard_kWh':candidate,'feasible':s['solver']['termination_condition']=='optimal' and s['post_charge_capacity_ok'],'solver_status':s['solver']['termination_condition'],'UEC_yuan_per_km':s['vehicle_UEC_yuan_per_km'],'charge_stops':s['positive_charge_stops'],'transport_time_h':s['transport_time_h']})
   checkpoint['commercial_35_last_completed']=rf.stem; checkpoint['commercial_35_results']=results; save_checkpoint()
  pd.DataFrame(results).to_csv(OUT/'commercial_pack_feasibility_35_corridors.csv',index=False,encoding='utf-8-sig')
 if args.stage=='packs_charge_sites':
  # Commercial-pack checks on G2/G30 and corridor matching after strict positive-q site audit.
  g2=route_file_for('g2京沪高速')
  for label,rf in [('G2',g2),('G30',g30)]:
   sites=positive_charge_sites_from_plan(plan_for(rf))
   for cap in [423.,513.,600.,750.]:
    solve_fixed_capacity(f'{label}_qsites_commercial_{int(cap)}kWh',rf,sites,cap)
  results=[]
  for rf in sorted(ROUTE_DIR.glob('g*.csv')):
   min_key='corridor_'+rf.stem+'_qsites_min'
   min_path=OUT/'cases'/min_key/'summary.json'
   if not min_path.exists(): raise RuntimeError(f'Run --stage corridors_charge_sites first; missing {min_path}')
   mins=json.loads(min_path.read_text(encoding='utf-8-sig'))
   capmin=float(mins['battery_capacity_kWh'])
   candidate=next((c for c in [423,513,600,750] if c+1e-6>=capmin),None)
   if candidate is None:
    results.append({'corridor':rf.stem,'minimum_capacity_kWh':capmin,'selected_standard_kWh':None,'feasible':False,'reason':'No available standard capacity at or above proven minimum'}); continue
   sites=positive_charge_sites_from_plan(plan_for(rf))
   s=solve_fixed_capacity(f'corridor_{rf.stem}_qsites_standard_{candidate}kWh',rf,sites,candidate)
   results.append({'corridor':rf.stem,'actual_positive_charge_site_count':len(sites),
    'minimum_capacity_kWh':capmin,'theoretical_lower_bound_kWh':mins.get('theoretical_capacity_lower_bound_kWh'),
    'selected_standard_kWh':candidate,'feasible':s.get('solver',{}).get('termination_condition')=='optimal' and s.get('post_charge_capacity_ok',False),
    'solver_status':s.get('solver',{}).get('termination_condition'),'optimality_gap':s.get('solver',{}).get('relative_gap'),
    'UEC_yuan_per_km':s.get('vehicle_UEC_yuan_per_km'),'charge_stops':s.get('positive_charge_stops'),
    'total_battery_charge_kWh':s.get('total_battery_side_charge_kWh'),'charge_time_h':s.get('charge_time_h'),
    'transport_time_h':s.get('transport_time_h'),'terminal_SOC_kWh':s.get('soc_terminal_kWh'),
    'station_markers_km':s.get('fixed_station_markers_km')})
   checkpoint['charge_site_packs_last_completed']=rf.stem; checkpoint['charge_site_packs_rows']=results; save_checkpoint()
  pd.DataFrame(results).to_csv(OUT/'commercial_pack_feasibility_35_charge_sites.csv',index=False,encoding='utf-8-sig')
 checkpoint['last_stage_completed']=args.stage; checkpoint['status']='stage_complete'; save_checkpoint()
 print(json.dumps({'stage':args.stage,'checkpoint':str(CHECKPOINT),'cases_completed':sum(v.get('stage')=='complete' for v in checkpoint['cases'].values()),'last_stage_completed':checkpoint.get('last_stage_completed')},ensure_ascii=False,indent=2))

if __name__=='__main__': main()
