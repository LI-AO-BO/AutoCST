"""Show local paired-job progress from saved receipts and solver logs. Never call CST."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import html
import json
import math
from pathlib import Path
import re
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else {}
    except (OSError, UnicodeError, ValueError):
        return {}


def tail(path):
    try:
        with path.open("rb") as stream:
            stream.seek(0, 2)
            stream.seek(max(stream.tell()-262144, 0))
            return stream.read(262144).decode("utf-8", errors="replace")
    except OSError:
        return ""


def parse_progress(log):
    values = {}
    for field,pattern in [
        ("pass", r"Adaptive mesh refinement pass\s+(\d+)"),
        ("cells", r"Number of mesh cells\s*:\s*(\d+)"),
        ("sample", r"Calculation\s+(\d+\s+of\s+\d+)\s+\(Frequency:")]:
        matches = re.findall(pattern,log)
        if matches:
            values[field] = matches[-1]
    return values


def number(value):
    if type(value) in (float,int) and math.isfinite(value):
        return f"{value:.6g}"
    return "—"


def status(folder, run_id, result):
    evidence = read(folder/"solver_evidence.json")
    info = read(folder/"job.json")
    params = info.get("parameters", {})
    text = tail(folder/"project/Result/Model.log")
    measures = parse_progress(text)
    label, level = "等待建模", "waiting"
    for file, state in [("preparation","建立模型"), ("prepared","模型就绪"),
                        ("start_intent","已请求求解"), ("solver_completed","求解调用已返回"),
                        ("solver_saved","已保存工程"),("numerical_check","已生成数值检查")]:
        if read(folder/(file+".json")):
            label,level=state,"pending"
    if label=="已请求求解" and measures:
        label="频点计算" if "sample" in measures else "自适应网格"
    if result:
        if result.get("state")=="completed" and result.get("numerical_check") is True:
            label,level="计算完成，数值检查通过","ok"
        else:
            label,level="已返回，请检查结果","attention"
    return {"run_id":run_id,"state":label,"level":level,
            "grid":number(params.get("gap_mesh_divisions")),
            "pass":number(evidence["adaptation_passes"]) if "adaptation_passes" in evidence else measures.get("pass","—"),
            "cells":number(evidence["final_mesh_cells"]) if "final_mesh_cells" in evidence else measures.get("cells","—"),
            "sample":measures.get("sample","—"),
            "delta":number(evidence.get("last_adaptation_delta_s")),
            "seconds":number(result.get("solver_seconds") if result else None)}


def snapshot(root, group):
    if not re.fullmatch(r"[0-9a-f]{16}",group):
        raise ValueError("Expected a 16-digit hexadecimal pair ID")
    folder = root/".autocst"/"paired"/group
    intent, header, outcome = (read(folder/f"{file}.json") for file in ("intent","pair","outcome"))
    summary = {"id":group, "done":False, "members":[], "workers":intent.get("lane_workers")}
    ids = header.get("runs")
    if not ids:
        return summary
    if (not isinstance(ids,list) or len(ids)!=2 or
            any(not isinstance(i,str) or not re.fullmatch(r"[a-f0-9]{32}",i) for i in ids) or ids[0]==ids[1]):
        raise ValueError("Unrecognized run IDs")
    results = outcome.get("lanes", [])
    if results:
        if outcome.get("pair_id")!=group or not isinstance(results,list) or len(results)!=2 or any(
                not isinstance(r,dict) or r.get("run_id")!=i or r.get("lane")!=k
                for r,i,k in zip(results,ids,"ab")):
            raise ValueError("Unmatched pair outcome")
        summary["done"]=True
    for idx,key in enumerate("ab"):
        run=folder/key/".autocst"/"research_runs"/ids[idx]
        summary["members"].append(status(run, ids[idx], results[idx] if results else {}))
    return summary


def render(groups, refresh):
    meta = '<meta http-equiv="refresh" content="5">' if refresh else ""
    blocks = []
    for idx,group in enumerate(groups,1):
        mode = {1:"依次运行", 2:"双路运行"}.get(group["workers"],"待分配")
        cards = []
        for k,m in zip("AB",group["members"]):
            readings = [("缝隙划分","grid"),("最近网格轮次","pass"),("网格数量","cells"),
                        ("最近频点序号","sample"),("末轮 ΔS","delta"),("求解用时（秒）","seconds")]
            table="".join(f"<dt>{term}</dt><dd>{html.escape(m[field])}</dd>" for term,field in readings)
            cards.append(f'<article class="{m["level"]}"><strong>{k}　{m["state"]}</strong>'
                         f'<dl>{table}</dl><small>任务 {m["run_id"][:12]}…</small></article>')
        detail="".join(cards) or "<article>等待配对记录</article>"
        blocks.append(f'<section><h2>第 {idx} 组　{mode}</h2><small>{group["id"]}</small>'
                      f'<div>{detail}</div></section>')
    when=datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
    caption = "自动刷新中" if refresh else "静态记录，已停止刷新"
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">{meta}
<title>AutoCST · 本地计算进度</title><style>
*{{box-sizing:border-box}}body{{font:16px/1.55 "Segoe UI","Microsoft YaHei",sans-serif;background:#f2f6f5;color:#183247;margin:0 auto;padding:24px;max-width:960px}}
header{{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:5px}}
h1{{font-size:25px;margin:0}}h2{{font-size:18px;display:inline-block;margin:20px 13px 10px 0}}
small,p{{font-size:14px;color:#4d6473}}div{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}
article{{background:white;border:1px solid #d5e2e2;padding:17px 21px;border-radius:10px;border-top:4px solid #8a9eaa}}
.pending{{border-top-color:#2967ad}}.ok{{border-top-color:#008271}}.attention{{border-top-color:#be4929}}
dl{{display:grid;grid-template-columns:1fr auto;gap:3px;margin:12px 0}}dd{{font-variant-numeric:tabular-nums;text-align:right;margin:0;font-weight:600}}
@media(max-width:580px){{body{{padding:14px}}div{{grid-template-columns:1fr}}}}
</style></head><body><header><h1>AutoCST　单元计算进度</h1><small>{caption} · {when}</small></header>
{"".join(blocks)}
<p>显示本机求解日志和运行记录中最近读到的值。破折号表示暂无记录，轮次与频点序号不能换算为完成百分比。数值检查通过后，仍需独立比较网格与实际响应。</p>
</body></html>"""


def watch(root, ids, seconds=0):
    if not ids or len(ids)>8 or len(set(ids))!=len(ids) or not 0<=seconds<=86400:
        raise ValueError("Supply 1–8 distinct pair IDs and a duration from 0 to 86400 seconds")
    token=hashlib.sha256(",".join(ids).encode()).hexdigest()[:16]
    destination=root/".autocst"/"pair_views"/token/"index.html"
    end=time.monotonic()+seconds
    first=True
    while True:
        groups=[snapshot(root,g) for g in ids]
        refresh=time.monotonic()<end and not all(x["done"] for x in groups)
        destination.parent.mkdir(exist_ok=True,parents=True)
        with tempfile.NamedTemporaryFile(dir=destination.parent,mode="w",encoding="utf-8",delete=False) as stream:
            stream.write(render(groups,refresh))
        temp=Path(stream.name)
        try:
            temp.replace(destination)
        finally:
            temp.unlink(missing_ok=True)
        if first:
            print(destination.resolve().as_uri(),flush=True)
            first=False
        if not refresh:
            return groups
        time.sleep(min(4.,max(0.,end-time.monotonic())))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pairs",nargs="+")
    parser.add_argument("--watch-seconds",type=int,default=0)
    args=parser.parse_args()
    data=watch(ROOT,args.pairs,args.watch_seconds)
    # Keep redirected output portable across the Windows OEM and UTF-8 code pages.
    print(json.dumps(data,allow_nan=False))
