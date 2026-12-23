"""Self-contained visual monitoring report."""

# ruff: noqa: E501

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from html import escape
from typing import Any
from urllib.parse import quote

from bpi_vif_manager.webapp.report_charts import (
    ChartEvent,
    TrendReportData,
    TrendSelection,
    TrendSeries,
    render_line_chart_svg,
)


@dataclass(frozen=True)
class ReportCoverage:
    assigned: int
    legacy: int
    unassigned: int
    rollup_minutes: int
    mounts: int
    attempts: int


_SIGNALS = (
    ("关联/DHCP 在线比例", "关联 / DHCP 在线", "online"),
    ("DUT 网关成功率", "DUT 网关", "dut"),
    ("WAN 公网成功率", "WAN 公网", "wan"),
    ("DNS 成功率", "DNS", "dns"),
    ("HTTP 可达率", "HTTP 可达", "http"),
)
_EVENT_LABELS = {
    "disconnect": "关联断开",
    "sample_gap": "采样空档",
    "mount_unconfirmed": "挂载未确认",
    "business": "业务事件",
    "business_unconfirmed": "业务未确认",
}


def _iso_text(value: float) -> str:
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _time(value: float) -> str:
    stamp = _iso_text(value)
    return f'<time datetime="{stamp}">{stamp.replace("T", " ").removesuffix("Z")}</time>'


def _signal_readouts(values: Mapping[str, str]) -> str:
    rows: list[str] = []
    for key, label, kind in _SIGNALS:
        value = values.get(key, "—")
        meter = ""
        if value.endswith("%"):
            width = max(0.0, min(100.0, float(value[:-1])))
            meter = f'<i style="width:{width:g}%"></i>'
        rows.append(
            f'<div class="signal signal--{kind}"><dt>{label}</dt><dd><strong>{escape(value)}</strong>'
            f'<span class="signal-track" aria-hidden="true">{meter}</span></dd></div>'
        )
    return "".join(rows)


def _metric_readouts(values: Mapping[str, str], metrics: Sequence[tuple[str, str]]) -> str:
    return "".join(
        f"<div><dt>{label}</dt><dd>{escape(values.get(key, '—'))}</dd></div>"
        for key, label in metrics
    )


def _event_summary(events: Sequence[ChartEvent]) -> str:
    counts = Counter(event.kind for event in events)
    return "".join(
        f'<li class="event-kind event-kind--{kind}">{label} <strong>{counts[kind]:,}</strong></li>'
        for kind, label in _EVENT_LABELS.items()
        if counts[kind]
    )


def _event_list(events: Sequence[ChartEvent], devices: Mapping[str, str]) -> str:
    if not events:
        return '<p class="empty">当前范围内没有记录到事件。</p>'

    rows: list[str] = []
    for event in reversed(events):
        kind = event.kind if event.kind in _EVENT_LABELS else "other"
        device = devices.get(event.device_id or "", "")
        source = f'<span class="event-source">{escape(device)}</span>' if device else ""
        rows.append(
            f'<li class="event event--{kind}">{_time(event.at)}'
            f"<span>{escape(event.text)}{source}</span></li>"
        )
    top = '<ol class="timeline">' + "".join(rows[:6]) + "</ol>"
    if len(rows) <= 6:
        return top
    return (
        top + f"<details><summary>查看其余 {len(rows) - 6:,} 条事件</summary>"
        '<ol class="timeline">' + "".join(rows[6:]) + "</ol></details>"
    )


def _coverage(coverage: ReportCoverage) -> str:
    groups = (
        ("assigned", "精确归属（已纳入趋势）", coverage.assigned),
        ("legacy", "旧版历史样本", coverage.legacy),
        ("unassigned", "未归属样本", coverage.unassigned),
    )
    total = sum(count for _, _, count in groups)
    bars = "".join(
        f'<span class="sample-{kind}" style="flex-grow:{count}"></span>'
        for kind, _, count in groups
        if count
    )
    key = "".join(
        f'<li><i class="sample-{kind}" aria-hidden="true"></i>{label}<strong>{count:,}</strong></li>'
        for kind, label, count in groups
    )
    return f"""
<div class="coverage-grid">
  <div>
    <h3>原始采样 <strong>{total:,}</strong></h3>
    <div class="sample-bar" aria-hidden="true">{bars}</div>
    <ul class="sample-key">{key}</ul>
  </div>
  <dl class="coverage-counts">
    <div><dt>挂载</dt><dd>{coverage.mounts:,}</dd></div>
    <div><dt>历史分钟记录</dt><dd>{coverage.rollup_minutes:,}</dd></div>
    <div><dt>业务尝试</dt><dd>{coverage.attempts:,}</dd></div>
  </dl>
</div>"""


def _selection_payload(
    selection: TrendSelection,
    trend_data: TrendReportData,
    devices: Mapping[str, str],
) -> dict[str, Any]:
    charts = selection.charts
    events = [
        event
        for event in trend_data.events
        if (selection.device_id is None or event.device_id == selection.device_id)
        and (selection.mount_id is None or event.mount_id == selection.mount_id)
    ]
    values = {item["label"]: item["value"] for item in selection.readouts}

    def chart(
        title: str,
        series: Sequence[TrendSeries],
        *,
        y_max: float | None = None,
        compact: bool = False,
        markers: Sequence[ChartEvent] = (),
        show_title: bool = False,
        responsive: bool = False,
    ) -> str:
        if not any(point.y is not None for item in series for point in item.points):
            return '<p class="chart-empty">当前范围内没有可绘制的采样。</p>'

        def svg(narrow: bool) -> str:
            return render_line_chart_svg(
                title,
                series,
                y_min=0,
                y_max=y_max,
                events=markers,
                window_start=trend_data.window_start,
                window_end=trend_data.window_end,
                compact=narrow,
                show_title=show_title,
            )

        if responsive:
            return (
                f'<div class="plot-wide">{svg(False)}</div>'
                f'<div class="plot-narrow">{svg(True)}</div>'
            )
        return svg(compact)

    rtt = [item for item in charts.probe if item.unit == "ms"]
    loss = [replace(item, axis="left") for item in charts.probe if item.unit == "%"]
    return {
        "key": selection.key,
        "label": selection.label,
        "deviceId": selection.device_id,
        "mountId": selection.mount_id,
        "readouts": list(selection.readouts),
        "successSvg": chart(
            "连接成功率",
            charts.success_rate,
            y_max=100,
            show_title=True,
            responsive=True,
            markers=[event for event in events if event.kind == "disconnect"],
        ),
        "rttSvg": chart("往返时延", rtt, compact=True),
        "lossSvg": chart("探测丢包率", loss, y_max=100, compact=True),
        "throughputSvg": chart("吞吐速率", charts.throughput, responsive=True),
        "signalMarkup": _signal_readouts(values),
        "rttMarkup": _metric_readouts(
            values,
            (
                ("DUT 平均 RTT", "DUT 平均"),
                ("WAN 平均 RTT", "WAN 平均"),
            ),
        ),
        "lossMarkup": _metric_readouts(
            values,
            (
                ("DUT 平均丢包率", "DUT 平均"),
                ("WAN 平均丢包率", "WAN 平均"),
            ),
        ),
        "throughputMarkup": _metric_readouts(
            values,
            (
                ("接收平均速率", "接收平均"),
                ("发送平均速率", "发送平均"),
            ),
        ),
        "events": [{"at": event.at, "kind": event.kind, "text": event.text} for event in events],
        "eventSummary": _event_summary(events),
        "eventMarkup": _event_list(events, devices),
    }


_STYLE = """
:root {
  color-scheme: light;
  --ink: #102e43;
  --muted: #4b6576;
  --surface: #ffffff;
  --page: #edf3f6;
  --line: #d4e1e8;
  --accent: #086a79;
  font: 15px/1.55 "Noto Sans CJK SC", "Microsoft YaHei UI", "PingFang SC", system-ui, sans-serif;
}
* { box-sizing: border-box; }
body { margin: 0; color: var(--ink); background: var(--page); }
main { max-width: 1360px; margin: auto; padding: clamp(16px, 4vw, 56px); }
h1, h2, h3, p, dl, dd { margin: 0; }
h1 { font-size: clamp(2.1rem, 5vw, 3.4rem); line-height: 1.15; }
h2 { font-size: 1.42rem; }
h3 { font-size: 1.04rem; }
a { color: var(--accent); text-underline-offset: .22em; }
time, strong, dd { font-variant-numeric: tabular-nums; }
time { white-space: nowrap; }
:focus-visible { outline: 3px solid var(--accent); outline-offset: 3px; }
.report-head { border-top: 5px solid var(--ink); padding: 24px 0; }
.report-range { margin-top: 12px; font-weight: 600; display: flex; flex-wrap: wrap; gap: 3px 12px; align-items: baseline; }
.scope-meta { display: flex; flex-wrap: wrap; gap: 6px 24px; color: var(--muted); margin-top: 9px; font-size: .88rem; }
.scope-meta span { overflow-wrap: anywhere; }
.scope-meta a { font-weight: 650; }
.surface { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; }
.hero { padding: clamp(12px, 2.3vw, 28px); border-top: 3px solid var(--accent); }
.section-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 6px 20px; }
.section-head p, .chart-note, .empty { color: var(--muted); font-size: .88rem; }
.section-head p { overflow-wrap: anywhere; }
.selectors { display: grid; grid-template-columns: minmax(125px, .6fr) minmax(0, 2fr); gap: 12px; margin: 16px 0 20px; }
label { min-width: 0; font-size: .82rem; font-weight: 650; color: var(--muted); }
select { display: block; width: 100%; min-width: 0; margin-top: 4px; padding: 8px 10px; border: 1px solid #9fb5c2; border-radius: 5px; background: var(--surface); color: var(--ink); font: inherit; }
.hero-grid { display: grid; grid-template-columns: minmax(0, 3fr) minmax(180px, 1fr); gap: 16px; align-items: center; }
.plot { min-width: 0; }
.plot svg { width: 100%; height: auto; display: block; }
.chart-empty { min-height: 130px; display: grid; place-items: center; text-align: center; padding: 20px; background: var(--page); color: var(--muted); border-radius: 6px; }
.plot-narrow { display: none; }
.chart-note { margin-top: 8px; }
.signals { display: grid; padding-left: 16px; border-left: 1px solid var(--line); gap: 10px; }
.signal { --signal-color: var(--accent); }
.signal--dut { --signal-color: #a45f00; }
.signal--wan { --signal-color: #167a96; }
.signal--dns { --signal-color: #167d52; }
.signal--http { --signal-color: #5b3fb5; }
.signal dt { font-size: .81rem; color: var(--muted); }
.signal dd { display: grid; grid-template-columns: minmax(65px, max-content) 1fr; align-items: center; gap: 8px; }
.signal strong { font-size: 1.12rem; }
.signal-track { height: 5px; border-radius: 4px; background: #e5edf1; overflow: hidden; }
.signal-track i { display: block; height: 100%; background: var(--signal-color); }
.section { margin-top: 24px; }
.trend-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-top: 10px; }
.figure, .event-section, .evidence { padding: clamp(12px, 2.2vw, 24px); min-width: 0; }
.throughput { grid-column: 1 / -1; }
.fig-readouts { display: flex; flex-wrap: wrap; gap: 6px 28px; margin: 8px 0; }
.fig-readouts div { display: flex; align-items: baseline; gap: 8px; }
.fig-readouts dt { color: var(--muted); font-size: .83rem; }
.fig-readouts dd { font-size: 1.1rem; font-weight: 700; }
.event-kinds, .sample-key, .timeline { padding: 0; margin: 0; list-style: none; }
.event-kinds { display: flex; flex-wrap: wrap; gap: 6px 18px; margin: 10px 0 12px; }
.event-kinds:empty { display: none; }
.event-kind { color: var(--muted); font-size: .84rem; }
.event-kind::before, .event::before { background: var(--marker, #598093); content: ""; display: inline-block; width: 8px; height: 8px; border-radius: 50%; }
.event-kind::before { margin-right: 6px; }
.event-kind--disconnect, .event--disconnect { --marker: #b1323d; }
.event-kind--sample_gap, .event--sample_gap { --marker: #a45f00; }
.event-kind--business, .event--business { --marker: var(--accent); }
.event { position: relative; display: grid; grid-template-columns: 165px minmax(0, 1fr); gap: 3px 12px; margin-left: 4px; padding: 6px 0 6px 16px; border-left: 1px solid var(--line); overflow-wrap: anywhere; }
.event::before { position: absolute; left: -4.5px; top: 14px; }
.event time, .event-source { color: var(--muted); font-size: .85rem; }
.event-source { display: block; }
.empty { margin-top: 8px; }
details { margin-top: 10px; }
summary { width: fit-content; cursor: pointer; color: var(--accent); font-weight: 650; }
details .timeline { margin-top: 7px; }
.coverage-grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 20px; margin-top: 12px; }
.coverage-grid h3 strong { font-size: 1.25rem; margin-left: 5px; }
.sample-bar { display: flex; height: 14px; border-radius: 6px; overflow: hidden; background: var(--line); margin: 8px 0 10px; }
.sample-bar span { flex-basis: 0; }
.sample-assigned { background: var(--accent); }
.sample-legacy { background: #768da5; }
.sample-unassigned { background: #d6974a; }
.sample-key { display: flex; flex-wrap: wrap; gap: 6px 16px; color: var(--muted); font-size: .82rem; }
.sample-key i { display: inline-block; width: 10px; height: 10px; margin-right: 5px; border-radius: 2px; }
.sample-key strong { margin-left: 5px; color: var(--ink); }
.coverage-counts { display: grid; gap: 4px; align-content: center; }
.coverage-counts div { display: flex; justify-content: space-between; gap: 12px; padding: 2px 0; border-bottom: 1px solid var(--line); }
.coverage-counts dt { color: var(--muted); }
.coverage-counts dd { font-weight: 700; }
.evidence-link { display: inline-block; margin-top: 14px; font-weight: 700; }
@media (max-width: 940px) {
  .hero-grid { grid-template-columns: minmax(0, 1fr); }
  .signals { grid-template-columns: repeat(auto-fit, minmax(117px, 1fr)); padding: 12px 0 0; border: 0; border-top: 1px solid var(--line); }
}
@media (max-width: 720px) {
  .trend-grid, .coverage-grid { grid-template-columns: minmax(0, 1fr); }
  .event { grid-template-columns: minmax(0, 1fr); }
}
@media screen and (max-width: 640px) {
  .plot-wide { display: none; }
  .plot-narrow { display: block; }
}
@media (max-width: 450px) {
  .selectors { grid-template-columns: minmax(0, 1fr); }
  .report-head { padding-top: 18px; }
}
@media print {
  @page { margin: 12mm; }
  body, main { background: var(--surface); }
  main { padding: 0; }
  .selectors, .evidence-link, .scope-meta a { display: none; }
  .hero-grid { grid-template-columns: minmax(0, 1fr); }
  .signals { grid-template-columns: repeat(5, minmax(0, 1fr)); padding: 8px 0 0; border: 0; }
  .hero, .figure, .evidence, .event { break-inside: avoid; }
  .signal-track, .sample-bar { print-color-adjust: exact; }
}
"""


def render_html_report(
    *,
    requested_start: float,
    requested_end: float,
    device_names: Sequence[str],
    client_type: str,
    coverage: ReportCoverage,
    trend_data: TrendReportData,
    markdown_filename: str,
) -> str:
    devices = {
        item.device_id: item.label
        for item in trend_data.dut_selections
        if item.device_id is not None
    }
    dut_selections = [
        _selection_payload(item, trend_data, devices) for item in trend_data.dut_selections
    ]
    client_selections = [
        _selection_payload(item, trend_data, devices)
        for item in trend_data.client_selections
        if item.mount_id is not None
    ]
    payload = {
        "dutSelections": dut_selections,
        "clientSelections": client_selections,
        "events": dut_selections[0]["events"],
    }
    encoded = (
        json.dumps(payload, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    initial = dut_selections[0]
    dut_options = "".join(
        f'<option value="{escape(item.key, quote=True)}">{escape(item.label)}</option>'
        for item in trend_data.dut_selections
    )
    client_options = "".join(
        f'<option value="{escape(item.key, quote=True)}">{escape(item.label)}</option>'
        for item in trend_data.client_selections
    )
    device_list = escape("、".join(device_names) or "—")
    evidence_href = quote(markdown_filename, safe="")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>监控报告</title>
<style>{_STYLE}</style>
</head>
<body>
<main>
  <header class="report-head">
    <h1>监控报告</h1>
    <p class="report-range">实际覆盖 {_time(trend_data.window_start)} 至 {_time(trend_data.window_end)}<span>UTC</span></p>
    <div class="scope-meta">
      <span>请求时间 {_time(requested_start)} 至 {_time(requested_end)} UTC</span>
      <span>设备 {device_list}</span><span>客户端类型 {escape(client_type)}</span>
      <a href="#evidence">查看证据来源</a>
    </div>
  </header>
  <section class="surface hero" aria-labelledby="connection-title">
    <div class="section-head"><h2 id="connection-title">连接概览</h2><p id="active-scope" aria-live="polite">全部 DUT / 全部客户端</p></div>
    <div class="selectors">
      <label>设备（DUT）<select id="dut-select">{dut_options}</select></label>
      <label>客户端挂载<select id="client-select">{client_options}</select></label>
    </div>
    <div class="hero-grid">
      <div>
        <div id="chart-success" class="plot">{initial["successSvg"]}</div>
        <p class="chart-note">横轴使用 UTC。断开的曲线表示缺测，竖线标记关联断开。</p>
      </div>
      <dl id="readouts" class="signals" aria-label="连接读数">{initial["signalMarkup"]}</dl>
    </div>
  </section>
  <section class="section" aria-labelledby="trend-title">
    <h2 id="trend-title">网络质量与速率</h2>
    <div class="trend-grid">
      <section class="surface figure" aria-labelledby="rtt-title">
        <h3 id="rtt-title">往返时延（RTT）</h3>
        <dl id="rtt-readouts" class="fig-readouts">{initial["rttMarkup"]}</dl>
        <div id="chart-rtt" class="plot">{initial["rttSvg"]}</div>
      </section>
      <section class="surface figure" aria-labelledby="loss-title">
        <h3 id="loss-title">探测丢包率</h3>
        <dl id="loss-readouts" class="fig-readouts">{initial["lossMarkup"]}</dl>
        <div id="chart-loss" class="plot">{initial["lossSvg"]}</div>
      </section>
      <section class="surface figure throughput" aria-labelledby="throughput-title">
        <h3 id="throughput-title">吞吐速率</h3>
        <dl id="throughput-readouts" class="fig-readouts">{initial["throughputMarkup"]}</dl>
        <div id="chart-throughput" class="plot">{initial["throughputSvg"]}</div>
      </section>
    </div>
  </section>
  <section class="section surface event-section" aria-labelledby="event-title">
    <div class="section-head"><h2 id="event-title">事件时间线</h2><p>最近事件在前，时间使用 UTC</p></div>
    <ul id="event-kinds" class="event-kinds" aria-label="当前范围内的事件数量">{initial["eventSummary"]}</ul>
    <div id="event-list">{initial["eventMarkup"]}</div>
  </section>
  <section id="evidence" class="section surface evidence" aria-labelledby="evidence-title">
    <div class="section-head"><h2 id="evidence-title">全报告采样与证据</h2><p>统计整个报告范围</p></div>
    {_coverage(coverage)}
    <a class="evidence-link" href="{evidence_href}">打开 Markdown 明细</a>
    <p class="chart-note">明细包含客户端挂载、IP、计数器空档、历史样本和业务记录。</p>
  </section>
</main>
<script>
const reportData = {encoded};
const dutSelect = document.getElementById('dut-select');
const clientSelect = document.getElementById('client-select');
const activeScope = document.getElementById('active-scope');
const output = [
  ['chart-success', 'successSvg'], ['readouts', 'signalMarkup'],
  ['chart-rtt', 'rttSvg'], ['rtt-readouts', 'rttMarkup'],
  ['chart-loss', 'lossSvg'], ['loss-readouts', 'lossMarkup'],
  ['chart-throughput', 'throughputSvg'], ['throughput-readouts', 'throughputMarkup'],
  ['event-list', 'eventMarkup'], ['event-kinds', 'eventSummary']
].map(([id, key]) => [document.getElementById(id), key]);

function fillClients(deviceKey) {{
  clientSelect.options.length = 0;
  const options = [{{ key: 'all', label: '全部客户端' }}, ...reportData.clientSelections.filter(
    item => deviceKey === 'all' || item.deviceId === deviceKey
  )];
  for (const item of options) {{
    const option = document.createElement('option');
    option.value = item.key;
    option.textContent = item.label;
    clientSelect.appendChild(option);
  }}
  clientSelect.value = 'all';
}}

function render() {{
  const dut = reportData.dutSelections.find(item => item.key === dutSelect.value);
  const client = reportData.clientSelections.find(item => item.key === clientSelect.value);
  const selection = client ?? dut;
  if (!selection) return;
  activeScope.textContent = client ? client.label : dut.label + ' / 全部客户端';
  for (const [element, key] of output) element.innerHTML = selection[key];
}}

dutSelect.addEventListener('change', () => {{
  fillClients(dutSelect.value);
  render();
}});
clientSelect.addEventListener('change', render);
</script>
</body>
</html>
"""
