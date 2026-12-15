"""Stage an isolated working tree; this script does not execute a research module."""
from pathlib import Path
import argparse, csv, hashlib, json, re, shutil
ROOT=Path(__file__).resolve().parent
OCP_OUT="py/UECstation/reviewer3_comment1_full35_capacity/results/ocp_capacity_corrected/"
SUP="revision/goal_21/supplement/"
def contained(parent,name):
 p=(parent/name).resolve()
 if not p.is_relative_to(parent.resolve()): raise ValueError(f"Path escapes workspace: {name}")
 return p
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 ap=argparse.ArgumentParser(description=__doc__)
 ap.add_argument("name",help="Fresh working-tree name")
 ap.add_argument("--profile",choices=["saved","g2","ocp","delivery"],default="saved")
 args=ap.parse_args()
 if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,50}",args.name): ap.error("Use letters, digits, underscores and hyphens")
 layout=json.loads((ROOT/"run_layout.json").read_text(encoding="utf-8-sig"))
 cases=json.loads((ROOT/"data/parameters/delivery_cases.json").read_text(encoding="utf-8-sig"))
 files=dict(layout["files"])
 missing=[]; routes={c["route_file"] for c in cases}
 for local,work,expected in layout["local_inputs"]:
  src=contained(ROOT,local); isroute=local.startswith("data/local/routes/")
  required=(args.profile!="saved" and local=="data/local/prices.csv" or isroute and
            (args.profile=="ocp" or args.profile=="delivery" and work in routes or args.profile=="g2" and src.name=="g2京沪高速.csv"))
  if not src.is_file():
   if required: missing.append(local)
   continue
  if digest(src)!=expected: ap.error(f"Input differs from the recorded study file: {local}")
  files[work]=local
 if missing: ap.error("Missing authorized local inputs:\n"+"\n".join(missing))
 runroot=contained(ROOT,"runs"); folder=contained(runroot,args.name)
 if folder.exists(): ap.error("Choose a fresh run name to preserve earlier files")
 folder.mkdir(parents=True,exist_ok=False)
 for work,local in files.items():
  if args.profile=="delivery" and work==SUP+"all_tightened_revalidation_results.csv": continue
  if args.profile=="ocp" and work.startswith(OCP_OUT): continue
  if args.profile=="g2" and work.startswith("revision/goal_13/results/"): continue
  dst=contained(folder,work);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(contained(ROOT,local),dst)
 by_archive={}
 for item in layout["archives"]: by_archive.setdefault(item["archive"],[]).append(item)
 for archive,items in by_archive.items():
  if args.profile=="ocp" and all(item["work"].startswith(OCP_OUT) for item in items): continue
  grouped={item["file"]:[] for item in items}
  with contained(ROOT,archive).open(encoding="utf-8-sig",newline="") as h:
   for row in csv.DictReader(h):
    if row["_archive_file"] in grouped: grouped[row["_archive_file"]].append(row)
  for item in items:
   rows=grouped[item["file"]]
   if not rows: raise ValueError(f"No rows for archived file {item['file']}")
   fields=json.loads(rows[0]["_archive_fields"])
   if any(json.loads(row["_archive_fields"])!=fields for row in rows): raise ValueError("Inconsistent archived schema")
   dst=contained(folder,item["work"]);dst.parent.mkdir(parents=True,exist_ok=True)
   with dst.open("w",encoding="utf-8-sig",newline="") as h:
    writer=csv.DictWriter(h,fieldnames=fields,extrasaction="ignore");writer.writeheader()
    for row in rows: writer.writerow({key:row.get(key,"") for key in fields})
 if args.profile=="delivery":
  with (ROOT/"results/delivery_window/all_results.csv").open(encoding="utf-8-sig",newline="") as h:
   witness={(r["corridor_id"],r["mode"],int(r["grace_period_pct"])) for r in csv.DictReader(h) if r["source"].startswith("nested-set")}
  if len(witness)!=22 or len(cases)!=264: raise ValueError("Unexpected delivery case or witness count")
  source=contained(folder,SUP+"fig4_final_validated_plot_data.csv")
  with source.open(encoding="utf-8-sig",newline="") as h:
   reader=csv.DictReader(h); fields=reader.fieldnames; proofs=[r for r in reader if (r["corridor_id"],r["mode"],int(r["grace_period_pct"])) in witness]
  if len(proofs)!=22: raise ValueError("Missing nested witness rows")
  witness_path=contained(folder,SUP+"witness_inputs.csv");witness_path.parent.mkdir(parents=True,exist_ok=True)
  with witness_path.open("x",encoding="utf-8-sig",newline="") as h:
   writer=csv.DictWriter(h,fieldnames=fields);writer.writeheader();writer.writerows(proofs)
  for case in cases:
   p=contained(folder,"revision/goal_21/cases/"+case["case_key"]+".json");p.parent.mkdir(parents=True,exist_ok=True)
   p.write_text(json.dumps(case,ensure_ascii=False),encoding="utf-8")
 (folder/".hdt_run").write_text(args.profile,encoding="utf-8")
 print(f"Staged {args.profile} working tree: {folder}")
 print("Only copies and route-file expansion were performed; no research model was run.")
if __name__=="__main__": main()
