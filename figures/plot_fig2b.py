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


# --- 1. Read final comparison results and the diesel benchmark ---
BASE_DIR = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[3]
DIESEL_FILE = BASE_DIR / 'p2b.csv'
RESULT_FILE = ROOT / 'results' / 'economic' / 'comparison.csv'

diesel = pd.read_csv(DIESEL_FILE, encoding='utf-8-sig')
results = pd.read_csv(RESULT_FILE, encoding='utf-8-sig')
required_diesel = ['Route_ID', 'total_dist_km', 'Truck_Traffic',
                   'HDDT_diesel_benchmark_UEC_CNY_per_km']
required_results = ['corridor_id', 'SOC_threshold_baseline_UEC_CNY_per_km',
                    'capacity_corrected_OCP_UEC_CNY_per_km',
                    'HDDT_diesel_benchmark_UEC_CNY_per_km']
for table, required, filename in [(diesel, required_diesel, DIESEL_FILE),
                                  (results, required_results, RESULT_FILE)]:
    missing = [c for c in required if c not in table.columns]
    if missing:
        raise ValueError(f'{filename.name}: missing columns {missing}')

def route_key(route):
    match = re.match(r'^[gG]\s*0*(\d+)', str(route).strip())
    if not match:
        raise ValueError(f'Invalid corridor identifier: {route!r}')
    return f"G{int(match.group(1))}"

diesel['_route_key'] = diesel['Route_ID'].map(route_key)
results['_route_key'] = results['corridor_id'].map(route_key)
for table, filename in [(diesel, DIESEL_FILE), (results, RESULT_FILE)]:
    if len(table) != 35 or table['_route_key'].duplicated().any():
        raise ValueError(f'{filename.name}: expected 35 unique corridor records')
if set(diesel['_route_key']) != set(results['_route_key']):
    raise ValueError('Corridor IDs do not match between the diesel and final results tables.')
merged = diesel.merge(results[['_route_key', 'SOC_threshold_baseline_UEC_CNY_per_km',
                               'capacity_corrected_OCP_UEC_CNY_per_km',
                               'HDDT_diesel_benchmark_UEC_CNY_per_km']],
                      on='_route_key', how='left', validate='one_to_one', suffixes=('_input', '_result'))
for col in ['HDDT_diesel_benchmark_UEC_CNY_per_km_input',
            'HDDT_diesel_benchmark_UEC_CNY_per_km_result']:
    merged[col] = pd.to_numeric(merged[col], errors='raise')
if not np.allclose(merged['HDDT_diesel_benchmark_UEC_CNY_per_km_input'],
                   merged['HDDT_diesel_benchmark_UEC_CNY_per_km_result'], rtol=0, atol=1e-10):
    raise ValueError('Diesel benchmark differs between the input and final result tables.')
df = pd.DataFrame({
    'Route_ID': merged['Route_ID'],
    'total_dist_km': pd.to_numeric(merged['total_dist_km'], errors='raise'),
    'Truck_Traffic': pd.to_numeric(merged['Truck_Traffic'], errors='raise'),
    'SOC_threshold_baseline_UEC_CNY_per_km': pd.to_numeric(merged['SOC_threshold_baseline_UEC_CNY_per_km'], errors='raise'),
    'capacity_corrected_OCP_UEC_CNY_per_km': pd.to_numeric(merged['capacity_corrected_OCP_UEC_CNY_per_km'], errors='raise'),
    'HDDT_diesel_benchmark_UEC_CNY_per_km': merged['HDDT_diesel_benchmark_UEC_CNY_per_km_input'],
})
for col in ['total_dist_km', 'Truck_Traffic', 'SOC_threshold_baseline_UEC_CNY_per_km',
            'capacity_corrected_OCP_UEC_CNY_per_km', 'HDDT_diesel_benchmark_UEC_CNY_per_km']:
    if not np.isfinite(df[col].to_numpy(dtype=float)).all():
        raise ValueError(f'Non-finite values in {col}.')

n_baseline = int((df['SOC_threshold_baseline_UEC_CNY_per_km'] < df['HDDT_diesel_benchmark_UEC_CNY_per_km']).sum())
n_ocp = int((df['capacity_corrected_OCP_UEC_CNY_per_km'] < df['HDDT_diesel_benchmark_UEC_CNY_per_km']).sum())
if (n_baseline, n_ocp) != (1, 18):
    raise ValueError(f'Unexpected competitiveness counts: {n_baseline}, {n_ocp}.')
print(f'HBET without OCP: mean UEC = {df["SOC_threshold_baseline_UEC_CNY_per_km"].mean():.6f}; below HDDT = {n_baseline}/35')
print(f'HBET with OCP:    mean UEC = {df["capacity_corrected_OCP_UEC_CNY_per_km"].mean():.6f}; below HDDT = {n_ocp}/35')
df.to_csv(BASE_DIR / 'p2b_revised.csv', index=False, encoding='utf-8-sig')

# --- 2. Data processing ---
# Sort by route length
df_sorted = df.sort_values(by='total_dist_km', ascending=True).reset_index(drop=True)

# UEC differences relative to HDDT
df_sorted['Diff_HBET_vs_HDDT'] = (df_sorted['SOC_threshold_baseline_UEC_CNY_per_km']
                                  - df_sorted['HDDT_diesel_benchmark_UEC_CNY_per_km'])
df_sorted['Diff_HBET_OCP_vs_HDDT'] = (df_sorted['capacity_corrected_OCP_UEC_CNY_per_km']
                                      - df_sorted['HDDT_diesel_benchmark_UEC_CNY_per_km'])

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
