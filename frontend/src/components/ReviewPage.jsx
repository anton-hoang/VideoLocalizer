import React, { useEffect, useState } from "react";
import { artifactUrl, requestPreviewFrame, requestVoiceAudition, saveReview } from "../api";

export default function ReviewPage({ job, onRenderStarted, onSaved }) {
  const [introTitle, setIntroTitle] = useState("");
  const [segments, setSegments] = useState([]);
  const [exportVertical, setExportVertical] = useState(true);
  const [shortsHighlightsOnly, setShortsHighlightsOnly] = useState(true);
  const [shortsTargetDuration, setShortsTargetDuration] = useState(58);
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [audioUrl, setAudioUrl] = useState("");
  const [auditioningIdx, setAuditioningIdx] = useState(null);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!job) return;
    setIntroTitle(job.options?.intro_title || "");
    setSegments(job.artifacts?.segments || []);
    setExportVertical(Boolean(job.options?.export_vertical));
    setShortsHighlightsOnly(job.options?.shorts_highlights_only !== false);
    setShortsTargetDuration(job.options?.shorts_target_duration || 58);
    if (job.artifacts?.preview_frame) {
      setPreviewUrl(`${artifactUrl(job.id, "preview_frame")}?t=${Date.now()}`);
    }
  }, [job?.id]);

  if (!job) {
    return (
      <div className="card">
        <h2>3. Màn hình rà soát trước khi render cuối</h2>
        <p style={{ color: "var(--muted)" }}>Hãy chọn một job đang chờ rà soát ở Trang 2.</p>
      </div>
    );
  }

  const updateSeg = (idx, field, value) => {
    setSegments((prev) =>
      prev.map((s, i) =>
        i === idx
          ? {
              ...s,
              [field]:
                field === "start" || field === "end"
                  ? Number(value)
                  : field === "is_highlight"
                    ? Boolean(value)
                    : value,
            }
          : s
      )
    );
  };

  const handlePreviewSegment = async (seg) => {
    setPreviewLoading(true);
    setError("");
    try {
      const ts = Number(seg.start) + Math.min(0.6, (Number(seg.end) - Number(seg.start)) / 2);
      const url = await requestPreviewFrame(job.id, {
        timestamp: Math.max(0, ts),
        telop_text: seg.telop_text || seg.translated_text,
        subtitle_text: job.options?.enable_subtitles ? seg.subtitle_text || seg.translated_text : "",
        intro_title: ts <= 4.0 ? introTitle : "",
      });
      setPreviewUrl(url);
    } catch (err) {
      setError(err.message);
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleAudition = async (idx, seg) => {
    const text = (seg.narration_text || seg.translated_text || seg.subtitle_text || seg.text || "").trim();
    if (!text) return;
    setAuditioningIdx(idx);
    setError("");
    try {
      const url = await requestVoiceAudition(job.id, text);
      setAudioUrl(url);
    } catch (err) {
      setError(err.message);
    } finally {
      setAuditioningIdx(null);
    }
  };

  const handleSave = async (renderNow) => {
    setSaving(true);
    setError("");
    setMsg("");
    try {
      await saveReview(job.id, {
        intro_title: introTitle,
        segments,
        export_vertical: exportVertical,
        shorts_highlights_only: shortsHighlightsOnly,
        shorts_target_duration: shortsTargetDuration,
        render_immediately: renderNow,
      });
      if (renderNow) {
        onRenderStarted(job.id);
      } else {
        setMsg("Đã lưu bản nháp chỉnh sửa thành công!");
        onSaved();
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
          <div>
            <h2 style={{ margin: 0 }}>
              3. Rà soát nội dung trước khi Render cuối — {job.filename} ({job.market.toUpperCase()})
            </h2>
            <p style={{ margin: "4px 0 0", color: "var(--muted)", fontSize: "0.88rem" }}>
              Kiểm tra và chỉnh sửa telop, phụ đề, lời thuyết minh và xem trước khung hình có chữ để tránh phải render lại video dài.
            </p>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn btn-secondary" disabled={saving} onClick={() => handleSave(false)}>
              💾 Lưu nháp
            </button>
            <button className="btn btn-success" disabled={saving} onClick={() => handleSave(true)}>
              🎬 Xác nhận & Render video cuối
            </button>
          </div>
        </div>

        {job.options?.enable_voice && (
          <div className="notice notice-warn" style={{ marginTop: 14 }}>
            📢 <strong>Nhắc khai báo nội dung AI:</strong> Job này có bật giọng đọc tổng hợp TTS. Khi đăng tải lên YouTube/TikTok, hãy bật mục khai báo "Nội dung đã chỉnh sửa hoặc tạo bằng AI" theo quy định nền tảng.
          </div>
        )}

        {msg && <div className="notice notice-info" style={{ marginTop: 12 }}>{msg}</div>}
        {error && <div className="notice notice-danger" style={{ marginTop: 12 }}>{error}</div>}
      </div>

      <div className="grid-2" style={{ gridTemplateColumns: "1.4fr 1fr" }}>
        <div className="card">
          <h3>Tiêu đề mở đầu (4 giây đầu)</h3>
          <input
            type="text"
            value={introTitle}
            onChange={(e) => setIntroTitle(e.target.value)}
            placeholder="Nhập tiêu đề mở đầu..."
          />

          <div
            style={{
              marginTop: 14,
              padding: 12,
              borderRadius: 10,
              background: "var(--panel-2)",
              border: "1px solid var(--border)",
              display: "flex",
              flexWrap: "wrap",
              gap: 14,
              alignItems: "center",
            }}
          >
            <label style={{ display: "flex", gap: 6, alignItems: "center", fontWeight: 600 }}>
              <input
                type="checkbox"
                checked={exportVertical}
                onChange={(e) => setExportVertical(e.target.checked)}
              />
              <span>Xuất Shorts 9:16</span>
            </label>
            {exportVertical && (
              <>
                <label style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <input
                    type="checkbox"
                    checked={shortsHighlightsOnly}
                    onChange={(e) => setShortsHighlightsOnly(e.target.checked)}
                  />
                  <span>Chỉ cắt cảnh hay nhất (~1p)</span>
                </label>
                {shortsHighlightsOnly && (
                  <select
                    style={{ width: "auto" }}
                    value={shortsTargetDuration}
                    onChange={(e) => setShortsTargetDuration(Number(e.target.value))}
                  >
                    <option value={30}>~30 giây</option>
                    <option value={45}>~45 giây</option>
                    <option value={58}>~58 giây (1 phút)</option>
                    <option value={90}>~90 giây</option>
                  </select>
                )}
              </>
            )}
            <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
              Tích ⭐ ở bảng dưới để ghim cảnh vào Shorts (bỏ trống = tự chọn cảnh hành động hay nhất).
            </span>
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 18 }}>
            <h3 style={{ margin: 0 }}>Bảng đoạn caption, bản dịch & lồng tiếng ({segments.length} đoạn)</h3>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                const lastEnd = segments.length ? segments[segments.length - 1].end : 0;
                setSegments((prev) => [
                  ...prev,
                  {
                    id: prev.length + 1,
                    start: lastEnd,
                    end: lastEnd + 3,
                    text: "",
                    translated_text: "",
                    telop_text: "",
                    subtitle_text: "",
                    narration_text: "",
                  },
                ]);
              }}
            >
              + Thêm đoạn
            </button>
          </div>

          <div style={{ overflowX: "auto", marginTop: 10 }}>
            <table className="review-table">
              <thead>
                <tr>
                  <th style={{ width: 64 }}>⭐ Shorts</th>
                  <th style={{ width: 110 }}>Mốc (s)</th>
                  <th>Câu gốc & Câu dịch</th>
                  <th>Telop (trên trái) & Phụ đề (dưới giữa)</th>
                  <th style={{ width: 145 }}>Thao tác</th>
                </tr>
              </thead>
              <tbody>
                {segments.map((seg, idx) => (
                  <tr key={idx}>
                    <td style={{ textAlign: "center", paddingTop: 16 }}>
                      <input
                        type="checkbox"
                        title="Ưu tiên đưa đoạn này vào Shorts 9:16 (~1 phút)"
                        checked={Boolean(seg.is_highlight)}
                        onChange={(e) => updateSeg(idx, "is_highlight", e.target.checked)}
                        style={{ width: 18, height: 18, cursor: "pointer" }}
                      />
                    </td>
                    <td>
                      <div style={{ display: "grid", gap: 4 }}>
                        <input
                          type="number"
                          step="0.1"
                          value={seg.start}
                          onChange={(e) => updateSeg(idx, "start", e.target.value)}
                        />
                        <input
                          type="number"
                          step="0.1"
                          value={seg.end}
                          onChange={(e) => updateSeg(idx, "end", e.target.value)}
                        />
                      </div>
                    </td>
                    <td>
                      <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 4 }}>
                        Gốc: <strong>{seg.text || "(trống)"}</strong>
                      </div>
                      <label className="field-label" style={{ fontSize: "0.76rem" }}>Câu dịch / Thuyết minh</label>
                      <textarea
                        rows={2}
                        value={seg.narration_text || seg.translated_text || ""}
                        onChange={(e) => {
                          updateSeg(idx, "translated_text", e.target.value);
                          updateSeg(idx, "narration_text", e.target.value);
                        }}
                      />
                    </td>
                    <td>
                      <label className="field-label" style={{ fontSize: "0.76rem" }}>Telop góc trên trái</label>
                      <input
                        type="text"
                        value={seg.telop_text || ""}
                        onChange={(e) => updateSeg(idx, "telop_text", e.target.value)}
                        style={{ marginBottom: 6 }}
                      />
                      <label className="field-label" style={{ fontSize: "0.76rem" }}>Phụ đề dưới giữa</label>
                      <input
                        type="text"
                        value={seg.subtitle_text || ""}
                        onChange={(e) => updateSeg(idx, "subtitle_text", e.target.value)}
                      />
                    </td>
                    <td>
                      <div style={{ display: "grid", gap: 6 }}>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={previewLoading}
                          onClick={() => handlePreviewSegment(seg)}
                        >
                          👁 Xem khung này
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={auditioningIdx === idx}
                          onClick={() => handleAudition(idx, seg)}
                        >
                          {auditioningIdx === idx ? "⏳ Đang tạo..." : "🔊 Nghe thử giọng"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <h3>Xem trước khung hình có chữ</h3>
          <p style={{ color: "var(--muted)", fontSize: "0.84rem", marginTop: 0 }}>
            Hiển thị đúng zoom ({job.options?.zoom}x), lật ({job.options?.flip}), telop góc trên trái và phụ đề dưới giữa (không đè nhau).
          </p>
          {previewUrl ? (
            <img src={previewUrl} alt="Khung xem trước có chữ" className="preview-img" />
          ) : (
            <div style={{ padding: 40, textAlign: "center", color: "var(--muted)", border: "1px dashed var(--border)", borderRadius: 10 }}>
              Bấm "👁 Xem khung này" ở bảng bên trái để xem trước
            </div>
          )}

          {audioUrl && (
            <div style={{ marginTop: 14 }}>
              <label className="field-label">Nghe thử giọng TTS vừa tạo:</label>
              <audio controls autoPlay src={audioUrl} style={{ width: "100%" }} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
