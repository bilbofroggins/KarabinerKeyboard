from src.components.banner import Banner, Link, draw_banner
from src.versions.updater import Snapshot, State, Updater


class UpdateView:
    """The update banner: offer, progress and failures."""

    def __init__(self, updater: Updater) -> None:
        self.updater = updater

    def banner(self, snap: Snapshot) -> Banner | None:
        """What to show for the current state, or None for no banner."""
        updater = self.updater
        if snap.state == State.AVAILABLE and not updater.dismissed:
            return Banner(f"Version {snap.latest} available",
                          links=[("Download & Install", updater.install)],
                          on_close=updater.dismiss)
        if snap.state == State.DOWNLOADING:
            percent = "" if snap.progress is None else f": {snap.progress:.0%}"
            return Banner(f"Downloading {snap.latest}{percent}",
                          links=[("Cancel", updater.cancel)])
        if snap.state == State.VERIFYING:
            return Banner(f"Checking {snap.latest}...")
        if snap.state == State.RESTARTING:
            return Banner("Restarting...")
        if snap.state == State.FAILED and not updater.dismissed:
            links: list[Link] = [("Retry", updater.install)] if updater.can_install else []
            links.append(("Show log", updater.open_log))
            return Banner("Update failed", detail=snap.error or '', links=links,
                          on_close=updater.dismiss)
        return None

    def draw(self, left_limit: int, bottom: int, right: int) -> int:
        """Draw the banner, if any, upwards from bottom. Returns its top row,
        or bottom when nothing was drawn."""
        banner = self.banner(self.updater.snapshot())
        if banner is None:
            return bottom
        return draw_banner(banner, left_limit, bottom, right)
