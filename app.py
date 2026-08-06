import os
import re
import io
import hashlib
import tempfile
import datetime as dt
from pathlib import Path

import numpy as np
import mne
import streamlit as st
from plotly.subplots import make_subplots
import plotly.graph_objects as go

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors as rl_colors
from reportlab.lib.units import cm
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image as RLImage
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

mne.set_log_level("ERROR")

_font_candidates = [
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/STHeiti Medium.ttc",
]
_font_registered = False
for _fp in _font_candidates:
    if os.path.exists(_fp):
        pdfmetrics.registerFont(TTFont("ArialUnicode", _fp))
        _font_registered = True
        break
if not _font_registered:
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    pdfmetrics.registerFont(UnicodeCIDFont("MSung-Light"))
CJK_FONT = "ArialUnicode" if _font_registered else "MSung-Light"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR.parent / "data"

STAGE_COLORS = {
    "W": "#e67e22",
    "N1": "#5dade2",
    "N2": "#2e86c1",
    "N3": "#1b4f72",
    "N4": "#7d3c98",
    "REM": "#27ae60",
    "?": "#888888",
    "Movement": "#c0392b",
}

STAGE_DESC_MAP = {
    "sleep stage w": "W",
    "sleep stage 1": "N1",
    "sleep stage 2": "N2",
    "sleep stage 3": "N3",
    "sleep stage 4": "N4",
    "sleep stage r": "REM",
    "sleep stage ?": "?",
    "movement time": "Movement",
}

JUMP_TARGETS = ["W", "N1", "N2", "N3", "REM"]

st.set_page_config(page_title="EDF Viewer", layout="wide")


# ---------- data loading ----------

@st.cache_resource(show_spinner="讀取 EDF 中...")
def load_raw(path: str):
    return mne.io.read_raw_edf(path, preload=True, verbose=False)


@st.cache_resource(show_spinner=False)
def load_annotations(path: str):
    return mne.read_annotations(path)


def list_data_edf_files():
    if not DATA_DIR.exists():
        return []
    files = sorted(DATA_DIR.glob("*.edf"))
    return [f for f in files if "hypnogram" not in f.name.lower()]


def find_hypnogram(psg_path: Path):
    if not DATA_DIR.exists():
        return None
    stem = re.sub(r"-psg$", "", psg_path.stem, flags=re.IGNORECASE)
    if len(stem) < 2:
        return None
    prefix = stem[:-1]
    for f in DATA_DIR.glob("*.edf"):
        if "hypnogram" in f.name.lower() and f.stem.startswith(prefix):
            return f
    return None


def save_uploaded_file(uploaded_file) -> Path:
    file_bytes = uploaded_file.getvalue()
    digest = hashlib.md5(file_bytes).hexdigest()
    tmp_path = Path(tempfile.gettempdir()) / f"edfviewer_{digest}.edf"
    if not tmp_path.exists():
        tmp_path.write_bytes(file_bytes)
    return tmp_path


# ---------- sleep stage helpers ----------

def normalize_stage(description: str):
    return STAGE_DESC_MAP.get(description.strip().lower())


def stage_at_time(annotations, t: float):
    if annotations is None:
        return None
    for onset, duration, desc in zip(
        annotations.onset, annotations.duration, annotations.description
    ):
        if onset <= t < onset + duration:
            return normalize_stage(desc)
    return None


def find_next_epoch_with_stage(annotations, epoch_length, n_epochs, from_idx, target):
    if annotations is None:
        return None
    order = list(range(from_idx + 1, n_epochs)) + list(range(0, from_idx + 1))
    for idx in order:
        mid_t = idx * epoch_length + epoch_length / 2
        if stage_at_time(annotations, mid_t) == target:
            return idx
    return None


# ---------- sleep report generation ----------

def format_hms(seconds):
    return str(dt.timedelta(seconds=int(round(seconds))))


def compute_sleep_stats(annotations):
    items = sorted(
        zip(annotations.onset, annotations.duration, annotations.description),
        key=lambda x: x[0],
    )
    stage_durations = {c: 0.0 for c in ["W", "N1", "N2", "N3", "N4", "REM"]}
    other_duration = 0.0
    sleep_onset = None
    for onset, duration, desc in items:
        code = normalize_stage(desc)
        if code in stage_durations:
            stage_durations[code] += duration
            if code != "W" and sleep_onset is None:
                sleep_onset = onset
        else:
            other_duration += duration

    scored_total = sum(stage_durations.values()) + other_duration
    tst = sum(v for k, v in stage_durations.items() if k != "W")

    if sleep_onset is not None:
        post_onset_wake = [
            (onset, duration) for onset, duration, desc in items
            if normalize_stage(desc) == "W" and onset >= sleep_onset
        ]
        waso = sum(duration for _, duration in post_onset_wake)
        n_awakenings = len(post_onset_wake)
    else:
        waso = 0.0
        n_awakenings = 0

    efficiency = (tst / scored_total * 100) if scored_total > 0 else 0.0

    return {
        "items": items,
        "stage_durations": stage_durations,
        "scored_total": scored_total,
        "tst": tst,
        "sleep_onset": sleep_onset,
        "waso": waso,
        "n_awakenings": n_awakenings,
        "efficiency": efficiency,
    }


def render_hypnogram_image(items):
    level = {"N4": 0, "N3": 1, "N2": 2, "N1": 3, "REM": 4, "W": 5}
    fig, ax = plt.subplots(figsize=(7.6, 2.6), dpi=150)
    prev_end = None
    prev_y = None
    for onset, duration, desc in items:
        code = normalize_stage(desc)
        if code not in level:
            prev_end, prev_y = None, None
            continue
        y = level[code]
        x0, x1 = onset / 3600, (onset + duration) / 3600
        ax.hlines(y, x0, x1, colors=STAGE_COLORS[code], linewidth=2.2)
        if prev_end is not None and abs(onset - prev_end) < 1e-6:
            ax.vlines(x0, prev_y, y, colors="#999999", linewidth=0.8)
        prev_end, prev_y = onset + duration, y

    ax.set_yticks(list(level.values()))
    ax.set_yticklabels(list(level.keys()))
    ax.set_xlabel("Time (hours)")
    ax.set_ylim(-0.5, 5.5)
    ax.grid(axis="x", linestyle=":", linewidth=0.5, alpha=0.5)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    buf.seek(0)
    return buf


def compute_channel_stats(raw):
    data = raw.get_data()
    rows = []
    for i, ch in enumerate(raw.ch_names):
        d = data[i]
        rows.append([ch, f"{d.max():.4f}", f"{d.min():.4f}", f"{d.mean():.4f}", f"{d.std():.4f}"])
    return rows


@st.cache_data(show_spinner="產生睡眠報告中...")
def generate_sleep_report_pdf(edf_path_str, hyp_path_str, display_name):
    raw = load_raw(edf_path_str)
    annotations = load_annotations(hyp_path_str)
    stats = compute_sleep_stats(annotations)
    hyp_img_buf = render_hypnogram_image(stats["items"])
    channel_rows = compute_channel_stats(raw)

    sfreq = raw.info["sfreq"]
    total_duration = raw.n_times / sfreq
    meas_date = raw.info.get("meas_date")
    meas_date_str = meas_date.strftime("%Y-%m-%d %H:%M:%S") if meas_date else "未知"

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        topMargin=1.5 * cm, bottomMargin=1.5 * cm,
        leftMargin=1.8 * cm, rightMargin=1.8 * cm,
    )

    title_style = ParagraphStyle("TitleZh", fontName=CJK_FONT, fontSize=18, leading=22)
    h2_style = ParagraphStyle("H2Zh", fontName=CJK_FONT, fontSize=12, leading=16,
                               spaceBefore=12, spaceAfter=6)
    cell_style = ParagraphStyle("CellZh", fontName=CJK_FONT, fontSize=9, leading=12)
    header_cell_style = ParagraphStyle("HeaderZh", fontName=CJK_FONT, fontSize=9, leading=12,
                                        textColor=rl_colors.HexColor("#222222"))

    def P(text, style=cell_style):
        return Paragraph(text, style)

    flow = [Paragraph("睡眠報告 Sleep Report", title_style), Spacer(1, 0.4 * cm)]

    info_rows = [
        [P("檔案名稱"), P(display_name)],
        [P("錄製時間"), P(meas_date_str)],
        [P("總記錄時長"), P(format_hms(total_duration))],
        [P("頻道數 / 取樣率"), P(f"{len(raw.ch_names)} 個頻道 / {sfreq:.1f} Hz")],
        [P("報告產生時間"), P(dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))],
    ]
    info_table = Table(info_rows, colWidths=[4 * cm, 11.5 * cm])
    info_table.setStyle(TableStyle([
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, rl_colors.HexColor("#dddddd")),
    ]))
    flow.append(info_table)

    flow.append(Paragraph("睡眠結構 Sleep Architecture", h2_style))
    arch_rows = [[P("項目", header_cell_style), P("數值", header_cell_style)]]
    arch_rows.append([P("總記錄時間 (TRT)"), P(format_hms(stats["scored_total"]))])
    arch_rows.append([P("總睡眠時間 (TST)"), P(format_hms(stats["tst"]))])
    arch_rows.append([P("睡眠效率 (Sleep Efficiency)"), P(f"{stats['efficiency']:.1f} %")])
    arch_rows.append([
        P("入睡潛伏期 (Sleep Onset Latency)"),
        P(format_hms(stats["sleep_onset"]) if stats["sleep_onset"] is not None else "N/A"),
    ])
    arch_rows.append([P("入睡後清醒時間 (WASO)"), P(format_hms(stats["waso"]))])
    arch_rows.append([P("覺醒次數"), P(str(stats["n_awakenings"]))])
    for code in ["W", "N1", "N2", "N3", "N4", "REM"]:
        seconds = stats["stage_durations"].get(code, 0.0)
        pct = (seconds / stats["scored_total"] * 100) if stats["scored_total"] > 0 else 0.0
        arch_rows.append([P(f"{code} 期"), P(f"{format_hms(seconds)}　({pct:.1f}%)")])

    arch_table = Table(arch_rows, colWidths=[8 * cm, 7.5 * cm])
    arch_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), rl_colors.HexColor("#f0f0f0")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, rl_colors.HexColor("#e5e5e5")),
    ]))
    flow.append(arch_table)

    flow.append(Paragraph("睡眠分期圖 Hypnogram", h2_style))
    img_w = 16.5 * cm
    img_h = img_w * 2.6 / 7.6
    flow.append(RLImage(hyp_img_buf, width=img_w, height=img_h))

    flow.append(Paragraph("頻道統計 Channel Statistics（全記錄）", h2_style))
    ch_header = [P("頻道", header_cell_style), P("最大值", header_cell_style),
                 P("最小值", header_cell_style), P("平均值", header_cell_style),
                 P("標準差", header_cell_style)]
    ch_rows = [ch_header] + [[P(v) for v in row] for row in channel_rows]
    ch_table = Table(ch_rows, colWidths=[4.5 * cm, 2.75 * cm, 2.75 * cm, 2.75 * cm, 2.75 * cm])
    ch_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), rl_colors.HexColor("#f0f0f0")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, rl_colors.HexColor("#e5e5e5")),
    ]))
    flow.append(ch_table)

    doc.build(flow)
    buf.seek(0)
    return buf.getvalue()


# ---------- session state helpers ----------

def clamp_epoch(idx, n_epochs):
    return max(0, min(idx, max(n_epochs - 1, 0)))


def shift_epoch(delta, n_epochs):
    new_val = clamp_epoch(st.session_state.epoch_idx + delta, n_epochs)
    st.session_state.epoch_idx = new_val
    st.session_state.epoch_jump_input = new_val


def jump_to_epoch(n_epochs):
    new_val = clamp_epoch(st.session_state.epoch_jump_input, n_epochs)
    st.session_state.epoch_idx = new_val
    st.session_state.epoch_jump_input = new_val


def jump_to_stage(annotations, epoch_length, n_epochs):
    target = st.session_state.stage_target
    found = find_next_epoch_with_stage(
        annotations, epoch_length, n_epochs, st.session_state.epoch_idx, target
    )
    if found is not None:
        st.session_state.epoch_idx = found
        st.session_state.epoch_jump_input = found
    else:
        st.session_state.stage_not_found = target


def on_epoch_length_change(n_epochs_fn):
    old_len = st.session_state.get("_prev_epoch_length", st.session_state.epoch_length)
    new_len = st.session_state.epoch_length
    current_time = st.session_state.epoch_idx * old_len
    new_idx = int(current_time // new_len)
    n_epochs = n_epochs_fn(new_len)
    new_idx = clamp_epoch(new_idx, n_epochs)
    st.session_state.epoch_idx = new_idx
    st.session_state.epoch_jump_input = new_idx
    st.session_state._prev_epoch_length = new_len


# ---------- sidebar: file selection ----------

st.sidebar.subheader("檔案來源")
source_mode = st.sidebar.radio("選擇方式", ["從 data/ 目錄選擇", "上傳檔案"], label_visibility="collapsed")

edf_path = None
display_name = None

if source_mode == "上傳檔案":
    uploaded = st.sidebar.file_uploader("上傳 .edf 檔案", type=["edf"])
    if uploaded is not None:
        edf_path = save_uploaded_file(uploaded)
        display_name = uploaded.name
else:
    available = list_data_edf_files()
    if available:
        choice = st.sidebar.selectbox(
            "選擇檔案", available, format_func=lambda p: p.name
        )
        edf_path = choice
        display_name = choice.name
    else:
        st.sidebar.info(f"{DATA_DIR} 中找不到 .edf 檔案")

if edf_path is None:
    st.info("請在左側選擇或上傳一個 .edf 檔案以開始。")
    st.stop()

raw = load_raw(str(edf_path))
sfreq = raw.info["sfreq"]
n_channels = len(raw.ch_names)
total_duration = raw.n_times / sfreq
meas_date = raw.info.get("meas_date")
meas_date_str = meas_date.strftime("%Y-%m-%d %H:%M:%S") if meas_date else "未知"
duration_str = str(dt.timedelta(seconds=int(total_duration)))

hyp_path = find_hypnogram(Path(edf_path))
annotations = load_annotations(str(hyp_path)) if hyp_path else None

# ---------- sidebar: channels & epoch length ----------

st.sidebar.subheader("頻道")
selected_channels = st.sidebar.multiselect(
    "選擇要顯示的頻道", raw.ch_names, default=raw.ch_names
)

st.sidebar.subheader("Epoch 設定")
if "epoch_length" not in st.session_state:
    st.session_state.epoch_length = 30
if "_prev_epoch_length" not in st.session_state:
    st.session_state._prev_epoch_length = st.session_state.epoch_length

n_epochs_for = lambda el: max(1, int(np.ceil(total_duration / el)))

st.sidebar.number_input(
    "Epoch 長度（秒）",
    min_value=1,
    max_value=600,
    step=1,
    key="epoch_length",
    on_change=lambda: on_epoch_length_change(n_epochs_for),
)

epoch_length = st.session_state.epoch_length
n_epochs = n_epochs_for(epoch_length)

if "epoch_idx" not in st.session_state:
    st.session_state.epoch_idx = 0
if "epoch_jump_input" not in st.session_state:
    st.session_state.epoch_jump_input = st.session_state.epoch_idx
st.session_state.epoch_idx = clamp_epoch(st.session_state.epoch_idx, n_epochs)

# ---------- sidebar: sleep report export ----------

st.sidebar.subheader("睡眠報告")
if annotations is not None:
    report_bytes = generate_sleep_report_pdf(str(edf_path), str(hyp_path), display_name)
    st.sidebar.download_button(
        "📄 下載睡眠報告 PDF",
        data=report_bytes,
        file_name=f"{Path(display_name).stem}_sleep_report.pdf",
        mime="application/pdf",
        use_container_width=True,
    )
else:
    st.sidebar.caption("無睡眠分期標註，無法產生報告")

# ---------- caption ----------

st.caption(
    f"📄 **{display_name}**　·　{n_channels} 個頻道　·　{sfreq:.1f} Hz　·　"
    f"總時長 {duration_str}　·　錄製時間 {meas_date_str}"
    + ("　·　含睡眠分期標註" if annotations is not None else "")
)

# ---------- epoch navigation row ----------

nav_cols = st.columns([0.8, 0.8, 1.3, 0.8, 0.8, 1.1, 1.3])

with nav_cols[0]:
    st.button("-100", use_container_width=True, on_click=shift_epoch, args=(-100, n_epochs))
with nav_cols[1]:
    st.button("-1", use_container_width=True, on_click=shift_epoch, args=(-1, n_epochs))
with nav_cols[2]:
    st.number_input(
        "Epoch",
        min_value=0,
        max_value=n_epochs - 1,
        step=1,
        key="epoch_jump_input",
        on_change=jump_to_epoch,
        args=(n_epochs,),
        label_visibility="collapsed",
    )
with nav_cols[3]:
    st.button("+1", use_container_width=True, on_click=shift_epoch, args=(1, n_epochs))
with nav_cols[4]:
    st.button("+100", use_container_width=True, on_click=shift_epoch, args=(100, n_epochs))
with nav_cols[5]:
    st.selectbox(
        "目標階段", JUMP_TARGETS, key="stage_target", label_visibility="collapsed",
        disabled=annotations is None,
    )
with nav_cols[6]:
    st.button(
        "跳到下一個 ▶",
        use_container_width=True,
        on_click=jump_to_stage,
        args=(annotations, epoch_length, n_epochs),
        disabled=annotations is None,
    )

epoch_idx = st.session_state.epoch_idx
epoch_start = epoch_idx * epoch_length
epoch_end = min(epoch_start + epoch_length, total_duration)

if st.session_state.pop("stage_not_found", None):
    st.warning(f"找不到其他 {st.session_state.stage_target} 分期的 epoch。")

# ---------- current sleep stage ----------

if annotations is not None:
    mid_t = epoch_start + epoch_length / 2
    current_stage = stage_at_time(annotations, mid_t)
    label = current_stage if current_stage else "未知"
    color = STAGE_COLORS.get(current_stage, "#888888")
    st.markdown(
        f"<div style='font-size:2rem; font-weight:700; color:{color}; "
        f"margin: 0.2rem 0 0.6rem 0;'>{label}"
        f"<span style='font-size:1rem; font-weight:400; color:#888; margin-left:0.8rem;'>"
        f"Epoch {epoch_idx} ・ {epoch_start:.0f}s – {epoch_end:.0f}s</span></div>",
        unsafe_allow_html=True,
    )
else:
    st.markdown(
        f"<div style='font-size:1rem; color:#888; margin: 0.2rem 0 0.6rem 0;'>"
        f"Epoch {epoch_idx} ・ {epoch_start:.0f}s – {epoch_end:.0f}s "
        f"(無睡眠分期標註)</div>",
        unsafe_allow_html=True,
    )

# ---------- waveform plot ----------

if not selected_channels:
    st.warning("請在左側 sidebar 選擇至少一個頻道。")
    st.stop()

start_sample = int(round(epoch_start * sfreq))
stop_sample = int(round(epoch_end * sfreq))
stop_sample = min(stop_sample, raw.n_times)

data, times = raw[selected_channels, start_sample:stop_sample]

n_ch = len(selected_channels)
fig = make_subplots(
    rows=n_ch, cols=1, shared_xaxes=True, vertical_spacing=0.02 if n_ch > 1 else 0,
    subplot_titles=None,
)

for i, ch_name in enumerate(selected_channels):
    fig.add_trace(
        go.Scattergl(x=times, y=data[i], mode="lines", name=ch_name, line=dict(width=1)),
        row=i + 1, col=1,
    )
    fig.update_yaxes(title_text=ch_name, title_font=dict(size=11), row=i + 1, col=1)

fig.update_xaxes(title_text="時間 (秒)", row=n_ch, col=1)
fig.update_layout(
    height=max(500, min(180 * n_ch, 1000)),
    showlegend=False,
    margin=dict(l=10, r=10, t=10, b=10),
    dragmode="pan",
)

st.plotly_chart(fig, use_container_width=True, config={"scrollZoom": True})

# ---------- stats expander ----------

with st.expander("頻道統計資訊（目前 epoch）", expanded=False):
    for i, ch_name in enumerate(selected_channels):
        ch_data = data[i]
        st.write(
            f"**{ch_name}** — 最大值: {ch_data.max():.4f}　"
            f"最小值: {ch_data.min():.4f}　"
            f"平均值: {ch_data.mean():.4f}　"
            f"標準差: {ch_data.std():.4f}"
        )
