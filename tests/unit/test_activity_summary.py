import unittest

from app.services.activity import summarize_response


class SummarizeResponseTests(unittest.TestCase):
    def test_scan_shape_wins_over_generic_jobid(self):
        self.assertEqual(
            summarize_response("/api/project-scan", True,
                                {"generations": [{}, {}], "jobId": "scan-1", "complete": True}),
            "2 generation(s)",
        )

    def test_refresh_shape_wins_over_generic_jobid(self):
        self.assertEqual(
            summarize_response("/api/project-refresh", True,
                                {"newGenerations": [{}], "newCount": 1, "jobId": "refresh-1"}),
            "1 new generation(s)",
        )

    def test_restore_shape_wins_over_generic_jobid(self):
        self.assertEqual(
            summarize_response("/api/restore-missing", True,
                                {"attempted": 2, "restored": 1, "failed": 1, "jobId": "restore-1"}),
            "1 restored, 1 failed of 2",
        )

    def test_ws_history_frames_shape(self):
        self.assertEqual(
            summarize_response("/api/ws-history", True, {"frames": [{}, {}, {}], "total": 3}),
            "3 frame(s)",
        )

    def test_queued_job_with_status_keeps_generic_text(self):
        self.assertEqual(
            summarize_response("/api/generate", True, {"jobId": "job_1", "status": "queued"}),
            "Accepted job job_1 (queued)",
        )

    def test_inspect_generation_shape_unaffected(self):
        self.assertEqual(
            summarize_response("/api/inspect/generation", True,
                                {"uid": "GEN-00001",
                                 "files": [{"media": {"exists": True}}, {"media": None}]}),
            "GEN-00001 · 2 clip(s), 1 media file(s) on disk",
        )
