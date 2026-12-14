import json

from agent.subscribers import Subscribers


class FakeTG:
    def __init__(self, updates):
        self.updates, self.sent = updates, []

    def post(self, url, data=None, timeout=None):
        method = url.rsplit("/", 1)[-1]

        class R:
            def __init__(s, payload):
                s.payload = payload

            def json(s):
                return s.payload
        if method == "getUpdates":
            off = int(data.get("offset", 0))
            return R({"ok": True, "result": [u for u in self.updates if u["update_id"] >= off]})
        self.sent.append((data["chat_id"], data["text"]))
        return R({"ok": True})


def upd(i, chat, text, kind="private"):
    return {"update_id": i, "message": {"chat": {"id": chat, "type": kind, "first_name": f"U{chat}"}, "text": text}}


def test_subscribe_unsubscribe(tmp_path):
    path = str(tmp_path / "abonnes" / "abonnes.json")
    tg = FakeTG([upd(1, 11, "/start"), upd(2, 22, "/start"), upd(3, 22, "/stop"), upd(4, 33, "salut"),
                 upd(5, 44, "/pronos"), upd(6, -100, "/start", kind="group")])
    s = Subscribers(path)
    st = s.poll("tok", "PRONOS DU JOUR", session=tg)
    s.save()
    assert s.chat_ids == ["11"] and st == {"new": 2, "left": 1}
    assert ("11", "PRONOS DU JOUR") in tg.sent and ("44", "PRONOS DU JOUR") in tg.sent
    assert any(c == "33" and "Commandes" in t for c, t in tg.sent)
    saved = json.load(open(path))
    assert saved["offset"] == 6
    # 2e passage : les anciens messages ne sont pas retraités
    tg.sent.clear()
    s2 = Subscribers(path)
    s2.poll("tok", "X", session=tg)
    assert tg.sent == []


def test_network_errors_do_not_crash(tmp_path, monkeypatch):
    import requests
    import agent.subscribers as sub
    monkeypatch.setattr(sub.time, "sleep", lambda s: None)

    class Flaky(FakeTG):
        n = 0

        def post(self, url, data=None, timeout=None):
            Flaky.n += 1
            if Flaky.n <= 2:
                raise requests.ConnectionError("Connection reset by peer")
            return super().post(url, data, timeout)

    tg = Flaky([upd(1, 11, "/start")])
    s = Subscribers(str(tmp_path / "a.json"))
    st = s.poll("tok", "X", session=tg)
    assert st["new"] == 1 and s.chat_ids == ["11"]

    class Down:
        def post(self, *a, **k):
            raise requests.ConnectionError("down")
    s2 = Subscribers(str(tmp_path / "b.json"))
    assert s2.poll("tok", "X", session=Down()) == {"new": 0, "left": 0}
