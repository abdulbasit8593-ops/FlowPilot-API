"""Configuration (config.json next to run.py, camelCase keys) and the data paths
derived from it.
"""
import json
from pathlib import Path

from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"
STATIC_DIR = BASE_DIR / "static"


class Config(BaseModel):
    port: int = 8001
    flowUrl: str = "https://flow.google.com"
    chromeProfilePath: str = str(BASE_DIR / "user_data")
    useActualChromeChannel: bool = False
    headless: bool = False
    chromeExtensionPath: str | None = None
    dataDir: str = str(BASE_DIR / "data")
    debugScreenshotsDir: str = "debug/screenshots"
    # Launch the automated Chrome as soon as the server starts (no manual
    # POST /api/launch). Set false to keep the old behaviour.
    autoLaunchBrowser: bool = True
    # ---- MCP server (app/mcp) ----
    mcpEnabled: bool = True
    ffmpegPath: str | None = None          # None -> ffmpeg/ffprobe from PATH
    freeModels: list[str] | None = None    # None -> app.engine.settings.FREE_MODELS
    routineModels: list[str] | None = None  # None -> app.engine.settings.ROUTINE_MODELS (paid, allowed without allow_paid)
    mcpPacingSeconds: float = 5.0          # minimum gap between two Generate clicks: the default of the dashboard's setting
    flowMaxConcurrent: int = 25            # submissions Google Flow may run at once (Flow allows 30; was 6 until 2026-10-22)
    mcpMaxParallel: int = 25               # default cap on generations the MCP keeps running per batch
    mcpMaxInFlight: int = 6                # NOT READ since 2026-10-29 afternoon: generations at once is the user's dashboard setting (app/mcp/safety.py)
    imageAnswerWaitSeconds: float = 8.0    # Flow answers an image submission only when the images are done: wait
    videoAnswerWaitSeconds: float = 8.0    # 2026-10-24: a video submit no longer waits ~20 s for Flow's answer; the tracker reads it late (as for images)
                                           # this long, then submit the next one (the tracker reads the late answer)
    mcpAutoRetry: bool = True
    # Save every finished output by its signed URL the moment Flow reports it done (app/services/auto_download.py,
    # 2026-10-29); false leaves it to the refresh after the batch and to whoever asks for the file.
    autoDownloadFinished: bool = True
    # ---- ad-production kits (app/mcp/kit.py, flow_kit) ----
    kitsDir: str | None = None             # None -> <dataDir>/kits
    whisperModel: str = "small"            # faster-whisper model for flow_analyze / flow_captions (tiny|base|small|medium)
    scenescopeDir: str | None = None       # the SceneScope folder: exact word timing for UGC take checks (None -> look for it)
    kitSheetModel: str = "Nano Banana 3"      # since 2026-12-10 (the user: "we will be nano banana 3 from now on")
    kitFrameModel: str = "Nano Banana 3"
    kitVideoModel: str = "Veo 3.1 - Lite [Lower Priority]"
    kitRealisticModel: str = "Omni 1.2 Flash"   # Flow's only Omni since 2026-12-05 ("Omni 1.1 Flash" in a config runs as 1.2)
    # ---- FlowPilot-Extension (2026-10-28): the user's own Chrome through the FlowPilot extension ----
    engine: str = "extension"              # "extension" (the user's Chrome, through the extension) | "playwright" (own Chrome)
    extensionTabUrl: str | None = None     # None -> flowUrl: what a new FlowPilot tab opens
    dataMode: str = "auto"                 # app/datalock.py: "auto" | "shared" | "test"
    sharedDataDir: str | None = None       # the data folder both apps use (None -> dataDir)
    testDataDir: str | None = None         # TEST mode's own folder (None -> <shared>/../flow-pilot-extension-test-data)
    originalAppDir: str | None = None
    originalPort: int = 8001
    takeOverOriginalPort: bool = True      # SHARED mode also listens on originalPort (Claude sessions use it)

    @property
    def kits_dir(self) -> Path:
        return Path(self.kitsDir) if self.kitsDir else Path(self.dataDir) / "kits"

    @property
    def mcp_dir(self) -> Path:
        return Path(self.dataDir) / "mcp"

    @property
    def uploads_dir(self) -> Path:
        return Path(self.dataDir) / "uploads"

    @property
    def downloads_dir(self) -> Path:
        return Path(self.dataDir) / "downloads"

    @property
    def screenshots_dir(self) -> Path:
        return Path(self.dataDir) / "screenshots"

    @property
    def project_thumbnails_dir(self) -> Path:
        return Path(self.dataDir) / "project_thumbnails"

    @property
    def clips_dir(self) -> Path:
        return Path(self.dataDir) / "clips"

    @property
    def projects_archive_dir(self) -> Path:
        return Path(self.dataDir) / "projects"

    def project_dir(self, project_id: str) -> Path:
        return self.projects_archive_dir / project_id

    def project_media_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "media"

    def project_thumbs_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "thumbs"

    def project_manifest_path(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "manifest.json"

    @property
    def debug_screenshots_path(self) -> Path:
        p = Path(self.debugScreenshotsDir)
        return p if p.is_absolute() else BASE_DIR / p

    def ensure_dirs(self) -> None:
        for d in (
            Path(self.dataDir),
            self.uploads_dir,
            self.downloads_dir,
            self.screenshots_dir,
            self.project_thumbnails_dir,
            self.clips_dir,
            self.projects_archive_dir,
            self.mcp_dir,
            self.kits_dir,
            self.debug_screenshots_path,
        ):
            d.mkdir(parents=True, exist_ok=True)


def load_config() -> Config:
    if CONFIG_PATH.exists():
        return Config(**json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    return Config()


CFG = load_config()
