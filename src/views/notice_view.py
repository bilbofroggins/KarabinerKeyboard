from src.components.banner import Banner, draw_banner
from src.logic.app_log import open_log
from src.logic.notices import Notices


class NoticeView:
    """The error banner (see src/logic/notices.py)."""

    def __init__(self, notices: Notices) -> None:
        self.notices = notices

    def draw(self, left_limit: int, bottom: int, right: int) -> int:
        """Draw the current notice, if any, upwards from bottom. Returns its
        top row, or bottom when nothing was drawn."""
        notice = self.notices.current()
        if notice is None:
            return bottom
        banner = Banner(notice.title, notice.detail, links=[("Show log", open_log)],
                        on_close=self.notices.dismiss)
        return draw_banner(banner, left_limit, bottom, right)
