from __future__ import annotations
from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
from pathlib import Path
import hashlib
import math
import runpy
import tempfile
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd
import pymupdf as fitz
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
GOAL29 = ROOT / "revision" / "goal_29"
OUT = Path(__file__).resolve().parent
SUMMARY_PATH = GOAL29 / "sensitivity_summary.csv"
CORRIDOR_PATH = GOAL29 / "sensitivity_corridor_results.csv"
BASELINE_PATH = GOAL29 / "baseline_verification.csv"
PDF_PATH = OUT / "environmental_sensitivity_v3.pdf"
PNG_PATH = OUT / "environmental_sensitivity_v3.png"
REPORT_PATH = OUT / "figure_layout_verification_v3.md"
FONT_FALLBACKS = ["Arial", "Helvetica", "DejaVu Sans"]
# Fig. 5's HBET / HBET+OCP colors are mapped to Without / With OCP.
COLORS = {"SOC-threshold baseline": "#5AA6D1", "OCP": "#264B96",
          "reference": "#333333", "grid": "#D9DDE3", "separator": "#D7DCE2"}
LABELS = {"SOC-threshold baseline": "Without OCP", "OCP": "With OCP"}
OPS = ["SOC-threshold baseline", "OCP"]
PARAMS = [
    {"key":"A_energy","title":"Vehicle energy consumption","group_label":"Energy consumption\n(×)","levels":[0.9,1.0,1.1],"ticks":["0.9","1.0","1.1"]},
    {"key":"B_payload_loss_offset","title":"Payload loss","group_label":"Payload loss\n(t)","levels":[-1.0,0.0,1.0],"ticks":["-1","Ref.","+1"]},
    {"key":"C_efficiency","title":"Charging efficiency","group_label":"Charging efficiency\n(%)","levels":[0.90,0.95,0.98],"ticks":["90","95","98"]},
    {"key":"D_grid_factor","title":"Grid emission factor","group_label":"Grid emission factor\n(×)","levels":[0.8,1.0,1.2],"ticks":["0.8","1.0","1.2"]},
]
SUMCOL = {"vkm":"平均车辆公里排放_kgCO2_per_km","tkm":"平均吨公里排放_gCO2_per_tkm",
          "vcount":"车辆公里低于柴油走廊数","tcount":"吨公里低于柴油走廊数"}
DETCOL = {"vkm":"ScopeB车辆公里排放_kgCO2_per_km","tkm":"ScopeB吨公里排放_gCO2_per_tkm",
          "vcount":"车辆公里严格低于柴油","tcount":"吨公里严格低于柴油"}
DIESEL_VKM = 1.018
DIESEL_TKM = 1.018 / 26.4 * 1000
FIGSIZE = (7.4, 4.8)
FONTSIZE, TITLESIZE, TICKSIZE = 7.0, 8.0, 6.2
LINEWIDTH, MARKERSIZE = 1.15, 3.4
GROUP_GAP = 3.6
V2_LAYOUT = {"left":0.105,"right":0.99,"bottom":0.27,"top":0.89,
             "wspace":0.31,"hspace":0.46}


def set_style():
    plt.rcParams.update({
        "font.family":"sans-serif", "font.sans-serif":FONT_FALLBACKS,
        "font.size":FONTSIZE, "axes.titlesize":TITLESIZE,
        "axes.labelsize":7.0, "xtick.labelsize":TICKSIZE, "ytick.labelsize":TICKSIZE,
        "legend.fontsize":7.0, "axes.linewidth":0.7, "xtick.direction":"out",
        "ytick.direction":"out", "xtick.major.width":0.7, "ytick.major.width":0.7,
        "xtick.major.size":2.5, "ytick.major.size":2.5,
        "pdf.fonttype":42, "ps.fonttype":42, "savefig.transparent":False,
        "savefig.facecolor":"white", "figure.facecolor":"white", "axes.facecolor":"white",
    })


def sha256_file(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):
            digest.update(block)
    return digest.hexdigest()


def axes_area_fraction(layout):
    width=(layout["right"]-layout["left"])/(2+layout["wspace"])
    height=(layout["top"]-layout["bottom"])/(2+layout["hspace"])
    return 4*width*height


def pdf_spacing_metrics(path,tick_label):
    with fitz.open(path) as doc:
        page=doc[0]
        top_title=min(page.search_for("Mean vehicle-kilometre emissions"),key=lambda b:b.y0)
        legend=max(page.search_for("Diesel reference"),key=lambda b:b.y1)
        ticks=sorted([b for b in page.search_for(tick_label) if b.y0>page.rect.height*0.7],key=lambda b:b.x0)
        groups=sorted(page.search_for("Payload loss"),key=lambda b:b.x0)
        if len(ticks)!=2 or len(groups)!=2:
            raise ValueError(f"Cannot compare bottom label spacing in {path}")
        group_units=[b for token in ["(×)","(t)","(%)"] for b in page.search_for(token)]
        words=page.get_text("words")
        return {
            "page_width_pt":page.rect.width,
            "page_height_pt":page.rect.height,
            "legend_title_gap_pt":top_title.y0-legend.y1,
            "tick_group_gap_pt":sum(g.y0-t.y1 for t,g in zip(ticks,groups))/2,
            "top_text_pad_pt":min(w[1] for w in words),
            "bottom_text_pad_pt":page.rect.height-max(b.y1 for b in group_units),
            "y_axis_title_count":len(page.search_for("Number of corridors below HDDT benchmark")),
        }


def validate(summary, details, baseline_file):
    required = {"参数族","情景值","运行方案","走廊数",*SUMCOL.values()}
    required_detail = {"参数族","情景值","运行方案","走廊编号",*DETCOL.values()}
    if not required.issubset(summary.columns):
        raise ValueError(f"Missing summary fields {required-set(summary.columns)}")
    if not required_detail.issubset(details.columns):
        raise ValueError(f"Missing corridor fields {required_detail-set(details.columns)}")
    if len(summary)!=24 or len(details)!=840 or len(baseline_file)!=70:
        raise ValueError("Expected 24 summary, 840 corridor, and 70 baseline rows.")
    if set(summary["运行方案"])!=set(OPS) or set(details["运行方案"])!=set(OPS):
        raise ValueError("Unexpected operation labels.")
    checks={}
    for p in PARAMS:
        s=summary.loc[summary["参数族"].eq(p["key"])]
        d=details.loc[details["参数族"].eq(p["key"])]
        if len(s)!=6 or len(d)!=210 or set(s["情景值"].astype(float))!=set(p["levels"]):
            raise ValueError(f"Incomplete parameter family: {p['key']}")
        for value in p["levels"]:
            ss=s.loc[np.isclose(s["情景值"].astype(float),value)]
            dd=d.loc[np.isclose(d["情景值"].astype(float),value)]
            if len(ss)!=2 or len(dd)!=70:
                raise ValueError(f"Incomplete setting {p['key']}={value}")
            for op in OPS:
                sr=ss.loc[ss["运行方案"].eq(op)]
                dr=dd.loc[dd["运行方案"].eq(op)]
                if len(sr)!=1 or len(dr)!=35 or dr["走廊编号"].nunique()!=35:
                    raise ValueError(f"Not 35 unique corridors: {p['key']} {value} {op}")
                r=sr.iloc[0]
                for metric in ("vkm","tkm"):
                    mean=dr[DETCOL[metric]].mean()
                    if not math.isclose(mean,float(r[SUMCOL[metric]]),rel_tol=0,abs_tol=5e-10):
                        raise ValueError(f"Summary mean mismatch: {p['key']} {value} {op} {metric}")
                if int(dr[DETCOL["vcount"]].astype(bool).sum())!=int(r[SUMCOL["vcount"]]):
                    raise ValueError("Vehicle-km count mismatch.")
                if int(dr[DETCOL["tcount"]].astype(bool).sum())!=int(r[SUMCOL["tcount"]]):
                    raise ValueError("Tonne-km count mismatch.")
        checks[p["key"]]=210
    base_levels={"A_energy":1.0,"B_payload_loss_offset":0.0,"C_efficiency":0.95,"D_grid_factor":1.0}
    baseline_columns={"vkm":"ScopeB车辆公里排放_kgCO2_per_km",
                      "tkm":"ScopeB吨公里排放_kgCO2_per_tkm"}
    baseline_checks={}
    for op in OPS:
        base_rows=baseline_file.loc[baseline_file["运行方案"].eq(op)]
        if len(base_rows)!=35 or base_rows["走廊编号"].nunique()!=35:
            raise ValueError(f"Baseline file does not contain 35 unique corridors for {op}")
        expected={"vkm":float(base_rows[baseline_columns["vkm"]].mean()),
                  "tkm":float(base_rows[baseline_columns["tkm"]].mean()*1000),
                  "vcount":int((base_rows[baseline_columns["vkm"]].astype(float) <
                                base_rows["柴油参考车辆公里排放_kgCO2_per_km"].astype(float)).sum()),
                  "tcount":int((base_rows[baseline_columns["tkm"]].astype(float) <
                                base_rows["柴油参考吨公里排放_kgCO2_per_tkm"].astype(float)).sum())}
        rows=[]
        for p in PARAMS:
            r=summary.loc[summary["参数族"].eq(p["key"]) &
                          np.isclose(summary["情景值"].astype(float),base_levels[p["key"]]) &
                          summary["运行方案"].eq(op)]
            if len(r)!=1: raise ValueError(f"Baseline missing for {p['key']} {op}")
            rows.append(r.iloc[0])
        vals={}
        for m,expected_value in expected.items():
            got=[float(r[SUMCOL[m]]) for r in rows]
            if max(got)-min(got)>5e-10 or not math.isclose(got[0],expected_value,abs_tol=1e-6):
                raise ValueError(f"Reference settings disagree for {op} {m}: {got}")
            vals[m]=got[0]
        baseline_checks[op]=vals
    return {"summary_rows":len(summary),"corridor_rows":len(details),
            "corridor_rows_per_family":checks,"baseline_checks":baseline_checks}


def make_plot_data(summary):
    out=[]
    for pi,p in enumerate(PARAMS):
        for li,(level,tick) in enumerate(zip(p["levels"],p["ticks"])):
            for op in OPS:
                r=summary.loc[summary["参数族"].eq(p["key"]) &
                              np.isclose(summary["情景值"].astype(float),level) &
                              summary["运行方案"].eq(op)]
                if len(r)!=1: raise ValueError(f"Ambiguous plotted value {p['key']} {level} {op}")
                r=r.iloc[0]
                out.append({"parameter_family":p["key"],"parameter_title":p["title"],
                            "scenario_value":level,"scenario_label":tick,"operation":op,
                            "x_position":pi*GROUP_GAP+li,"vkm":float(r[SUMCOL["vkm"]]),
                            "tkm":float(r[SUMCOL["tkm"]]),
                            "vcount":int(r[SUMCOL["vcount"]]),"tcount":int(r[SUMCOL["tcount"]])})
    return pd.DataFrame(out)


def panel(ax,data,key,label,ylabel,reference=None,show_x_labels=False):
    # Very pale baseline bands sit behind all curves and markers.
    for pi,p in enumerate(PARAMS):
        baseline_x=pi*GROUP_GAP+1
        ax.axvspan(baseline_x-0.34,baseline_x+0.34,
                   facecolor="#F1F3F4",edgecolor="none",zorder=0)
    for pi,p in enumerate(PARAMS):
        subset=data.loc[data["parameter_family"].eq(p["key"])]
        for op in OPS:
            rows=subset.loc[subset["operation"].eq(op)].sort_values("x_position")
            ax.plot(rows["x_position"],rows[key],color=COLORS[op],linewidth=LINEWIDTH,
                    marker="s" if op==OPS[0] else "o",markersize=MARKERSIZE,
                    markerfacecolor=COLORS[op],markeredgecolor=COLORS[op],
                    markeredgewidth=0.45,zorder=3)
        if pi<3:
            ax.axvline(pi*GROUP_GAP+(GROUP_GAP+2)/2,color=COLORS["separator"],linewidth=0.7,zorder=1)
        if show_x_labels:
            ax.text(pi*GROUP_GAP+1,-0.18,p["group_label"],
                    transform=ax.get_xaxis_transform(),ha="center",va="top",
                    fontsize=6.1,color="#30343B",linespacing=1.32)
    if show_x_labels:
        all_ticks=[(pi*GROUP_GAP+i,tick) for pi,p in enumerate(PARAMS) for i,tick in enumerate(p["ticks"])]
        ax.set_xticks([x for x,_ in all_ticks],labels=[tick for _,tick in all_ticks])
        ax.tick_params(axis="x",labelbottom=True,pad=2.5)
    else:
        ax.tick_params(axis="x",labelbottom=False)
    if reference is not None:
        ax.axhline(reference,color="#555555",linestyle=(0,(3,2)),linewidth=1.0,zorder=1)
    if ylabel:
        ax.set_ylabel(ylabel,labelpad=3)
    ax.set_xlim(-0.65,3*GROUP_GAP+2.65)
    ax.grid(axis="y",color=COLORS["grid"],linewidth=0.45)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(axis="x",pad=2)
    ax.set_title(label,loc="left",pad=5,fontweight="bold")
    if key in ("vcount","tcount"):
        ax.set_ylim(0,36.5)
        ax.set_yticks([0,5,10,15,20,25,30,35])
    else:
        values=data[key].astype(float).to_numpy()
        low=min(float(values.min()),float(reference))
        high=max(float(values.max()),float(reference))
        pad=max((high-low)*0.11,abs(float(reference))*0.015)
        ax.set_ylim(low-pad,high+pad)


def main():
    set_style()
    input_paths=[SUMMARY_PATH,CORRIDOR_PATH,BASELINE_PATH]
    input_hashes_before={str(p):sha256_file(p) for p in input_paths}
    summary=pd.read_csv(SUMMARY_PATH,encoding="utf-8-sig")
    details=pd.read_csv(CORRIDOR_PATH,encoding="utf-8-sig")
    baseline_file=pd.read_csv(BASELINE_PATH,encoding="utf-8-sig")
    audit=validate(summary,details,baseline_file)
    data=make_plot_data(summary)
    fig,axes=plt.subplots(2,2,figsize=FIGSIZE,sharex=True)
    panel(axes[0,0],data,"vkm","a  Mean vehicle-kilometre emissions",
          "Mean emission intensity (kg CO2/km)",DIESEL_VKM,show_x_labels=False)
    panel(axes[0,1],data,"tkm","b  Mean tonne-kilometre emissions",
          "Mean emission intensity (g CO2/(t·km))",DIESEL_TKM,show_x_labels=False)
    panel(axes[1,0],data,"vcount","c  Vehicle-kilometre competitiveness",
          "Number of corridors below HDDT benchmark",show_x_labels=True)
    panel(axes[1,1],data,"tcount","d  Tonne-kilometre competitiveness",
          None,show_x_labels=True)
    handles=[
        Line2D([0],[0],color=COLORS[OPS[0]],marker="s",markerfacecolor=COLORS[OPS[0]],
               markeredgecolor=COLORS[OPS[0]],linewidth=LINEWIDTH,markersize=MARKERSIZE,
               label="Without OCP"),
        Line2D([0],[0],color=COLORS["OCP"],marker="o",markerfacecolor=COLORS["OCP"],
               markeredgecolor=COLORS["OCP"],linewidth=LINEWIDTH,markersize=MARKERSIZE,
               label="With OCP"),
        Line2D([0],[0],color="#555555",linestyle=(0,(3,2)),linewidth=1,
               label="Diesel reference"),
    ]
    fig.legend(handles=handles,loc="upper center",bbox_to_anchor=(0.5,0.995),ncol=3,
               frameon=False,handlelength=1.6,columnspacing=1.5)
    fig.subplots_adjust(left=0.10,right=0.98,bottom=0.16,top=0.89,wspace=0.20,hspace=0.18)
    axes_area_fraction_actual=sum(ax.get_position().width*ax.get_position().height for ax in axes.flat)
    fig.savefig(PDF_PATH,format="pdf",bbox_inches="tight",pad_inches=0.03,facecolor="white")
    fig.savefig(PNG_PATH,format="png",dpi=600,bbox_inches="tight",pad_inches=0.03,facecolor="white")
    plt.close(fig)
    with Image.open(PNG_PATH) as exported_png:
        png_width,png_height=exported_png.size
        png_dpi=exported_png.info.get("dpi",(600,600))

    with fitz.open(PDF_PATH) as pdf_doc:
        pdf_page_count=len(pdf_doc)
        if pdf_page_count!=1:
            raise ValueError(f"Expected one PDF page, found {pdf_page_count}")
        page=pdf_doc[0]
        pdf_text=page.get_text()
        raster_count=sum(len(p.get_images(full=True)) for p in pdf_doc)
        if raster_count:
            raise ValueError(f"PDF contains {raster_count} raster image object(s), expected vector-only output")
        expected_text=["Mean vehicle-kilometre emissions","Mean tonne-kilometre emissions",
                       "Vehicle-kilometre competitiveness","Tonne-kilometre competitiveness",
                       "Energy consumption","Payload loss","Charging efficiency",
                       "Grid emission factor","Ref.","Without OCP","With OCP"]
        missing=[token for token in expected_text if token not in pdf_text]
        if missing:
            raise ValueError(f"PDF text is missing expected labels: {missing}")
        text_bounds=page.rect
        text_words=page.get_text("words")
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines",[]):
                for span in line.get("spans",[]):
                    x0,y0,x1,y1=span["bbox"]
                    if x0<text_bounds.x0-0.5 or y0<text_bounds.y0-0.5 or x1>text_bounds.x1+0.5 or y1>text_bounds.y1+0.5:
                        raise ValueError(f"Text is outside the PDF page bounds: {span['text']}")
        overlapping_words=[]
        for i,word_a in enumerate(text_words):
            for word_b in text_words[i+1:]:
                overlap_x=max(0,min(word_a[2],word_b[2])-max(word_a[0],word_b[0]))
                overlap_y=max(0,min(word_a[3],word_b[3])-max(word_a[1],word_b[1]))
                if overlap_x>0.25 and overlap_y>0.25:
                    overlapping_words.append((word_a[4],word_b[4]))
        if overlapping_words:
            raise ValueError(f"PDF text boxes overlap: {overlapping_words[:12]}")
        with tempfile.TemporaryDirectory(prefix="goal29_v2_render_") as temp_dir:
            render_path=Path(temp_dir)/"environmental_sensitivity_v3_render.png"
            rendered=page.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
            rendered.save(render_path)
            with Image.open(render_path) as rendered_image:
                render_size=rendered_image.size
                if min(render_size)<500:
                    raise ValueError(f"Rendered PDF page is unexpectedly small: {render_size}")

    if input_hashes_before != {str(p):sha256_file(p) for p in input_paths}:
        raise RuntimeError("Input changed while plotting")

if __name__ == "__main__":
    main()
