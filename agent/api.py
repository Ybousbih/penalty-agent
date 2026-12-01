"""Client minimal pour API-Football v3 (https://www.api-football.com).

Gère : clé API, quota journalier, limite par minute, erreurs renvoyées dans le
champ "errors" (l'API répond souvent HTTP 200 même en cas d'erreur).
"""
from __future__ import annotations

import json
import logging
import time

import requests

log = logging.getLogger(__name__)

BASE_URL = "https://v3.football.api-sports.io"


class ApiError(Exception):
    """Erreur renvoyée par l'API (clé invalide, paramètre faux...)."""


class PlanError(ApiError):
    """La saison / ligue demandée n'est pas incluse dans ton abonnement."""


class QuotaExhausted(Exception):
    """Plus de requêtes disponibles aujourd'hui : on s'arrête proprement."""


class ApiFootball:
    def __init__(
        self,
        key: str,
        base_url: str = BASE_URL,
        daily_reserve: int = 3,
        min_interval: float = 0.25,
        session: requests.Session | None = None,
        sleep=time.sleep,
    ):
        if not key:
            raise ValueError("Clé API manquante (variable API_FOOTBALL_KEY).")
        self.base_url = base_url.rstrip("/")
        self.daily_reserve = daily_reserve
        self.min_interval = min_interval
        self.session = session or requests.Session()
        self.session.headers.update({"x-apisports-key": key})
        self.sleep = sleep
        self.calls = 0
        self.remaining_day: int | None = None
        self.limit_day: int | None = None
        self.plan: str | None = None
        self._last = 0.0

    # ------------------------------------------------------------------ status
    def status(self) -> dict:
        """Infos abonnement. L'endpoint /status ne consomme pas de quota."""
        r = self.session.get(f"{self.base_url}/status", timeout=30)
        r.raise_for_status()
        data = r.json()
        resp = data.get("response") or {}
        if isinstance(resp, list):  # certaines versions renvoient [] si erreur
            resp = resp[0] if resp else {}
        if data.get("errors"):
            raise ApiError(_fmt_errors(data["errors"]))
        req = resp.get("requests") or {}
        sub = resp.get("subscription") or {}
        self.plan = sub.get("plan")
        if req.get("limit_day") is not None:
            self.limit_day = int(req["limit_day"])
            self.remaining_day = self.limit_day - int(req.get("current") or 0)
        return resp

    # --------------------------------------------------------------------- get
    def get(self, endpoint: str, **params):
        if self.remaining_day is not None and self.remaining_day <= self.daily_reserve:
            raise QuotaExhausted(
                f"Quota du jour atteint ({self.remaining_day} requêtes restantes)."
            )
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        last_err = None
        for attempt in range(5):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                self.sleep(wait)
            self._last = time.monotonic()
            try:
                r = self.session.get(url, params=params, timeout=40)
            except requests.RequestException as e:  # réseau
                last_err = e
                log.warning("Erreur réseau (%s), nouvel essai...", e)
                self.sleep(5 * (attempt + 1))
                continue
            self.calls += 1
            self._read_headers(r.headers)
            if r.status_code == 429:
                log.info("Limite par minute atteinte, pause 61 s")
                self.sleep(61)
                continue
            if r.status_code >= 500:
                last_err = ApiError(f"HTTP {r.status_code}")
                self.sleep(5 * (attempt + 1))
                continue
            if r.status_code != 200:
                raise ApiError(f"HTTP {r.status_code} : {r.text[:300]}")
            data = r.json()
            errors = data.get("errors")
            if errors:
                if isinstance(errors, dict):
                    keys = {k.lower() for k in errors}
                    if "ratelimit" in keys:
                        self.sleep(61)
                        continue
                    if "requests" in keys:
                        self.remaining_day = 0
                        raise QuotaExhausted(_fmt_errors(errors))
                    if "plan" in keys or "access" in keys:
                        raise PlanError(_fmt_errors(errors))
                raise ApiError(_fmt_errors(errors))
            if self._remaining_minute is not None and self._remaining_minute <= 1:
                self.sleep(60)
            return data.get("response", [])
        raise ApiError(f"Échec après plusieurs essais : {last_err}")

    # ---------------------------------------------------------------- helpers
    _remaining_minute: int | None = None

    def _read_headers(self, headers):
        day = headers.get("x-ratelimit-requests-remaining")
        lim = headers.get("x-ratelimit-requests-limit")
        minute = headers.get("x-ratelimit-remaining")
        try:
            if day is not None:
                self.remaining_day = int(day)
            if lim is not None:
                self.limit_day = int(lim)
            if minute is not None:
                self._remaining_minute = int(minute)
        except ValueError:
            pass


def _fmt_errors(errors) -> str:
    if isinstance(errors, dict):
        return " | ".join(f"{k}: {v}" for k, v in errors.items())
    if isinstance(errors, list):
        return " | ".join(str(e) for e in errors)
    return json.dumps(errors, ensure_ascii=False)
