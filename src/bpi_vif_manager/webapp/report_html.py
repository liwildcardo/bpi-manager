"""Self-contained white-theme HTML monitoring report."""

# ruff: noqa: E501

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timezone
from html import escape

from bpi_vif_manager.webapp.report_charts import (
    ChartEvent,
    TrendCharts,
    TrendReportData,
    TrendSelection,
    render_line_chart_svg,
)


def _average(values: Sequence[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return sum(present) / len(present) if present else None


def _iso_text(value: float) -> str:
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _number(value: float | None, suffix: str = "") -> str:
    if value is None:
        return "—"
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{text}{suffix}"


def _selection_readouts(charts: TrendCharts) -> list[dict[str, str]]:
    success = {series.key: series for series in charts.success_rate}
    probe = {series.key: series for series in charts.probe}
    return [
        {
            "label": "DUT 网关成功率",
            "value": _number(_average([point.y for point in success["dut_success"].points]), "%"),
        },
        {
            "label": "WAN 公网成功率",
            "value": _number(_average([point.y for point in success["wan_success"].points]), "%"),
        },
        {
            "label": "DNS 成功率",
            "value": _number(_average([point.y for point in success["dns_success"].points]), "%"),
        },
        {
            "label": "HTTP 可达率",
            "value": _number(_average([point.y for point in success["http_success"].points]), "%"),
        },
        {
            "label": "DUT 平均 RTT",
            "value": _number(_average([point.y for point in probe["dut_rtt"].points]), " ms"),
        },
        {
            "label": "WAN 平均 RTT",
            "value": _number(_average([point.y for point in probe["wan_rtt"].points]), " ms"),
        },
        {
            "label": "DUT 平均丢包率",
            "value": _number(_average([point.y for point in probe["dut_loss"].points]), "%"),
        },
        {
            "label": "WAN 平均丢包率",
            "value": _number(_average([point.y for point in probe["wan_loss"].points]), "%"),
        },
    ]


def _events_for_selection(
    selection: TrendSelection, events: Sequence[ChartEvent]
) -> tuple[ChartEvent, ...]:
    if selection.mount_id is not None:
        return tuple(event for event in events if event.mount_id == selection.mount_id)
    if selection.device_id is not None:
        return tuple(event for event in events if event.device_id == selection.device_id)
    return tuple(events)


def _selection_payload(
    selection: TrendSelection,
    window_start: float,
    window_end: float,
    events: Sequence[ChartEvent],
) -> dict:
    charts = selection.charts
    selection_events = _events_for_selection(selection, events)
    return {
        "key": selection.key,
        "label": selection.label,
        "deviceId": selection.device_id,
        "mountId": selection.mount_id,
        "readouts": list(selection.readouts),
        "successSvg": render_line_chart_svg(
            "连接成功率",
            charts.success_rate,
            y_min=0,
            y_max=100,
            events=selection_events,
            window_start=window_start,
            window_end=window_end,
        ),
        "probeSvg": render_line_chart_svg(
            "探测 RTT / 丢包率",
            charts.probe,
            y_min=0,
            right_min=0,
            right_max=100,
            window_start=window_start,
            window_end=window_end,
        ),
        "throughputSvg": render_line_chart_svg(
            "吞吐速率",
            charts.throughput,
            y_min=0,
            window_start=window_start,
            window_end=window_end,
        ),
        "events": [
            {
                "at": event.at,
                "kind": event.kind,
                "text": event.text,
            }
            for event in selection_events
        ],
    }


def render_html_report(
    *,
    title: str,
    metadata_html: str,
    readouts: Sequence[tuple[str, str]],
    trend_data: TrendReportData,
    details_html: str,
    markdown_filename: str,
) -> str:
    payload = {
        "dutSelections": [
            _selection_payload(
                item, trend_data.window_start, trend_data.window_end, trend_data.events
            )
            for item in trend_data.dut_selections
        ],
        "clientSelections": [
            _selection_payload(
                item, trend_data.window_start, trend_data.window_end, trend_data.events
            )
            for item in trend_data.client_selections
        ],
        "events": [
            {"at": event.at, "kind": event.kind, "text": event.text} for event in trend_data.events
        ],
    }
    encoded = (
        json.dumps(payload, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    initial_readouts = "".join(
        f'<div class="readout"><span>{escape(label)}</span><strong>{escape(value)}</strong></div>'
        for label, value in readouts
    )
    initial_events = (
        "".join(
            f"<li>{escape(_iso_text(event.at))}：{escape(event.text)}</li>"
            for event in trend_data.events
        )
        or "<li>无数据事件</li>"
    )
    initial_dut_options = "".join(
        f'<option value="{escape(item.key, quote=True)}">{escape(item.label)}</option>'
        for item in trend_data.dut_selections
    )
    initial_client_options = "".join(
        f'<option value="{escape(item.key, quote=True)}">{escape(item.label)}</option>'
        for item in trend_data.client_selections
    )
    initial_selection = (
        payload["dutSelections"][0]
        if payload["dutSelections"]
        else payload["clientSelections"][0]
        if payload["clientSelections"]
        else None
    )
    initial_success = (
        initial_selection["successSvg"]
        if initial_selection
        else render_line_chart_svg("连接成功率", ())
    )
    initial_probe = (
        initial_selection["probeSvg"]
        if initial_selection
        else render_line_chart_svg("探测 RTT / 丢包率", ())
    )
    initial_throughput = (
        initial_selection["throughputSvg"]
        if initial_selection
        else render_line_chart_svg("吞吐速率", ())
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{escape(title)}</title>
<style>
:root {{ color-scheme: light; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: #f3f6f7; color: #183038; font-family: 'Microsoft YaHei','PingFang SC',Arial,sans-serif; line-height: 1.5; }}  # noqa: E501
main {{ max-width: 1180px; margin: 0 auto; padding: 28px; background: #ffffff; min-height: 100vh; }}
header {{ border-bottom: 1px solid #d8e2e5; padding-bottom: 18px; }}
h1 {{ margin: 0 0 8px; font-size: 27px; }}
h2 {{ font-size: 19px; margin: 26px 0 12px; }}
h3 {{ font-size: 16px; }}
.meta {{ color: #5e7479; font-size: 13px; }}
.readouts {{ display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 10px; margin: 20px 0; }}  # noqa: E501
.readout {{ background: #f5f8f8; border: 1px solid #d8e2e5; padding: 12px; }}
.readout span {{ display: block; color: #5e7479; font-size: 12px; }}
.readout strong {{ display: block; color: #167a96; font-size: 21px; margin-top: 4px; }}
.selectors {{ display: flex; flex-wrap: wrap; gap: 12px; margin: 18px 0; }}
label {{ color: #425b61; font-size: 13px; }}
select {{ margin-left: 6px; min-width: 220px; padding: 7px; border: 1px solid #b5c6c9; background: #ffffff; color: #183038; }}  # noqa: E501
.chart {{ border: 1px solid #d8e2e5; padding: 12px; margin: 14px 0; background: #ffffff; }}
.chart svg {{ display: block; width: 100%; height: auto; }}
.events {{ margin: 10px 0 20px; padding-left: 22px; color: #425b61; }}
.details {{ overflow-x: auto; }}
.details table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin: 10px 0 22px; }}
.details th, .details td {{ border: 1px solid #d8e2e5; padding: 7px; text-align: left; vertical-align: top; }}  # noqa: E501
.details th {{ background: #eef3f4; }}
.file-note {{ margin-top: 26px; padding-top: 14px; border-top: 1px solid #d8e2e5; color: #5e7479; }}
@media (max-width: 800px) {{ .readouts {{ grid-template-columns: repeat(2,minmax(0,1fr)); }} main {{ padding: 16px; }} }}  # noqa: E501
@media print {{ body, main {{ background: #ffffff; }} main {{ max-width: none; padding: 0; }} select {{ border: 0; }} .chart {{ break-inside: avoid; }} }}  # noqa: E501
</style>
</head>
<body>
<main>
<header>
<h1>{escape(title)}</h1>
<div class="meta">{metadata_html}</div>
</header>
<section id="readouts" class="readouts">{initial_readouts}</section>
<div class="selectors">
<label>DUT <select id="dut-select">{initial_dut_options}</select></label>
<label>客户端 <select id="client-select">{initial_client_options}</select></label>
</div>
<section id="chart-success" class="chart">{initial_success}</section>
<section id="chart-probe" class="chart">{initial_probe}</section>
<section id="chart-throughput" class="chart">{initial_throughput}</section>
<h2>数据事件</h2>
<ul id="event-list" class="events">{initial_events}</ul>
<section class="details">
<h2>详细证据</h2>
{details_html}
</section>
<div class="file-note">同目录 Markdown 证据文件：{escape(markdown_filename)}</div>
</main>
<script>
const reportData = {encoded};
const dutSelect = document.getElementById('dut-select');
const clientSelect = document.getElementById('client-select');
const readouts = document.getElementById('readouts');
const successChart = document.getElementById('chart-success');
const probeChart = document.getElementById('chart-probe');
const throughputChart = document.getElementById('chart-throughput');
const eventList = document.getElementById('event-list');
let currentClient = 'all';

function option(value, label) {{
  const node = document.createElement('option');
  node.value = value;
  node.textContent = label;
  return node;
}}

function fillClients(deviceId) {{
  clientSelect.innerHTML = '';
  reportData.clientSelections.filter(item => deviceId === 'all' || item.deviceId === deviceId || item.key === 'all')  // noqa: E501
    .forEach(item => clientSelect.appendChild(option(item.key, item.label)));
  currentClient = 'all';
  clientSelect.value = currentClient;
}}

function eventTime(value) {{
  return new Date(value * 1000).toISOString().replace('T', ' ').replace('.000Z', ' UTC');
}}

function escapeHtml(value) {{
  return String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}}

function render() {{
  const client = reportData.clientSelections.find(item => item.key === currentClient);
  const dut = reportData.dutSelections.find(item => item.key === dutSelect.value);
  const selection = currentClient !== 'all' && client ? client : dut;
  if (!selection) return;
  readouts.innerHTML = selection.readouts.map(item =>
    '<div class="readout"><span>' + escapeHtml(item.label) + '</span><strong>' + escapeHtml(item.value) + '</strong></div>'
  ).join('');
  successChart.innerHTML = selection.successSvg;
  probeChart.innerHTML = selection.probeSvg;
  throughputChart.innerHTML = selection.throughputSvg;
  eventList.innerHTML = selection.events.length
    ? selection.events.map(event => '<li>' + eventTime(event.at) + '：' + escapeHtml(event.text) + '</li>').join('')  // noqa: E501
    : '<li>无数据事件</li>';
}}

fillClients('all');
dutSelect.addEventListener('change', () => {{
  fillClients(dutSelect.value);
  render();
}});
clientSelect.addEventListener('change', () => {{
  currentClient = clientSelect.value;
  render();
}});
render();
</script>
</body>
</html>
"""
