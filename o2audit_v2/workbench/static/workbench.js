const $ = (sel) => document.querySelector(sel);
const state = {
  view: "audits",
  status: null,
  selectedAuditId: null,
  selectedUnitId: null,
  selectedEvidenceIdx: 0,
  selectedBuildId: null,
  buildFilter: "all",
  ruleQuery: "",
};

function esc(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { el.hidden = true; }, 3200);
}

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try { detail = (await res.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.text();
}

async function waitJob(jobId) {
  for (let i = 0; i < 120; i++) {
    const job = await api(`/api/jobs/${jobId}`);
    if (job.status === "done" || job.status === "failed") return job;
    await new Promise((r) => setTimeout(r, 300));
  }
  return api(`/api/jobs/${jobId}`);
}

async function refreshStatus() {
  state.status = await api("/api/status");
  const hashEl = $("#active-hash");
  const dotEl = $("#active-dot");
  if (state.status.active) {
    hashEl.textContent = state.status.active.sha256.slice(0, 12);
    dotEl.classList.add("on");
  } else {
    hashEl.textContent = "未激活";
    dotEl.classList.remove("on");
  }
}

function openModal(title, html) {
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML = html;
  $("#modal").showModal();
}

async function renderAudits() {
  const [datasets, jobs] = await Promise.all([api("/api/datasets"), api("/api/jobs?kind=audit")]);
  if (!state.selectedAuditId && jobs.length) state.selectedAuditId = jobs[0].id;
  const rows = state.selectedAuditId ? await api(`/api/audits/${state.selectedAuditId}/rows`) : [];
  if (rows.length && !rows.some((r) => r.audit_unit_id === state.selectedUnitId)) {
    state.selectedUnitId = rows[0].audit_unit_id;
    state.selectedEvidenceIdx = 0;
  }
  const detail = state.selectedAuditId && state.selectedUnitId
    ? await api(`/api/audits/${state.selectedAuditId}/rows/${state.selectedUnitId}`)
    : null;

  const evList = detail?.output?.evidence || [];
  const activeEv = evList[state.selectedEvidenceIdx] || evList[0] || null;
  const firstMat = detail?.task?.materials?.[0] || null;
  const matId = activeEv?.material_id || firstMat?.material_id;
  const pageIdx = activeEv?.page_index || firstMat?.page_index || 1;
  const imgUrl = detail && matId
    ? `/api/audits/${state.selectedAuditId}/rows/${state.selectedUnitId}/materials/${matId}/${pageIdx}`
    : null;
  const box = activeEv?.bbox;
  const boxStyle = box
    ? `left:${(box[0] * 100).toFixed(2)}%;top:${(box[1] * 100).toFixed(2)}%;width:${((box[2] - box[0]) * 100).toFixed(2)}%;height:${((box[3] - box[1]) * 100).toFixed(2)}%;`
    : "";

  const decisionStage = (detail?.trace?.stages || []).find((s) => s.stage === "decision");
  const checks = decisionStage?.checks || [];

  $("#content").innerHTML = `
    <div class="toolbar">
      <h1>审核证据</h1>
      <div class="actions">
        <button class="btn" id="btn-demo">运行一笔官方示例</button>
        <select id="sel-dataset">${datasets.map((d) => `<option value="${esc(d.id)}">${esc(d.name)} (${d.total})</option>`).join("")}</select>
        <button class="btn quiet" id="btn-run-batch" ${datasets.length ? "" : "disabled"}>批量审核</button>
        <label class="btn quiet">上传材料 ZIP<input type="file" id="up-zip" accept=".zip" hidden></label>
        ${state.selectedAuditId ? `<a class="btn quiet" href="/api/audits/${esc(state.selectedAuditId)}/export">导出 JSONL</a><a class="btn quiet" href="/api/audits/${esc(state.selectedAuditId)}/summary">导出统计</a>` : ""}
      </div>
    </div>

    <div class="card actions">
      <label class="muted">审核批次：</label>
      <select id="sel-audit">${jobs.map((j) => `<option value="${esc(j.id)}" ${j.id === state.selectedAuditId ? "selected" : ""}>${esc(j.id.slice(0, 8))} · ${esc(j.status)} (${j.result?.total ?? "-"} 条)</option>`).join("")}</select>
      <label class="muted">审核单元：</label>
      <select id="sel-unit">${rows.map((r) => `<option value="${esc(r.audit_unit_id)}" ${r.audit_unit_id === state.selectedUnitId ? "selected" : ""}>${esc(r.rule_id)}@${esc(r.rule_version)} · ${esc(r.label || "error")} · ${esc(r.audit_unit_id.slice(0, 12))}</option>`).join("")}</select>
      ${detail ? `<button class="btn quiet" id="btn-trace">查看审核轨迹</button>` : ""}
    </div>

    ${detail ? `
      <div class="grid-2">
        <div class="card">
          <h2>原图与证据框定位 ${matId ? `<span class="muted mono">(${esc(matId)} · 第 ${pageIdx} 页)</span>` : ""}</h2>
          <div class="viewer-stage">
            ${imgUrl ? `<div class="viewer-wrap"><img src="${imgUrl}" alt="审核材料原图">${box ? `<div class="bbox-overlay" style="${boxStyle}"></div>` : ""}</div>` : `<p class="muted">本单元无需图像或无材料</p>`}
          </div>
        </div>
        <div>
          <div class="card">
            <h2>判定结论与溯源信息</h2>
            <p>
              <span class="badge ${esc(detail.output.label || "error")}">${esc(detail.output.label || "error")}</span>
              <span class="badge quiet">${esc(detail.output.applicability || "-")}</span>
              <strong style="margin-left:8px">${esc(detail.output.rule_id)} v${esc(detail.output.rule_version)}</strong>
            </p>
            <p>${esc(detail.output.reason)}</p>
            <p class="muted mono">执行产物：${esc(detail.output.artifact_version)}<br>产物 SHA-256：${esc(detail.artifact?.sha256 || "-")}</p>
            <details style="margin-top:8px">
              <summary style="cursor:pointer;font-weight:600">展开规则原文</summary>
              <pre>${esc(detail.rule || "暂无原文")}</pre>
            </details>
            ${checks.length ? `<details style="margin-top:8px"><summary style="cursor:pointer;font-weight:600">核验步骤明细 (${checks.length})</summary><pre>${esc(JSON.stringify(checks, null, 2))}</pre></details>` : ""}
          </div>
          <div class="card">
            <h2>可定位证据 (${evList.length})</h2>
            ${evList.length ? evList.map((e, idx) => `
              <button class="evidence-item ${idx === state.selectedEvidenceIdx ? "selected" : ""}" data-ev="${idx}">
                <div><strong>${esc(e.fact)}</strong></div>
                <div class="muted mono">${esc(e.material_id)} · 第 ${e.page_index} 页 ${e.bbox ? `· [${e.bbox.map((n) => n.toFixed(2)).join(", ")}]` : "· 整页引用"}</div>
              </button>
            `).join("") : `<p class="muted">本判定无需图像引用（如不适用短路）或未返回具体框。</p>`}
          </div>
        </div>
      </div>
    ` : `<div class="card"><p class="muted">尚未运行审核任务。点击右上角「运行一笔官方示例」即可自动导入规则、构建并演示 B001 3.1。</p></div>`}
  `;

  $("#btn-demo").onclick = async () => {
    try {
      if (!state.status?.rule_versions) {
        toast("正在导入官方 62 条规则...");
        await api("/api/rules/public", { method: "POST" });
      }
      if (!state.status?.active) {
        toast("正在构建规则产物...");
        const b = await api("/api/builds", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
        await waitJob(b.id);
        await refreshStatus();
      }
      toast("正在执行官方示例审核...");
      const a = await api("/api/audits", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dataset: "public-development", selection: state.status.demo_audit_id }),
      });
      await waitJob(a.id);
      state.selectedAuditId = a.id;
      state.selectedUnitId = state.status.demo_audit_id;
      state.selectedEvidenceIdx = 0;
      toast("官方示例审核完成！");
      await render();
    } catch (err) { toast(`失败：${err.message}`); }
  };

  $("#btn-run-batch").onclick = async () => {
    try {
      const ds = $("#sel-dataset").value;
      const a = await api("/api/audits", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ dataset: ds }) });
      toast("批量审核已排队，正在执行...");
      await waitJob(a.id);
      state.selectedAuditId = a.id;
      state.selectedUnitId = null;
      await render();
    } catch (err) { toast(`失败：${err.message}`); }
  };

  $("#up-zip").onchange = async (ev) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      await api("/api/datasets", { method: "POST", body: fd });
      toast("数据集 ZIP 导入成功");
      await render();
    } catch (err) { toast(`导入失败：${err.message}`); }
  };

  const selAudit = $("#sel-audit");
  if (selAudit) selAudit.onchange = () => { state.selectedAuditId = selAudit.value; state.selectedUnitId = null; render(); };
  const selUnit = $("#sel-unit");
  if (selUnit) selUnit.onchange = () => { state.selectedUnitId = selUnit.value; state.selectedEvidenceIdx = 0; render(); };
  document.querySelectorAll("[data-ev]").forEach((btn) => {
    btn.onclick = () => { state.selectedEvidenceIdx = Number(btn.dataset.ev); render(); };
  });
  const btnTrace = $("#btn-trace");
  if (btnTrace && detail) {
    btnTrace.onclick = () => openModal("审核执行轨迹 (Trace)", `<pre>${esc(JSON.stringify(detail.trace, null, 2))}</pre>`);
  }
}

async function renderRules() {
  const data = await api("/api/rules");
  const filtered = data.rules.filter((r) => !state.ruleQuery || `${r.rule_id} ${r.version || r.rule_version} ${r.title || ""}`.toLowerCase().includes(state.ruleQuery.toLowerCase()));
  const latestImport = data.imports[0];

  $("#content").innerHTML = `
    <div class="toolbar">
      <h1>规则管理 (${data.rules.length} 条版本)</h1>
      <div class="actions">
        <button class="btn" id="btn-import-public">导入官方规则</button>
        <label class="btn quiet">导入规则 JSONL<input type="file" id="up-rules" accept=".jsonl,.txt" hidden></label>
        <button class="btn quiet" id="btn-build-all" ${data.rules.length ? "" : "disabled"}>构建全部</button>
      </div>
    </div>

    ${latestImport ? `
      <div class="alert ${latestImport.result.errors?.length ? "error" : "ok"}">
        最近导入（${esc(latestImport.filename)}）：新增 <strong>${latestImport.result.imported}</strong> 条，重复跳过 <strong>${latestImport.result.duplicates}</strong> 条，异常行 <strong>${latestImport.result.errors?.length || 0}</strong> 条。
        ${latestImport.result.errors?.length ? `<ul>${latestImport.result.errors.map((e) => `<li>第 ${e.line ?? "-"} 行（${esc(e.rule_id || "未知")}）：${esc(e.message)}</li>`).join("")}</ul>` : ""}
      </div>
    ` : ""}

    <div class="card">
      <div class="actions" style="margin-bottom:12px">
        <input type="text" id="rule-search" placeholder="搜索规则 ID 或名称，例如 B001 / R050" value="${esc(state.ruleQuery)}" style="min-width:260px">
      </div>
      <table class="table">
        <thead><tr><th>规则 ID</th><th>版本</th><th>规则摘要</th><th>操作</th></tr></thead>
        <tbody>
          ${filtered.map((r) => {
            const ver = r.version || r.rule_version;
            return `<tr>
              <td><strong>${esc(r.rule_id)}</strong></td>
              <td>${esc(ver)}</td>
              <td>${esc((r.rule_text || "").slice(0, 90))}</td>
              <td><button class="btn quiet" data-build-one="${esc(r.rule_id)}@${esc(ver)}">构建此规则</button></td>
            </tr>`;
          }).join("")}
        </tbody>
      </table>
    </div>
  `;

  $("#btn-import-public").onclick = async () => {
    try {
      const res = await api("/api/rules/public", { method: "POST" });
      toast(`导入完成：新增 ${res.imported}，重复 ${res.duplicates}`);
      await refreshStatus();
      await render();
    } catch (err) { toast(`导入失败：${err.message}`); }
  };
  $("#up-rules").onchange = async (ev) => {
    const f = ev.target.files?.[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    try {
      const res = await api("/api/rules/import", { method: "POST", body: fd });
      toast(`导入完成：新增 ${res.imported}，错误 ${res.errors.length}`);
      await refreshStatus();
      await render();
    } catch (err) { toast(`失败：${err.message}`); }
  };
  $("#btn-build-all").onclick = async () => {
    try {
      const job = await api("/api/builds", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
      state.selectedBuildId = job.id;
      location.hash = "#builds";
      await waitJob(job.id);
      await refreshStatus();
      await render();
    } catch (err) { toast(`构建失败：${err.message}`); }
  };
  $("#rule-search").oninput = (e) => { state.ruleQuery = e.target.value; renderRules(); };
  document.querySelectorAll("[data-build-one]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        const job = await api("/api/builds", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rule: btn.dataset.buildOne }),
        });
        state.selectedBuildId = job.id;
        location.hash = "#builds";
        await waitJob(job.id);
        await render();
      } catch (err) { toast(`构建失败：${err.message}`); }
    };
  });
}

async function renderBuilds() {
  const jobs = await api("/api/jobs?kind=build");
  if (!state.selectedBuildId && jobs.length) state.selectedBuildId = jobs[0].id;
  const detail = state.selectedBuildId ? await api(`/api/jobs/${state.selectedBuildId}`) : null;
  const steps = (detail?.steps || []).filter((s) => state.buildFilter === "all" || s.status === state.buildFilter);
  const hasErrors = (detail?.steps || []).some((s) => s.status === "error");

  $("#content").innerHTML = `
    <div class="toolbar">
      <h1>构建状态</h1>
      <div class="actions">
        <select id="sel-build">${jobs.map((j) => `<option value="${esc(j.id)}" ${j.id === state.selectedBuildId ? "selected" : ""}>${esc(j.id.slice(0, 8))} · ${esc(j.status)} · 恢复 ${j.recovered} 次</option>`).join("")}</select>
        <select id="sel-filter">
          <option value="all" ${state.buildFilter === "all" ? "selected" : ""}>全部状态</option>
          <option value="done" ${state.buildFilter === "done" ? "selected" : ""}>仅已完成</option>
          <option value="error" ${state.buildFilter === "error" ? "selected" : ""}>仅失败项</option>
          <option value="queued" ${state.buildFilter === "queued" ? "selected" : ""}>待处理</option>
        </select>
        ${hasErrors ? `<button class="btn" id="btn-retry">仅重试失败项</button>` : ""}
      </div>
    </div>
    ${detail ? `
      <div class="card">
        <p>
          任务 ID：<code class="mono">${esc(detail.id)}</code> · 状态：<span class="badge ${esc(detail.status)}">${esc(detail.status)}</span>
          · 完成 <strong>${detail.result?.built ?? 0}</strong> / 失败 <strong>${detail.result?.failed ?? 0}</strong> / 复用 <strong>${detail.result?.reused ?? 0}</strong>
          ${detail.recovered ? `· 中断恢复 ${detail.recovered} 次` : ""}
        </p>
        ${detail.error ? `<div class="alert error">${esc(detail.error)}</div>` : ""}
        <table class="table">
          <thead><tr><th>规则版本</th><th>状态</th><th>产物版本</th><th>SHA-256 / 失败原因</th></tr></thead>
          <tbody>
            ${steps.map((s) => `<tr>
              <td><strong>${esc(s.key)}</strong></td>
              <td><span class="badge ${esc(s.status)}">${esc(s.status)}</span></td>
              <td class="mono">${esc(s.data?.entry?.artifact_version || "-")}</td>
              <td class="mono">${esc(s.error || s.data?.entry?.sha256 || "-")}</td>
            </tr>`).join("")}
          </tbody>
        </table>
      </div>
    ` : `<div class="card"><p class="muted">暂无构建任务，请先到「规则管理」导入并构建规则。</p></div>`}
  `;
  const sb = $("#sel-build");
  if (sb) sb.onchange = () => { state.selectedBuildId = sb.value; render(); };
  $("#sel-filter").onchange = (e) => { state.buildFilter = e.target.value; render(); };
  const br = $("#btn-retry");
  if (br) {
    br.onclick = async () => {
      try {
        const retried = await api(`/api/jobs/${detail.id}/retry`, { method: "POST" });
        state.selectedBuildId = retried.id;
        toast(`已创建幂等重试任务 ${retried.id.slice(0, 8)}`);
        await waitJob(retried.id);
        await render();
      } catch (err) { toast(`重试失败：${err.message}`); }
    };
  }
}

async function renderVersions() {
  const [releases, datasets, comparisons] = await Promise.all([
    api("/api/releases"),
    api("/api/datasets"),
    api("/api/jobs?kind=compare"),
  ]);
  const bases = releases.filter((r) => !r.candidate);
  const cands = releases.filter((r) => r.candidate);

  $("#content").innerHTML = `
    <div class="toolbar">
      <h1>版本比较与安全发布</h1>
      <div class="actions">
        <button class="btn" id="btn-build-cand">构建候选取证策略 (retry_ocr)</button>
      </div>
    </div>

    <div class="card">
      <h2>运行基线 vs 候选对照</h2>
      <div class="actions">
        <select id="cmp-base">${bases.map((r) => `<option value="${esc(r.id)}">基线 ${esc(r.id.slice(0, 8))} (${esc(r.sha256.slice(0, 10))})</option>`).join("")}</select>
        <select id="cmp-cand">${cands.map((r) => `<option value="${esc(r.id)}">候选 ${esc(r.id.slice(0, 8))} (父:${esc((r.parent || "").slice(0, 8))})</option>`).join("")}</select>
        <select id="cmp-ds">${datasets.map((d) => `<option value="${esc(d.id)}">${esc(d.name)}</option>`).join("")}</select>
        <button class="btn quiet" id="btn-run-cmp" ${bases.length && cands.length ? "" : "disabled"}>运行对照</button>
      </div>
    </div>

    <div class="card">
      <h2>对照报告</h2>
      <table class="table">
        <thead><tr><th>任务</th><th>基线 → 候选</th><th>修复 / 新增错误 / 未变化</th><th>晋升门禁</th><th>操作</th></tr></thead>
        <tbody>
          ${comparisons.map((c) => {
            const cmp = c.result?.comparison || {};
            const ok = Boolean(c.result?.promotion_eligible);
            return `<tr>
              <td class="mono">${esc(c.id.slice(0, 8))}</td>
              <td class="mono">${esc((c.result?.baseline || "").slice(0, 8))} → ${esc((c.result?.candidate || "").slice(0, 8))}</td>
              <td>${cmp.repaired_count ?? "-"} / ${cmp.new_errors_count ?? "-"} / ${cmp.unchanged_count ?? "-"}</td>
              <td><span class="badge ${ok ? "pass" : "reject"}">${ok ? "允许激活" : "禁止激活"}</span></td>
              <td><button class="btn quiet" data-activate="${esc(c.result?.candidate || "")}" data-cmp="${esc(c.id)}" ${ok ? "" : "disabled"}>激活候选</button></td>
            </tr>`;
          }).join("")}
        </tbody>
      </table>
    </div>

    <div class="card">
      <h2>产物版本历史与回滚</h2>
      <table class="table">
        <thead><tr><th>版本 ID</th><th>类型</th><th>目录 SHA-256</th><th>状态</th><th>操作</th></tr></thead>
        <tbody>
          ${releases.map((r) => `<tr>
            <td class="mono">${esc(r.id.slice(0, 12))}</td>
            <td>${r.candidate ? "候选" : "基线"}</td>
            <td class="mono">${esc(r.sha256.slice(0, 18))}…</td>
            <td>${r.active ? `<span class="badge pass">当前活动</span>` : `<span class="muted">历史版本</span>`}</td>
            <td>${!r.active && r.can_rollback ? `<button class="btn quiet" data-rollback="${esc(r.id)}">回滚到此版本</button>` : "-"}</td>
          </tr>`).join("")}
        </tbody>
      </table>
    </div>
  `;

  $("#btn-build-cand").onclick = async () => {
    try {
      const job = await api("/api/builds", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ candidate: true }) });
      toast("候选版本构建中...");
      await waitJob(job.id);
      await render();
    } catch (err) { toast(`失败：${err.message}`); }
  };
  $("#btn-run-cmp").onclick = async () => {
    try {
      const job = await api("/api/comparisons", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ baseline: $("#cmp-base").value, candidate: $("#cmp-cand").value, dataset: $("#cmp-ds").value }),
      });
      toast("版本对照执行中...");
      await waitJob(job.id);
      await render();
    } catch (err) { toast(`失败：${err.message}`); }
  };
  document.querySelectorAll("[data-activate]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api("/api/releases/activate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ candidate: btn.dataset.activate, comparison: btn.dataset.cmp }),
        });
        toast("候选版本已激活！");
        await refreshStatus();
        await render();
      } catch (err) { toast(`激活失败：${err.message}`); }
    };
  });
  document.querySelectorAll("[data-rollback]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api("/api/releases/rollback", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ release: btn.dataset.rollback }),
        });
        toast("已安全回滚到指定历史版本");
        await refreshStatus();
        await render();
      } catch (err) { toast(`回滚失败：${err.message}`); }
    };
  });
}

async function renderPlugins() {
  const [plugins, audits, evalJobs] = await Promise.all([
    api("/api/plugins"),
    api("/api/jobs?kind=audit"),
    api("/api/jobs?kind=evaluate"),
  ]);
  const doneAudits = audits.filter((a) => a.status === "done");

  $("#content").innerHTML = `
    <div class="toolbar">
      <h1>评估插件配置</h1>
      <div class="actions">
        <select id="eval-audit">${doneAudits.map((a) => `<option value="${esc(a.id)}">审核批次 ${esc(a.id.slice(0, 8))} (${a.result?.total ?? 0} 条)</option>`).join("")}</select>
        <button class="btn" id="btn-run-eval" ${doneAudits.length ? "" : "disabled"}>运行已启用插件</button>
      </div>
    </div>

    <div class="card">
      <h2>已注册插件开关（禁用后调用次数严格为 0）</h2>
      ${Object.entries(plugins).map(([name, enabled]) => `
        <div class="actions" style="justify-content:space-between;padding:8px 0;border-bottom:1px solid var(--border)">
          <div><strong>${esc(name)}</strong> <span class="muted">（独立只读子进程隔离）</span></div>
          <label><input type="checkbox" data-plugin="${esc(name)}" ${enabled ? "checked" : ""}> ${enabled ? "已启用" : "已禁用"}</label>
        </div>
      `).join("")}
    </div>

    <div class="card">
      <h2>最近评估报告</h2>
      ${evalJobs.slice(0, 5).map((j) => `
        <details style="margin-bottom:10px" open>
          <summary style="cursor:pointer"><strong>${esc(j.id.slice(0, 8))}</strong> · 调用计数：<code>${esc(JSON.stringify(j.result?.calls || {}))}</code></summary>
          <pre>${esc(JSON.stringify(j.result?.reports || {}, null, 2))}</pre>
        </details>
      `).join("") || `<p class="muted">尚无评估报告。</p>`}
    </div>
  `;

  document.querySelectorAll("[data-plugin]").forEach((cb) => {
    cb.onchange = async () => {
      try {
        await api(`/api/plugins/${cb.dataset.plugin}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enabled: cb.checked }),
        });
        toast(`插件 ${cb.dataset.plugin} 已${cb.checked ? "启用" : "禁用"}`);
        await render();
      } catch (err) { toast(`失败：${err.message}`); }
    };
  });
  $("#btn-run-eval").onclick = async () => {
    try {
      const job = await api("/api/evaluations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ audit: $("#eval-audit").value }),
      });
      toast("插件评估执行中...");
      await waitJob(job.id);
      await render();
    } catch (err) { toast(`评估失败：${err.message}`); }
  };
}

async function render() {
  state.view = (location.hash || "#audits").replace("#", "");
  document.querySelectorAll(".main-nav a").forEach((a) => {
    a.classList.toggle("active", a.dataset.view === state.view);
  });
  try {
    if (state.view === "rules") await renderRules();
    else if (state.view === "builds") await renderBuilds();
    else if (state.view === "versions") await renderVersions();
    else if (state.view === "plugins") await renderPlugins();
    else await renderAudits();
  } catch (err) {
    $("#content").innerHTML = `<div class="alert error">页面加载失败：${esc(err.message)}</div>`;
  }
}

window.addEventListener("hashchange", render);
window.addEventListener("DOMContentLoaded", async () => {
  await refreshStatus();
  await render();
});
