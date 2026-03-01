from __future__ import annotations

import os
import tempfile
from typing import List, Optional

from fastapi import FastAPI, UploadFile, File, Form
from fastapi.responses import JSONResponse, FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware

from parser import (
    load_template_definition,
    parse_physician_availability,
    infer_month_year_days_from_filenames,
)
from scheduler import build_schedule
from exporter import export_schedule_xlsx
from compare import compare_with_manual_schedule

APP_DATA_DIR = os.environ.get("KEA_APP_DATA_DIR", tempfile.gettempdir())

app = FastAPI(title="KEA Scheduler MVP", version="0.2")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return """
<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>KEA Scheduler Trial</title>
  <style>
    body { font-family: system-ui, -apple-system, Segoe UI, Roboto, Arial; margin: 24px; }
    .card { max-width: 1100px; margin: 0 auto; padding: 18px; border: 1px solid #ddd; border-radius: 14px; }
    .drop { border: 2px dashed #aaa; border-radius: 14px; padding: 22px; text-align: center; }
    .row { display:flex; gap:12px; flex-wrap:wrap; align-items:center; }
    input, button { font-size: 14px; padding: 8px 10px; }
    button { cursor:pointer; }
    pre { background:#f7f7f7; padding: 12px; border-radius: 12px; overflow:auto; max-height: 320px; }
    .muted { color:#666; font-size: 13px; }
    ul { margin: 8px 0; max-height: 140px; overflow:auto; }
    .pill { display:inline-block; padding: 2px 8px; border-radius: 999px; border:1px solid #ddd; font-size: 12px; margin-left: 6px; color:#444;}
  </style>
</head>
<body>
  <div class="card">
    <h2>KEA Scheduler Trial <span class="pill">v0.2</span></h2>
    <p class="muted">
      Upload the <strong>Template/Master</strong> to define shift rows, then drop up to 100 completed preference sheets.
      Flags any shift-slot/day with availability below a threshold (default 10).
    </p>

    <div class="row">
      <label>Template (.xlsx): <input id="template" type="file" accept=".xlsx" /></label>
      <label>Manual schedule (optional, .xlsx): <input id="manual" type="file" accept=".xlsx,.xlsm" /></label>
      <label>Threshold: <input id="threshold" type="number" min="0" value="10" style="width:80px" /></label>
      <label>Upload folder (Chrome/Edge): <input id="folder" type="file" webkitdirectory directory multiple /></label>
      <label>Upload files: <input id="files" type="file" multiple accept=".xlsx,.xlsm" /></label>
      <button id="run">Generate schedule</button>
    </div>

    <div style="height:12px"></div>

    <div class="drop" id="drop">
      <strong>Drag & drop preference sheets here</strong>
      <div class="muted">Or use the file inputs above.</div>
    </div>

    <h3>Selected preference sheets</h3>
    <ul id="list"></ul>

    <h3>Result</h3>
    <div id="result" class="muted">No run yet.</div>
    <pre id="log"></pre>
  </div>

<script>
  const drop = document.getElementById("drop");
  const list = document.getElementById("list");
  const log = document.getElementById("log");
  const result = document.getElementById("result");
  const fileInput = document.getElementById("files");
  const folderInput = document.getElementById("folder");
  const templateInput = document.getElementById("template");
  const manualInput = document.getElementById("manual");
  const thresholdInput = document.getElementById("threshold");
  const runBtn = document.getElementById("run");

  let selectedFiles = [];
  function refreshList(){
    list.innerHTML = "";
    selectedFiles.forEach(f => {
      const li = document.createElement("li");
      li.textContent = f.name;
      list.appendChild(li);
    });
  }

  function addFiles(files){
    for (const f of files){
      const nm = f.name.toLowerCase();
      if (!nm.endsWith(".xlsx") && !nm.endsWith(".xlsm")) continue;
      selectedFiles.push(f);
    }
    const seen = new Set();
    selectedFiles = selectedFiles.filter(f => (seen.has(f.name) ? false : seen.add(f.name)));
    refreshList();
  }

  fileInput.addEventListener("change", e => addFiles(e.target.files));
  folderInput.addEventListener("change", e => addFiles(e.target.files));

  drop.addEventListener("dragover", e => { e.preventDefault(); drop.style.borderColor="#333"; });
  drop.addEventListener("dragleave", e => { drop.style.borderColor="#aaa"; });
  drop.addEventListener("drop", e => {
    e.preventDefault();
    drop.style.borderColor="#aaa";
    addFiles(e.dataTransfer.files);
  });

  runBtn.addEventListener("click", async () => {
    if (!templateInput.files.length){
      alert("Please select the template/master .xlsx first.");
      return;
    }
    if (selectedFiles.length === 0){
      alert("Please select at least one completed preference sheet.");
      return;
    }

    const form = new FormData();
    form.append("template", templateInput.files[0]);
    selectedFiles.forEach(f => form.append("files", f));
    if (manualInput.files.length) form.append("manual_schedule", manualInput.files[0]);
    form.append("threshold", thresholdInput.value || "10");

    result.textContent = "Running...";
    log.textContent = "";

    const resp = await fetch("/generate", { method:"POST", body: form });
    if (!resp.ok){
      const txt = await resp.text();
      result.textContent = "Error";
      log.textContent = txt;
      return;
    }
    const data = await resp.json();
    log.textContent = JSON.stringify(data, null, 2);
    if (data.download_url){
      let html = `Done. <a href="${data.download_url}">Download schedule</a>`;
      if (data.coverage_url) html += ` | <a href="${data.coverage_url}">Download coverage report</a>`;
      result.innerHTML = html;
    } else {
      result.textContent = "Done (no download returned).";
    }
  });
</script>
</body>
</html>
    """

@app.post("/generate")
async def generate(
    template: UploadFile = File(...),
    files: List[UploadFile] = File(...),
    threshold: int = Form(10),
    manual_schedule: Optional[UploadFile] = File(None),
) -> JSONResponse:
    run_dir = tempfile.mkdtemp(prefix="kea_run_", dir=APP_DATA_DIR)

    template_path = os.path.join(run_dir, template.filename)
    with open(template_path, "wb") as f:
        f.write(await template.read())

    file_paths: List[str] = []
    for uf in files[:200]:
        p = os.path.join(run_dir, uf.filename)
        with open(p, "wb") as f:
            f.write(await uf.read())
        file_paths.append(p)

    manual_path = None
    if manual_schedule is not None:
        manual_path = os.path.join(run_dir, manual_schedule.filename)
        with open(manual_path, "wb") as f:
            f.write(await manual_schedule.read())

    template_def = load_template_definition(template_path)
    inferred = infer_month_year_days_from_filenames([os.path.basename(template_path)] + [os.path.basename(p) for p in file_paths])

    physicians = []
    errors = []
    for p in file_paths:
        try:
            parsed = parse_physician_availability(p, template_def, month_days=inferred["month_days"])
            physicians.append(parsed)
        except Exception as e:
            errors.append({"file": os.path.basename(p), "error": str(e)})

    schedule, qa, coverage = build_schedule(
    template_def,
    physicians,
    month_days=inferred["month_days"],
    low_avail_threshold=threshold,
    month=inferred.get("month"),
    year=inferred.get("year"),
)
    manual_diff = None
    if manual_path:
        try:
            manual_diff = compare_with_manual_schedule(manual_path, template_def, schedule, month_days=inferred["month_days"])
        except Exception as e:
            manual_diff = {"error": str(e)}

    out_path = os.path.join(run_dir, f"{inferred['month_name']}_{inferred['year']}_Schedule.xlsx")
    coverage_path = os.path.join(run_dir, f"{inferred['month_name']}_{inferred['year']}_Coverage.xlsx")
    export_schedule_xlsx(out_path, coverage_path, template_def, schedule, qa, coverage, month_days=inferred["month_days"], month_name=inferred["month_name"], year=inferred["year"])

    run_id = os.path.basename(run_dir)
    download_name = os.path.basename(out_path)
    coverage_name = os.path.basename(coverage_path)

    app.state._downloads = getattr(app.state, "_downloads", {})
    app.state._downloads[(run_id, download_name)] = out_path
    app.state._downloads[(run_id, coverage_name)] = coverage_path

    return JSONResponse({
        "run_id": run_id,
        "inferred": inferred,
        "threshold": threshold,
        "parsed_count": len(physicians),
        "parse_errors": errors,
        "qa": qa,
        "coverage_summary": coverage.get("summary"),
        "manual_comparison": manual_diff,
        "download_url": f"/download/{run_id}/{download_name}",
        "coverage_url": f"/download/{run_id}/{coverage_name}",
    })

@app.get("/download/{run_id}/{filename}")
def download(run_id: str, filename: str) -> FileResponse:
    path = getattr(app.state, "_downloads", {}).get((run_id, filename))
    if not path or not os.path.exists(path):
        return FileResponse(path="", status_code=404)
    return FileResponse(path, filename=filename, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
