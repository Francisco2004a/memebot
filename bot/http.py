"""Petit client HTTP avec timeout et nouvelles tentatives."""
import time

import requests

UA = {"User-Agent": "Mozilla/5.0 (MemeBotPro paper-trading)"}


class SourceError(Exception):
    pass


def get_json(url, params=None, retries=2, timeout=15):
    last = None
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code == 429:  # trop de requêtes -> on attend
                time.sleep(2 + attempt * 3)
                last = SourceError(f"429 {url}")
                continue
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            last = e
            time.sleep(1 + attempt * 2)
    raise SourceError(f"{url}: {last}")
