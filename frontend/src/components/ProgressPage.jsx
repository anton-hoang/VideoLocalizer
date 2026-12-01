import React from "react";
import { cancelJob, retryJob } from "../api";

const STATUS_LABELS = {
  queued: "Đang chờ hàng đợi",
  processing: "Đang phân tích & dịch",
  awaiting_review: "Chờ rà soát (Trang 3)",
  rendering: "Đang render video cuối",
  completed: "Hoàn thành",
  cancelled: "Đã huỷ",
  failed: "Gặp lỗi",
};

export default function ProgressPage({
  jobs,
  activeJobId,
  onSelectJob,
  onGoReview,
  onGoResult,
  onRefresh,
}) {
  const activeJob = jobs.find((j) => j.id === activeJobId) || jobs[0] || null;

  const handleCancel = async (id) => {
    await cancelJob(id);
    onRefresh();
  };

  const handleRetry = async (id) => {
    await retryJob(id);
    onRefresh();
  };

  return (
    <div className="grid-2" style={{ gridTemplateColumns: "minmax(280px, 360px) 1fr" }}>
      <div className="card">
        <h3>Danh sách Job ({jobs.length})</h3>
        {jobs.length === 0 ? (
          <p style={{ color: "var(--muted)" }}>Chưa có job nào. Hãy tải video ở Trang 1.</p>
        ) : (
          <div style={{ display: "grid", gap: 10 }}>
            {jobs.map((job) => (
              <div
                key={job.id}
                onClick={() => onSelectJob(job.id)}
                style={{
                  padding: 12,
                  borderRadius: 10,
                  cursor: "pointer",
                  border: `1px solid ${activeJob?.id === job.id ? "var(--cyan)" : "var(--border)"}`,
                  background: activeJob?.id === job.id ? "rgba(34,211,238,0.1)" : "var(--panel-2)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <strong style={{ fontSize: "0.9rem", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {job.filename}
                  </strong>
                  <span className="pill" style={{ padding: "2px 8px", fontSize: "0.75rem" }}>
                    {job.market.toUpperCase()}
                  </span>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 8 }}>
                  <span className={`badge badge-${job.status}`}>{STATUS_LABELS[job.status] || job.status}</span>
                  <span style={{ fontSize: "0.82rem", color: "var(--muted)" }}>{job.progress}%</span>
                </div>
                <div className="progress-track" style={{ marginTop: 6, height: 7 }}>
                  <div className="progress-fill" style={{ width: `${job.progress}%` }} />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="card">
        {!activeJob ? (
          <p style={{ color: "var(--muted)" }}>Chọn một job bên trái để xem tiến độ chi tiết từng bước.</p>
        ) : (
          <>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
              <div>
                <h2 style={{ margin: 0 }}>
                  {activeJob.filename} · Thị trường {activeJob.market.toUpperCase()}
                </h2>
                <div style={{ color: "var(--muted)", fontSize: "0.84rem", marginTop: 4 }}>
                  Mã job: <code>{activeJob.id}</code> · Bước hiện tại: <strong>{activeJob.current_step}</strong>
                </div>
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {activeJob.status === "awaiting_review" && (
                  <button className="btn btn-success" onClick={() => onGoReview(activeJob.id)}>
                    ✏️ Mở màn hình Rà soát (Trang 3)
                  </button>
                )}
                {activeJob.status === "completed" && (
                  <button className="btn btn-success" onClick={() => onGoResult(activeJob.id)}>
                    📦 Xem & Tải kết quả (Trang 4)
                  </button>
                )}
                {["queued", "processing", "rendering"].includes(activeJob.status) && (
                  <button className="btn btn-danger btn-sm" onClick={() => handleCancel(activeJob.id)}>
                    ⏹ Huỷ job
                  </button>
                )}
                {activeJob.status === "failed" && (
                  <button className="btn btn-secondary btn-sm" onClick={() => handleRetry(activeJob.id)}>
                    🔄 Thử lại (giữ nguyên các bước đã xong)
                  </button>
                )}
              </div>
            </div>

            <div style={{ margin: "16px 0" }}>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                <span>Tiến độ tổng</span>
                <strong>{activeJob.progress}%</strong>
              </div>
              <div className="progress-track">
                <div className="progress-fill" style={{ width: `${activeJob.progress}%` }} />
              </div>
            </div>

            {activeJob.error && (
              <div className="notice notice-danger">
                <strong>Lỗi:</strong> {activeJob.error}
                <div style={{ fontSize: "0.82rem", marginTop: 4 }}>
                  Các kết quả trung gian của những bước trước vẫn được lưu an toàn trong SQLite & thư mục job.
                </div>
              </div>
            )}

            <h3>Chi tiết từng bước pipeline</h3>
            <div style={{ display: "grid", gap: 8, marginBottom: 18 }}>
              {(activeJob.steps || []).map((st) => (
                <div
                  key={st.name}
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1fr 110px 60px",
                    alignItems: "center",
                    gap: 10,
                    padding: "9px 12px",
                    borderRadius: 8,
                    background: "var(--panel-2)",
                    border: "1px solid var(--border)",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600, fontSize: "0.9rem" }}>{st.label}</div>
                    {st.message && (
                      <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: 2 }}>{st.message}</div>
                    )}
                  </div>
                  <span className={`badge badge-${st.status}`} style={{ textAlign: "center" }}>
                    {st.status}
                  </span>
                  <div style={{ textAlign: "right", fontSize: "0.85rem", fontWeight: 600 }}>{st.progress}%</div>
                </div>
              ))}
            </div>

            <h3>Nhật ký xử lý (Logs)</h3>
            <div className="log-box">
              {(activeJob.logs || []).map((line, i) => (
                <div key={i}>{line}</div>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
