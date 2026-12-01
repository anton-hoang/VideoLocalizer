const API_BASE = import.meta.env.VITE_API_BASE || "";

async function handleJson(res) {
  if (!res.ok) {
    let msg = `Lỗi HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return res.json();
}

export async function fetchHealth() {
  return handleJson(await fetch(`${API_BASE}/api/health`));
}

export async function fetchPresets() {
  return handleJson(await fetch(`${API_BASE}/api/presets`));
}

export async function fetchGlossaries() {
  return handleJson(await fetch(`${API_BASE}/api/glossaries`));
}

export async function fetchGlossary(name) {
  return handleJson(await fetch(`${API_BASE}/api/glossaries/${encodeURIComponent(name)}`));
}

export async function saveGlossary(name, payload) {
  return handleJson(
    await fetch(`${API_BASE}/api/glossaries/${encodeURIComponent(name)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function createBatchJobs(formData) {
  return handleJson(
    await fetch(`${API_BASE}/api/jobs/batch`, {
      method: "POST",
      body: formData,
    })
  );
}

export async function fetchJobs() {
  return handleJson(await fetch(`${API_BASE}/api/jobs`));
}

export async function fetchJob(jobId) {
  return handleJson(await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}`));
}

export async function cancelJob(jobId) {
  return handleJson(await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" }));
}

export async function retryJob(jobId) {
  return handleJson(await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/retry`, { method: "POST" }));
}

export async function saveReview(jobId, payload) {
  return handleJson(
    await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/review`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function requestPreviewFrame(jobId, payload) {
  const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/preview-frame`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error("Không tạo được ảnh xem trước");
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export async function requestVoiceAudition(jobId, text) {
  const fd = new FormData();
  fd.append("text", text);
  const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/audition-voice`, {
    method: "POST",
    body: fd,
  });
  if (!res.ok) throw new Error("Không tạo được bản nghe thử giọng");
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export function artifactUrl(jobId, key) {
  return `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/files/${encodeURIComponent(key)}`;
}
