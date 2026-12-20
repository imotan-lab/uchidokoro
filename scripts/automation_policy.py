# -*- coding: utf-8 -*-
"""automation_policy.py — ★機械が自動で通信してよい先を決める唯一の場所★

★なぜ要るのか（2026-08-16・台帳#376／Codex依頼213・214の助言）★
  P-WORLDと一撃へ、**規約を読まないまま毎晩アクセスしていた**。
  原因は「巡回先の設定（directory-catalogs.json）にURLを足すだけで
  通信できてしまう」ことで、規約の確認がどこにも要求されていなかった。

  そこで**通信してよい先を、規約の確認つきで1か所に集めた**。
  ここに `APPROVED` として載っていて、用途と道筋が合っているときだけ通す。

★blocked_hosts.py との違い★
  blocked_hosts は「絶対に通さない先」の**最後の砦**（黒い名簿）。
  こちらは「通してよい先」の**入口の名簿**（白い名簿）。
  ★黒が常に勝つ★＝ここで APPROVED でも、あちらで止めていれば止まる。

★載っていない先はどうなるか★
  `allows()` は偽を返す。呼び出し側が「通さない」を選べる。
  ★今すぐ全部の通信を白名簿にはしない★＝メーカー公式の巡回先が
  何十社もあり、一度に切り替えると新台が止まる。
  **新しく巡回先を足すときの関所**として先に置き、
  既存の巡回先は順に載せていく（載っていない先は監査が知らせる）。

使い方:
    python scripts/automation_policy.py --check
    python scripts/automation_policy.py --url https://p-town.dmm.com/machines/1
    python scripts/automation_policy.py --selftest
"""
from __future__ import annotations

import argparse
import datetime
import io
import os
import sys
import urllib.parse

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "scripts"))

POLICY = os.path.join(BASE, "assets", "data", "automation-policy.json")
SCHEMA = "automation-policy/v1"

APPROVED, PENDING, BLOCKED = "APPROVED", "PENDING", "BLOCKED"
STATUSES = (APPROVED, PENDING, BLOCKED)

# 1件に必ず要る欄（★足りなければ読まずに止める★）
REQUIRED = ("purpose", "path_prefixes", "method", "terms_url", "checked_at",
            "checked_by", "why", "evidence_ref", "recheck_by", "status")


class PolicyError(Exception):
    """名簿を読めない・壊れている（★迷ったら通さない★）。"""


def load(path: str | None = None) -> dict:
    import safe_json as _sj
    d = _sj.read_json(path or POLICY, expect=dict)
    if d.get("schema") != SCHEMA:
        raise PolicyError(f"通信の名簿の形が違います: {d.get('schema')!r}")
    hosts = d.get("hosts")
    if not isinstance(hosts, dict):
        raise PolicyError("通信の名簿の中身が壊れています")
    for h, c in hosts.items():
        if not isinstance(c, dict):
            raise PolicyError(f"通信の名簿の項目が壊れています: {h}")
        miss = [k for k in REQUIRED if k not in c]
        if miss:
            raise PolicyError(f"{h}: 欄が足りません: {miss}")
        if c["status"] not in STATUSES:
            raise PolicyError(f"{h}: 知らない状態です: {c['status']!r}")
        if c["status"] == APPROVED:
            for k in ("terms_url", "checked_at", "checked_by", "why",
                      "recheck_by"):
                if not str(c.get(k) or "").strip():
                    raise PolicyError(
                        f"{h}: 通してよいと書くなら {k} が要ります"
                        "／★規約を確かめずに通さない★")
            if not c["path_prefixes"] or not c["purpose"]:
                raise PolicyError(
                    f"{h}: 用途と道筋（path_prefixes）が要ります"
                    "／★サイト丸ごとを許可しない★")
        _purpose_paths_problem(h, c)
    return d


def _purpose_paths_problem(h: str, c: dict) -> None:
    """★用途ごとの道筋（任意の欄 purpose_paths）の形★（2026-12-13）

    書いてある用途は、path_prefixes ではなく★その道筋だけ★を通す
    （画像の置き場を、記事を読む用途に開けないため）。
    ★用途は purpose にも載っていること・道筋は空にしない・サイト丸ごと（/）は不可★
    """
    pp = c.get("purpose_paths")
    # ★画像を取る用途（_image で終わる名前）は、用途ごとの道筋が必ず要る★（書き忘れで記事のページまで開けない）
    img = [x for x in (c.get("purpose") or []) if str(x).endswith("_image")]
    if "purpose_paths" not in c:
        if img:
            raise PolicyError(f"{h}: 画像の用途 {img[0]} には purpose_paths（その用途の道筋）が要ります")
        return
    if any(x not in (pp or {}) for x in img):
        raise PolicyError(f"{h}: 画像の用途には purpose_paths（その用途の道筋）が要ります")
    if not isinstance(pp, dict) or not pp:
        raise PolicyError(f"{h}: purpose_paths の形が違います（用途 → 道筋の一覧）")
    for k, v in pp.items():
        if k not in (c.get("purpose") or []):
            raise PolicyError(f"{h}: purpose_paths の用途 {k} が purpose にありません")
        if not isinstance(v, list) or not v or any(
                not isinstance(x, str) or not x.strip("/") for x in v):
            raise PolicyError(f"{h}: purpose_paths の {k} の道筋が空か、サイト丸ごとです")


def _host_of(url: str) -> str:
    return (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()


def _under(path: str, prefix: str) -> bool:
    """★道筋は「区切りのところ」で比べる★（2026-08-17・Codex依頼228の指摘4）

    ★なぜ startswith ではだめか★
      `/slot` を許すと `/slot-other`（別のディレクトリ）まで通っていた。
      文字の前方一致は、道筋の親子関係ではない。
    """
    p = "/" + str(path or "").strip("/")
    q = "/" + str(prefix or "").strip("/")
    if q == "/":                      # 「サイト全部」を許した場合
        return True
    return p == q or p.startswith(q + "/")


def allows(url: str, purpose: str = "", today: str = "",
           policy: dict | None = None) -> tuple:
    """★このURLへ、この用途で通信してよいか★

    返すもの: (よい?, 理由)
    ★迷ったら通さない★＝載っていない・期限切れ・道筋違いは全部だめ。
    """
    import blocked_hosts as _bh
    # ★黒い名簿が常に勝つ★
    if _bh.is_blocked(url):
        return False, "★規約で禁止された先です（blocked_hosts）★"
    try:
        d = policy if policy is not None else load()
    except Exception as e:                # noqa: BLE001
        return False, f"通信の名簿を読めません: {str(e)[:100]}"
    host = _host_of(url)
    if not host:
        return False, f"URLからホストを読めません: {str(url)[:60]}"
    conf = d["hosts"].get(host)
    if conf is None:
        return False, (f"通信の名簿に載っていません: {host}"
                       "／★規約を確かめて automation-policy.json に"
                       "足してください★")
    if conf["status"] != APPROVED:
        return False, (f"{host} は {conf['status']} です: "
                       f"{str(conf.get('why') or '')[:120]}")
    today = today or datetime.date.today().isoformat()
    if str(conf.get("recheck_by") or "") < today:
        return False, (f"{host} の規約の確認期限を過ぎています"
                       f"（{conf.get('recheck_by')}）"
                       "／★読み直して日付を更新してください★")
    path = urllib.parse.urlsplit(str(url)).path or "/"
    # ★★「.」「..」の段を含む道筋は通さない★★（2026-12-20・Codex review431 の2）＝
    #   `/slot/../logout` は文字では /slot の下に見えるが、相手は /logout として読む。
    #   %2e のように符号化した形も戻してから見る（戻すのは判定の写しだけ）。
    #   ★前後に空白のあるURLも通さない★（Codex review432 の1＝urllib の Request が送る前に空白を削るので、
    #   「/slot/.. 」は判定では通り、相手には /slot/.. が届いていた）。段の比べ方も空白を外してから。
    if str(url) != str(url).strip():
        return False, f"{host} のURLの前後に空白があります"
    _segs = urllib.parse.unquote(path).replace("\\", "/").split("/")
    if any(s.strip() in (".", "..") for s in _segs):
        return False, f"{host} の道筋に「.」「..」の段があります（{path[:60]}）"
    # ★用途ごとの道筋が書いてある用途は、その道筋だけ★（2026-12-13）
    pp = conf.get("purpose_paths") if isinstance(conf.get("purpose_paths"), dict) else {}
    if str(purpose).endswith("_image") and not pp.get(purpose):
        # ★画像の用途は、その用途の道筋が無ければ通さない★（記事の道筋へ戻さない・review415 の4）
        return False, f"{host} に画像の用途 {purpose} の道筋（purpose_paths）がありません"
    prefixes = pp.get(purpose) or conf["path_prefixes"]
    if not any(_under(path, p) for p in prefixes):
        return False, (f"{host} で通してよい道筋ではありません"
                       f"（{path[:40]} / 許可: {prefixes}）")
    # ★用途は必ず名乗ること★（2026-08-16・依頼215の指摘3）
    #   空を「照合しない」にすると、用途を書かずに呼べば検査を素通りできる。
    if not purpose:
        return False, (f"{host} へ通信する用途が指定されていません"
                       "／★何のために取りに行くかを名乗ってください★")
    if purpose not in conf["purpose"]:
        return False, (f"{host} をこの用途では通しません"
                       f"（{purpose} / 許可: {conf['purpose']}）")
    return True, f"{host} は確認済みです（規約 {conf['checked_at']} 確認）"


def disagreements(policy: dict | None = None) -> list:
    """★名簿どうしの食い違い★（巡回先・出典・黒い名簿と突き合わせる）"""
    import blocked_hosts as _bh
    import safe_json as _sj
    ng = []
    try:
        d = policy if policy is not None else load()
    except Exception as e:                # noqa: BLE001
        return [f"通信の名簿を読めません: {str(e)[:120]}"]
    for h, c in d["hosts"].items():
        blocked = _bh.is_blocked("https://" + h + "/")
        if c["status"] == APPROVED and blocked:
            ng.append(f"{h}: 通してよいと書いてあるのに、"
                      "黒い名簿（blocked_hosts）が止めています")
        if c["status"] == BLOCKED and not blocked:
            ng.append(f"{h}: 通さないと書いてあるのに、"
                      "黒い名簿（blocked_hosts）に入っていません"
                      "／★最後の砦が効きません★")
    # ★巡回先の設定に、名簿で通していない先が生きていないか★
    #   ★名鑑もメーカー公式も両方みる★（2026-08-16・依頼215の指摘3）
    #   片方だけだと「監査は0件なのに、名簿に無い先へ実通信できる」形が残る。
    #   ★設定の形は名簿ごとに違う★（2026-08-16・依頼216の指摘1）
    #   directory-catalogs は `directories[].surfaces[].url` に実URLを持つ。
    #   前は `catalogs[].list_url` しか見ていなかったので、
    #   **実際に毎晩取りに行く先を1つも見ておらず、0件＝安全に見えていた**。
    for fname, purpose, top in (
            ("directory-catalogs.json", "claim_material", "directories"),
            ("maker-catalogs.json", "new_machine_discovery", "catalogs")):
        p = os.path.join(BASE, "assets", "data", fname)
        if not os.path.isfile(p):
            continue
        try:
            cats = _sj.read_json(p, expect=dict)
        except Exception as e:            # noqa: BLE001
            ng.append(f"{fname} を読めません: {str(e)[:100]}")
            continue
        got = cats.get(top)
        if not isinstance(got, dict):
            # ★形が変わったら「問題なし」にしない★（黙って見逃さない）
            ng.append(f"{fname}: {top} が見当たりません"
                      "／★形が変わっていないか確かめてください★")
            continue
        for cid, conf in got.items():
            if not isinstance(conf, dict):
                # ★形が違うものを黙って飛ばさない★（依頼217の指摘1）
                ng.append(f"{fname} の {cid}: 設定の形が違います"
                          "／★確かめられないので通しません★")
                continue
            # ★使うのをやめた先（OFF_TOS＝規約／OFF_REFUSED＝相手の拒否）は見ない★
            #   （2026-11-03・ちょんぼりすた）。巡回しないので通信の検査も要らない。
            if str(conf.get("status") or "").startswith("OFF_"):
                continue
            urls = [conf.get(k) for k in ("list_url", "base_url", "url")]
            sf = conf.get("surfaces")
            if sf is not None and not isinstance(sf, list):
                ng.append(f"{fname} の {cid}: surfaces が配列ではありません")
                continue
            for s in (sf or []):
                if not isinstance(s, dict):
                    ng.append(f"{fname} の {cid}: surfaces の要素の形が違います")
                    continue
                urls.append(s.get("url"))
            # ★同じホストでも道筋ごとに見る★（2026-08-16・依頼217の指摘1）
            #   ホストで束ねていたので、DMMの `/machines` が通った時点で
            #   **同じホストの `/makers/44` を見ずに飛ばして**いた
            #   （＝許可していない道筋が0件に見えていた・実測で確認）。
            seen = set()
            for u in [x for x in urls if x]:
                key = (_host_of(u), urllib.parse.urlsplit(str(u)).path or "/")
                if key in seen:
                    continue              # 同じホスト＋同じ道筋は1回だけ
                seen.add(key)
                # ★理由を問わず、通せない先が生きていたら知らせる★
                ok, why = allows(u, purpose, policy=d)
                if not ok:
                    ng.append(f"{fname} の {cid} へは通せません: "
                              f"{key[0]}{key[1]} / {why[:100]}")
    return ng


# ---------------------------------------------------------------- selftest

# ★規約を読み直す期限の何日前から知らせるか★（運営者が規約を読み直して日付を更新するための猶予）
DUE_WARN_DAYS = 45


def due_soon(d: dict, catalogs_text: str, today: str, days: int = DUE_WARN_DAYS) -> list:
    """★規約・投稿欄の確認期限が近い（または過ぎた）先★ → [(名前, 期限)]

    （2026-11-10・代役の指摘＝期限を過ぎると取得も監査53も止まり、新台・育成・配信がまとめて止まるのに、
    前もって知らせる見張りが無かった）。名簿の APPROVED の先と、名鑑の投稿欄の確認期限（_recheck_by）を見る。
    """
    import re as _re
    lim = (datetime.date.fromisoformat(today) + datetime.timedelta(days=days)).isoformat()
    out = []
    for h, c in sorted((d.get("hosts") or {}).items()):
        rb = str(c.get("recheck_by") or "")
        if c.get("status") == APPROVED and rb and rb <= lim:
            out.append((f"{h} の規約", rb))
    for rb in sorted(set(_re.findall(r'"_recheck_by":\s*"([^"]+)"', catalogs_text or ""))):
        if rb <= lim:
            out.append(("名鑑の投稿欄の確認", rb))
    return out


def selftest() -> int:
    results = []

    def t(name, cond):
        results.append((name, bool(cond)))
        print(("✅ " if cond else "❌ ") + name)

    d = load()
    t("★★通信の名簿を読める★★（欄がそろっている）", len(d["hosts"]) >= 3)
    ok, why = allows("https://p-town.dmm.com/machines/5049",
                     "machine_identity", "2026-08-16", d)
    t("★★確認済みの先は通る★★（DMMの機種ページ）", ok)
    ok, why = allows("https://www.p-world.co.jp/machine/database/10513",
                     "machine_identity", "2026-08-16", d)
    t("★★規約で禁止した先は通さない★★（P-WORLD）", not ok)
    ok, why = allows("https://1geki.jp/kaiseki/1", "", "2026-08-16", d)
    t("★★もう一方の禁止先も通さない★★（一撃）", not ok)
    ok, why = allows("https://shiranai.example/x", "", "2026-08-16", d)
    t("★★名簿に載っていない先は通さない★★"
      "（URLを足すだけで通信できたのが今回の原因）",
      not ok and "載っていません" in why)
    ok, why = allows("https://p-town.dmm.com/shops/1", "", "2026-08-16", d)
    t("★★同じサイトでも、許した道筋の外は通さない★★"
      "（新台の発見に許した先で、店舗情報を取りに行かない）", not ok)
    # ★★道筋は区切りのところで比べる★★（2026-08-17・Codex依頼228の指摘4）
    #   ★直す前はここが通っていた★＝文字の前方一致で見ていたので、
    #   `/machines` を許すと `/machines-secret` のような**別のディレクトリ**
    #   まで通った。名簿の道筋の意味が骨抜きになる。
    ok, why = allows("https://p-town.dmm.com/machines-secret/1",
                     "machine_identity", "2026-08-16", d)
    t("★★似た名前の別ディレクトリを通さない★★"
      "（/machines を許しても /machines-secret は別の場所）", not ok)
    ok, why = allows("https://p-town.dmm.com/machines", "machine_identity",
                     "2026-08-16", d)
    t("　（対照）道筋そのものは通る", ok)
    ok, why = allows("https://p-town.dmm.com/machines/5086",
                     "machine_identity", "2026-08-16", d)
    t("　（対照）その下のページも通る", ok)
    # ★★「..」で許した道筋の外へ出る形を通さない★★（2026-12-20・Codex review431 の2）
    _dots = [allows(u, "machine_identity", "2026-08-16", d)[0] for u in (
        "https://p-town.dmm.com/machines/../shops/1",
        "https://p-town.dmm.com/machines/%2e%2e/shops/1",
        "https://p-town.dmm.com/machines/./5086")]
    t("★★「.」「..」の段を含む道筋は通さない★★（/machines/../shops・%2e%2e の形も）",
      _dots == [False, False, False])
    _sp = [allows(u, "machine_identity", "2026-08-16", d)[0] for u in (
        "https://p-town.dmm.com/machines/.. ",
        "https://p-town.dmm.com/machines/%2e%2e ",
        " https://p-town.dmm.com/machines/5086")]
    t("★★前後に空白のあるURLは通さない★★（送る前に空白が削られ「..」が相手に届く・review432）",
      _sp == [False, False, False])
    t("　（部品）区切りで比べている",
      _under("/machines/5086", "/machines") and _under("/machines", "/machines")
      and not _under("/machines-secret/1", "/machines")
      and not _under("/machinesx", "/machines"))
    ok, why = allows("https://p-town.dmm.com/machines/1", "x_no_such",
                     "2026-08-16", d)
    t("★★許していない用途では通さない★★", not ok)
    ok, why = allows("https://p-town.dmm.com/machines/1", "", "2099-01-01", d)
    t("★★規約の確認期限を過ぎたら通さない★★（規約は書き換わる）",
      not ok and "期限" in why)

    def raises(fn, word=""):
        try:
            fn()
            return False
        except PolicyError as e:
            return (word in str(e)) if word else True

    import copy
    bad = copy.deepcopy(d)
    bad["hosts"]["p-town.dmm.com"].pop("why")
    t("　欄が足りなければ読まずに止める", raises(lambda: _check(bad)))
    bad2 = copy.deepcopy(d)
    bad2["hosts"]["p-town.dmm.com"]["recheck_by"] = ""
    t("★★通してよいと書くなら、確認の記録が要る★★"
      "（規約を確かめずに通さない）", raises(lambda: _check(bad2)))
    bad3 = copy.deepcopy(d)
    bad3["hosts"]["p-town.dmm.com"]["path_prefixes"] = []
    t("★★サイト丸ごとの許可はできない★★", raises(lambda: _check(bad3)))

    # ★★用途ごとの道筋（purpose_paths・2026-12-13）★★＝画像の置き場は、画像を取る用途にだけ開ける
    ok_img, _w = allows("https://www.slopachi-quest.com/wp-content/uploads/2023/10/a.png",
                        "reset_ev_image", "2026-12-13", d)
    t("★★画像の用途は、画像の置き場の道筋を通る★★", ok_img)
    ok_art, _w = allows("https://www.slopachi-quest.com/wp-content/uploads/2023/10/a.png",
                        "claim_material", "2026-12-13", d)
    t("★★記事を読む用途では、画像の置き場を通さない★★", not ok_art)
    ok_pg, _w = allows("https://www.slopachi-quest.com/article/tensura-tenjou/",
                       "reset_ev_image", "2026-12-13", d)
    t("★★画像の用途では、記事のページを通さない（その用途の道筋だけ）★★", not ok_pg)
    ok_ev, _w = allows("https://www.slopachi-quest.com/article/tensura-tenjou/",
                       "reset_ev", "2026-12-13", d)
    t("　（対照）記事の用途は今までどおり記事のページを通る", ok_ev)
    bad4 = copy.deepcopy(d)
    bad4["hosts"]["www.slopachi-quest.com"]["purpose_paths"] = {"reset_ev_image": ["/wp-content/uploads"],
                                                                "x_no_such": ["/wp-content/uploads"]}
    t("★purpose_paths の用途が purpose に無ければ読まずに止める★", raises(lambda: _check(bad4)))
    bad5 = copy.deepcopy(d)
    bad5["hosts"]["www.slopachi-quest.com"]["purpose_paths"] = {"reset_ev_image": ["/"]}
    t("★purpose_paths でもサイト丸ごとの許可はできない★", raises(lambda: _check(bad5)))
    bad6 = copy.deepcopy(d)
    bad6["hosts"]["www.slopachi-quest.com"]["purpose_paths"] = {"reset_ev_image": []}
    t("★purpose_paths の道筋が空なら読まずに止める★", raises(lambda: _check(bad6)))
    bad7 = copy.deepcopy(d)
    bad7["hosts"]["www.slopachi-quest.com"]["purpose_paths"] = None
    t("★purpose_paths が null なら読まずに止める（記事の道筋へ戻さない・review414 の5）★", raises(lambda: _check(bad7)))
    bad8 = copy.deepcopy(d)
    bad8["hosts"]["www.slopachi-quest.com"].pop("purpose_paths")
    t("★画像の用途があるのに purpose_paths が無ければ読まずに止める★", raises(lambda: _check(bad8)))
    ok9, _w = allows("https://www.slopachi-quest.com/article/tensura-tenjou/", "reset_ev_image", "2026-12-13", bad8)
    t("★検査していない名簿を直接渡されても、画像の用途は記事の道筋へ戻さない（review415 の4）★", not ok9)

    t("★★黒い名簿と食い違っていない★★（BLOCKED は必ず止まる）",
      not [x for x in disagreements(d) if "黒い名簿" in x])

    # ★★同じホストでも道筋ごとに見る★★（2026-08-16・依頼217の指摘1）
    #   ホストで束ねていたので、DMMの `/machines` が通った時点で
    #   **同じホストの `/makers/44` を見ずに飛ばして**いた（実測で再現）。
    import copy
    import json as _json
    import tempfile as _tf

    def _with(dirs):
        """試験用の巡回先の設定を、その場だけ差し替えて見る。"""
        import safe_json as _sj2
        real = _sj2.read_json
        fd, p = _tf.mkstemp(suffix=".json")
        os.close(fd)
        with open(p, "w", encoding="utf-8") as f:
            _json.dump({"schema_version": "x", "directories": dirs}, f,
                       ensure_ascii=False)

        def fake(path, **k):
            if path.endswith("directory-catalogs.json"):
                return real(p, **k)
            if path.endswith("maker-catalogs.json"):
                return {"catalogs": {}}
            return real(path, **k)
        _sj2.read_json = fake
        try:
            return disagreements(copy.deepcopy(d))
        finally:
            _sj2.read_json = real
            os.unlink(p)

    _same_host = {"x": {"status": "ACTIVE", "surfaces": [
        {"url": "https://p-town.dmm.com/machines/1"},
        {"url": "https://p-town.dmm.com/shops/1"}]}}
    t("★★同じホストでも、許していない道筋は見逃さない★★"
      "（ホストで束ねていたので0件に見えていた）",
      any("/shops/1" in x for x in _with(_same_host)))
    t("　surfaces の中の許した道筋は通る",
      not [x for x in _with({"x": {"status": "ACTIVE", "surfaces": [
          {"url": "https://p-town.dmm.com/machines/1"}]}}) if "shops" in x])
    t("★★設定の形が違ったら黙って飛ばさない★★（fail-closed）",
      bool(_with({"x": "これは辞書ではない"}))
      and bool(_with({"x": {"status": "ACTIVE", "surfaces": "配列ではない"}}))
      and bool(_with({"x": {"status": "ACTIVE", "surfaces": ["辞書ではない"]}})))
    t("　OFF_TOS の巡回先は見ない（もう使わないので）",
      not _with({"x": {"status": "OFF_TOS", "surfaces": [
          {"url": "https://www.p-world.co.jp/x"}]}}))
    t("　OFF_REFUSED（相手の拒否でやめた先）も見ない",
      not _with({"x": {"status": "OFF_REFUSED", "surfaces": [
          {"url": "https://chonborista.com/slot-list/"}]}}))
    t("　ACTIVE のまま許可していない先は今までどおり見つける",
      bool(_with({"x": {"status": "ACTIVE", "surfaces": [
          {"url": "https://chonborista.com/slot-list/"}]}})))
    t("★★規約の記録がGitに載っていること★★"
      "（載っていないと、根拠が他のPCから読めない）",
      all(os.path.isfile(os.path.join(BASE, c["evidence_ref"]))
          for c in d["hosts"].values() if c.get("evidence_ref")))

    _dd = {"hosts": {"a.example": {"status": APPROVED, "recheck_by": "2027-02-16"},
                     "b.example": {"status": APPROVED, "recheck_by": "2027-06-01"},
                     "c.example": {"status": "BLOCKED", "recheck_by": "2026-01-01"}}}
    t("★★規約の確認期限が45日以内に来る先を知らせる（止めた先は見ない・名鑑の投稿欄も見る）★★（代役の指摘）",
      due_soon(_dd, '{"_recheck_by": "2027-01-20"}', "2027-01-05")
      == [("a.example の規約", "2027-02-16"), ("名鑑の投稿欄の確認", "2027-01-20")]
      and due_soon(_dd, "", "2026-11-10") == [])

    ng = sum(1 for _, o in results if not o)
    print()
    print("%d/%d 合格" % (len(results) - ng, len(results)))
    return 1 if ng else 0


def _check(d: dict) -> dict:
    """load() の検査だけをその場で掛ける（試験用）。"""
    import json
    import tempfile
    fd, p = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        return load(p)
    finally:
        os.unlink(p)


def main() -> int:
    ap = argparse.ArgumentParser(description="自動で通信してよい先の名簿")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--url")
    ap.add_argument("--purpose", default="")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--due", action="store_true",
                    help="見張り番用：規約・投稿欄の確認期限が45日以内なら 1／読めなければ 2")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.selftest:
        return selftest()
    if a.due:
        try:
            d = load()
            cat = io.open(os.path.join(BASE, "assets", "data", "directory-catalogs.json"), encoding="utf-8").read()
        except Exception as e:                                   # noqa: BLE001
            print(f"🟠 通信の名簿を読めません（{type(e).__name__}）")
            return 2
        got = due_soon(d, cat, datetime.date.today().isoformat())
        if got:
            print("🟡 規約を読み直す期限が近い先があります（過ぎると新台・育成・配信が止まる）: "
                  + "・".join(f"{n}（{rb}）" for n, rb in got)
                  + "／運営者が規約を読み直し、automation-policy.json の recheck_by を更新する")
            return 1
        print("🟢 規約の確認期限：45日以内のものはありません")
        return 0
    if a.url:
        ok, why = allows(a.url, a.purpose)
        print(("通せます: " if ok else "★通しません★ ") + why)
        return 0 if ok else 1
    try:
        d = load()
    except PolicyError as e:
        print("★" + str(e) + "★")
        return 1
    ng = disagreements(d)
    for h, c in sorted(d["hosts"].items()):
        print("  %-9s %-22s 用途=%s 期限=%s"
              % (c["status"], h, ",".join(c["purpose"]) or "-",
                 c["recheck_by"] or "-"))
    if ng:
        print()
        print("★食い違い★")
        for x in ng:
            print("  -", x)
        return 1
    print()
    print("食い違いはありません")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
