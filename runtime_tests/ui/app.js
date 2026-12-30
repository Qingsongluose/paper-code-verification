const state = { summary: null };
const outcomeLabel = {
  success: "Successfully Executed",
  success_with_modifications: "Executed with Modifications",
  partial: "Partially Executed",
  failed: "Failed",
  not_verifiable: "Not Verifiable",
};

function text(value) { return value == null ? "Not recorded" : String(value); }
function list(values) { return values?.length ? `<ul>${values.map(v => `<li>${escapeHtml(v)}</li>`).join("")}</ul>` : "Not recorded"; }
function escapeHtml(value) { return text(value).replace(/[&<>'"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;","\"":"&quot;"})[c]); }

function renderSummary(summary) {
  const counts = summary.latest_counts || {};
  document.querySelector("#total-count").textContent = summary.latest_runs?.length ?? 0;
  document.querySelector("#success-count").textContent = counts.success ?? 0;
  document.querySelector("#modified-count").textContent = counts.success_with_modifications ?? 0;
  document.querySelector("#partial-count").textContent = counts.partial ?? 0;
  document.querySelector("#updated-at").textContent = summary.updated_at ? `Index updated ${new Date(summary.updated_at).toLocaleString()}` : "";
  document.querySelector("#runs-table").innerHTML = (summary.latest_runs || []).map(run => `
    <tr><td>${escapeHtml(run.paper_code_id)}</td><td>${escapeHtml(run.project)}</td>
    <td><span class="status ${escapeHtml(run.outcome)}">${escapeHtml(outcomeLabel[run.outcome] || run.outcome)}</span></td>
    <td>${escapeHtml(run.tested_at)}</td><td><button data-run-id="${escapeHtml(run.run_id)}">Open evidence</button></td></tr>`).join("");
  document.querySelectorAll("button[data-run-id]").forEach(button => button.addEventListener("click", () => loadDetail(button.dataset.runId)));
}

function renderTasks(store) {
  const tasks = store.tasks || [];
  const body = document.querySelector("#tasks-table");
  if (!tasks.length) {
    body.innerHTML = '<tr><td colspan="5">No workflow tasks have been submitted. The dashboard remains read-only until a local repository is submitted through the workflow tool.</td></tr>';
    return;
  }
  body.innerHTML = tasks.map(task => `<tr>
    <td>${escapeHtml(task.task_id)}</td><td>${escapeHtml(task.project)}</td>
    <td><span class="status ${escapeHtml(task.state)}">${escapeHtml(task.state.replaceAll("_", " "))}</span></td>
    <td>${escapeHtml(new Date(task.updated_at).toLocaleString())}</td>
    <td>${task.approval ? escapeHtml(`${task.approval.reviewer}: ${task.approval.note}`) : "Not approved"}</td>
  </tr>`).join("");
}

function link(value, label) {
  const url = escapeHtml(value);
  return `<a class="external-link" href="${url}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`;
}

function renderIntake(store) {
  const submissions = store.submissions || [];
  const body = document.querySelector("#intake-table");
  if (!submissions.length) {
    body.innerHTML = '<tr><td colspan="5">No paper-code links have been registered yet.</td></tr>';
    return;
  }
  body.innerHTML = submissions.slice().reverse().map(submission => `<tr>
    <td>${escapeHtml(submission.submission_id)}</td>
    <td>${link(submission.paper_url, "Open paper")}</td>
    <td>${link(submission.repository_url, "Open repository")}</td>
    <td><span class="state">${escapeHtml(submission.state.replaceAll("_", " "))}</span></td>
    <td>${escapeHtml(new Date(submission.created_at).toLocaleString())}</td>
  </tr>`).join("");
}

function card(title, pairs) {
  return `<article><h3>${escapeHtml(title)}</h3><dl>${pairs.map(([key, value]) => `<dt>${escapeHtml(key)}</dt><dd>${value}</dd>`).join("")}</dl></article>`;
}

async function loadDetail(runId) {
  const heading = document.querySelector("#detail-heading");
  const status = document.querySelector("#detail-status");
  const summary = document.querySelector("#detail-summary");
  const content = document.querySelector("#detail-content");
  heading.textContent = "Loading evidence";
  status.textContent = "";
  content.innerHTML = "";
  try {
    const response = await fetch(`/api/run/${encodeURIComponent(runId)}`);
    const run = await response.json();
    if (!response.ok) throw new Error(run.error || "Could not load run evidence.");
    heading.textContent = `${run.paper_code_id} - ${run.project}`;
    status.className = `status ${run.outcome}`;
    status.textContent = outcomeLabel[run.outcome] || run.outcome;
    summary.textContent = run.decision?.summary || "No decision summary recorded.";
    const limits = run.resource_limits || {};
    const outputs = (run.outputs || []).map(output => `${output.name}: ${output.size_bytes ?? "?"} bytes; SHA-256 ${output.sha256 || "not recorded"}`);
    const modifications = (run.modifications || []).map(item => `${item.kind}: ${item.description}`);
    content.innerHTML = [
      card("Repository and test", [["Pinned revision", escapeHtml(run.repository?.revision)], ["Verification level", escapeHtml(run.verification_level)], ["Test date", escapeHtml(run.tested_at)], ["Docker image", escapeHtml(run.environment?.container_image)], ["Base image", escapeHtml(run.environment?.base_image)]]),
      card("Resource limits", [["CPU", escapeHtml(limits.cpus)], ["Memory", escapeHtml(`${limits.memory_mb} MB`)], ["Process limit", escapeHtml(limits.pids)], ["Runtime network", escapeHtml(limits.network)], ["Timeout", escapeHtml(`${limits.timeout_seconds} seconds`)]]),
      card("Execution", [["Build exit code", escapeHtml(run.execution?.build_exit_code)], ["Container exit code", escapeHtml(run.execution?.run_exit_code)], ["Timed out", escapeHtml(run.execution?.timed_out)], ["Build duration", escapeHtml(`${run.execution?.build_seconds} seconds`)], ["Run duration", escapeHtml(`${run.execution?.run_seconds} seconds`)]]),
      card("Evidence and decision", [["Decision basis", list(run.decision?.basis)], ["Modifications", list(modifications)], ["Outputs", list(outputs)], ["Build log", escapeHtml(run.evidence?.build_log)], ["Standard output", escapeHtml(run.evidence?.stdout_log)], ["Error output", escapeHtml(run.evidence?.stderr_log)]]),
    ].join("");
  } catch (error) {
    heading.textContent = "Evidence unavailable";
    summary.textContent = error.message;
  }
}

function registerIntakeForm() {
  const form = document.querySelector("#intake-form");
  const status = document.querySelector("#intake-status");
  form.addEventListener("submit", async event => {
    event.preventDefault();
    status.textContent = "Saving links for review...";
    try {
      const payload = {
        paper_url: document.querySelector("#paper-url").value.trim(),
        repository_url: document.querySelector("#repository-url").value.trim(),
        note: document.querySelector("#submission-note").value.trim(),
      };
      const response = await fetch("/api/intake", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not save this submission.");
      form.reset();
      status.textContent = `${result.submission_id} recorded. It is waiting for review; nothing has been downloaded or run.`;
    } catch (error) {
      status.textContent = error.message;
    }
  });
}

async function start() {
  try {
    const [response, taskResponse, intakeResponse] = await Promise.all([fetch("/api/summary"), fetch("/api/tasks"), fetch("/api/intake")]);
    const [summary, tasks, intake] = await Promise.all([response.json(), taskResponse.json(), intakeResponse.json()]);
    if (!response.ok) throw new Error(summary.error || "Could not load evidence index.");
    state.summary = summary;
    renderSummary(summary);
    renderTasks(tasks);
    renderIntake(intake);
  } catch (error) {
    document.querySelector("#runs-table").innerHTML = `<tr><td colspan="5">${escapeHtml(error.message)}</td></tr>`;
    document.querySelector("#tasks-table").innerHTML = `<tr><td colspan="5">Workflow task status is unavailable.</td></tr>`;
    document.querySelector("#intake-table").innerHTML = `<tr><td colspan="5">Link registrations are unavailable.</td></tr>`;
  }
}
registerIntakeForm();
start();
