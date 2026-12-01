import React, { useEffect, useState } from "react";
import { fetchGlossaries, fetchHealth, fetchJobs, fetchPresets } from "./api";
import ProgressPage from "./components/ProgressPage";
import ResultPage from "./components/ResultPage";
import ReviewPage from "./components/ReviewPage";
import UploadPage from "./components/UploadPage";

export default function App() {
  const [page, setPage] = useState("upload");
  const [presets, setPresets] = useState([]);
  const [glossaries, setGlossaries] = useState([]);
  const [health, setHealth] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [activeJobId, setActiveJobId] = useState(null);

  const loadMeta = async () => {
    try {
      const [h, p, g] = await Promise.all([fetchHealth(), fetchPresets(), fetchGlossaries()]);
      setHealth(h);
      setPresets(p);
      setGlossaries(g);
    } catch (e) {
      console.error("Failed loading metadata:", e);
    }
  };

  const refreshJobs = async () => {
    try {
      const list = await fetchJobs();
      setJobs(list);
      if (!activeJobId && list.length > 0) {
        setActiveJobId(list[0].id);
      }
    } catch (e) {
      console.error("Failed loading jobs:", e);
    }
  };

  useEffect(() => {
    loadMeta();
    refreshJobs();
  }, []);

  // Poll job statuses automatically when on Progress/Review pages or while jobs are active
  useEffect(() => {
    const hasActive = jobs.some((j) => ["queued", "processing", "rendering"].includes(j.status));
    if (!hasActive && page !== "progress") return;
    const timer = setInterval(refreshJobs, 2000);
    return () => clearInterval(timer);
  }, [jobs, page]);

  const activeJob = jobs.find((j) => j.id === activeJobId) || jobs[0] || null;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <h1>🎮 VideoLocalizer</h1>
          <p>
            Tự động bản địa hoá video game cho Nhật · Mỹ · Hàn · Việt
            {health && (
              <>
                {" · "}
                {health.video_encoder && health.video_encoder !== "libx264"
                  ? `⚡ GPU ${health.video_encoder}`
                  : "💻 CPU libx264"}
                {" · "}
                LLM: <code>{health.llm_provider === "openai" ? health.llm_model : health.llm_provider}</code>
                {" · "}
                OCR: <code>{health.ocr_engine || (health.tesseract_available ? "tesseract" : "none")}</code>
              </>
            )}
          </p>
        </div>

        <nav className="nav-steps">
          <button
            className={`nav-btn ${page === "upload" ? "active" : ""}`}
            onClick={() => setPage("upload")}
          >
            1. Tải lên & Tuỳ chọn
          </button>
          <button
            className={`nav-btn ${page === "progress" ? "active" : ""}`}
            onClick={() => {
              refreshJobs();
              setPage("progress");
            }}
          >
            2. Tiến độ ({jobs.length})
          </button>
          <button
            className={`nav-btn ${page === "review" ? "active" : ""}`}
            onClick={() => setPage("review")}
          >
            3. Rà soát (Bắt buộc)
          </button>
          <button
            className={`nav-btn ${page === "result" ? "active" : ""}`}
            onClick={() => setPage("result")}
          >
            4. Kết quả & Tải về
          </button>
        </nav>
      </header>

      {page === "upload" && (
        <UploadPage
          presets={presets}
          glossaries={glossaries}
          onJobsCreated={(created) => {
            if (created.length > 0) setActiveJobId(created[0].id);
            refreshJobs();
            setPage("progress");
          }}
        />
      )}

      {page === "progress" && (
        <ProgressPage
          jobs={jobs}
          activeJobId={activeJobId}
          onSelectJob={(id) => setActiveJobId(id)}
          onGoReview={(id) => {
            setActiveJobId(id);
            setPage("review");
          }}
          onGoResult={(id) => {
            setActiveJobId(id);
            setPage("result");
          }}
          onRefresh={refreshJobs}
        />
      )}

      {page === "review" && (
        <ReviewPage
          job={activeJob}
          onSaved={refreshJobs}
          onRenderStarted={(id) => {
            setActiveJobId(id);
            refreshJobs();
            setPage("progress");
          }}
        />
      )}

      {page === "result" && <ResultPage job={activeJob} />}
    </div>
  );
}
