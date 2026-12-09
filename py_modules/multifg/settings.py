"""Per-game choices, stored as JSON in the plugin's settings folder."""

import json
from pathlib import Path


class Settings:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
        tmp.replace(self.path)

    def test_builds(self, current_version: str) -> bool:
        """Whether this plugin updates from the "test" prerelease. Until it's set, a test build keeps to test builds
        and a release to releases."""
        value = self.load().get("test_builds")
        return bool(value) if value is not None else "-test." in (current_version or "")

    def set_test_builds(self, on: bool) -> None:
        data = self.load()
        data["test_builds"] = bool(on)
        self.save(data)

    def hide_opti_splash(self) -> bool:
        """OptiScaler's "press Insert" start-up message is hidden in the games (hidden by default, Martin's pick: some
        games show it again and again while playing)."""
        value = self.load().get("hide_opti_splash")
        return True if value is None else bool(value)

    def set_hide_opti_splash(self, on: bool) -> None:
        data = self.load()
        data["hide_opti_splash"] = bool(on)
        self.save(data)

    def setup_done(self) -> bool:
        """The first-time install setup was finished or skipped (the panel stops offering it)."""
        return bool(self.load().get("setup_done"))

    def set_setup_done(self, done: bool) -> None:
        data = self.load()
        data["setup_done"] = bool(done)
        self.save(data)

    def game_choice(self, appid: str) -> str:
        return self.load().get("games", {}).get(appid, {}).get("backend", "none")

    def game_value(self, appid: str, key: str, default=None):
        """Another per-game setting kept next to the choice (e.g. "fsr4_watermark")."""
        return self.load().get("games", {}).get(appid, {}).get(key, default)

    def set_game_value(self, appid: str, key: str, value) -> None:
        data = self.load()
        data.setdefault("games", {}).setdefault(appid, {})[key] = value
        self.save(data)

    def clear_game_value(self, appid: str, key: str) -> None:
        data = self.load()
        game = data.get("games", {}).get(appid)
        if game is None or key not in game:
            return
        game.pop(key)
        if not game:
            data["games"].pop(appid)
        self.save(data)

    def games_using(self, part: str) -> list[str]:
        """App ids of the games whose choice includes part (e.g. "mako")."""
        games = self.load().get("games", {})
        return [a for a, g in games.items() if part in str(g.get("backend", "")).split("+")]

    def set_game_choice(self, appid: str, backend: str) -> None:
        data = self.load()
        games = data.setdefault("games", {})
        if backend == "none":
            # the game's other settings (e.g. its OptiScaler proxy DLL) stay for the next time it's set up
            game = games.get(appid, {})
            game.pop("backend", None)
            if not game:
                games.pop(appid, None)
        else:
            games.setdefault(appid, {})["backend"] = backend
        self.save(data)
