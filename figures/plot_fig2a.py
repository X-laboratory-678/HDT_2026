from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import os
import pandas as pd
import matplotlib.pyplot as plt

# ================= Global style =================
plt.rcParams['font.family'] = 'Arial'
plt.rcParams['font.size'] = 10.5
plt.rcParams['axes.linewidth'] = 0.9
plt.rcParams['xtick.direction'] = 'out'
plt.rcParams['ytick.direction'] = 'out'
plt.rcParams['xtick.major.width'] = 0.8
plt.rcParams['ytick.major.width'] = 0.8
plt.rcParams['xtick.major.size'] = 3.2
plt.rcParams['ytick.major.size'] = 3.2
plt.rcParams['pdf.fonttype'] = 42
plt.rcParams['ps.fonttype'] = 42


def draw_p2a():
    # Read p2a.csv from the same directory as this script.
    work_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(work_dir, 'p2a.csv')
    if not os.path.exists(file_path):
        print(f"Error: cannot find {file_path}")
        return

    # ================= Data =================
    df = pd.read_csv(file_path)
    required_cols = [
        'Year', 'Route', 'Rated_Power_MW',
        'Unit_Cost_Gray', 'Unit_Cost_Yellow', 'Unit_Cost_Blue'
    ]
    missing_cols = [c for c in required_cols if c not in df.columns]
    if missing_cols:
        raise ValueError(f"Missing columns in p2a.csv: {missing_cols}")

    df_2025 = df[df['Year'] == 2025].copy()
    if df_2025.empty:
        print("No data for 2025.")
        return

    # A site must have positive installed power for cost weighting.
    numeric_cols = required_cols[2:]
    for col in numeric_cols:
        df_2025[col] = pd.to_numeric(df_2025[col], errors='raise')
    if df_2025[numeric_cols].isna().any().any():
        raise ValueError("The 2025 site data contain missing power/cost values.")
    if (df_2025['Rated_Power_MW'] <= 0).any():
        raise ValueError("Rated_Power_MW must be positive for every site.")

    # ================= Corridor-level aggregation =================
    # The original script kept only the first site per corridor.
    # Instead, sum the investments of ALL sites, then divide by their
    # total rated power. Preserve the original route order (sort=False).
    #
    # Source unit: 10,000 CNY/MW.
    # Site investment: unit cost * site rated power (10,000 CNY).
    # 100 x (10,000 CNY) = 1 million CNY.
    df_2025['Hardware_Investment'] = (
        df_2025['Unit_Cost_Gray'] * df_2025['Rated_Power_MW']
    )
    df_2025['Storage_Investment'] = (
        df_2025['Unit_Cost_Yellow'] * df_2025['Rated_Power_MW']
    )
    df_2025['Grid_Investment'] = (
        df_2025['Unit_Cost_Blue'] * df_2025['Rated_Power_MW']
    )

    df_plot = (
        df_2025.groupby('Route', sort=False)
        .agg(
            Site_Count=('Rated_Power_MW', 'size'),
            Total_Power_MW=('Rated_Power_MW', 'sum'),
            Hardware_Investment=('Hardware_Investment', 'sum'),
            Storage_Investment=('Storage_Investment', 'sum'),
            Grid_Investment=('Grid_Investment', 'sum'),
        )
        .reset_index()
    )

    # All three series are now in million CNY/MW.
    df_plot['Charging_Hardware'] = (
        df_plot['Hardware_Investment'] / df_plot['Total_Power_MW'] / 100.0
    )
    df_plot['Energy_Storage'] = (
        df_plot['Storage_Investment'] / df_plot['Total_Power_MW'] / 100.0
    )
    df_plot['Grid_Connection'] = (
        df_plot['Grid_Investment'] / df_plot['Total_Power_MW'] / 100.0
    )

    routes = df_plot['Route']
    charger = df_plot['Charging_Hardware'].to_numpy()
    storage = df_plot['Energy_Storage'].to_numpy()
    grid = df_plot['Grid_Connection'].to_numpy()

    # Print key values for checking against the revised manuscript.
    for route_name in ['G7', 'G15']:
        record = df_plot.loc[df_plot['Route'] == route_name]
        if not record.empty:
            r = record.iloc[0]
            total = (r['Charging_Hardware'] +
                     r['Energy_Storage'] + r['Grid_Connection'])
            grid_share = 100.0 * r['Grid_Connection'] / total
            print(
                f"{route_name}: sites={int(r['Site_Count'])}, "
                f"rated power={r['Total_Power_MW']:.2f} MW, "
                f"hardware={r['Charging_Hardware']:.4f}, "
                f"storage={r['Energy_Storage']:.4f}, "
                f"grid={r['Grid_Connection']:.4f}, "
                f"total={total:.4f} million CNY/MW, "
                f"grid share={grid_share:.2f}%"
            )

    # ================= Figure =================
    # tuned for one subfigure at ~0.48\textwidth in Overleaf
    fig, ax = plt.subplots(figsize=(8.4, 4.8))

    # Nature-like restrained colors (unchanged)
    c_charger = '#C9C1BC'   # muted warm grey
    c_storage = '#E58A1F'   # restrained orange
    c_grid = '#5A7FA6'      # muted blue

    bar_width = 0.78

    # stacked bars (unchanged)
    ax.bar(
        routes, charger,
        color=c_charger,
        width=bar_width,
        edgecolor='none',
        label='Charging hardware',
        zorder=3
    )
    ax.bar(
        routes, storage,
        bottom=charger,
        color=c_storage,
        width=bar_width,
        edgecolor='none',
        label='Energy storage',
        zorder=3
    )
    ax.bar(
        routes, grid,
        bottom=charger + storage,
        color=c_grid,
        width=bar_width,
        edgecolor='none',
        label='Grid connection',
        zorder=3
    )

    # ================= Axes =================
    ax.set_ylabel('Charging station cost (million CNY MW$^{-1}$)', fontsize=13)
    ax.set_xlabel('')
    ax.set_title('')

    # Clean spines
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)

    # subtle gridlines
    ax.grid(axis='y', linestyle='-', linewidth=0.6,
            color='#D9D9D9', alpha=0.85, zorder=0)
    ax.grid(axis='x', visible=False)

    # ticks
    ax.tick_params(axis='x', rotation=50, labelsize=10.5, pad=2.5, length=3.0)
    ax.tick_params(axis='y', labelsize=11.5, length=3.0)

    for label in ax.get_xticklabels():
        label.set_horizontalalignment('right')

    # legend: larger and clearer above panel
    ax.legend(
        loc='lower left',
        bbox_to_anchor=(0.0, 1.03),
        ncol=3,
        frameon=False,
        fontsize=11.5,
        handlelength=2.0,
        handleheight=0.9,
        columnspacing=1.5,
        handletextpad=0.6,
        borderaxespad=0
    )

    # Limits and margins
    ax.margins(x=0.01)
    ax.set_ylim(0, max(charger + storage + grid) * 1.10)

    # better spacing for rotated x labels + top legend
    plt.subplots_adjust(left=0.12, right=0.995, top=0.84, bottom=0.28)

    # ================= Save =================
    out_png = os.path.join(work_dir, 'p2a_redrawn.png')
    out_pdf = os.path.join(work_dir, 'p2a_redrawn.pdf')

    plt.savefig(out_png, dpi=800, bbox_inches='tight')
    plt.savefig(out_pdf, bbox_inches='tight')
    print(f"Saved: {out_png}")
    print(f"Saved: {out_pdf}")

    plt.show()


if __name__ == '__main__':
    draw_p2a()
