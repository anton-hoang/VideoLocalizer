"""End-to-end API & mandatory copyright/ethics enforcement tests."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app


def test_health_and_presets_endpoints():
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"
        assert body["voice_cloning_supported"] is False
        assert set(["ja", "us", "kr", "vn"]).issubset(set(body["fonts"].keys()))

        p = client.get("/api/presets")
        assert p.status_code == 200
        codes = [item["code"] for item in p.json()]
        assert {"ja", "us", "kr", "vn"}.issubset(set(codes))


def test_upload_blocked_without_mandatory_rights_confirmation(sample_video: Path):
    with TestClient(app) as client:
        with sample_video.open("rb") as f:
            r = client.post(
                "/api/jobs/batch",
                files=[("files", ("demo.mp4", f, "video/mp4"))],
                data={
                    "markets": '["vn"]',
                    "rights_confirmed": "false",
                    "video_source": "https://example.com/orig",
                },
            )
        assert r.status_code == 400
        assert "sở hữu video" in r.json()["detail"]


def test_full_end_to_end_prepare_review_render_api(sample_video: Path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("TTS_PROVIDER", "mock")
    monkeypatch.setenv("ASR_PROVIDER", "mock")

    from app.queue_worker import get_queue_manager

    with TestClient(app) as client:
        # 1. Batch upload for 2 markets simultaneously (ja + vn) with rights_confirmed=true
        with sample_video.open("rb") as f:
            r = client.post(
                "/api/jobs/batch",
                files=[("files", ("showcase.mp4", f, "video/mp4"))],
                data={
                    "markets": '["vn"]',
                    "rights_confirmed": "true",
                    "video_source": "Official Game Showcase Channel",
                    "zoom": "1.15",
                    "flip": "horizontal",
                    "enable_voice": "true",
                    "enable_subtitles": "true",
                    "burn_subtitles": "true",
                    "subtitle_mode": "karaoke",
                    "enable_thumbnail": "true",
                    "enable_avatar": "true",
                    "export_light": "true",
                    "export_vertical": "false",
                    "manual_segments_json": (
                        '[{"id":1,"start":0.0,"end":3.0,"text":"New Boss Raid"},'
                        '{"id":2,"start":3.0,"end":5.8,"text":"Shadow Blade New Skin"}]'
                    ),
                },
            )
        assert r.status_code == 200
        jobs = r.json()
        assert len(jobs) == 1
        job_id = jobs[0]["id"]

        # Wait briefly or run synchronously through queue_manager if still queued
        qm = get_queue_manager()
        import time

        for _ in range(60):
            st = client.get(f"/api/jobs/{job_id}").json()
            if st["status"] in ("awaiting_review", "failed"):
                break
            time.sleep(0.25)

        st = client.get(f"/api/jobs/{job_id}").json()
        assert st["status"] == "awaiting_review", f"Unexpected status: {st}"
        assert st["artifacts"]["metadata"]["source_credit_included"] is True
        assert st["artifacts"]["metadata"]["ai_voice_disclosure_included"] is True
        assert len(st["artifacts"]["metadata"]["titles"]) == 3

        # 2. Preview frame endpoint works
        pf = client.post(
            f"/api/jobs/{job_id}/preview-frame",
            json={"timestamp": 1.5, "telop_text": "Boss mới!", "subtitle_text": "Phụ đề xem trước"},
        )
        assert pf.status_code == 200
        assert pf.headers["content-type"] == "image/png"

        # 3. Audition voice endpoint works
        aud = client.post(f"/api/jobs/{job_id}/audition-voice", data={"text": "Xin chào các game thủ!"})
        assert aud.status_code == 200
        assert len(aud.content) > 500

        # 4. Save review edits and trigger final render
        segs = st["artifacts"]["segments"]
        segs[0]["telop_text"] = "Đột kích Boss Mùa 5!"
        rev = client.put(
            f"/api/jobs/{job_id}/review",
            json={"intro_title": "CẬP NHẬT MÙA 5", "segments": segs, "render_immediately": True},
        )
        assert rev.status_code == 200

        for _ in range(120):
            fin = client.get(f"/api/jobs/{job_id}").json()
            if fin["status"] in ("completed", "failed"):
                break
            time.sleep(0.3)

        fin = client.get(f"/api/jobs/{job_id}").json()
        assert fin["status"] == "completed", f"Render failed: {fin.get('error')} | logs: {fin.get('logs')[-5:]}"

        # 5. Verify all generated download endpoints return 200
        for key in ["final_video", "light_video", "srt", "vtt", "thumbnail", "avatar"]:
            dl = client.get(f"/api/jobs/{job_id}/files/{key}")
            assert dl.status_code == 200, f"Missing artifact {key}"
            assert len(dl.content) > 100
