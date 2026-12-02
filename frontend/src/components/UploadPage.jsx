import React, { useRef, useState } from "react";
import { createBatchJobs } from "../api";

export default function UploadPage({ presets, glossaries, onJobsCreated }) {
  const fileInputRef = useRef(null);
  const [files, setFiles] = useState([]);
  const [dragging, setDragging] = useState(false);
  const [selectedMarkets, setSelectedMarkets] = useState(["vn", "ja"]);

  // Processing options
  const [zoom, setZoom] = useState(1.15);
  const [flip, setFlip] = useState("none");
  const [enableVoice, setEnableVoice] = useState(false);
  const [voiceMode, setVoiceMode] = useState("auto");
  const [enableSubtitles, setEnableSubtitles] = useState(true);
  const [burnSubtitles, setBurnSubtitles] = useState(true);
  const [subtitleMode, setSubtitleMode] = useState("karaoke");
  const [enableThumbnail, setEnableThumbnail] = useState(true);
  const [enableAvatar, setEnableAvatar] = useState(false);
  const [exportLight, setExportLight] = useState(true);
  const [exportVertical, setExportVertical] = useState(true);
  const [shortsHighlightsOnly, setShortsHighlightsOnly] = useState(true);
  const [shortsTargetDuration, setShortsTargetDuration] = useState(58);
  const [introTitle, setIntroTitle] = useState("");
  const [glossaryName, setGlossaryName] = useState(glossaries[0] || "default_game");

  // Optional manual segments mode
  const [useManualSegments, setUseManualSegments] = useState(false);
  const [manualSegments, setManualSegments] = useState([
    { id: 1, start: 0, end: 4, text: "New Boss Raid" },
    { id: 2, start: 4, end: 8, text: "Shadow Blade New Skin" },
    { id: 3, start: 8, end: 12, text: "Season 5 Battle Pass" },
  ]);

  // Mandatory copyright & ethics
  const [rightsConfirmed, setRightsConfirmed] = useState(false);
  const [videoSource, setVideoSource] = useState("");
  const [commentaryNote, setCommentaryNote] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const addFiles = (incoming) => {
    const arr = Array.from(incoming || []).filter((f) => f.type.startsWith("video/") || /\.(mp4|mov|mkv|webm)$/i.test(f.name));
    if (arr.length) {
      setFiles((prev) => [...prev, ...arr]);
      setError("");
    }
  };

  const toggleMarket = (code) => {
    setSelectedMarkets((prev) =>
      prev.includes(code) ? prev.filter((m) => m !== code) : [...prev, code]
    );
  };

  const updateManualSeg = (idx, field, val) => {
    setManualSegments((prev) =>
      prev.map((s, i) => (i === idx ? { ...s, [field]: field === "text" ? val : Number(val) } : s))
    );
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    if (!rightsConfirmed) {
      setError("Bạn bắt buộc phải tích xác nhận quyền sở hữu hoặc được phép sử dụng video.");
      return;
    }
    if (!files.length) {
      setError("Vui lòng chọn hoặc kéo thả ít nhất một video.");
      return;
    }
    if (!selectedMarkets.length) {
      setError("Vui lòng chọn ít nhất một thị trường đích.");
      return;
    }

    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    fd.append("markets", JSON.stringify(selectedMarkets));
    fd.append("rights_confirmed", String(rightsConfirmed));
    fd.append("video_source", videoSource);
    fd.append("user_commentary_note", commentaryNote);
    fd.append("zoom", String(zoom));
    fd.append("flip", flip);
    fd.append("enable_voice", String(enableVoice));
    fd.append("voice_mode", voiceMode);
    fd.append("enable_subtitles", String(enableSubtitles));
    fd.append("burn_subtitles", String(burnSubtitles));
    fd.append("subtitle_mode", subtitleMode);
    fd.append("enable_thumbnail", String(enableThumbnail));
    fd.append("enable_avatar", String(enableAvatar));
    fd.append("export_light", String(exportLight));
    fd.append("export_vertical", String(exportVertical));
    fd.append("shorts_highlights_only", String(shortsHighlightsOnly));
    fd.append("shorts_target_duration", String(shortsTargetDuration));
    fd.append("intro_title", introTitle);
    fd.append("glossary_name", glossaryName);
    if (useManualSegments) {
      fd.append("manual_segments_json", JSON.stringify(manualSegments));
    }

    setSubmitting(true);
    try {
      const created = await createBatchJobs(fd);
      onJobsCreated(created);
    } catch (err) {
      setError(err.message || "Không thể khởi tạo job.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit}>
      <div className="card">
        <h2>1. Tải video game (hỗ trợ nhiều video cùng lúc)</h2>
        <div
          className={`dropzone ${dragging ? "dragging" : ""}`}
          onClick={() => fileInputRef.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            addFiles(e.dataTransfer.files);
          }}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept="video/*"
            multiple
            style={{ display: "none" }}
            onChange={(e) => addFiles(e.target.files)}
          />
          <div style={{ fontSize: "1.1rem", fontWeight: 700, marginBottom: 6 }}>
            Kéo thả video showcase/update game vào đây hoặc bấm để chọn
          </div>
          <div style={{ color: "var(--muted)", fontSize: "0.88rem" }}>
            Khuyến nghị MP4 1080p60, độ dài 1–15 phút. Có thể chọn nhiều file và bản địa hoá sang nhiều thị trường một lượt.
          </div>
        </div>

        {files.length > 0 && (
          <div style={{ marginTop: 14 }}>
            <div className="pill-list">
              {files.map((f, idx) => (
                <div key={`${f.name}-${idx}`} className="pill" style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <span>🎬 {f.name} ({(f.size / (1024 * 1024)).toFixed(1)} MB)</span>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => setFiles((prev) => prev.filter((_, i) => i !== idx))}
                  >
                    ✕
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      <div className="card">
        <h2>2. Chọn thị trường đích (chọn nhiều thị trường một lượt)</h2>
        <div className="grid-4">
          {presets.map((p) => {
            const active = selectedMarkets.includes(p.code);
            return (
              <div
                key={p.code}
                className={`market-card ${active ? "selected" : ""}`}
                onClick={() => toggleMarket(p.code)}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong>{p.name}</strong>
                  <input type="checkbox" checked={active} readOnly />
                </div>
                <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: 6 }}>
                  Mã: <code>{p.code}</code> · Ngôn ngữ: {p.language_name}
                </div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 4 }}>
                  TTS: {p.tts_voice || "Mặc định"}
                </div>
                <div style={{ fontSize: "0.76rem", marginTop: 4, color: p.font_ok ? "#34d399" : "#fbbf24" }}>
                  {p.font_ok ? "✓ Font sẵn sàng" : "⚠ Thiếu font CJK"}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <h3>3. Khung hình & Biến đổi (thực hiện trước khi chèn chữ)</h3>
          <div style={{ marginBottom: 14 }}>
            <label className="field-label">
              Hệ số Zoom quanh tâm: <strong style={{ color: "var(--cyan)" }}>{zoom.toFixed(2)}x</strong> (1.00 – 1.50)
            </label>
            <input
              type="range"
              min="1.0"
              max="1.5"
              step="0.05"
              value={zoom}
              onChange={(e) => setZoom(parseFloat(e.target.value))}
            />
          </div>

          <div style={{ marginBottom: 14 }}>
            <label className="field-label">Kiểu lật khung hình</label>
            <select value={flip} onChange={(e) => setFlip(e.target.value)}>
              <option value="none">Không lật (Khuyến nghị giữ HUD game đọc được)</option>
              <option value="horizontal">Lật ngang (Horizontal flip)</option>
              <option value="vertical">Lật dọc (Vertical flip)</option>
            </select>
          </div>

          <div style={{ marginBottom: 14 }}>
            <label className="field-label">Tiêu đề mở đầu 4 giây (để trống để LLM tự chọn)</label>
            <input
              type="text"
              value={introTitle}
              onChange={(e) => setIntroTitle(e.target.value)}
              placeholder="Ví dụ: TỔNG HỢP BẢN CẬP NHẬT MÙA 5"
            />
          </div>

          <div>
            <label className="field-label">Bảng thuật ngữ game (Glossary JSON)</label>
            <select value={glossaryName} onChange={(e) => setGlossaryName(e.target.value)}>
              {(glossaries.length ? glossaries : ["default_game"]).map((g) => (
                <option key={g} value={g}>
                  {g}.json
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="card">
          <h3>4. Lồng tiếng, Phụ đề, Ảnh bìa & Xuất file</h3>
          <div style={{ display: "grid", gap: 10 }}>
            <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="checkbox" checked={enableVoice} onChange={(e) => setEnableVoice(e.target.checked)} />
              <span>Bật lồng tiếng tổng hợp (TTS + tự hạ nhạc nền ducking)</span>
            </label>

            {enableVoice && (
              <div style={{ paddingLeft: 24 }}>
                <label className="field-label">Chế độ lồng tiếng</label>
                <select value={voiceMode} onChange={(e) => setVoiceMode(e.target.value)}>
                  <option value="auto">Tự động (ASR nếu có lời, viết thuyết minh nếu chỉ có gameplay)</option>
                  <option value="narration">Thuyết minh gameplay theo thị trường</option>
                  <option value="dub">Dịch & lồng tiếng lời thoại gốc (Whisper ASR)</option>
                </select>
                <div className="notice notice-info" style={{ marginTop: 8, marginBottom: 0 }}>
                  📢 <strong>Chính sách nội dung AI:</strong> Khi đăng video có giọng tổng hợp lên YouTube/TikTok, vui lòng bật nhãn khai báo nội dung có sử dụng AI. Công cụ <strong>không hỗ trợ nhân bản giọng người thật</strong>.
                </div>
              </div>
            )}

            <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="checkbox" checked={enableSubtitles} onChange={(e) => setEnableSubtitles(e.target.checked)} />
              <span>Xuất phụ đề đa ngôn ngữ (SRT + VTT riêng)</span>
            </label>

            {enableSubtitles && (
              <div style={{ paddingLeft: 24, display: "grid", gap: 8 }}>
                <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <input type="checkbox" checked={burnSubtitles} onChange={(e) => setBurnSubtitles(e.target.checked)} />
                  <span>In cứng phụ đề ASS dưới giữa (không đè telop góc trên trái)</span>
                </label>
                <select value={subtitleMode} onChange={(e) => setSubtitleMode(e.target.value)}>
                  <option value="karaoke">Kiểu Karaoke nổi bật từng từ</option>
                  <option value="sentence">Kiểu cuốn theo từng câu</option>
                </select>
              </div>
            )}

            <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="checkbox" checked={enableThumbnail} onChange={(e) => setEnableThumbnail(e.target.checked)} />
              <span>Tạo ảnh bìa chia đôi 1280×720 (tự chọn khung đẹp, tránh che mặt nhân vật)</span>
            </label>

            <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="checkbox" checked={enableAvatar} onChange={(e) => setEnableAvatar(e.target.checked)} />
              <span>Tạo ảnh đại diện kênh 800×800 (tuỳ chọn)</span>
            </label>

            <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="checkbox" checked={exportLight} onChange={(e) => setExportLight(e.target.checked)} />
              <span>Xuất thêm bản nén nhẹ (720p)</span>
            </label>

            <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="checkbox" checked={exportVertical} onChange={(e) => setExportVertical(e.target.checked)} />
              <span>Xuất thêm bản dọc 9:16 (TikTok / YouTube Shorts / Reels)</span>
            </label>

            {exportVertical && (
              <div style={{ paddingLeft: 24, display: "grid", gap: 8 }}>
                <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <input
                    type="checkbox"
                    checked={shortsHighlightsOnly}
                    onChange={(e) => setShortsHighlightsOnly(e.target.checked)}
                  />
                  <span>✨ Chỉ lấy những cảnh hay nhất để ghép Shorts ~1 phút (tự chấm chuyển động, âm thanh & chiêu thức nổi bật)</span>
                </label>
                {shortsHighlightsOnly && (
                  <div>
                    <label className="field-label">Thời lượng mục tiêu cho Shorts 9:16</label>
                    <select
                      value={shortsTargetDuration}
                      onChange={(e) => setShortsTargetDuration(Number(e.target.value))}
                    >
                      <option value={30}>~30 giây (siêu ngắn, nhịp cực nhanh)</option>
                      <option value={45}>~45 giây (gọn gàng)</option>
                      <option value={58}>~58 giây (≈ 1 phút · chuẩn YouTube Shorts)</option>
                      <option value={90}>~90 giây (Reels / TikTok dài)</option>
                    </select>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h3 style={{ margin: 0 }}>5. Chế độ nhập tay danh sách đoạn (tuỳ chọn khi OCR kém)</h3>
          <label style={{ display: "flex", gap: 8, alignItems: "center", cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={useManualSegments}
              onChange={(e) => setUseManualSegments(e.target.checked)}
            />
            <span>Dùng danh sách đoạn nhập tay thay cho OCR</span>
          </label>
        </div>

        {useManualSegments && (
          <div style={{ marginTop: 12 }}>
            {manualSegments.map((seg, idx) => (
              <div key={idx} style={{ display: "grid", gridTemplateColumns: "95px 95px 1fr 42px", gap: 8, marginBottom: 8 }}>
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  value={seg.start}
                  onChange={(e) => updateManualSeg(idx, "start", e.target.value)}
                  placeholder="Bắt đầu (s)"
                />
                <input
                  type="number"
                  step="0.5"
                  min="0.5"
                  value={seg.end}
                  onChange={(e) => updateManualSeg(idx, "end", e.target.value)}
                  placeholder="Kết thúc (s)"
                />
                <input
                  type="text"
                  value={seg.text}
                  onChange={(e) => updateManualSeg(idx, "text", e.target.value)}
                  placeholder="Nội dung caption gốc..."
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => setManualSegments((prev) => prev.filter((_, i) => i !== idx))}
                >
                  ✕
                </button>
              </div>
            ))}
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                const lastEnd = manualSegments.length ? manualSegments[manualSegments.length - 1].end : 0;
                setManualSegments((prev) => [
                  ...prev,
                  { id: prev.length + 1, start: lastEnd, end: lastEnd + 4, text: "" },
                ]);
              }}
            >
              + Thêm đoạn
            </button>
          </div>
        )}
      </div>

      {/* Mandatory Copyright & Ethics Panel */}
      <div className="card" style={{ borderColor: "rgba(245, 158, 11, 0.55)" }}>
        <h2>⚖️ Cam kết bản quyền & Đạo đức nội dung (Bắt buộc)</h2>

        <div className="notice notice-warn">
          <strong>Lưu ý quan trọng về bản quyền:</strong> Zoom và lật khung hình <strong>KHÔNG đủ</strong> để biến video của người khác thành sản phẩm của bạn. Hãy luôn đảm bảo bạn có quyền sử dụng hợp pháp và <strong>thêm giá trị thật</strong> (thuyết minh phân tích, bình luận trải nghiệm, hướng dẫn chơi game do chính bạn tự viết).
        </div>

        <div className="grid-2" style={{ marginBottom: 14 }}>
          <div>
            <label className="field-label">Nguồn video (tự động chèn dòng ghi nguồn vào mô tả)</label>
            <input
              type="text"
              value={videoSource}
              onChange={(e) => setVideoSource(e.target.value)}
              placeholder="Ví dụ: Kênh chính thức Nhà phát hành / Link video gốc..."
            />
          </div>
          <div>
            <label className="field-label">Ghi chú giá trị gia tăng / bình luận riêng của bạn (khuyến khích)</label>
            <input
              type="text"
              value={commentaryNote}
              onChange={(e) => setCommentaryNote(e.target.value)}
              placeholder="Ví dụ: Phân tích meta mùa 5 & hướng dẫn build đồ..."
            />
          </div>
        </div>

        <label
          style={{
            display: "flex",
            gap: 10,
            alignItems: "center",
            padding: 12,
            borderRadius: 10,
            background: rightsConfirmed ? "rgba(16, 185, 129, 0.14)" : "rgba(239, 68, 68, 0.12)",
            border: `1px solid ${rightsConfirmed ? "rgba(16, 185, 129, 0.5)" : "rgba(239, 68, 68, 0.5)"}`,
            cursor: "pointer",
            fontWeight: 600,
          }}
        >
          <input
            type="checkbox"
            checked={rightsConfirmed}
            onChange={(e) => setRightsConfirmed(e.target.checked)}
            style={{ width: 18, height: 18 }}
          />
          <span>Tôi sở hữu video này hoặc đã được chủ sở hữu cho phép</span>
        </label>

        {error && (
          <div className="notice notice-danger" style={{ marginTop: 12 }}>
            {error}
          </div>
        )}

        <div style={{ marginTop: 16, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
          <div style={{ color: "var(--muted)", fontSize: "0.86rem" }}>
            Tổng số job sẽ tạo: <strong>{files.length * selectedMarkets.length}</strong> ({files.length} video × {selectedMarkets.length} thị trường)
          </div>
          <button
            type="submit"
            className="btn btn-success"
            disabled={!rightsConfirmed || submitting || !files.length || !selectedMarkets.length}
          >
            {submitting ? "Đang tải lên & đưa vào hàng đợi..." : "🚀 Bắt đầu phân tích & chuẩn bị rà soát"}
          </button>
        </div>
      </div>
    </form>
  );
}
