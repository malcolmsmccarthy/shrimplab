import os
import json
import numpy as np
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo
from openpyxl import Workbook
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap, Normalize
import matplotlib.dates as mdates
import matplotlib.path as mpath, matplotlib.patches as mpatches

import sys
tank  = sys.argv[1] if len(sys.argv) > 1 else "1"
_hraw = sys.argv[2] if len(sys.argv) > 2 else ""
hours = float(_hraw) if _hraw.strip() else None   # ""/missing -> None (interactive or env-range)

_DESK = os.path.expanduser("~/Claude/tanklab-chart")
SRC  = f"{_DESK}/tank{tank}_snapshot.jsonl"
XLSX = f"{_DESK}/tank{tank}_data.xlsx"
PNG  = f"{_DESK}/tank{tank}_chart.png"
JSON_OUT = f"{_DESK}/tank{tank}_data.json"
CT   = ZoneInfo("America/Chicago")

# timestamp windows (CT) when the probe was OUT of the tank (buffer/cal).
EXCLUDE = [
    ("2026-06-15 18:24", "2026-06-15 18:56"),  # probe out for buffer/cal
    ("2026-06-17 15:25", "2026-06-17 19:04"),  # full recal afternoon: cal #1, distilled rinse/parking, cal #2 -- probe back in tank 19:04
]

import subprocess, io
from datetime import time as _time
DB = "tanklab"

def _prompt(msg):
    try:
        return input(msg).strip()
    except EOFError:
        return ""

def _psql_capture(sql, tuples_only=False):
    _args = ["psql", "service=tanklab", "-v", "ON_ERROR_STOP=1"]
    _args += (["-tAc", sql] if tuples_only else ["-c", sql])
    _r = subprocess.run(_args, capture_output=True, text=True)
    if _r.returncode != 0:
        raise SystemExit("DB query failed:\n" + _r.stderr)
    return _r.stdout

def _interactive_window(lo, hi):
    # returns (start_ts, end_ts, tod) in CT; tod is (time, time) or None (optional daily window)
    print(f"\nData available: {lo:%Y-%m-%d %H:%M} -> {hi:%Y-%m-%d %H:%M} CT")
    while True:
        d0 = _prompt("  start date (YYYY-MM-DD): ")
        d1 = _prompt("  end   date (YYYY-MM-DD): ")
        if not (d0 and d1):
            print("  ! both dates required\n"); continue
        try:
            a = pd.Timestamp(f"{d0} 00:00:00", tz=CT)
            b = pd.Timestamp(f"{d1} 23:59:59", tz=CT)
        except Exception:
            print("  ! bad date format, use YYYY-MM-DD\n"); continue
        if b < a:
            print("  ! end is before start\n"); continue
        if a < lo or b > hi:
            _n = []
            if a < lo: _n.append(f"start {d0} precedes data begin ({lo:%Y-%m-%d %H:%M})")
            if b > hi: _n.append(f"end {d1} is past data end ({hi:%Y-%m-%d %H:%M})")
            print("  note: " + "; ".join(_n) + " -- using available data in range")
        break
    tod = None
    if _prompt("  also filter by time-of-day within each day? [y/N]: ").lower().startswith("y"):
        while True:
            t0 = _prompt("    from (HH:MM): "); t1 = _prompt("    to   (HH:MM): ")
            try:
                h0, m0 = (int(v) for v in t0.split(":"))
                h1, m1 = (int(v) for v in t1.split(":"))
                tod = (_time(h0, m0), _time(h1, m1))
            except Exception:
                print("    ! bad time format, use HH:MM (24h)\n"); continue
            print(f"  daily window {t0}-{t1} will be applied within the range")
            break
    return a, b, tod

# --- decide the time window BEFORE querying, so only the needed rows cross the wire ---
# A cheap indexed min/max probe drives both the interactive prompt and the "last N hours of data"
# bound; the heavy pull is then constrained by a server-side WHERE on the ts index, and TimescaleDB
# chunk-excludes the rest. This is what SL-DOC-006 s5.1 specifies (the old code windowed client-side).
_mm = _psql_capture(f"SELECT extract(epoch from min(ts))||','||extract(epoch from max(ts)) "
                    f"FROM readings WHERE tank_id = {int(tank)}", tuples_only=True).strip()
if not _mm or "," not in _mm:
    raise SystemExit(f"No rows for tank {tank} in {DB}.readings")
_min_ep, _max_ep = (float(v) for v in _mm.split(","))
_min_dt = pd.Timestamp(_min_ep, unit="s", tz="UTC").tz_convert(CT)
_max_dt = pd.Timestamp(_max_ep, unit="s", tz="UTC").tz_convert(CT)

_tod = None
if os.environ.get("SHRIMPLAB_START") and os.environ.get("SHRIMPLAB_END"):
    _lo = pd.Timestamp(os.environ["SHRIMPLAB_START"] + " 00:00:00", tz=CT)
    _hi = pd.Timestamp(os.environ["SHRIMPLAB_END"]   + " 23:59:59", tz=CT)
    print(f"Range {os.environ['SHRIMPLAB_START']} -> {os.environ['SHRIMPLAB_END']} (CT)")
elif hours is None and sys.stdin.isatty():
    _lo, _hi, _tod = _interactive_window(_min_dt, _max_dt)
else:
    _h = 24.0 if hours is None else hours
    _hi = _max_dt
    _lo = _max_dt - pd.Timedelta(hours=_h)
    print(f"Windowing to last {_h:g}h of data ({_lo:%Y-%m-%d %H:%M} -> {_hi:%Y-%m-%d %H:%M} CT)")

# clamp to what actually exists
if _lo < _min_dt: _lo = _min_dt
if _hi > _max_dt: _hi = _max_dt

_lo_utc = _lo.tz_convert("UTC"); _hi_utc = _hi.tz_convert("UTC")
_sql = f"""COPY (
  SELECT tank_id, extract(epoch FROM ts)::bigint AS ts, ts AS ts_tz,
         ph, ph_raw, water_temp_c, air_temp_c, tds_ppm, ec_us,
         humidity_pct, pressure_hpa, boot_id, uptime_s
  FROM readings
  WHERE tank_id = {int(tank)}
    AND ts >= timestamptz '{_lo_utc:%Y-%m-%d %H:%M:%S}+00'
    AND ts <= timestamptz '{_hi_utc:%Y-%m-%d %H:%M:%S}+00'
  ORDER BY ts
) TO STDOUT WITH (FORMAT csv, HEADER true)"""
_res = subprocess.run(["psql","service=tanklab","-v","ON_ERROR_STOP=1","-c",_sql],
                      capture_output=True, text=True)
if _res.returncode != 0:
    raise SystemExit("DB query failed:\n" + _res.stderr)
df = pd.read_csv(io.StringIO(_res.stdout))
if df.empty:
    raise SystemExit(f"No rows for tank {tank} in the selected window "
                     f"({_lo:%Y-%m-%d %H:%M} -> {_hi:%Y-%m-%d %H:%M} CT)")
df["dt"] = pd.to_datetime(df["ts_tz"], utc=True, format="ISO8601").dt.tz_convert(CT)
print(f"Loaded {len(df)} records (windowed server-side) from {DB}.readings (tank {tank})")

# --- detect power-off gaps: stretches where the node stopped publishing (>60s between records) ---
# Runs on RAW df: during calibration the node still publishes every 5s (no time-gap, handled by EXCLUDE);
# a real power-off/unplug leaves an actual gap in the timestamps. This catches only true silence.
GAP_THRESHOLD_S = 15   # >=3 missed 5s records = real drop; below this is single-publish jitter
# POWEROFF entries: (last_seen_dt, first_back_dt, kind) where kind in {"power","network","unknown"}
#   boot_id changes across the gap -> node rebooted -> power loss
#   boot_id identical across the gap -> node stayed up, lost the broker -> network loss
#   boot_id missing on either side (pre-boot_id data) -> unknown -> treated as power/neutral
POWEROFF = []
_sorted = df.sort_values("dt").reset_index(drop=True)
_dts = _sorted["dt"]
_bids = _sorted["boot_id"] if "boot_id" in _sorted.columns else pd.Series([None]*len(_sorted))
_deltas = _dts.diff().dt.total_seconds()
for _i in range(1, len(_dts)):
    if _deltas.iloc[_i] > GAP_THRESHOLD_S:
        _b0, _b1 = _bids.iloc[_i-1], _bids.iloc[_i]
        if pd.isna(_b0) or pd.isna(_b1):
            _kind = "unknown"
        elif _b0 == _b1:
            _kind = "network"
        else:
            _kind = "power"
        POWEROFF.append((_dts.iloc[_i-1], _dts.iloc[_i], _kind))
if POWEROFF:
    _np = sum(1 for *_ , k in POWEROFF if k in ("power","unknown"))
    _nn = sum(1 for *_ , k in POWEROFF if k == "network")
    print(f"Detected {len(POWEROFF)} gap(s) > {GAP_THRESHOLD_S}s  (power/unknown: {_np}, network: {_nn})")

before = len(df)
for a, b in EXCLUDE:
    a = pd.Timestamp(a, tz=CT); b = pd.Timestamp(b, tz=CT)
    df = df[~((df["dt"] >= a) & (df["dt"] <= b))]
print(f"Excluded {before - len(df)} points in probe-out windows")

# --- optional daily time-of-day refinement (interactive mode only) ---
# The date window is already applied server-side at query time; only the interactive
# "filter by time-of-day within each day" sub-option remains a client-side mask.
if _tod is not None:
    _ts, _te = _tod
    _tt = df["dt"].dt.time
    _m = (_tt >= _ts) & (_tt <= _te) if _ts <= _te else (_tt >= _ts) | (_tt <= _te)
    _before_tod = len(df)
    df = df[_m]
    print(f"Daily time-of-day window applied: kept {len(df)} of {_before_tod} points")

df = df.sort_values("dt").set_index("dt")
_cols = ["ph", "water_temp_c", "air_temp_c", "tds_ppm", "ec_us", "humidity_pct", "pressure_hpa"]
agg = df[_cols].resample("5min").mean().dropna().reset_index()
print(f"Binned to {len(agg)} 5-min points | pH {agg['ph'].min():.2f}-{agg['ph'].max():.2f}")

# --- clean data-only xlsx (NO embedded chart) ---
wb = Workbook(); ws = wb.active; ws.title = "data"
ws.append(["time (CT)", "pH", "water_temp_C", "air_temp_C", "TDS_ppm", "EC_uS", "humidity_pct", "pressure_hPa"])
for _, r in agg.iterrows():
    ws.append([r["dt"].strftime("%m-%d %H:%M"), round(r["ph"],3), round(r["water_temp_c"],2),
               round(r["air_temp_c"],2), round(r["tds_ppm"],1), round(r["ec_us"],1),
               round(r["humidity_pct"],1), round(r["pressure_hpa"],1)])
ws.column_dimensions["A"].width = 14
wb.save(XLSX)
print(f"Wrote ~/Claude/tanklab-chart/tank{tank}_data.xlsx")

# --- JSON output mode: `pull <tank> <hours> json` -> data as JSON, no chart ---
panel_arg = sys.argv[3] if len(sys.argv) > 3 else "all"
if panel_arg.strip().lower() == "json":
    _recs = []
    for _, r in agg.iterrows():
        _recs.append({
            "time": r["dt"].strftime("%Y-%m-%d %H:%M"),
            "ph": round(r["ph"], 3),
            "water_temp_C": round(r["water_temp_c"], 2),
            "air_temp_C": round(r["air_temp_c"], 2),
            "TDS_ppm": round(r["tds_ppm"], 1),
            "EC_uS": round(r["ec_us"], 1),
            "humidity_pct": round(r["humidity_pct"], 1),
            "pressure_hPa": round(r["pressure_hpa"], 1),
        })
    with open(JSON_OUT, "w") as _jf:
        json.dump(_recs, _jf, indent=2)
    print(f"Wrote ~/Claude/tanklab-chart/tank{tank}_data.json ({len(_recs)} binned points) -- skipping chart")
    sys.exit(0)

# --- multi-panel PNG ---
ALL_PANELS = ["ph", "temp", "tds", "ambient"]
if panel_arg.lower() in ("all", ""):
    panels = ALL_PANELS[:]
else:
    _req = [p.strip().lower() for p in panel_arg.split(",")]
    panels = [p for p in ALL_PANELS if p in _req] or ALL_PANELS[:]
print(f"Panels: {panels}")

times = agg["dt"].dt.tz_localize(None)
x = mdates.date2num(times)
BG="#0f1117"; GRID="#1e222b"; SPINE="#2a2e38"; TXT="#e5e7eb"; MUT="#9ca3af"
CMAP = LinearSegmentedColormap.from_list("v", ["#1b3a6b","#2a7d9c","#3fb0a0","#d4a843","#e07b39"])

def _style(ax):
    ax.set_facecolor(BG); ax.tick_params(colors=MUT)
    ax.grid(True, color=GRID, lw=0.7)
    for s in ax.spines.values(): s.set_color(SPINE)

def _gradient(ax, x, v, ylabel, pad_frac=0.06, lw=2.0, ylim=None, fill_floor=None):
    v = np.asarray(v, float)
    rng = (v.max() - v.min()) or 1.0
    ymin = v.min() - pad_frac*rng; ymax = v.max() + pad_frac*rng
    floor = fill_floor if fill_floor is not None else ymin
    norm = Normalize(vmin=v.min(), vmax=v.max())
    grad = np.linspace(0,1,256).reshape(-1,1)
    im = ax.imshow(grad, aspect="auto", cmap=CMAP, extent=[x.min(),x.max(),floor,ymax], origin="lower", alpha=0.32, zorder=0)
    verts = list(zip(x,v))+[(x[-1],floor),(x[0],floor)]
    im.set_clip_path(mpatches.PathPatch(mpath.Path(verts), transform=ax.transData))
    pts = np.array([x,v]).T.reshape(-1,1,2); segs = np.concatenate([pts[:-1],pts[1:]],axis=1)
    lc = LineCollection(segs, cmap=CMAP, norm=norm, linewidth=lw, zorder=3); lc.set_array(v); ax.add_collection(lc)
    ax.set_ylim(*(ylim if ylim else (ymin, ymax))); ax.set_ylabel(ylabel, color=TXT); _style(ax)

plt.rcParams.update({"font.family":"DejaVu Sans","font.size":11})
N = len(panels)
fig, axes = plt.subplots(N, 1, figsize=(13, 2.5*N + 0.6), dpi=130, sharex=True,
                         layout="constrained", gridspec_kw={"hspace":0.16})
if N == 1: axes = [axes]
fig.patch.set_facecolor(BG)

_idx = {p:i for i,p in enumerate(panels)}
_twins = {}   # panel index -> twin axis (for ambient/pressure)

if "ph" in _idx:
    _gradient(axes[_idx["ph"]], x, agg["ph"].to_numpy(), "pH", pad_frac=0.08)

if "temp" in _idx:
    ax = axes[_idx["temp"]]
    _wt = agg["water_temp_c"].to_numpy(); _at = agg["air_temp_c"].to_numpy()
    _all = np.concatenate([_wt, _at]); _pad = 0.06*((_all.max()-_all.min()) or 1.0)
    _ylo = _all.min()-_pad; _yhi = _all.max()+_pad
    _gradient(ax, x, _wt, "temp °C", ylim=(_ylo, _yhi), fill_floor=_ylo)
    ax.plot(x, _at, color="#e0843f", lw=1.5, ls="--", zorder=4)
    from matplotlib.lines import Line2D
    handles = [Line2D([0],[0], color="#3fb0a0", lw=2, label="water"),
               Line2D([0],[0], color="#e0843f", lw=1.5, ls="--", label="air")]
    _lg = ax.legend(handles=handles, loc="upper right", fontsize=8, facecolor=BG, edgecolor=SPINE, labelcolor=MUT, framealpha=0.6)
    _lg.set_zorder(20)   # keep legend above calibration/power-off bands

if "tds" in _idx:
    _gradient(axes[_idx["tds"]], x, agg["tds_ppm"].to_numpy(), "TDS ppm")

if "ambient" in _idx:
    ax = axes[_idx["ambient"]]
    _gradient(ax, x, agg["humidity_pct"].to_numpy(), "humidity %")
    axp = ax.twinx()
    _twins[_idx["ambient"]] = axp   # remember twin so calibration bands can draw above the pressure line
    axp.plot(x, agg["pressure_hpa"], color="#c9a86a", lw=1.4, ls="--", label="pressure", zorder=4)
    axp.set_ylabel("pressure hPa", color=MUT); axp.tick_params(colors=MUT)
    for s in axp.spines.values(): s.set_color(SPINE)
    _lgp = axp.legend(loc="upper right", fontsize=8, facecolor=BG, edgecolor=SPINE, labelcolor=MUT, framealpha=0.6)
    _lgp.set_zorder(20)   # keep pressure legend above bands

# --- calibration / probe-out bands: shade excluded windows so gaps read as intentional ---
_xlo_num, _xhi_num = float(x.min()), float(x.max())
for _ca, _cb in EXCLUDE:
    # match x-axis construction (line ~161): CT wall-clock, tz STRIPPED before date2num
    _ba = mdates.date2num(pd.Timestamp(_ca, tz=CT).tz_localize(None).to_pydatetime())
    _bb = mdates.date2num(pd.Timestamp(_cb, tz=CT).tz_localize(None).to_pydatetime())
    # clip to plotted span; skip if no overlap with the current window
    _ba_c, _bb_c = max(_ba, _xlo_num), min(_bb, _xhi_num)
    if _bb_c <= _ba_c:
        continue
    for _bi, _axb in enumerate(axes):
        _axb.axvspan(_ba_c, _bb_c, color=BG, alpha=0.82, zorder=5)
        _axb.axvline(_ba_c, color=SPINE, lw=0.6, ls=":", alpha=0.7, zorder=6)
        _axb.axvline(_bb_c, color=SPINE, lw=0.6, ls=":", alpha=0.7, zorder=6)
        # if this panel has a twin (pressure), redraw the band on it ABOVE the pressure line
        _tw = _twins.get(_bi)
        if _tw is not None:
            _tw.axvspan(_ba_c, _bb_c, color=BG, alpha=0.82, zorder=8)
            _tw.axvline(_ba_c, color=SPINE, lw=0.6, ls=":", alpha=0.7, zorder=9)
            _tw.axvline(_bb_c, color=SPINE, lw=0.6, ls=":", alpha=0.7, zorder=9)
    # label every panel, at the band base, only on bands wide enough to hold the word
    if (_bb_c - _ba_c) > 0.05 * (_xhi_num - _xlo_num):
        for _li, _axl in enumerate(axes):
            _tgt = _twins.get(_li, _axl)   # label on twin if present, so it sits above the pressure line
            _tgt.annotate("calibration", xy=((_ba_c+_bb_c)/2, 0.045),
                          xycoords=("data","axes fraction"),
                          ha="center", va="bottom", fontsize=7, color=MUT,
                          zorder=10, alpha=0.85)

# --- power-off bands: auto-detected node outages (POWEROFF), drawn distinct from calibration ---
_PWR_EDGE = "#a05a5a"   # muted red: power loss / unknown (node went fully dark)
_NET_EDGE = "#5a82a8"   # muted blue: network loss (node stayed up, lost the broker)
_MIX_EDGE = "#8a6aa8"   # muted purple: mixed cluster (both power and network events)
# precompute EXCLUDE windows as date-nums so we can skip outages already covered by a calibration band
_excl_num = [(mdates.date2num(pd.Timestamp(_a, tz=CT).tz_localize(None).to_pydatetime()),
              mdates.date2num(pd.Timestamp(_b, tz=CT).tz_localize(None).to_pydatetime()))
             for _a, _b in EXCLUDE]

# --- merge outages that sit too close to resolve at the current zoom into one cluster band ---
# Events within MERGE_FRAC of the visible window collapse into a single span. Cluster kind:
#   "power" if ANY member is power/unknown (the flag-worthy event), "network" only if all are network.
# Self-scaling: at 72h a tight knot of events becomes one mark; zooming in separates them again.
# capture axes pixel width here (before the merge) so BOTH merge and labels are pixel-based.
fig.canvas.draw()
_AX_PX = axes[0].get_window_extent().width
MIN_LABEL_PX = 8    # vertical text needs ~8 px of band width to sit legibly between the edges
MERGE_PX = 18       # events whose on-screen gap is under this many px crowd visually -> merge
_px_per_data = _AX_PX / (_xhi_num - _xlo_num)
if POWEROFF:
    _merge_gap = MERGE_PX / _px_per_data   # px threshold -> data units for the comparison below
    _po_num = sorted(
        ((mdates.date2num(_a.tz_localize(None).to_pydatetime()),
          mdates.date2num(_b.tz_localize(None).to_pydatetime()), _k) for _a, _b, _k in POWEROFF),
        key=lambda t: t[0])
    _merged = []
    _cs, _ce, _kinds = _po_num[0][0], _po_num[0][1], [_po_num[0][2]]
    for _s2, _e2, _k2 in _po_num[1:]:
        if _s2 - _ce <= _merge_gap:
            _ce = max(_ce, _e2); _kinds.append(_k2)
        else:
            _merged.append((_cs, _ce, _kinds)); _cs, _ce, _kinds = _s2, _e2, [_k2]
    _merged.append((_cs, _ce, _kinds))
    # rebuild POWEROFF as merged spans (back to Timestamps so the draw loop is unchanged)
    POWEROFF = []
    for _cs, _ce, _kinds in _merged:
        _has_net = any(_k == "network" for _k in _kinds)
        _has_pwr = any(_k != "network" for _k in _kinds)  # power or unknown
        _ck = "mixed" if (_has_net and _has_pwr) else ("network" if _has_net else "power")
        POWEROFF.append((pd.Timestamp(mdates.num2date(_cs)).tz_localize(None),
                         pd.Timestamp(mdates.num2date(_ce)).tz_localize(None), _ck))

# (axes pixel width _AX_PX and MIN_LABEL_PX were captured above, before the merge)

for _pa, _pb, _kind in POWEROFF:
    _pan = mdates.date2num(_pa.tz_localize(None).to_pydatetime())
    _pbn = mdates.date2num(_pb.tz_localize(None).to_pydatetime())
    if _kind == "mixed":
        _edge, _txt = _MIX_EDGE, "Multiple outages"
    elif _kind == "network":
        _edge, _txt = _NET_EDGE, "Network loss"
    else:
        _edge, _txt = _PWR_EDGE, "Powered off"
    # skip if this gap overlaps any calibration window (probe-handling during cal, not a mystery outage)
    if any(_pan < _eb and _pbn > _ea for _ea, _eb in _excl_num):
        continue
    _pan_c, _pbn_c = max(_pan, _xlo_num), min(_pbn, _xhi_num)
    if _pbn_c <= _pan_c:
        continue
    # true gap fraction of the visible window, measured BEFORE the cosmetic widen below
    _gap_frac = (_pbn_c - _pan_c) / (_xhi_num - _xlo_num)
    # widen a hair so very short outages stay visible as a sliver
    _wmin = 0.018 * (_xhi_num - _xlo_num)
    if (_pbn_c - _pan_c) < _wmin:
        _mid = (_pan_c + _pbn_c) / 2
        _pan_c, _pbn_c = _mid - _wmin/2, _mid + _wmin/2
    for _pi2, _axb in enumerate(axes):
        _axb.axvspan(_pan_c, _pbn_c, color=BG, alpha=0.88, zorder=5)
        _axb.axvline(_pan_c, color=_edge, lw=0.8, ls="-", alpha=0.8, zorder=6)
        _axb.axvline(_pbn_c, color=_edge, lw=0.8, ls="-", alpha=0.8, zorder=6)
        _tw = _twins.get(_pi2)
        if _tw is not None:
            _tw.axvspan(_pan_c, _pbn_c, color=BG, alpha=0.88, zorder=8)
            _tw.axvline(_pan_c, color=_edge, lw=0.8, ls="-", alpha=0.8, zorder=9)
            _tw.axvline(_pbn_c, color=_edge, lw=0.8, ls="-", alpha=0.8, zorder=9)
    # gate the label on the DRAWN pixel width (post-widen), so any band wide enough to SEE is
    # labelled -- no visible-but-blank bands. Density at wide zoom is handled by the merge pass,
    # not by withholding labels here.
    _band_px = ((_pbn_c - _pan_c) / (_xhi_num - _xlo_num)) * _AX_PX
    if _band_px >= MIN_LABEL_PX:
        for _li, _axl in enumerate(axes):
            _tgt = _twins.get(_li, _axl)
            _tgt.annotate(_txt, xy=(_pan_c + 0.54*(_pbn_c-_pan_c), 0.5),
                          xycoords=("data","axes fraction"),
                          ha="center", va="center", rotation=90, fontsize=6.5, color=_edge,
                          zorder=10, alpha=0.95)

_bottom = axes[-1]
# auto-scale tick density by window span so labels never collide
_span_h = (times.iloc[-1] - times.iloc[0]).total_seconds() / 3600.0
if   _span_h <= 30:  _ivl = 2
elif _span_h <= 60:  _ivl = 4
elif _span_h <= 96:  _ivl = 6
else:                _ivl = 12
# ISO format: date (YYYY-MM-DD) at midnight/day-boundary ticks, HH:MM elsewhere
_prev_day = [None]
def _isofmt(val, pos=None):
    dt = mdates.num2date(val)
    day = dt.strftime("%Y-%m-%d")
    if _prev_day[0] != day:
        _prev_day[0] = day
        return f"{day}\n{dt.strftime('%H:%M')}"
    return dt.strftime("%H:%M")
_bottom.xaxis.set_major_locator(mdates.HourLocator(interval=_ivl))
_bottom.xaxis.set_major_formatter(plt.FuncFormatter(_isofmt))
_bottom.set_xlim(x.min(), x.max())

t0 = agg["dt"].iloc[0]; t1 = agg["dt"].iloc[-1]
sub = f"{t0:%b %d %H:%M} – {t1:%b %d %H:%M} CT"
fig.suptitle(f"ShrimpLab · Tank {tank} · {sub}", color=TXT, fontsize=13, x=0.01, ha="left")

plt.savefig(PNG, facecolor=fig.get_facecolor(), bbox_inches="tight")
print(f"Wrote ~/Claude/tanklab-chart/tank{tank}_chart.png")
