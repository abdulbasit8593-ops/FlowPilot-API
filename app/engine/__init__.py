"""Engine public API (the browser-driving functions the services use)."""
from app.engine.batches import scan_batch_items
from app.engine.browser import close_browser, launch_browser, refresh_active_page
from app.engine.downloads import download_all_liked_videos, download_liked_video
from app.engine.flow_state import get_flow_state
from app.engine.media import select_media_by_name, upload_media
from app.engine.prompt import generate_prompt, set_prompt
from app.engine.settings import apply_view_settings, set_settings
from app.engine.state import STATE
from app.engine.ui_scan import scan_ui_structure

__all__ = [
    "scan_batch_items",
    "close_browser",
    "launch_browser",
    "refresh_active_page",
    "download_all_liked_videos",
    "download_liked_video",
    "get_flow_state",
    "select_media_by_name",
    "upload_media",
    "generate_prompt",
    "set_prompt",
    "apply_view_settings",
    "set_settings",
    "STATE",
    "scan_ui_structure",
]
