import React, { useState } from "react";
import { artifactUrl } from "../api";

export default function ResultPage({ job }) {
  const [copied, setCopied] = useState("");

  if (!job) {
    return (
      <div className="card">
        <h2>4. Kết quả bản địa hoá</h2>
        <p style={{ color: "var(--muted)" }}>Chưa có job hoàn thành nào được chọn.</p>
      </div>
    );
  }

  const meta = job.artifacts?.metadata;
  const copyText = async (label, value) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(label);
      setTimeout(() => setCopied(""), 1800);
    } catch {
      // ignore
    }
  };

  return (
    <div>
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
          <div>
            <h2 style={{ margin: 0 }}>
              🎉 Hoàn tất: {job.filename} → Thị trường {job.market.toUpperCase()}
            </h2>
            <p style={{ margin: "4px 0 0", color: "var(--muted)", fontSize: "0.88rem" }}>
              Tải video đã chỉnh, phụ đề SRT/VTT, ảnh bìa 1280×720 và sao chép tiêu đề/mô tả theo ngôn ngữ đích.
            </p>
          </div>
          {copied && <span className="badge badge-completed">✓ Đã sao chép {copied}</span>}
        </div>

        {meta?.ai_voice_disclosure_included && (
          <div className="notice notice-warn" style={{ marginTop: 12, marginBottom: 0 }}>
            📢 Video có sử dụng giọng tổng hợp AI — phần mô tả bên dưới đã tự đính kèm ghi chú khai báo theo chính sách YouTube/TikTok.
          </div>
        )}
      </div>

      <div className="grid-2">
        <div className="card">
          <h3>Video thành phẩm & Tải xuống</h3>
          {job.artifacts?.final_video && (
            <video
              controls
              src={artifactUrl(job.id, "final_video")}
              style={{ width: "100%", borderRadius: 10, background: "#000", marginBottom: 14 }}
            />
          )}

          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {job.artifacts?.final_video && (
              <a className="btn btn-success" href={artifactUrl(job.id, "final_video")} download>
                ⬇ Video chính MP4 (H.264)
              </a>
            )}
            {job.artifacts?.light_video && (
              <a className="btn btn-secondary" href={artifactUrl(job.id, "light_video")} download>
                ⬇ Bản nén nhẹ (720p)
              </a>
            )}
            {job.artifacts?.vertical_video && (
              <a className="btn btn-success" href={artifactUrl(job.id, "vertical_video")} download>
                ⬇ {job.artifacts?.shorts_clips?.length ? "Tải Shorts 9:16 Highlight (~1p)" : "Bản dọc 9:16"}
              </a>
            )}
            {job.artifacts?.srt_path && (
              <a className="btn btn-secondary" href={artifactUrl(job.id, "srt")} download>
                ⬇ Phụ đề .SRT
              </a>
            )}
            {job.artifacts?.vtt_path && (
              <a className="btn btn-secondary" href={artifactUrl(job.id, "vtt")} download>
                ⬇ Phụ đề .VTT
              </a>
            )}
          </div>
        </div>

        <div className="card">
          <h3>Ảnh bìa (1280×720) & Ảnh đại diện (800×800)</h3>
          {job.artifacts?.thumbnail_path ? (
            <div style={{ marginBottom: 14 }}>
              <img
                src={artifactUrl(job.id, "thumbnail")}
                alt="Thumbnail 1280x720"
                className="preview-img"
              />
              <div style={{ marginTop: 8 }}>
                <a className="btn btn-secondary btn-sm" href={artifactUrl(job.id, "thumbnail")} download>
                  ⬇ Tải ảnh bìa 1280×720 (.PNG)
                </a>
              </div>
            </div>
          ) : (
            <p style={{ color: "var(--muted)" }}>Không bật tạo ảnh bìa cho job này.</p>
          )}

          {job.artifacts?.avatar_path && (
            <div style={{ display: "flex", alignItems: "center", gap: 14, marginTop: 12 }}>
              <img
                src={artifactUrl(job.id, "avatar")}
                alt="Avatar 800x800"
                style={{ width: 96, height: 96, borderRadius: 14, border: "1px solid var(--border)" }}
              />
              <a className="btn btn-secondary btn-sm" href={artifactUrl(job.id, "avatar")} download>
                ⬇ Tải ảnh đại diện 800×800 (.PNG)
              </a>
            </div>
          )}
        </div>
      </div>

      {job.artifacts?.vertical_video && (
        <div className="card">
          <h3>📱 Video Shorts 9:16 ({job.artifacts?.shorts_clips?.length ? "Chỉ ghép cảnh hay nhất ~1 phút" : "Toàn bộ video"})</h3>
          <div className="grid-2" style={{ gridTemplateColumns: "minmax(220px, 280px) 1fr", alignItems: "start" }}>
            <video
              controls
              src={artifactUrl(job.id, "vertical_video")}
              style={{ width: "100%", maxHeight: 460, borderRadius: 12, background: "#000", border: "1px solid var(--border)" }}
            />
            <div>
              {job.artifacts?.shorts_clips?.length > 0 ? (
                <>
                  <p style={{ marginTop: 0, color: "var(--muted)", fontSize: "0.88rem" }}>
                    Đã tự chọn <strong>{job.artifacts.shorts_clips.length} cảnh hay nhất</strong> (tổng thời lượng{" "}
                    <strong>
                      {job.artifacts.shorts_clips.reduce((acc, c) => acc + (c.end - c.start), 0).toFixed(1)}s
                    </strong>
                    ) theo chuyển động, âm thanh cao trào & đánh dấu ⭐:
                  </p>
                  <div style={{ display: "grid", gap: 6 }}>
                    {job.artifacts.shorts_clips.map((clip, i) => (
                      <div
                        key={i}
                        style={{
                          padding: "8px 12px",
                          borderRadius: 8,
                          background: "var(--panel-2)",
                          border: "1px solid var(--border)",
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: 10,
                          fontSize: "0.86rem",
                        }}
                      >
                        <div>
                          <strong style={{ color: "var(--cyan)" }}>
                            {clip.start.toFixed(1)}s – {clip.end.toFixed(1)}s
                          </strong>{" "}
                          · <strong>{clip.label}</strong>
                          {clip.reason && (
                            <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{clip.reason}</div>
                          )}
                        </div>
                        <span className="pill" style={{ whiteSpace: "nowrap" }}>
                          Điểm {Math.round((clip.score || 0) * 100)}
                        </span>
                      </div>
                    ))}
                  </div>
                </>
              ) : (
                <p style={{ color: "var(--muted)" }}>Bản dọc 9:16 toàn thời lượng video.</p>
              )}
            </div>
          </div>
        </div>
      )}

      {meta && (
        <div className="card">
          <h3>3 phương án tiêu đề theo ngôn ngữ đích</h3>
          <div style={{ display: "grid", gap: 8, marginBottom: 18 }}>
            {(meta.titles || []).map((title, idx) => (
              <div
                key={idx}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 10,
                  padding: "10px 12px",
                  borderRadius: 8,
                  background: "var(--panel-2)",
                  border: "1px solid var(--border)",
                }}
              >
                <span>
                  <strong style={{ color: "var(--cyan)" }}>#{idx + 1}:</strong> {title}
                </span>
                <button className="btn btn-secondary btn-sm" onClick={() => copyText(`tiêu đề #${idx + 1}`, title)}>
                  📋 Copy
                </button>
              </div>
            ))}
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <h3 style={{ margin: 0 }}>Mô tả video (đã kèm danh sách tính năng & ghi nguồn)</h3>
            <button className="btn btn-secondary btn-sm" onClick={() => copyText("mô tả", meta.description)}>
              📋 Copy mô tả
            </button>
          </div>
          <textarea rows={9} readOnly value={meta.description} />

          <div style={{ marginTop: 16 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
              <h3 style={{ margin: 0 }}>Hashtag</h3>
              <button
                className="btn btn-secondary btn-sm"
                onClick={() => copyText("hashtag", (meta.hashtags || []).join(" "))}
              >
                📋 Copy hashtag
              </button>
            </div>
            <div className="pill-list">
              {(meta.hashtags || []).map((tag, i) => (
                <span key={i} className="pill">
                  {tag}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
