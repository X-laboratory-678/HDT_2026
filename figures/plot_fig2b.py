from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import pandas as pd
import matplotlib.pyplot as plt
import numpy as np
import re
from pathlib import Path
from matplotlib.ticker import MaxNLocator

# ================= Global style =================
plt.rcParams['font.family'] = 'Arial'
plt.rcParams['font.size'] = 10.5
plt.rcParams['axes.linewidth'] = 0.9
plt.rcParams['xtick.direction'] = 'out'
plt.rcParams['ytick.direction'] = 'out'
plt.rcParams['xtick.major.width'] = 0.8
plt.rcParams['ytick.major.width'] = 0.8
plt.rcParams['xtick.major.size'] = 3.0
plt.rcParams['ytick.major.size'] = 3.0
plt.rcParams['pdf.fonttype'] = 42
plt.rcParams['ps.fonttype'] = 42


def simplify_route_label(route):
    """
    Convert route labels such as:
    g36NingLuo / G36NingLuo -> G36
    """
    route_str = str(route).strip()
    match = re.match(r'^[gG](\d+)', route_str)
    if match:
        return f"G{int(match.group(1))}"
    return route_str


# --- 1. Read original plotting data and revised results ---
BASE_DIR = Path(__file__).resolve().parent
ORIGINAL_FILE = BASE_DIR / 'p2b.csv'
RESULT_FILE = BASE_DIR / '35走廊完整经济性对照表_中文列名.csv'

original = pd.read_csv(ORIGINAL_FILE, encoding='utf-8-sig')
results = pd.read_csv(RESULT_FILE, encoding='utf-8-sig')

required_original = ['Route_ID', 'total_dist_km', 'Truck_Traffic',
                     'UEC_es', 'UEC_youhua', 'UEC_chaiyou']
required_results = ['走廊编号', '原论文柴油车UEC_元每km',
                    '新终端SOC匹配基线UEC_元每km', '容量约束修正OCP_元每km']
for table, required, filename in [(original, required_original, ORIGINAL_FILE),
                                   (results, required_results, RESULT_FILE)]:
    missing = [c for c in required if c not in table.columns]
    if missing:
        raise ValueError(f'{filename.name}: missing columns {missing}')

# Match by highway ID, not by row position (e.g., g36NingLuo -> G36).
original['_route_key'] = original['Route_ID'].map(simplify_route_label)
results['_route_key'] = results['走廊编号'].map(simplify_route_label)
for table in (original, results):
    if not table['_route_key'].str.fullmatch(r'G\d+').all():
        raise ValueError('Invalid highway ID.')
    if len(table) != 35 or table['_route_key'].duplicated().any():
        raise ValueError('Expected 35 unique highway IDs in each input file.')
if set(original['_route_key']) != set(results['_route_key']):
    raise ValueError('Highway IDs do not match between the two input files.')

new_uec = results[['_route_key'] + required_results[1:]].rename(columns={
    '原论文柴油车UEC_元每km': '_diesel_check',
    '新终端SOC匹配基线UEC_元每km': '_baseline_new',
    '容量约束修正OCP_元每km': '_ocp_new',
})
df = original.merge(new_uec, on='_route_key', how='left',
                    sort=False, validate='one_to_one')
for c in ['UEC_chaiyou', '_diesel_check', '_baseline_new', '_ocp_new',
          'total_dist_km', 'Truck_Traffic']:
    df[c] = pd.to_numeric(df[c], errors='raise')
    if not np.isfinite(df[c]).all():
        raise ValueError(f'Invalid numerical values in {c}.')

# Preserve the original diesel comparator, distance and traffic data.
if not np.allclose(df['UEC_chaiyou'], df['_diesel_check'], rtol=0, atol=1e-8):
    raise ValueError('Diesel UEC values differ from the original plotting file.')

df['UEC_es'] = df['_baseline_new']
df['UEC_youhua'] = df['_ocp_new']
df = df.drop(columns=['_route_key', '_diesel_check', '_baseline_new', '_ocp_new'])

# Verify the revised economic comparison before plotting.
n_baseline = int((df['UEC_es'] < df['UEC_chaiyou']).sum())
n_ocp = int((df['UEC_youhua'] < df['UEC_chaiyou']).sum())
if (n_baseline, n_ocp) != (1, 18):
    raise ValueError(f'Unexpected competitiveness counts: {n_baseline}, {n_ocp}.')
print(f'HBET without OCP: mean UEC = {df["UEC_es"].mean():.6f}; below HDDT = {n_baseline}/35')
print(f'HBET with OCP:    mean UEC = {df["UEC_youhua"].mean():.6f}; below HDDT = {n_ocp}/35')

# Save a separate plotting dataset; never overwrite p2b.csv.
df.to_csv(BASE_DIR / 'p2b_revised.csv', index=False, encoding='utf-8-sig')

# --- 2. Data processing ---
# Sort by route length
df_sorted = df.sort_values(by='total_dist_km', ascending=True).reset_index(drop=True)

# UEC differences relative to HDDT
df_sorted['Diff_HBET_vs_HDDT'] = df_sorted['UEC_es'] - df_sorted['UEC_chaiyou']
df_sorted['Diff_HBET_OCP_vs_HDDT'] = df_sorted['UEC_youhua'] - df_sorted['UEC_chaiyou']

# Simplified route labels: keep only Gxx
df_sorted['Route_ID_display'] = df_sorted['Route_ID'].apply(simplify_route_label)

# --- 3. Plot ---
fig, axes = plt.subplots(
    3, 1,
    figsize=(8.6, 8.0),
    sharex=True,
    gridspec_kw={'height_ratios': [1.15, 1.0, 1.15]}
)

plt.subplots_adjust(left=0.13, right=0.995, top=0.85, bottom=0.08, hspace=0.06)

x = np.arange(len(df_sorted))
width_top = 0.34
width_bottom = 0.58

# ==========================================
# Panel 1: UEC Difference
# ==========================================
ax1 = axes[0]

ax1.bar(
    x - width_top / 2,
    df_sorted['Diff_HBET_vs_HDDT'],
    width_top,
    label='HBET vs HDDT',
    color='#A8D47E',
    edgecolor='none',
    zorder=3
)

ax1.bar(
    x + width_top / 2,
    df_sorted['Diff_HBET_OCP_vs_HDDT'],
    width_top,
    label='HBET + OCP vs HDDT',
    color='#33A02C',
    edgecolor='none',
    zorder=3
)

ax1.axhline(0, color='black', linewidth=0.8, zorder=2)

ax1.set_ylabel('UEC Difference\n(CNY/km)', fontsize=13.5)
# Place the legend in its own row above the route labels.
handles, labels = ax1.get_legend_handles_labels()
legend = fig.legend(
    handles, labels,
    loc='upper center',
    bbox_to_anchor=((0.13 + 0.995) / 2, 0.985),
    ncol=2,
    frameon=False,
    fontsize=12.5,
    handlelength=1.8,
    handletextpad=0.6,
    columnspacing=2.0,
    borderaxespad=0.0
)

# Move x labels to top
ax1.xaxis.set_ticks_position('top')
ax1.set_xticks(x)
ax1.set_xticklabels(df_sorted['Route_ID_display'], fontsize=11.5)

plt.setp(
    ax1.xaxis.get_majorticklabels(),
    rotation=63,
    ha='left',
    rotation_mode='anchor'
)

ax1.tick_params(
    axis='x',
    top=True,
    labeltop=True,
    bottom=False,
    labelbottom=False,
    pad=1.5,
    labelsize=11.5
)
ax1.tick_params(axis='y', labelsize=12.5)
ax1.yaxis.set_major_locator(MaxNLocator(nbins=6))

# ==========================================
# Panel 2: Route length
# ==========================================
ax2 = axes[1]
ax2.bar(
    x,
    df_sorted['total_dist_km'],
    width=width_bottom,
    color='#D95F02',
    edgecolor='none'
)
ax2.set_ylabel('Length (km)', fontsize=13.5)
ax2.tick_params(axis='y', labelsize=12.5)
ax2.yaxis.set_major_locator(MaxNLocator(nbins=6, integer=True))

# ==========================================
# Panel 3: Truck traffic
# ==========================================
ax3 = axes[2]
ax3.bar(
    x,
    df_sorted['Truck_Traffic'],
    width=width_bottom,
    color='#7570B3',
    edgecolor='none'
)
ax3.set_ylabel('Truck Traffic\n(veh/day)', fontsize=13.5)
ax3.tick_params(axis='y', labelsize=12.5)
ax3.yaxis.set_major_locator(MaxNLocator(nbins=6, integer=True))

# ==========================================
# Style cleanup
# ==========================================
for i, ax in enumerate(axes):
    ax.spines['right'].set_visible(False)
    ax.spines['left'].set_visible(True)
    ax.spines['top'].set_visible(False)

    if i == 0:
        # Top panel: keep only left spine; zero line already drawn by axhline
        ax.spines['bottom'].set_visible(False)

    elif i == 1:
        # Middle panel: keep bottom spine so the x-axis horizontal line is visible
        ax.spines['bottom'].set_visible(True)
        ax.tick_params(axis='x', bottom=False, labelbottom=False, top=False)

    else:
        # Bottom panel: keep bottom spine
        ax.spines['bottom'].set_visible(True)
        ax.tick_params(axis='x', bottom=False, labelbottom=False, top=False)

# Compact the gap between the legend and the highway labels.
# Measure the rendered text so this also works with different font installations.
fig.canvas.draw()
renderer = fig.canvas.get_renderer()
label_top = max(t.get_window_extent(renderer).y1
                for t in ax1.get_xticklabels() if t.get_visible())
legend_bottom = legend.get_window_extent(renderer).y0
target_gap = 5.0 * fig.dpi / 72.0  # 5 points
new_top = fig.subplotpars.top + (legend_bottom - label_top - target_gap) / fig.bbox.height
fig.subplots_adjust(top=new_top)

# --- Save revised figures without overwriting the original figures ---
plt.savefig(BASE_DIR / 'p2b_compact.png', dpi=800, bbox_inches='tight')
plt.savefig(BASE_DIR / 'p2b_compact.pdf', bbox_inches='tight')
print('Saved: p2b_revised.csv, p2b_compact.png, p2b_compact.pdf')

plt.show()