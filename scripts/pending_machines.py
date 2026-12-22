# -*- coding: utf-8 -*-
"""pending_machines.py — 見つけたが、まだ記事にできていない新台の控え。

★何のためにあるか★
  新台を見つけても、材料がそろわず記事にできない日がある。そこで
  「見つけた事実」だけを覚えておき、翌日以降にやり直す。
  ★数値や記事は持たない★（持つと古い値が生き残る）。

★v2：主キーをURLから採番したIDへ変えた★（2026-08-16・台帳#376／Codex依頼212）
  規約でP-WORLDからDMMへ移したとき、**同じ機種のURLが変わりました**。
  URLを主キーにしていると、URLが変わった瞬間に
  「別の機種」として二重に入るか、控えが迷子になります。

  そこで**一度だけ採番したID（queue_id）を主キー**にし、URLは中身の
  ひとつに格下げしました。移行前のURLは `legacy_url` に履歴として残しますが、
  ★取りに行く先には使いません★（そもそも blocked_hosts が通信を止めます）。

★状態★
  READY             … 機種ページが分かっている（DMMの機種ID付き）
  AWAITING_DMM_ID   … 機種は分かっているが、DMMのカレンダーにまだ載っていない
                      （P-WORLD時代に見つけたもの。★消さずに毎晩見に行く★）

使い方:
    python scripts/pending_machines.py list
    python scripts/pending_machines.py --selftest
    python scripts/pending_machines.py migrate --apply   # v1 → v2
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "scripts"))

import safe_json as _sj                # noqa: E402

STORE = os.path.join(os.path.expanduser("~"), "Documents", "uchidokoro",
                     "add_machine_pending.json")
SCHEMA = "add-machine-pending/v2"
SCHEMA_V1 = "add-machine-pending/v1"

# ★これ以上待っても載らないなら、人に見てもらう★
GIVE_UP_DAYS = 60

# 状態（★増やすときはここだけを直す★）
READY = "READY"
AWAITING_DMM_ID = "AWAITING_DMM_ID"
STATES = (READY, AWAITING_DMM_ID)


class PendingError(RuntimeError):
    pass


def _today() -> str:
    return date.today().isoformat()


def _empty() -> dict:
    return {"schema": SCHEMA, "next_id": 1, "items": {}}


def load() -> dict:
    """待ち行列を読む。★壊れていたら止まる（黙って空にしない）★"""
    if not os.path.exists(STORE):
        return _empty()
    got = _sj.read_json(STORE, expect=dict)
    if got.get("schema") == SCHEMA_V1:
        raise PendingError(
            "待ち行列がまだ古い形（v1）です／"
            "★python scripts/pending_machines.py migrate --apply で移してください★")
    if got.get("schema") != SCHEMA:
        raise PendingError(f"待ち行列の形が違います: {got.get('schema')!r}")
    if not isinstance(got.get("items"), dict):
        raise PendingError("待ち行列の中身が壊れています")
    if not isinstance(got.get("next_id"), int) or got["next_id"] < 1:
        raise PendingError("待ち行列の採番が壊れています")
    for qid, it in got["items"].items():
        if not isinstance(it, dict):
            raise PendingError(f"待ち行列の項目が壊れています: {qid}")
        if it.get("queue_id") != qid:
            raise PendingError(f"待ち行列の鍵と中身が食い違います: {qid}")
        if it.get("state") not in STATES:
            raise PendingError(f"知らない状態です（{qid}）: {it.get('state')!r}")
    # ★外した機種の控え★（2026-11-10・無い古い形は空として読む）
    gu = got.get("gave_up", {})
    if not isinstance(gu, dict) or not all(
            isinstance(v, dict) and v.get("queue_id") == k and v.get("gave_up_at") for k, v in gu.items()):
        raise PendingError("外した機種の控え（gave_up）が壊れています")
    return got


def save(data: dict) -> None:
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    tmp = STORE + ".new"
    with open(tmp, "w", encoding="utf-8", newline=chr(10)) as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write(chr(10))
    os.replace(tmp, STORE)              # ★書き換え中に壊れないように★


def _next_qid(data: dict) -> str:
    """★一度だけ採番する★（使い回さない・空きを詰めない）"""
    n = int(data.get("next_id", 1))
    while ("q_%04d" % n) in data["items"]:
        n += 1                          # 念のため（採番が巻き戻っていた場合）
    data["next_id"] = n + 1
    return "q_%04d" % n


def find_by_machine_id(data: dict, source_machine_id: str) -> dict | None:
    """DMMの機種IDで探す（★同じ機種を二重に持たないため★）。"""
    mid = str(source_machine_id or "").strip()
    if not mid:
        return None
    for it in data["items"].values():
        if str(it.get("source_machine_id") or "") == mid:
            return it
    return None


def find_by_url(data: dict, url: str) -> dict | None:
    """★機種ページのURLで探す★（台帳#485）

    ★鍵ではなく identity_url を見る★＝待ち行列の鍵は採番したID（q_0001…）。
    ★空のURLは絶対に当てない★＝DMMのカレンダー待ちの機種は identity_url が
    空なので、空どうしが一致すると**別の機種の欄へ保存できてしまう**。
    ★末尾のスラッシュは落として比べる★（既存機種を引く枝と同じ物差し）。
    ★移行前のURL（legacy_url）は見ない★＝取りに行かない決まりと揃える。
    """
    want = str(url or "").rstrip("/")
    # ★★空のURLは絶対に当てない★★（ここ1か所で見る）
    #   DMMのカレンダー待ちの機種は identity_url が空なので、
    #   空どうしが一致すると**別の機種の欄へ保存できてしまう**。
    #   ★同じことを内側でも見ない★＝内側は外側に助けられて一度も効かず、
    #   壊しても試験が緑のままになる（2026-08-27・壊し方の道具が指摘）。
    if not want:
        return None
    for it in (data or {}).get("items", {}).values():
        if str((it or {}).get("identity_url") or "").rstrip("/") == want:
            return it
    return None


def find_by_core(data: dict, name: str):
    """★機種名の芯が完全一致するもの★（DMMにまだ載っていない控えとの結び付け用）

    ★前方一致や似ている判定はしない★（当サイトの鉄則）。
    完全一致で決まらないものは、二重に持ったまま人・2AIに見てもらう。
    取りこぼすより二重のほうが安全（取りこぼすと機種が消える）。
    """
    import claim_identity as _ci
    core = _ci.normalize_core(str(name or ""))
    if len(core) < 2:
        return []
    return [it for it in data["items"].values()
            if _ci.normalize_core(str(it.get("name") or "")) == core]


def folded_ids(it: dict) -> set:
    """★その行へ2AIがまとめた・移した古い番号とページ★（まとめた行の中に残っている分もたどる）"""
    out, stack = set(), [it]
    while stack:
        x = stack.pop()
        if not isinstance(x, dict):
            continue
        for ent in (x.get("merged_from") or []) + (x.get("moved_from") or []):
            if not isinstance(ent, dict):
                continue
            for k in ("source_machine_id", "identity_url"):
                v = str(ent.get(k) or "").rstrip("/")
                if v:
                    out.add(v)
            stack.append(ent.get("row"))
    return out


def find_folded(data: dict, source_machine_id: str = "", url: str = "") -> dict | None:
    """★古い番号（またはページ）が、2AIの判断でどの行へまとめられた・移されたか★（無ければ None）"""
    want = {v for v in (str(source_machine_id or "").strip(), str(url or "").rstrip("/")) if v}
    if not want:                        # 番号もページも無ければ探さない
        return None
    # ★外した機種の控え（gave_up）へ移った行の履歴も見る★（Codex review305＝まとめた先を GONE で外すと、
    #   古い番号がカレンダーに残っているだけで新しい行として入れ直されていた）
    for it in list((data.get("items") or {}).values()) + list((data.get("gave_up") or {}).values()):
        if isinstance(it, dict) and want & folded_ids(it):
            return it
    return None


def add(data: dict, name: str, url: str, maker: str, release: str,
        reason: str = "", extra: dict | None = None,
        source_machine_id: str = "", identity_source: str = "",
        state: str = READY) -> dict:
    """待ち行列に入れる（既にあれば試した回数と理由を更新する）。

    ★同じ機種かどうかは「DMMの機種ID」で見る★（2026-08-16）
      URLは変わりうるが、機種IDは機種ごとに1つ。
      機種IDが分からないとき（移行前の控え）はURLで探す。

    ★extra＝あとで引き直せない手掛かり★（2026-08-13・台帳#335）
      カレンダーから消えると待ち行列だけでは二度と分からなくなるもの。
      ★空では上書きしない／違う値でも上書きしない★（食い違いは残す）。
    """
    # ★名前が無くても覚える★（2026-07-31・Codex17回目）
    #   ページを読めなかったURLは名前が取れない。そこで拒否すると、
    #   **そのURLは既知になったまま二度と出てこない**＝機種が消える。
    if state not in STATES:
        raise PendingError(f"知らない状態です: {state!r}")
    if state == READY and not url:
        raise PendingError("機種ページのURLは必ず要ります")
    if state == AWAITING_DMM_ID and not str(name or "").strip():
        raise PendingError("機種ページが無いときは、せめて名前が要ります")
    it = find_by_machine_id(data, source_machine_id)
    if it is None and url:
        it = next((x for x in data["items"].values()
                   if str(x.get("identity_url") or "") == url), None)
    if it is None:
        # ★★2AIがほかの行へまとめた・移した古い番号は、新しい行として入れ直さない★★（2026-11-15・Codex review304）＝
        #   古い番号がカレンダーに残っていると、毎晩また2行になって同じ問いが出続ける。
        #   ★まとめた先の行は書き換えない★（古い番号の名前・日付を新しい番号の行へ混ぜない）＝
        #   待ち行列に入らない写しを返す（呼ぶ側の note_calendar もその写しにだけ書く）。
        folded = find_folded(data, source_machine_id, url)
        if folded is not None:
            return {"queue_id": folded["queue_id"], "name": name, "identity_url": url,
                    "source_machine_id": str(source_machine_id or ""), "folded_into": folded["queue_id"]}
    if it:
        it["tries"] = int(it.get("tries", 0)) + 1
        # ★見つけ直しでは「最後に試した日」を進めない★（2026-11-25・Codexの3回目の指摘＝毎晩の巡回で見つけ直すと
        #   前の晩に着手できなかった機種と着手した機種が同じ日付にそろい、着手できなかった機種が先頭から外れた）。
        #   試した日を書くのは記事づくりに着手した mark_tried だけ
        it["last_reason"] = reason[:300]
        # ★名前や登場年月が変わることがある（公式の書き換え）★
        # ★★空の値では上書きしない★★（2026-10-02・Codex review201）＝
        #   機種ページを読めなかった晩は名前以外が空で来るので、
        #   覚えていた導入日とメーカーが消え、導入3日前の🔴が出なくなっていた。
        if str(name or "").strip():
            it["name"] = name
        if str(maker or "").strip():
            it["maker"] = maker
        if str(release or "").strip():
            it["release"] = release
            # ★導入日を最後に受け取った日★（2026-11-10・代役の指摘＝カレンダーから消えた機種の古い日付で🔴を出さない）
            it["release_seen"] = _today()
            # ★導入日が来た＝もう未定ではない★（2026-10-02・Codex review202）
            #   巡回で日付が分かっても印が残ると、記事づくりまで進めなかった晩、
            #   番兵がその機種を「未定」として黙って🔴を出さなかった。
            it.pop("release_tbd", None)
            # ★★日の欄も新しい導入日にそろえる★★（2026-10-02・Codex review203）
            #   release_of() は日の欄を優先するので、古い日が残ると
            #   早まった・延びた導入日が番兵に届かない。
            _r = str(release).strip()
            if len(_r) >= 10:
                it["release_day"] = _r[:10]
            elif not str(it.get("release_day") or "").startswith(_r[:7]):
                it.pop("release_day", None)
        if url:
            it["identity_url"] = url
        if source_machine_id:
            it["source_machine_id"] = str(source_machine_id)
        if identity_source:
            it["identity_source"] = identity_source
        # ★状態は勝手に進めない★（2026-08-16・依頼214の指摘3）
        #   以前はここで「機種ページのURLが来た＝待ちが解けた」として
        #   READY へ戻していた。しかし巡回は**確かめられなかった機種も**
        #   控えへ入れ直すので、確かめていないものが READY になり、
        #   その晩の記事づくりの列に入っていた。
        #   ★待ちを解くのは、機種ページを確かめられた時だけ★
        #   （dmm_discover.rebind_waiting が check_one の合格を見て決める）
        for k, v in (extra or {}).items():
            if not v:
                continue                  # ★空では上書きしない★
            old = it.get(k)
            if old and old != v:
                # ★一度覚えたものは変えない★（2026-08-13・依頼170のP1）
                #   ここを上書きにすると、翌日のカレンダーが違う表示名を
                #   返しただけで**公開直前の照合がその値に合わせて緩む**。
                it.setdefault(k + "_conflict", []).append(v)
                it[k + "_conflict"] = sorted(set(it[k + "_conflict"]))[:5]
                continue
            it[k] = v
        return it
    qid = _next_qid(data)
    data["items"][qid] = {
        "queue_id": qid, "state": state,
        "name": name, "identity_url": url, "maker": maker, "release": release,
        "identity_source": identity_source or ("dmm" if url else ""),
        "source_machine_id": str(source_machine_id or ""),
        "first_seen": _today(), "last_try": _today(), "tries": 1,
        **({"release_seen": _today()} if str(release or "").strip() else {}),
        "last_reason": reason[:300],
        **{k: v for k, v in (extra or {}).items() if v}}
    return data["items"][qid]


def note_calendar(item, day: str) -> bool:
    """★DMMの導入カレンダーで見た日付と、見た日を専用の欄に残す★（2026-11-11・Codexの指摘＝実害）

    release_seen は機種ページから取った日付でも更新されるので、「カレンダーで見た」根拠にならない。
    機種ページが「未定」のときに使ってよいのは calendar_day（日まで）・calendar_seen（見た日）だけ。
    """
    import re as _rec
    d = str(day or "")
    if not isinstance(item, dict) or not _rec.fullmatch(r"20\d\d-\d\d-\d\d", d):
        return False
    item["calendar_day"] = d
    item["calendar_seen"] = _today()
    return True


def note_page_release(item, undecided: bool) -> None:
    """★DMMの機種ページそのものが導入日を「未定」と書いているか★を専用の欄（page_undecided）に残す（2026-12-20・Codex review420）

    release_tbd は毎晩の発見（add）がカレンダーの日付で外し、記事づくりが付け直す＝その晩の順番しだいで外れたまま残る。
    また、2AIが正しいと決めたカレンダーの日付で記事を作ると release_tbd は外れる（記事づくりには使える日付があるため）。
    ★番兵が見るのはこちら★＝機種ページで日付を確かめられた時だけ外す（取れなかった晩は触らない＝呼ぶ側が呼ばない）。
    """
    if not isinstance(item, dict):
        return
    if undecided:
        item["page_undecided"] = True
        item.pop("page_release", None)     # ★機種ページが「未定」になった＝前に確かめた日付はもう使わない★
    else:
        item.pop("page_undecided", None)


def set_page_release_date(item, release: str) -> None:
    """★待ち行列の導入日を、機種ページで確かめた日付にする★（年月は release・日まであれば release_day）（Codex review422）"""
    r = str(release or "").strip()
    if not isinstance(item, dict) or not r:
        return
    item["release"] = r[:7]
    if len(r) >= 10:
        item["release_day"] = r[:10]
    else:
        item.pop("release_day", None)
    item["release_seen"] = _today()
    note_page_date(item, r)


def note_page_date(item, release: str) -> None:
    """★機種ページで確かめた導入日を専用の欄（page_release）に残す★（Codex review423）

    毎晩の発見（add）はカレンダーの日付で release・release_day を書き直すので、機種ページが取れなかった晩に
    延期前の古い日付へ戻る。番兵はこの欄があれば、こちらを導入日として読む（release_of と同じ月なら日まで使う）。
    """
    r = str(release or "").strip()
    if isinstance(item, dict) and r:
        item["page_release"] = r[:10]


def alert_release(item: dict) -> str:
    """★番兵が導入日として読む日付★（Codex review423）

    機種ページで確かめた日付（page_release）があればそれ。release_of が同じ月を日まで言っていれば日まで使う
    （機種ページが月までのときはカレンダーの日を使う決まり）。無ければ release_of。
    """
    rel = release_of(item)
    pr = str(item.get("page_release") or "").strip()
    if not pr:
        return rel
    if len(pr) >= 10:
        return pr
    # ★機種ページが月までなら、同じ月を日まで言っている方を使う★（待ち行列の日→カレンダーの日の順・Codex review424＝
    #   記事づくりが release_day を外したあと、月の1日として早すぎる🔴が出た）
    for c in (rel, str(item.get("calendar_day") or "").strip()):
        if len(c) == 10 and c.startswith(pr):
            return c
    return pr


def migrate_page_undecided(data: dict) -> list:
    """★「未定」の印（page_undecided）を作る前からある行に、印を付ける★（2026-12-20・Codex review421・一度だけ流す）

    付けるのは release_tbd の行と、最後の理由が機種ページの「未定」だった行だけ（機種ページを取れた晩に外れる）。
    付けた行の queue_id を返す。
    """
    import dmm_machine as _dmg
    out = []
    for qid, it in (data.get("items") or {}).items():
        if not isinstance(it, dict) or "page_undecided" in it:
            continue
        if it.get("release_tbd") or _dmg.RELEASE_UNDECIDED_MARK in str(it.get("last_reason") or ""):
            it["page_undecided"] = True
            out.append(qid)
    return out


def fetch_url(item: dict) -> str:
    """★取りに行ってよいURL★（移行前のURLは絶対に返さない）

    `legacy_url` は履歴として残すが、再取得には使わない。
    （そもそも blocked_hosts.py が通信を止めるが、
      **そこへ持って行かない**のがここの役目）
    """
    return str((item or {}).get("identity_url") or "")


def done(data: dict, queue_id: str) -> bool:
    """記事にできたので外す。"""
    return data["items"].pop(str(queue_id or ""), None) is not None


def waited_days(item: dict, today: str = "") -> int:
    """見つけてから何日たったか。"""
    try:
        a = datetime.fromisoformat(item.get("first_seen") or "")
        b = datetime.fromisoformat(today or _today())
    except ValueError:
        return 0
    return (b - a).days


def release_of(item: dict) -> str:
    """★待ち行列の導入日★（2026-10-02）

    日まで分かっていれば release_day、無ければ年月の release。
    （release は待ち行列の決まりで年月までにしてあるので、
      日は別の欄に持つ＝今までの読み手を変えない）
    """
    return str(item.get("release_day") or item.get("release") or "").strip()


def release_last_day(item: dict) -> str:
    """導入日のいちばん遅い可能性（日ならその日・月ならその月末・分からなければ空）。

    ★DMMが「未定」と書いている印があれば空★（Codex review200）＝
    未定になる前の古い日付が欄に残っていても、それで数えない。
    """
    if item.get("release_tbd"):
        return ""
    r = release_of(item)
    try:
        if len(r) == 10:
            return date.fromisoformat(r).isoformat()
        if len(r) == 7:
            return month_end(r)
    except (ValueError, TypeError):
        return ""
    return ""


def would_give_up(it: dict, today: str = "") -> bool:
    """★確かめた日を除いて、打ち切りの条件を満たすか★（取り直す候補を選ぶため）"""
    today = today or _today()
    if it.get("state") != READY:
        return False
    if waited_days(it, today) < GIVE_UP_DAYS:
        return False
    if int(it.get("runs", 0)) < 1:
        return False
    last = release_last_day(it)
    if not last:
        return False
    try:
        return (date.fromisoformat(today[:10])
                - date.fromisoformat(last)).days >= GIVE_UP_DAYS
    except ValueError:
        return False


def give_up(data: dict, today: str = "") -> list:
    """★導入日から GIVE_UP_DAYS 日たっても記事にできないものを外して返す★

    ★★数える起点は導入日★★（2026-10-02・運営者の判断）
      直す前は「見つけた日」から数えていたので、8月に見つけた11月導入の
      機種が導入前に打ち切られるところだった（SAO・聖闘士星矢）。
      導入前は出典に情報が無いのが当たり前なので、日数だけで切らない。
      ★導入日が分からない（未定・読めない）ものは打ち切らない★。
      外したものは呼ぶ側がその晩のログに残す（台帳は2026-10-01に廃止）。

    ★一度も記事づくりを試していないものは打ち切らない★（Codex21回目）
      待ち行列の先頭が詰まっていると後ろは一度も試されない。
      試してもいないものを日数だけで捨てると、機種が黙って消える。
    """
    today = today or _today()
    out = []
    for qid, it in list(data["items"].items()):
        if it.get("state") != READY:
            # ★DMMに載るのを待っている控えは打ち切らない★
            #   （2026-08-16・依頼213の指摘4）
            #   8月に見つけた11月導入の機種は、載るのを待っているだけで
            #   60日たつ。ここで区別しないと、**待たせるために作った控えを
            #   待ち終わる前に捨てる**（聖闘士星矢がまさにその形）。
            #   期限を過ぎた分は calendar_missing_due() が台帳へ知らせ、
            #   ★控えは残したまま★載るのを待ち続ける。
            continue
        if waited_days(it, today) < GIVE_UP_DAYS:
            continue
        if int(it.get("runs", 0)) < 1:
            continue                      # ★まだ一度も試していない★
        # ★★導入日をその日にDMMで確かめたものだけ打ち切る★★
        #   （2026-10-02・Codex review201/202）＝古い日付のまま外すと、
        #   確かめたあとに延期・未定になった機種が消える。
        #   呼ぶ側（add_machine_run）は、would_give_up の候補を先に取り直してから呼ぶ。
        if str(it.get("release_checked") or "")[:10] != today[:10]:
            continue
        last = release_last_day(it)
        if not last:
            continue                      # ★導入日が分からないものは打ち切らない★
        try:
            gone = (date.fromisoformat(today[:10])
                    - date.fromisoformat(last)).days
        except ValueError:
            continue
        if gone < GIVE_UP_DAYS:
            continue                      # ★導入日から GIVE_UP_DAYS 日たっていない★
        it = data["items"].pop(qid)
        # ★★外した機種は捨てずに控える★★（2026-11-10・運営者「更新されないページ他にもないの？」）＝
        #   直す前は外したら二度と拾わず（新台を見つける側は今月から3か月先しか見ない）、
        #   あとから解析が出ても記事にならなかった。REVIVE_DAYS ごとに revive() が待ち行列へ戻す。
        data.setdefault("gave_up", {})[qid] = dict(it, gave_up_at=today[:10])
        out.append(it)
    return out


REVIVE_DAYS = 30          # 外した機種を、もう一度試すまでの日数
REVIVE_LIMIT_DAYS = 365   # 導入日からこの日数を過ぎたら、もう試さない（控えは残す）


def revive(data: dict, today: str = "") -> list:
    """★外した機種を、REVIVE_DAYS 日ごとに1回だけ待ち行列へ戻す★（2026-11-10）

    戻すときは試した回数を0にする（give_up は「一度も試していないものは外さない」ので、
    その晩に1回試してから、まだ記事にできなければ次の give_up でまた控えに戻る＝30日に1回だけ試す）。
    ★導入日から REVIVE_LIMIT_DAYS 日を過ぎたものは戻さない★（控えには残す）。
    ★同じ機種が待ち行列にもう在れば戻さない★（新台を見つける側が拾い直した場合）。
    戻した項目の一覧を返す（呼ぶ側がその晩のログに残す）。
    """
    today = today or _today()
    out = []
    for qid, it in list((data.get("gave_up") or {}).items()):
        try:
            since = (date.fromisoformat(today[:10]) - date.fromisoformat(str(it.get("gave_up_at"))[:10])).days
        except ValueError:
            continue
        if since < REVIVE_DAYS:
            continue
        last = release_last_day(it)
        try:
            age = (date.fromisoformat(today[:10]) - date.fromisoformat(last)).days if last else None
        except ValueError:
            age = None
        # ★ページが消えて外した控えは、導入日が分からなくても外した日から数えて試し直す★（Codexの指摘＝
        #   未定のまま外すと二度と戻らず、ページが戻っても記事にならなかった）
        if age is None and it.get("gone_reason"):
            age = since
        if age is None or age > REVIVE_LIMIT_DAYS:
            continue
        _same = data["items"].get(qid) or (it.get("source_machine_id")
                                           and find_by_machine_id(data, str(it["source_machine_id"])))
        if _same:
            # ★捨てる前に、2AIがまとめた・移した古い番号の履歴を待ち行列の行へ引き継ぐ★（Codex review306＝
            #   履歴ごと消えると、古い番号がまた新しい行として入れ直された）
            for _k in ("merged_from", "moved_from"):
                if it.get(_k):
                    _same.setdefault(_k, []).extend(json.loads(json.dumps(it[_k], ensure_ascii=False)))
            data["gave_up"].pop(qid)
            continue
        back = {k: v for k, v in data["gave_up"].pop(qid).items()
                if k not in ("gave_up_at", "gone_reason", "gone_by", "gone_why", "page_gone")}
        back["runs"] = 0
        # ★止まった回数も0から数え直す★（2026-11-10）＝朝の点検（check_stuck）は戻した機種も
        #   「同じ理由で続けて止まる」で知らせるので、外す前の回数が残ると戻した翌朝に必ず鳴る
        back["tries"] = 0
        back["blocker_streak"] = 0
        back["revived_at"] = today[:10]
        data["items"][qid] = back
        out.append(back)
    return out


NIGHT_ROLLOVER_HOUR = 12   # task_guard.NIGHT_ROLLOVER_HOUR と同じ（★取り込まない＝材料の契約の依存を増やさない★）


def _night(now=None) -> str:
    """いまの「晩」の名前（task_guard._night_id と同じ決まり＝昼12時で切り替わる）。
    ★暦日で数えない★＝23:30に始まる夜のタスクは0時をまたぐので、暦日だと「続けて」が途切れる"""
    from datetime import timedelta
    now = now or datetime.now()
    if now.hour < NIGHT_ROLLOVER_HOUR:
        now = now - timedelta(days=1)
    return now.strftime("%Y-%m-%d")


def note_page_gone(it: dict, night: str = "") -> None:
    """★DMMの機種ページが404だった晩を数える★（同じ晩に何度呼んでも1晩と数える）

    （2026-11-14）DMMが機種IDを振り直すと古い機種ページは404になり、新しいIDはカレンダーから
    別の控えとして入る（Lアサルトリリィ＝5118→5147）。古い控えは導入日が「未定」のままなので
    導入日から60日の打ち切りに届かず、毎晩5分ずつ試して失敗し続けた。
    ★これは観測だけ★＝外す・まとめるは2AIが決める（2026-11-15・same_machine_questions）。
    続けて何晩無いかは、2AIへの問いに添える材料。
    ★数えるのは「続けて」404だった晩だけ★（Codexの指摘）＝前の404が前の晩でなければ1から数え直す
    （503など別の失敗の晩・タスクが動かなかった晩をはさんだら続いていない）。
    """
    night = (night or _night())[:10]
    g = dict(it.get("page_gone") or {})
    if g.get("last") == night:
        return
    try:
        cont = bool(g.get("last")) and (date.fromisoformat(night) - date.fromisoformat(str(g["last"])[:10])).days == 1
    except ValueError:
        cont = False
    it["page_gone"] = {"first": g.get("first") if cont else night, "last": night,
                       "nights": (int(g.get("nights", 0) or 0) + 1) if cont else 1}


def clear_page_gone(it: dict) -> None:
    """機種ページが読めたら、404の数をやめる（★1晩でも読めれば数え直し★）。"""
    it.pop("page_gone", None)


def page_gone_tonight(it: dict, night: str = "") -> bool:
    """★今晩、DMMの機種ページが無かった（404）か★（2026-11-15）"""
    return str((it.get("page_gone") or {}).get("last") or "") == (night or _night())[:10]


# ★★同じ機種かどうか・消えたかどうかは2AIが決める★★（2026-11-15・運営者）
#   ＞ 変わる可変のものは基準にするのやめるのはどう？
#   ＞ 単純に機種名でDMMで2AIなんだからわかるくない？
#   DMMの機種IDは変わる（Lアサルトリリィ 5118→5147）。IDで見分けると、振り直された機種が
#   別の行として入り、古い行は毎晩404で空回りした。直す前は「3晩続けて404なら外す」と
#   機械が数えて決めていたが、それをやめて2AIに聞く。
#   ★機械がするのは候補を挙げることだけ★＝名前の芯が同じ2行／今晩ページが無かった行。
#   名前が同じでも別機種（L版と無印・パチンコ版）はあるので、★名前で機械が「同じ」と決めない★。
#   決まるまでは2行のまま残す（取りこぼすより二重のほうが安全＝find_by_core と同じ）。
#   答えを書くのは scripts/pending_same.py（判断者の組と理由が要る）。
SAME_TOOL = "python scripts/pending_same.py --apply <決定ファイル>"


def judged_different(a: dict, b: dict) -> bool:
    """★2AIが「別の機種」と決めた組か★＝決めたときと同じページの組のときだけ効く
    （どちらかのページが変われば、もう一度聞く）"""
    rec = (a.get("not_same") or {}).get(str(b.get("queue_id") or ""))
    return (isinstance(rec, dict)
            and rec.get("self_url") == str(a.get("identity_url") or "")
            and rec.get("other_url") == str(b.get("identity_url") or ""))


def _row_text(it: dict, night: str) -> str:
    gone = (f"（★今晩ページが無い＝404・続けて{(it.get('page_gone') or {}).get('nights', 1)}晩★）"
            if page_gone_tonight(it, night) else "")
    return (f"  {it.get('queue_id')}「{it.get('name') or '（名前なし）'}」 "
            f"{it.get('identity_url') or '（機種ページ未定）'}{gone}"
            f"／導入 {release_of(it) or '不明'}／メーカー {it.get('maker') or '不明'}"
            f"／見つけた日 {it.get('first_seen') or '不明'}")


def same_machine_questions(data: dict, night: str = "") -> list:
    """★待ち行列の中で「同じ機種かもしれない行」と「ページが消えた行」を2AIへの問いにする★

    返すのは {"kind", "ids", "text"} の並び。kind＝pending_same（名前の芯が同じ2行）／
    pending_gone（今晩404で、組になる行が無い）。
    """
    import claim_identity as _ci
    night = (night or _night())[:10]
    rows = sorted((it for it in (data.get("items") or {}).values() if isinstance(it, dict)),
                  key=lambda x: str(x.get("queue_id") or ""))
    groups = {}
    for it in rows:
        core = _ci.normalize_core(str(it.get("name") or ""))
        if len(core) >= 2:
            groups.setdefault(core, []).append(it)
    out, asked = [], set()
    for core in sorted(groups):
        g = groups[core]
        for i in range(len(g)):
            for j in range(i + 1, len(g)):
                a, b = g[i], g[j]
                if judged_different(a, b):     # ★両方の行に同じ記録を書くので片側で見る★
                    continue
                qa, qb = str(a.get("queue_id")), str(b.get("queue_id"))
                asked |= {qa, qb}
                out.append({"kind": "pending_same", "ids": [qa, qb], "text": (
                    "待ち行列に、名前の芯が同じ行が2つあります。DMMの機種ページを開いて、同じ機種かを2AIで決めてください"
                    "（DMMは機種の番号を振り直すことがある）。\n" + _row_text(a, night) + "\n" + _row_text(b, night)
                    + "\n同じ機種なら1行にまとめる（★ページが在る方を keep に★）: " + SAME_TOOL
                    + '\n  {"decision": "SAME", "keep": "<残す行>", "drop": "<まとめて消す行>", "by": ["claude", "codex"], "why": "<15字以上>"}'
                    + "\n別の機種なら: " + SAME_TOOL
                    + f'\n  {{"decision": "DIFFERENT", "ids": ["{qa}", "{qb}"], "by": ["claude", "codex"], "why": "<15字以上>"}}')})
    for it in rows:
        q = str(it.get("queue_id") or "")
        if q in asked or not page_gone_tonight(it, night):
            continue
        out.append({"kind": "pending_gone", "ids": [q], "text": (
            "DMMの機種ページが無くなっています（404）。DMMの導入カレンダーとDMMの検索で機種名から探し、"
            "新しい番号のページがあるか・機種そのものが消えたかを2AIで決めてください。\n" + _row_text(it, night)
            + "\n新しいページが見つかったら: " + SAME_TOOL
            + f'\n  {{"decision": "MOVE", "id": "{q}", "url": "https://p-town.dmm.com/machines/<番号>", "by": ["claude", "codex"], "why": "<15字以上>"}}'
            + "\n機種が消えた（どこにも無い）なら、待ち行列から外す（外した機種の控えに残り、30日ごとに試し直す）: " + SAME_TOOL
            + f'\n  {{"decision": "GONE", "id": "{q}", "by": ["claude", "codex"], "why": "<15字以上>"}}')})
    return out


def merge_same(data: dict, keep: str, drop: str, by=None, why: str = "", today: str = "") -> dict:
    """★2AIが同じ機種と決めた2行を1行にまとめる★（keep を残し、drop を消す）

    drop にしかない手がかり（日まで分かった導入日・メーカー）は keep へ写す。見つけた日は早いほう。
    ★drop の中身はまるごと merged_from[].row に残す★（あとで経緯を追えるように）。
    カレンダーで見た日付（calendar_day）は写さない＝その番号のカレンダーの記録なので。
    """
    today = (today or _today())[:10]
    items = data.get("items") or {}
    k, d = items.get(str(keep or "")), items.get(str(drop or ""))
    if not isinstance(k, dict) or not isinstance(d, dict) or str(keep) == str(drop):
        raise PendingError(f"まとめる2行が待ち行列にありません: {keep!r} {drop!r}")
    if not k.get("release_day") and d.get("release_day") and (
            not k.get("release") or str(d["release_day"])[:7] == str(k.get("release"))[:7]):
        k["release_day"] = d["release_day"]
        if not k.get("release"):
            k["release"] = str(d["release_day"])[:7]
    if not str(k.get("maker") or "").strip() and str(d.get("maker") or "").strip():
        k["maker"] = d["maker"]
    if d.get("first_seen") and (not k.get("first_seen") or str(d["first_seen"]) < str(k["first_seen"])):
        k["first_seen"] = d["first_seen"]
    # ★消す行は中身まるごと row に残す★（Codex review304＝型式名・メーカーの食い違いの記録・
    #   その行が持っていたまとめた・移した履歴まで消えていた）
    k.setdefault("merged_from", []).append({
        "queue_id": str(drop), "name": d.get("name", ""), "identity_url": d.get("identity_url", ""),
        "source_machine_id": d.get("source_machine_id", ""), "merged_at": today,
        "by": list(by or []), "why": str(why or ""), "row": json.loads(json.dumps(d, ensure_ascii=False))})
    for other in items.values():               # ★消す行を名指しした「別の機種」の記録も片づける★
        if isinstance(other, dict):
            (other.get("not_same") or {}).pop(str(drop), None)
    del items[str(drop)]
    return k


def mark_not_same(data: dict, a: str, b: str, by=None, why: str = "", today: str = "") -> None:
    """★2AIが別の機種と決めた組を両方の行に残す★（同じページの組のあいだは、もう聞かない）"""
    today = (today or _today())[:10]
    items = data.get("items") or {}
    ra, rb = items.get(str(a or "")), items.get(str(b or ""))
    if not isinstance(ra, dict) or not isinstance(rb, dict) or str(a) == str(b):
        raise PendingError(f"別の機種と決める2行が待ち行列にありません: {a!r} {b!r}")
    for x, y in ((ra, rb), (rb, ra)):
        x.setdefault("not_same", {})[str(y["queue_id"])] = {
            "self_url": str(x.get("identity_url") or ""), "other_url": str(y.get("identity_url") or ""),
            "at": today, "by": list(by or []), "why": str(why or "")}


def move_page(data: dict, queue_id: str, url: str, machine_id: str, by=None, why: str = "",
              today: str = "") -> dict:
    """★2AIが見つけた新しい機種ページへ、その行を移す★（番号を振り直された機種）

    ★古いページは moved_from に残す★。ページが無い印は外す（翌晩、新しいページで確かめ直す）。
    """
    today = (today or _today())[:10]
    it = (data.get("items") or {}).get(str(queue_id or ""))
    if not isinstance(it, dict):
        raise PendingError(f"移す行が待ち行列にありません: {queue_id!r}")
    # ★古い番号のカレンダーで見た日付は、履歴へ移して行から外す★（Codex review304＝新しい番号の機種ページが
    #   「未定」のとき、古い番号で見た日付が新しい番号の日付として使われていた）。新しい番号のカレンダーで見直す
    it.setdefault("moved_from", []).append({
        "identity_url": it.get("identity_url", ""), "source_machine_id": it.get("source_machine_id", ""),
        "calendar_day": it.pop("calendar_day", ""), "calendar_seen": it.pop("calendar_seen", ""),
        "moved_at": today, "by": list(by or []), "why": str(why or "")})
    # ★「未定」の印は外さない★（Codex review421＝外すと、古い番号の導入日 release_day で番兵が🔴を出した）。
    #   新しい番号の機種ページを取れた晩に、発見・記事づくりが付け直す（取れるまでは「未定」の機種として黙る）
    it["identity_url"] = str(url)
    it["source_machine_id"] = str(machine_id)
    it["state"] = READY
    clear_page_gone(it)
    return it


def retire_gone(data: dict, queue_id: str, today: str = "", by=None, why: str = "") -> dict | None:
    """★機種ページが消えた控えを、待ち行列から外して控え（gave_up）へ移す★（消さない）

    revive() が REVIVE_DAYS ごとに1回だけ戻して試し直す（ページが戻っていれば続けられる）。
    外した項目を返す（無ければ None）。
    """
    today = (today or _today())[:10]
    it = data["items"].pop(str(queue_id or ""), None)
    if it is None:
        return None
    data.setdefault("gave_up", {})[str(queue_id)] = dict(it, gave_up_at=today, gone_reason="DMM_PAGE_GONE",
                                                         gone_by=list(by or []), gone_why=str(why or ""))
    return it


def calendar_fresh(day: str, seen: str, today: str, days: int = 2) -> bool:
    """★カレンダーで見た日付 day が、今もカレンダーに載っているとみてよいか★（夜の処理と番兵の1か所・代役 review447・448）

    見た日（seen）が days 日以内なら True。★夜の発見は過ぎた月のカレンダーを読まない★ので、過ぎた月の日付は、
    その月の終わりから1日以内（最後の晩か、その前の晩）まで載っていたら「消えていない」とみる（月が替わっただけで、確かめた日付を捨てない）。
    ★効くのは翌月のあいだだけ★（代役 review449＝期限が無く、月末に消えた日付への CONFIRM が何か月も効いた）。
    """
    try:
        t, sn = date.fromisoformat(str(today)[:10]), date.fromisoformat(str(seen)[:10])
        date.fromisoformat(str(day)[:10])
    except ValueError:
        return False
    if 0 <= (t - sn).days <= days:
        return True
    d, s_ = str(day)[:7], str(seen)[:7]
    _y, _m = int(d[:4]), int(d[5:7])
    _next = "%04d-%02d" % ((_y + 1, 1) if _m == 12 else (_y, _m + 1))
    if str(today)[:7] == _next and s_ == d and sn <= t:
        return 0 <= (date.fromisoformat(month_end(d)) - sn).days <= 1
    return False


def month_end(ym: str) -> str:
    """その月の最終日（★導入日が月までしか分からないときの期限★）。"""
    y, m = int(str(ym)[:4]), int(str(ym)[5:7])
    y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
    return (date(y2, m2, 1) - __import__("datetime").timedelta(days=1)) \
        .isoformat()


def calendar_missing_due(data: dict, today: str = "") -> list:
    """★DMMに載らないまま導入日を過ぎた控え★（台帳へ一度だけ知らせる）

    （2026-08-16・依頼213／Codexの助言）
    ★控えは消さない★＝知らせたあとも載るのを待ち続ける
    （あとから載れば自動の経路へ戻せる）。
    日まで分かっていればその日、月までなら月末を期限とする。
    """
    today = today or _today()
    out = []
    for it in data["items"].values():
        if it.get("state") != AWAITING_DMM_ID:
            continue
        if it.get("calendar_missing_reported_at"):
            continue                      # ★知らせるのは一度だけ★
        rel = str(it.get("release") or "")
        if len(rel) == 7:
            limit = month_end(rel)
        elif len(rel) == 10:
            limit = rel
        else:
            continue                      # 期限を決められない＝知らせない
        if today >= limit:
            out.append(it)
    return out


def mark_tried(data: dict, queue_id: str, blocker: str = "") -> None:
    """★実際に記事づくりを試したことを残す★（2026-07-31・Codex21回目）

    これが無いと、詰まっている先頭の数件だけを毎晩見続けて、
    **6件目以降は一度も試されないまま60日で打ち切られる**。

    ★★なぜ止まったかも残す★★（2026-08-22・Codexの設計レビュー）
      ★これが無くて起きたこと★＝新台タスクは5日連続で公開0件だったのに、
      毎日エラーなく完走していたので誰も気づかなかった。
      「何回試したか」だけでは、**同じ理由で止まり続けているのか**
      **毎回違う理由なのか**が分からない。

      ★同じ理由で2回続いたら知らせる★のが主監視（add_machine_health）。
      全体の「公開0件」だけを見ていると、
      ★他の機種が毎日出ている裏で、1機種だけ永久に止まっていても
      見つからない★（Codexの指摘）。

      blocker は短い符丁（例: TAIL_CONFLICT / NOT_ENOUGH_DIRECTORIES /
      MAKER_UNKNOWN / NO_MATERIAL）。★自由文を入れない★＝
      文言を変えるたびに見張りが壊れるため。
    """
    it = data["items"].get(str(queue_id or ""))
    if not it:
        return
    it["last_try"] = _today()
    it["runs"] = int(it.get("runs", 0)) + 1
    # ★★ここでは連続の理由を触らない★★（2026-08-22・Codexの指摘で直した）
    #   ★直す前に何が起きていたか★＝
    #     本番は毎晩 mark_tried（試す前）→ mark_blocked（結果が出てから）の順。
    #     mark_tried が理由なしで呼ばれると連続を0へ戻していたので、
    #     ★同じ理由で何晩止まっても streak は毎回1に戻り、2に届かなかった★
    #     ＝「同じ理由で2回続いたら知らせる」が**一度も発火しない**。
    #   ★私の試験が見逃した理由★＝streak=2 の偽物を直接作って
    #     通知側だけを調べていた。**本番の順で2晩通していなかった**。
    #   ＝状態を変えるのは mark_blocked（＋1）と mark_unblocked（0）だけにする。
    if blocker:
        mark_blocked(data, queue_id, blocker)


def mark_blocked(data: dict, queue_id: str, blocker: str) -> None:
    """★試したあとで、止まった理由だけを足す★（2026-08-22）

    `mark_tried` は**試す前**に呼ぶ（途中で落ちても記録が残るように）ので、
    そこでは理由がまだ分からない。結果が出てから、ここで足す。

    ★同じ理由が続いた回数を数える★＝
      `add_machine_health` が「同じ理由で2回止まったら知らせる」に使う。
      全体の「公開0件」だけを見ていると、
      ★他の機種が毎日出ている裏で1機種だけ永久に止まっていても
      見つからない★（2026-08-22・Codexの指摘）。
    """
    it = data["items"].get(str(queue_id or ""))
    if not it:
        return
    b = str(blocker or "").strip()[:40]
    if not b:
        return
    if it.get("last_blocker") == b:
        it["blocker_streak"] = int(it.get("blocker_streak", 0)) + 1
    else:
        it["last_blocker"] = b
        it["blocker_streak"] = 1


def mark_unblocked(data: dict, queue_id: str) -> None:
    """★止まらずに進んだので、連続を切る★（2026-08-22）"""
    it = data["items"].get(str(queue_id or ""))
    if not it:
        return
    it["last_blocker"] = ""
    it["blocker_streak"] = 0


def due(data: dict, all_states: bool = False) -> list:
    """今日やり直すもの。★古いものから★（先に見つけたものを先に）

    ★機種ページが分かっているものだけ返す★（2026-08-16・依頼213の指摘4）
      DMMに載るのを待っている控えは、記事づくりの列に入れない。
      入れると毎晩「試した」ことになり、**待っているだけなのに
      60日で打ち切られる**（聖闘士星矢がその形）。
      待っている分を進めるのは巡回（dmm_discover）だけ。
      一覧を見たいときは all_states=True。
    """
    xs = [x for x in data["items"].values()
          if all_states or x.get("state") == READY]
    return sorted(xs, key=lambda x: (x.get("first_seen") or "",
                                     x.get("queue_id") or ""))


# ----------------------------------------------------------------- migrate

def migrate_v1(old: dict) -> dict:
    """★v1（URLが鍵）をv2（採番したIDが鍵）へ移す★

    移行前のURLは `legacy_url` に残す（履歴・取りに行く先には使わない）。
    P-WORLDの控えは機種ページを取りに行けないので AWAITING_DMM_ID。
    """
    import blocked_hosts as _bh
    out = _empty()
    for url, it in sorted((old.get("items") or {}).items()):
        it = dict(it)
        it.pop("url", None)
        blocked = _bh.is_blocked(url)
        qid = _next_qid(out)
        row = {"queue_id": qid,
               "state": AWAITING_DMM_ID if blocked else READY,
               "name": it.pop("name", ""), "maker": it.pop("maker", ""),
               "release": it.pop("release", ""),
               "identity_url": "" if blocked else url,
               "identity_source": "" if blocked else "dmm",
               "source_machine_id": "",
               "first_seen": it.pop("first_seen", _today()),
               "last_try": it.pop("last_try", _today()),
               "tries": int(it.pop("tries", 1)),
               "last_reason": it.pop("last_reason", "")}
        if blocked:
            # ★履歴として残すが、取りに行く先には使わない★
            row["legacy_url"] = url
            row["legacy_source"] = "p-world"
        row.update(it)                    # 覚えた手掛かり（pworld_maker 等）
        out["items"][qid] = row
    return out


# ---------------------------------------------------------------- selftest

def selftest() -> int:
    results = []
    nl = chr(10)

    def t(name, cond):
        results.append((name, bool(cond)))
        print(("✅" if cond else "❌") + " " + name)

    DMM = "https://p-town.dmm.com/machines/"
    d = _empty()
    a1 = add(d, "テスト機", DMM + "5049", "m", "2026-09", "名鑑にまだ無い",
             source_machine_id="5049")
    t("★見つけた機種を覚える★", len(d["items"]) == 1)
    t("　主キーは採番したID（URLではない）",
      a1["queue_id"] == "q_0001" and d["items"]["q_0001"] is a1)
    t("　覚えるのは事実だけ（数値や記事は持たない）",
      set(a1) == {"queue_id", "state", "name", "identity_url", "maker",
                  "release", "identity_source", "source_machine_id",
                  "first_seen", "last_try", "tries", "last_reason", "release_seen"})
    d["items"]["q_0001"]["release_seen"] = "2000-01-01"
    d["items"]["q_0001"]["last_try"] = "2000-01-02"
    add(d, "テスト機", DMM + "5049", "m", "2026-09", "まだ無い",
        source_machine_id="5049")
    t("★★見つけ直しでは「最後に試した日」を進めない★★（Codexの3回目の指摘＝着手できなかった機種が先頭から外れた）",
      d["items"]["q_0001"].get("last_try") == "2000-01-02")
    t("★★既にある控えでも、導入日を受け取ったら受け取った日を新しくする★★（代役の指摘＝未定の新台の🔴は既存の控えで決まる）",
      d["items"]["q_0001"].get("release_seen") == _today())
    t("★★同じ機種を二重に持たない（試した回数が増える）★★",
      len(d["items"]) == 1 and d["items"]["q_0001"]["tries"] == 2)
    # ★★URLが変わっても同じ機種と分かる★★（v2の要）
    add(d, "テスト機", DMM + "5049?ref=x", "m", "2026-09", "URLが変わった",
        source_machine_id="5049")
    t("★★URLが変わっても同じ機種として扱う★★（機種IDで見るから）",
      len(d["items"]) == 1 and d["items"]["q_0001"]["tries"] == 3)
    add(d, "テスト機（改名）", DMM + "5049", "m", "2026-10",
        source_machine_id="5049")
    t("　公式が名前や登場月を書き換えたら追従する",
      d["items"]["q_0001"]["name"] == "テスト機（改名）"
      and d["items"]["q_0001"]["release"] == "2026-10")

    # ── 2026-08-27・台帳#485 URLで探す ──────────────────────────
    dU = _empty()
    add(dU, "URLのある機種", DMM + "5086", "m", "2026-10",
        source_machine_id="5086")
    add(dU, "DMM待ちの機種", "", "m", "2026-11", state=AWAITING_DMM_ID)
    t("★★機種ページのURLで引ける（鍵は採番IDなので鍵では引けない）★★"
      "／★これが無いと2AIが決めた値を新台へ記録できない★",
      (find_by_url(dU, DMM + "5086") or {}).get("name") == "URLのある機種")
    t("　末尾のスラッシュは無視する",
      (find_by_url(dU, DMM + "5086/") or {}).get("name") == "URLのある機種")
    t("★★空のURLは絶対に当てない（DMM待ちの機種へ誤って結び付く）★★",
      find_by_url(dU, "") is None)
    t("　知らないURLは何も返さない", find_by_url(dU, DMM + "9999") is None)
    t("　採番IDそのものでは引けない（鍵はURLではない）",
      find_by_url(dU, "q_0001") is None)

    t("★記事にできたら外す★", done(d, "q_0001") and not d["items"])
    t("　無いものを外そうとしても壊れない", done(d, "q_9999") is False)
    t("★★採番は使い回さない★★（消したIDを次の機種に当てない）",
      add(d, "次の機種", DMM + "5050", "m", "2026-09",
          source_machine_id="5050")["queue_id"] == "q_0002")

    d2 = _empty()
    add(d2, "古い機種", DMM + "1", "m", "2026-01", source_machine_id="1")
    d2["items"]["q_0001"]["first_seen"] = "2026-01-01"
    mark_tried(d2, "q_0001")                       # ★一度は試している★
    d2["items"]["q_0001"]["release_checked"] = "2026-07-31"
    add(d2, "新しい機種", DMM + "2", "m", "2026-09", source_machine_id="2")
    t("★★待ちすぎたものだけ取り出す★★（黙って消さない・その晩のログに残すため）",
      [x["name"] for x in give_up(d2, "2026-07-31")] == ["古い機種"]
      and len(d2["items"]) == 1)
    t("　まだ待てるものは残る", "q_0002" in d2["items"])

    d3 = _empty()
    add(d3, "あと", DMM + "8", "m", "2026-09", source_machine_id="8")
    d3["items"]["q_0001"]["first_seen"] = "2026-07-30"
    add(d3, "さき", DMM + "9", "m", "2026-09", source_machine_id="9")
    d3["items"]["q_0002"]["first_seen"] = "2026-07-01"
    t("★先に見つけたものから試す★", [x["name"] for x in due(d3)] == ["さき", "あと"])

    d4 = _empty()
    add(d4, "一度も試していない機種", DMM + "7", "m", "2026-01",
        source_machine_id="7")
    d4["items"]["q_0001"]["first_seen"] = "2026-01-01"
    t("★★一度も記事づくりを試していないものは打ち切らない★★"
      "（先頭が詰まると後ろは一度も試されない・Codex21回目）",
      give_up(d4) == [] and "q_0001" in d4["items"])
    mark_tried(d4, "q_0001")
    d4["items"]["q_0001"]["release_checked"] = _today()
    t("　一度でも試したものは、待ちすぎたら取り出す", len(give_up(d4)) == 1)

    # ★★導入前の機種は、見つけてからの日数で打ち切らない★★（2026-10-02）
    #   8/13に見つけた11月導入の機種が、10/12に導入前のまま消えるところだった。
    d5 = _empty()
    add(d5, "11月導入の機種", DMM + "5", "m", "2026-11", source_machine_id="5")
    d5["items"]["q_0001"]["first_seen"] = "2026-08-13"
    mark_tried(d5, "q_0001")
    t("★★導入前の機種は、見つけて60日たっても打ち切らない★★"
      "（数える起点は導入日・2026-10-02）",
      give_up(d5, "2026-10-13") == [] and "q_0001" in d5["items"])
    d5["items"]["q_0001"]["release_checked"] = "2027-01-28"
    _d5a = give_up(d5, "2027-01-28")
    if "q_0001" in d5["items"]:              # ★壊れた版では先に消えている★
        d5["items"]["q_0001"]["release_checked"] = "2027-01-29"
    t("　導入日（月なら月末）から60日たってから打ち切る",
      _d5a == [] and len(give_up(d5, "2027-01-29")) == 1)
    # ★★外した機種は控え、30日ごとに1回だけ戻す★★（2026-11-10＝直す前は二度と拾わなかった）
    t("★★外した機種は捨てずに控える★★",
      (d5.get("gave_up") or {}).get("q_0001", {}).get("gave_up_at") == "2027-01-29"
      and "q_0001" not in d5["items"])
    t("　外して30日たたないうちは戻さない", revive(d5, "2027-02-27") == [] and "q_0001" not in d5["items"])
    _rv = revive(d5, "2027-02-28")
    t("★★外して30日たったら待ち行列へ戻す（試した回数は0に戻す）★★",
      len(_rv) == 1 and d5["items"]["q_0001"]["runs"] == 0
      and d5["items"]["q_0001"]["revived_at"] == "2027-02-28" and "q_0001" not in d5["gave_up"])
    t("　戻すとき止まった回数も0から数え直す（外す前の回数で翌朝に鳴らない）",
      d5["items"]["q_0001"].get("tries") == 0 and d5["items"]["q_0001"].get("blocker_streak") == 0)
    t("　戻した機種も、1回試すまでは外さない（1回だけ試す）",
      give_up(d5, "2027-02-28") == [] and "q_0001" in d5["items"])
    _old = _empty()
    _old["gave_up"] = {"q_0009": {"queue_id": "q_0009", "name": "古い", "release": "2025-01",
                                  "gave_up_at": "2025-06-01", "state": READY}}
    t("★導入日から1年を過ぎたものは戻さない（控えには残す）★",
      revive(_old, "2026-11-10") == [] and "q_0009" in _old["gave_up"])
    _dup = _empty()
    add(_dup, "拾い直された機種", DMM + "77", "m", "2026-09", source_machine_id="77")
    _dup["gave_up"] = {"q_0050": {"queue_id": "q_0050", "name": "拾い直された機種", "release": "2026-09",
                                  "source_machine_id": "77", "gave_up_at": "2026-10-01", "state": READY}}
    t("　同じ機種が待ち行列にもう在れば、戻さずに控えから消す",
      revive(_dup, "2026-11-10") == [] and "q_0050" not in _dup["gave_up"] and len(_dup["items"]) == 1)
    # ★★DMMの機種ページが消えた行と、名前の芯が同じ行は、2AIへの問いにする★★（2026-11-15・Lアサルトリリィ 5118→5147）
    _pg = _empty()
    add(_pg, "振り直された機種", DMM + "88", "m", "2026-12", source_machine_id="88")
    _gi = _pg["items"]["q_0001"]
    for _dd in ("2026-11-14", "2026-11-14", "2026-11-15"):
        note_page_gone(_gi, _dd)
    t("　同じ日に何度404でも1晩と数える", _gi["page_gone"] == {"first": "2026-11-14", "last": "2026-11-15", "nights": 2})
    note_page_gone(_gi, "2026-11-16")
    note_page_gone(_gi, "2026-11-16")     # ★同じ晩の2回目（打ち切り候補の見直しと記事づくりの見直し）★
    t("　同じ晩に2回見直しても、続けて数えた晩は崩れない", _gi["page_gone"]["nights"] == 3)
    t("　「晩」は昼12時で切り替わる（0時をまたいだ処理も前の晩のうち・task_guard と同じ）",
      _night(datetime(2026, 11, 17, 0, 10)) == "2026-11-16" and _night(datetime(2026, 11, 16, 23, 36)) == "2026-11-16"
      and _night(datetime(2026, 11, 17, 12, 0)) == "2026-11-17"
      and NIGHT_ROLLOVER_HOUR == __import__("task_guard").NIGHT_ROLLOVER_HOUR)
    _gap = {"state": READY}
    for _dd in ("2026-11-01", "2026-11-03", "2026-11-05"):
        note_page_gone(_gap, _dd)
    t("　間の空いた404は続けてと数えない（2AIへ添える晩の数）",
      _gap["page_gone"]["nights"] == 1 and _gap["page_gone"]["first"] == "2026-11-05")
    t("　今晩404だったかは、今晩の印だけで見る",
      page_gone_tonight(_gi, "2026-11-16") and not page_gone_tonight(_gi, "2026-11-17"))
    _qs = same_machine_questions(_pg, "2026-11-16")
    t("★★今晩ページが無く、組になる行も無ければ「消えたか・新しいページがあるか」を2AIに聞く★★",
      [q["kind"] for q in _qs] == ["pending_gone"] and _qs[0]["ids"] == ["q_0001"]
      and '"decision": "MOVE"' in _qs[0]["text"] and '"decision": "GONE"' in _qs[0]["text"]
      and "pending_same.py --apply" in _qs[0]["text"] and "続けて3晩" in _qs[0]["text"])
    t("　今晩404を見ていなければ聞かない（機械が勝手に外すこともしない）",
      same_machine_questions(_pg, "2026-11-17") == [] and "q_0001" in _pg["items"])
    _sm = _empty()
    add(_sm, "L アサルトリリィ", DMM + "5118", "dmm:スパイキー", "2026-12", source_machine_id="5118")
    add(_sm, "Lアサルトリリィ", DMM + "5147", "dmm:スパイキー", "2026-12", source_machine_id="5147")
    add(_sm, "別の機種", DMM + "9", "m", "2026-12", source_machine_id="9")
    _sm["items"]["q_0001"]["release_day"] = "2026-12-07"
    _sm["items"]["q_0001"]["first_seen"] = "2026-09-24"
    note_page_gone(_sm["items"]["q_0001"], "2026-11-16")
    _qs2 = same_machine_questions(_sm, "2026-11-16")
    t("★★名前の芯が同じ2行は「同じ機種か」を2AIに聞く（番号が違っても）★★",
      [q["kind"] for q in _qs2] == ["pending_same"] and _qs2[0]["ids"] == ["q_0001", "q_0002"]
      and '"decision": "SAME"' in _qs2[0]["text"] and '"decision": "DIFFERENT"' in _qs2[0]["text"]
      and "今晩ページが無い" in _qs2[0]["text"])
    t("★★名前が同じだけで機械は1行にまとめない（決まるまで2行のまま）★★",
      len(_sm["items"]) == 3)
    _sm["items"]["q_0001"].update(dmm_model_code="古い型式", dmm_maker_conflict=["別の表示名"],
                                  moved_from=[{"identity_url": DMM + "5000", "source_machine_id": "5000"}])
    _mk = merge_same(_sm, "q_0002", "q_0001", ["claude", "codex"], "同じ機種で番号が振り直された", "2026-11-16")
    _row = ((_mk.get("merged_from") or [{}])[0]).get("row") or {}
    t("★★消した行の中身はまるごと残す（型式名・食い違いの記録・前の履歴）★★（Codex review304）",
      _row.get("dmm_model_code") == "古い型式" and _row.get("dmm_maker_conflict") == ["別の表示名"]
      and (_row.get("moved_from") or [{}])[0].get("identity_url") == DMM + "5000")
    t("　その行が前にまとめた・移した古い番号も、まとめた先から見つかる",
      find_folded(_sm, "5000") is _mk and find_folded(_sm, "", DMM + "5118/") is _mk
      and find_folded(_sm, "5147") is None)
    t("★★2AIが同じと決めたら1行にまとめ、消す行の手がかり（日まで分かった導入日・見つけた日）を写す★★",
      "q_0001" not in _sm["items"] and _mk.get("release_day") == "2026-12-07" and _mk.get("first_seen") == "2026-09-24"
      and (_mk.get("merged_from") or [{}])[0].get("identity_url") == DMM + "5118"
      and (_mk.get("merged_from") or [{}])[0].get("by") == ["claude", "codex"]
      and _mk["identity_url"] == DMM + "5147")
    t("　まとめたら、もう問いは出ない", same_machine_questions(_sm, "2026-11-16") == [])
    _back = add(_sm, "L アサルトリリィ", DMM + "5118", "", "2026-12", source_machine_id="5118")
    note_calendar(_back, "2026-12-07")
    t("★★まとめて消した古い番号がカレンダーに残っていても、新しい行として入れ直さない★★（Codex review304）",
      len(_sm["items"]) == 2 and _back.get("folded_into") == "q_0002"
      and same_machine_questions(_sm, "2026-11-16") == [])
    t("　まとめた先の行は、古い番号の名前・カレンダーの日付で書き換えない",
      _mk.get("identity_url") == DMM + "5147" and _mk.get("name") == "Lアサルトリリィ" and "calendar_day" not in _mk)
    _dfx = _empty()
    add(_dfx, "L似た機種", DMM + "11", "m", "2026-12", source_machine_id="11")
    add(_dfx, "似た機種", DMM + "12", "m", "2026-12", source_machine_id="12")
    mark_not_same(_dfx, "q_0001", "q_0002", ["claude", "codex"], "L版と無印で別の機種", "2026-11-16")
    t("★★2AIが別の機種と決めた組は、同じページのあいだはもう聞かない★★",
      same_machine_questions(_dfx, "2026-11-16") == [])
    _dfx2 = json.loads(json.dumps(_dfx))
    _dfx["items"]["q_0002"]["identity_url"] = DMM + "13"
    _dfx2["items"]["q_0001"]["identity_url"] = DMM + "14"
    t("★★どちらかのページが変われば、もう一度聞く（相手の行・自分の行のどちらでも）★★",
      [q["kind"] for q in same_machine_questions(_dfx, "2026-11-16")] == ["pending_same"]
      and [q["kind"] for q in same_machine_questions(_dfx2, "2026-11-16")] == ["pending_same"])
    _mv = _empty()
    add(_mv, "移る機種", DMM + "21", "m", "2026-12", source_machine_id="21")
    note_page_gone(_mv["items"]["q_0001"], "2026-11-16")
    note_calendar(_mv["items"]["q_0001"], "2026-12-07")
    move_page(_mv, "q_0001", DMM + "22", "22", ["claude", "codex"], "新しい番号のページを見つけた", "2026-11-16")
    _mvi = _mv["items"]["q_0001"]
    t("★★移したら、古い番号のカレンダーで見た日付は履歴へ移して行から外す★★（Codex review304）",
      "calendar_day" not in _mvi and "calendar_seen" not in _mvi
      and _mvi["moved_from"][0].get("calendar_day") == "2026-12-07")
    _mvb = add(_mv, "移る機種", DMM + "21", "", "2026-12", source_machine_id="21")
    t("★★移した古い番号がカレンダーに残っていても、新しい行として入れ直さない★★（Codex review304）",
      len(_mv["items"]) == 1 and _mvb.get("folded_into") == "q_0001")
    t("★★2AIが見つけた新しいページへ移す（古いページは残す・404の印は外す）★★",
      _mvi["identity_url"] == DMM + "22" and _mvi["source_machine_id"] == "22"
      and _mvi["moved_from"][0]["identity_url"] == DMM + "21" and "page_gone" not in _mvi)
    note_page_gone(_mv["items"]["q_0001"], "2026-11-17")
    retire_gone(_mv, "q_0001", "2026-11-17", ["claude", "codex"], "新しい番号のページも無くなった")
    _mvc = add(_mv, "移る機種", DMM + "21", "", "2026-12", source_machine_id="21")
    t("★★移した先を消えた機種として外したあとも、古い番号を新しい行として入れ直さない★★（Codex review305）",
      _mv["items"] == {} and _mvc.get("folded_into") == "q_0001" and "q_0001" in _mv["gave_up"])
    add(_mv, "移る機種", DMM + "22", "", "2026-12", source_machine_id="22")
    revive(_mv, "2026-12-17")
    _mvd = add(_mv, "移る機種", DMM + "21", "", "2026-12", source_machine_id="21")
    t("★★試し直しで控えの行を捨てるときも、古い番号の履歴は待ち行列の行へ引き継ぐ★★（Codex review306）",
      "q_0001" not in _mv["gave_up"] and len(_mv["items"]) == 1 and _mvd.get("folded_into") == "q_0002")
    t("　まとめる・移す行が無ければ止める",
      _raises(lambda: merge_same(_sm, "q_0002", "q_0099"))
      and _raises(lambda: merge_same(_sm, "q_0002", "q_0002"))
      and _raises(lambda: mark_not_same(_dfx, "q_0001", "q_0099"))
      and _raises(lambda: move_page(_mv, "q_0099", DMM + "1", "1")))
    _out = retire_gone(_pg, "q_0001", "2026-11-16", ["claude", "codex"], "どこにも無い機種と2AIで決めた")
    t("★★2AIが消えたと決めた行は消さず、外した機種の控えへ移す（理由・判断者つき）★★",
      _out is not None and "q_0001" not in _pg["items"]
      and ((_pg.get("gave_up") or {}).get("q_0001") or {}).get("gone_reason") == "DMM_PAGE_GONE"
      and ((_pg.get("gave_up") or {}).get("q_0001") or {}).get("gone_by") == ["claude", "codex"]
      and ((_pg.get("gave_up") or {}).get("q_0001") or {}).get("gave_up_at") == "2026-11-16")
    _rb = revive(_pg, "2026-12-16")
    t("　30日たったら今までどおり1回だけ試し直す（理由の印と古い404の印は外す）",
      len(_rb) == 1 and not ({"gone_reason", "gone_by", "page_gone"} & set(_pg["items"].get("q_0001") or {"gone_reason": 1})))
    _pgu = _empty()
    _pgu["gave_up"] = {"q_0070": {"queue_id": "q_0070", "name": "導入日が未定で消えた機種", "release": "",
                                  "release_tbd": True, "state": READY, "gave_up_at": "2026-11-16",
                                  "gone_reason": "DMM_PAGE_GONE"}}
    t("★★導入日が分からないまま外した控えも、外した日から30日で試し直す★★（Codexの指摘＝二度と戻らなかった）",
      len(revive(_pgu, "2026-12-16")) == 1 and "q_0070" in _pgu["items"])
    d6 = _empty()
    add(d6, "導入日が未定の機種", DMM + "6", "m", "", source_machine_id="6")
    d6["items"]["q_0001"]["first_seen"] = "2026-01-01"
    mark_tried(d6, "q_0001")
    t("★★導入日が分からないものは打ち切らない★★",
      give_up(d6, "2027-01-01") == [] and "q_0001" in d6["items"])
    d7 = _empty()
    add(d7, "日まで分かった機種", DMM + "7", "m", "2026-10", source_machine_id="7")
    d7["items"]["q_0001"]["first_seen"] = "2026-01-01"
    d7["items"]["q_0001"]["release_day"] = "2026-10-05"
    mark_tried(d7, "q_0001")
    d7["items"]["q_0001"]["release_checked"] = "2026-12-04"
    d9 = _empty()
    add(d9, "確かめていない機種", DMM + "9", "m", "2026-01", source_machine_id="9")
    d9["items"]["q_0001"]["first_seen"] = "2026-01-01"
    mark_tried(d9, "q_0001")
    d9["items"]["q_0001"]["release_checked"] = "2026-10-04"
    t("★★その日に導入日を確かめていなければ打ち切らない★★"
      "（前日の確認では、そのあとの延期・未定を見落とす・Codex review202）",
      give_up(d9, "2026-10-05") == [] and would_give_up(d9["items"]["q_0001"], "2026-10-05")
      and len(give_up(d9, "2026-10-04")) == 1)
    d11 = _empty()
    add(d11, "未定だった機種", DMM + "11", "m", "", source_machine_id="11")
    d11["items"]["q_0001"]["release_tbd"] = True
    add(d11, "未定だった機種", DMM + "11", "m", "2026-11-02", source_machine_id="11")
    t("★★巡回で導入日が来たら、未定の印を外す★★（Codex review202）",
      "release_tbd" not in d11["items"]["q_0001"])
    d12 = _empty()
    add(d12, "導入日が変わる機種", DMM + "12", "m", "2026-11-02", source_machine_id="12")
    d12["items"]["q_0001"]["release_day"] = "2026-10-25"   # ★同じ月の中で変わる★
    add(d12, "導入日が変わる機種", DMM + "12", "m", "2026-10-19", source_machine_id="12")
    _a = release_of(d12["items"]["q_0001"])
    add(d12, "導入日が変わる機種", DMM + "12", "m", "2026-12", source_machine_id="12")
    t("★★導入日が変わったら、日の欄も新しい日にそろえる★★（Codex review203）",
      _a == "2026-10-19")
    t("　月だけの導入日に変わり、古い日と月が違えば古い日を捨てる",
      release_of(d12["items"]["q_0001"]) == "2026-12")
    # ★★カレンダーで見た日付は専用の欄に残す★★（2026-11-11・Codexの指摘＝release_seen は機種ページの日付でも更新される）
    _it_c = {}
    _nc = [note_calendar(_it_c, "2026-12-07"), note_calendar({}, "2026-12"), note_calendar(None, "2026-12-07")]
    t("★★カレンダーで見た日付（日まで）と見た日を calendar_day・calendar_seen に残す★★",
      _nc == [True, False, False] and _it_c == {"calendar_day": "2026-12-07", "calendar_seen": _today()})
    import inspect as _ins_c
    import dmm_discover as _ddc
    t("　（配線）DMMの巡回は、待ち行列へ入れた2か所とも カレンダーの日付を残す",
      _ins_c.getsource(_ddc).count("_pend.note_calendar(_it_h, row.get(\"release_date\") or \"\")") == 1
      and _ins_c.getsource(_ddc).count("_pend.note_calendar(_it_q, row[\"release_date\"])") == 1)
    # ★★機種ページそのものが「未定」かは専用の欄★★（2026-12-20・Codex review420）
    _pu = {"release_tbd": True}
    note_page_release(_pu, True)
    _pu1 = dict(_pu)
    note_page_release(_pu, False)
    _mg = {"items": {"q_1": {"release_tbd": True}, "q_2": {"last_reason": "機種ページを確かめられません: 導入開始日は未定です: 未定"},
                     "q_3": {"last_reason": "材料が無い"}, "q_4": {"release_tbd": True, "page_undecided": False}}}
    _mg_ids = migrate_page_undecided(_mg)
    t("★★印を作る前からある「未定」の行に印を付ける（release_tbd・最後の理由が未定）／ほかの行と、印の欄がある行は触らない★★（Codex review421 の1）",
      _mg_ids == ["q_1", "q_2"] and _mg["items"]["q_1"].get("page_undecided") is True
      and _mg["items"]["q_2"].get("page_undecided") is True and "page_undecided" not in _mg["items"]["q_3"]
      and _mg["items"]["q_4"]["page_undecided"] is False)
    _mvp = _empty()
    add(_mvp, "未定の機種", DMM + "30", "m", "2026-12-21", source_machine_id="30")
    _mvp["items"]["q_0001"]["page_undecided"] = True
    _mvp["items"]["q_0001"]["page_gone"] = {"nights": 1, "last": _today()}
    move_page(_mvp, "q_0001", DMM + "31", "31", ["claude", "codex"], "新しい番号のページが見つかった")
    t("★★新しい番号へ移しても「未定」の印は外さない（古い番号の導入日で🔴を出さない）★★（Codex review421 の2）",
      _mvp["items"]["q_0001"].get("page_undecided") is True)
    _spr = {"release": "2026-12", "release_day": "2026-12-21", "calendar_day": "2026-12-21"}
    set_page_release_date(_spr, "2027-03-08")
    _spr2 = {"release": "2026-12", "release_day": "2026-12-21"}
    set_page_release_date(_spr2, "2027-03")
    t("★★機種ページで確かめた日付を待ち行列の導入日にする（カレンダーの日付は calendar_day に残す）★★（Codex review422）",
      _spr["release"] == "2027-03" and _spr["release_day"] == "2027-03-08" and _spr["calendar_day"] == "2026-12-21"
      and _spr2["release"] == "2027-03" and "release_day" not in _spr2)
    _apd = {"release": "2026-12", "release_day": "2026-12-21"}
    note_page_date(_apd, "2027-03-08")
    _apd_m = {"release": "2026-12", "release_day": "2026-12-21", "page_release": "2026-12"}
    _apu = {"page_release": "2027-03-08", "release_day": "2026-12-21"}
    note_page_release(_apu, True)
    t("★★番兵が読む導入日は、機種ページで確かめた日付が先（同じ月を日まで言っていれば日まで）★★（Codex review423）",
      alert_release(_apd) == "2027-03-08" and alert_release(_apd_m) == "2026-12-21"
      and alert_release({"release": "2026-12", "page_release": "2026-12", "calendar_day": "2026-12-21"}) == "2026-12-21"
      and alert_release({"release": "2026-12", "page_release": "2026-12", "calendar_day": "2027-01-05"}) == "2026-12"
      and alert_release({"release": "2026-12", "release_day": "2026-12-21"}) == "2026-12-21"
      and "page_release" not in _apu)
    t("　（配線）巡回は、食い違った晩に機種ページの日付を書く",
      "_pend.set_page_release_date(_it_h, got[\"page_release\"])" in _ins_c.getsource(_ddc)
      and "out[\"page_release\"] = got[\"release_date\"]" in _ins_c.getsource(_ddc)
      and "_pend.note_page_date(_it_q, got[\"page_date\"])" in _ins_c.getsource(_ddc))
    t("★★機種ページの「未定」の印（page_undecided）は付けた・外したとおりに残り、release_tbd とは別★★",
      _pu1 == {"release_tbd": True, "page_undecided": True} and _pu == {"release_tbd": True})
    t("　（配線）巡回は、機種ページが取れた晩だけ「未定」の印を書く（取れなかった晩は触らない）",
      "if \"page_undecided\" in got:\n                    _pend.note_page_release(_it_h, got[\"page_undecided\"])" in _ins_c.getsource(_ddc)
      and "_pend.note_page_release(_it_q, got.get(\"page_undecided\", False))" in _ins_c.getsource(_ddc))
    d10 = _empty()
    add(d10, "覚えている機種", DMM + "10", "maker_x", "2026-10-19",
        source_machine_id="10")
    add(d10, "覚えている機種", DMM + "10", "", "", source_machine_id="10")
    t("★★読めなかった晩の空の値で、覚えていた導入日とメーカーを消さない★★"
      "（Codex review201）",
      d10["items"]["q_0001"]["release"] == "2026-10-19"
      and d10["items"]["q_0001"]["maker"] == "maker_x")
    d8 = _empty()
    add(d8, "未定に戻った機種", DMM + "8", "m", "2026-01", source_machine_id="8")
    d8["items"]["q_0001"]["first_seen"] = "2026-01-01"
    d8["items"]["q_0001"]["release_tbd"] = True
    mark_tried(d8, "q_0001")
    d8["items"]["q_0001"]["release_checked"] = "2027-01-01"   # ★確かめた日の関門は通す★
    t("★★「未定」の印があれば、古い日付が残っていても打ち切らない★★"
      "（Codex review200）",
      give_up(d8, "2027-01-01") == [] and "q_0001" in d8["items"])
    t("★★日まで分かっていれば、月末ではなくその日から数える★★",
      release_of(d7["items"]["q_0001"]) == "2026-10-05"
      and len(give_up(d7, "2026-12-04")) == 1)

    t("★★名前が無くても覚える★★"
      "（読めなかったURLを拒否すると、既知のまま二度と出てこない・Codex17回目）",
      add(_empty(), "", DMM + "3", "m", "2026-09")["identity_url"] == DMM + "3")
    t("　機種ページのURLは必ず要る",
      _raises(lambda: add(_empty(), "X", "", "m", "2026-09")))
    t("★★形が違う待ち行列は読まずに止まる★★（黙って空にしない）",
      _raises(lambda: _check_schema({"schema": "べつのもの", "items": {}})))
    t("　中身が壊れていても止まる",
      _raises(lambda: _check_schema({"schema": SCHEMA, "items": []})))

    # ★あとで引き直せない手掛かりを覚える★（2026-08-13・台帳#335）
    _d = _empty()
    add(_d, "試験機", DMM + "4", "", "", reason="確かめられません",
        source_machine_id="4",
        extra={"pworld_maker": "ミズホ", "pworld_id": "10546"})
    t("★★覚えた手掛かりが残る★★（メーカーを引き直せる）",
      _d["items"]["q_0001"].get("pworld_maker") == "ミズホ"
      and _d["items"]["q_0001"].get("pworld_id") == "10546")
    add(_d, "試験機", DMM + "4", "universal", "2026-11", reason="2回目",
        source_machine_id="4", extra={"pworld_maker": "", "pworld_id": ""})
    t("★★空では上書きしない★★（一度覚えたものを消さない）",
      _d["items"]["q_0001"].get("pworld_maker") == "ミズホ")
    add(_d, "試験機", DMM + "4", "universal", "2026-11", reason="3回目",
        source_machine_id="4", extra={"pworld_maker": "メーシー"})
    t("★★違う値が来ても上書きしない★★（守りが緩まない）",
      _d["items"]["q_0001"].get("pworld_maker") == "ミズホ")
    t("　食い違いは残す（あとで人・2AIが見る）",
      _d["items"]["q_0001"].get("pworld_maker_conflict") == ["メーシー"])

    # ★★DMMにまだ載っていない機種を、消さずに待たせる★★（2026-08-16）
    _w = _empty()
    _it = add(_w, "L聖闘士星矢 黄金十二宮", "", "", "2026-11-02",
              reason="DMMのカレンダーに無い", state=AWAITING_DMM_ID)
    t("★★機種ページが無くても控えを持てる★★"
      "（DMMに載るのが遅い機種を落とさない）",
      _it["state"] == AWAITING_DMM_ID and _it["identity_url"] == "")
    t("　機種ページが無いときは、せめて名前が要る",
      _raises(lambda: add(_empty(), "", "", "", "2026-11",
                          state=AWAITING_DMM_ID)))
    t("★★取りに行ってよいURLに、移行前のURLは出てこない★★",
      fetch_url({"identity_url": "", "legacy_url": "https://www.p-world.co.jp/x"})
      == "")
    # DMMに現れたら、同じ控えを READY にできる
    _same = find_by_core(_w, "Ｌ聖闘士星矢　黄金十二宮")
    t("★機種名の芯が同じ控えを見つけられる★（全半角・記号の差を吸収）",
      len(_same) == 1 and _same[0]["queue_id"] == _it["queue_id"])
    # ★★待っている控えを、待ち終わる前に捨てない★★（2026-08-16・依頼213の指摘4）
    #   8月に見つけた11月導入の機種は、載るのを待っているだけで60日たつ。
    #   区別しないと「待たせるために作った控え」を待ち終わる前に捨てる。
    _w["items"][_it["queue_id"]]["first_seen"] = "2026-01-01"
    mark_tried(_w, _it["queue_id"])
    t("★★DMMに載るのを待っている控えは60日で打ち切らない★★"
      "（待たせるために作った控えを、待ち終わる前に捨てない）",
      give_up(_w, "2026-08-16") == [] and _it["queue_id"] in _w["items"])
    t("★★待っている控えは記事づくりの列に入れない★★"
      "（入れると毎晩『試した』ことになる）",
      due(_w) == [] and len(due(_w, all_states=True)) == 1)
    # ★★導入日を過ぎたら一度だけ知らせる★★（控えは消さない）
    t("　月末が期限になる（導入日が月までしか分からないとき）",
      month_end("2026-11") == "2026-11-30" and month_end("2026-12")
      == "2026-12-31" and month_end("2028-02") == "2028-02-29")
    _w["items"][_it["queue_id"]]["release"] = "2026-11"
    t("★★導入の月が終わるまでは知らせない★★",
      calendar_missing_due(_w, "2026-11-29") == [])
    _due = calendar_missing_due(_w, "2026-11-30")
    t("★★導入の月が終わってもDMMに無ければ知らせる★★（★控えは消さない★）",
      len(_due) == 1 and _it["queue_id"] in _w["items"])
    _w["items"][_it["queue_id"]]["calendar_missing_reported_at"] = "2026-11-30"
    t("　知らせるのは一度だけ（毎晩は鳴らさない）",
      calendar_missing_due(_w, "2026-12-25") == [])
    # ★★機種ページのURLが来ただけでは、待ちを解かない★★
    #   （2026-08-16・依頼214の指摘3）
    #   巡回は**確かめられなかった機種も**控えへ入れ直す。ここで
    #   READY へ戻していたので、確かめていないものが記事づくりの列に入った。
    _w2 = _empty()
    _wt = add(_w2, "待っている機種", "", "", "2026-11", state=AWAITING_DMM_ID)
    # 巡回が機種IDを結んだ状態（rebind_waiting がやること）
    _wt["source_machine_id"] = "5079"
    add(_w2, "待っている機種", DMM + "5079", "", "",
        reason="確かめられませんでした", source_machine_id="5079")
    t("★★機種ページのURLが来ただけでは待ちを解かない★★"
      "（確かめられていないものを記事づくりの列に入れない）",
      len(_w2["items"]) == 1
      and _w2["items"][_wt["queue_id"]]["state"] == AWAITING_DMM_ID
      and due(_w2) == [])
    t("　（対照）新しい機種は今までどおり READY で入る",
      add(_empty(), "新しい機種", DMM + "5080", "m", "2026-11",
          source_machine_id="5080")["state"] == READY)
    t("　似ているだけの名前は結び付けない（★前方一致で寄せない★）",
      find_by_core(_w, "L聖闘士星矢") == [])

    # ★★v1からの移行★★
    _v1 = {"schema": SCHEMA_V1, "items": {
        "https://www.p-world.co.jp/machine/database/10536": {
            "name": "L聖闘士星矢 黄金十二宮", "url": "https://www.p-world.co.jp/"
            "machine/database/10536", "maker": "", "release": "2026-11",
            "first_seen": "2026-08-01", "last_try": "2026-08-15", "tries": 3,
            "last_reason": "材料不足", "pworld_maker": "サミー"},
        "https://p-town.dmm.com/machines/5086": {
            "name": "L転生王女と天才令嬢の魔法革命",
            "url": "https://p-town.dmm.com/machines/5086", "maker": "",
            "release": "2026-10", "first_seen": "2026-08-10",
            "last_try": "2026-08-15", "tries": 1, "last_reason": ""}}}
    _v2 = migrate_v1(_v1)
    _pw = [x for x in _v2["items"].values() if "聖闘士" in x["name"]][0]
    _dm = [x for x in _v2["items"].values() if "転生王女" in x["name"]][0]
    t("★★v1から移せる（鍵が採番したIDになる）★★",
      _v2["schema"] == SCHEMA and len(_v2["items"]) == 2
      and all(k.startswith("q_") for k in _v2["items"]))
    t("★★取りに行けないURLの控えは待ち状態にする★★（消さない）",
      _pw["state"] == AWAITING_DMM_ID and _pw["identity_url"] == ""
      and _pw["legacy_url"].endswith("/10536"))
    t("　移行しても、覚えた手掛かりは失わない",
      _pw.get("pworld_maker") == "サミー" and _pw["tries"] == 3)
    t("　取りに行けるURLの控えはそのまま使える",
      _dm["state"] == READY and _dm["identity_url"].endswith("/5086"))
    t("★★移したものをそのまま読める★★（形の検査を通る）",
      _check_ok(_v2))

    # ★★本番と同じ順で2晩通す★★（2026-08-22・Codexの指摘で作り直した）
    #   ★直す前の試験の誤り★＝blocker_streak=2 の偽物を直接作って
    #   通知側だけを調べていた。だから
    #   ★mark_tried が毎晩0へ戻していた配線漏れを見逃した★
    #   （同じ理由で何晩止まっても streak は1のまま＝通知が一度も出ない）。
    #   ＝★最終状態を直接置かず、状態の移り変わりを実際に通す★
    _d2 = {"schema": SCHEMA, "next_id": 2,
           "items": {"q_1": {"queue_id": "q_1", "name": "試験機",
                             "state": "READY", "tries": 0, "runs": 0}}}
    for _ in range(2):
        mark_tried(_d2, "q_1")                       # ←本番はこの順
        mark_blocked(_d2, "q_1", "TAIL_CONFLICT")
    t("★★本番の順で2晩通すと、同じ理由の連続が2になる★★"
      "（mark_tried が毎晩0へ戻していた）",
      _d2["items"]["q_1"].get("blocker_streak") == 2
      and _d2["items"]["q_1"].get("last_blocker") == "TAIL_CONFLICT")

    mark_tried(_d2, "q_1")
    mark_blocked(_d2, "q_1", "NO_MATERIAL")
    t("　理由が変わったら1から数え直す",
      _d2["items"]["q_1"]["blocker_streak"] == 1
      and _d2["items"]["q_1"]["last_blocker"] == "NO_MATERIAL")

    mark_unblocked(_d2, "q_1")
    t("　公開できたら連続は消える",
      _d2["items"]["q_1"]["blocker_streak"] == 0
      and _d2["items"]["q_1"]["last_blocker"] == "")

    mark_tried(_d2, "q_1")
    t("★理由なしの mark_tried は連続を消さない★",
      "blocker_streak" in _d2["items"]["q_1"])

    t("★★カレンダーの日付の新しさ：2日以内／過ぎた月は月末から1日以内まで載っていれば翌月のあいだだけ新しい★★（代役 review448・449）",
      [calendar_fresh("2026-12-22", "2026-12-20", "2026-12-21"), calendar_fresh("2026-12-22", "2026-12-15", "2026-12-21"),
       calendar_fresh("2026-12-22", "2026-12-31", "2027-01-03"), calendar_fresh("2026-12-22", "2026-12-27", "2027-01-03"),
       calendar_fresh("2027-01-05", "2026-12-28", "2027-01-03"), calendar_fresh("x", "2026-12-20", "2026-12-21"),
       calendar_fresh("2026-12-22", "2026-12-29", "2027-01-03"), calendar_fresh("2026-12-22", "2026-12-31", "2027-02-03")]
      == [True, False, True, False, False, False, False, False])

    # ★★数えるのは、全部の試験が終わったこの場所だけ★★（2026-08-22）
    #   ★実際にやらかしたこと★＝ここより**手前**で ng を計算していたので、
    #   あとから足した試験が❌でも
    #   ★「44/44 合格」と表示され、終了コードも0だった★。
    #   ＝**試験が落ちても緑に見える**＝いちばん危ない壊れ方。
    #   （新しい試験を末尾に足すのは自然な操作なので、また起きる）
    ng = [n for n, ok in results if not ok]
    print(f"{nl}{len(results) - len(ng)}/{len(results)} 合格")
    if ng:
        print("失敗:", ng)
    return 1 if ng else 0


def _check_schema(got: dict) -> None:
    if got.get("schema") != SCHEMA:
        raise PendingError("形が違います")
    if not isinstance(got.get("items"), dict):
        raise PendingError("中身が壊れています")


def _check_ok(data: dict) -> bool:
    """load() と同じ検査を、ファイルを介さずに掛ける。"""
    try:
        _check_schema(data)
        for qid, it in data["items"].items():
            if it.get("queue_id") != qid or it.get("state") not in STATES:
                return False
        return isinstance(data.get("next_id"), int) and data["next_id"] >= 1
    except PendingError:
        return False


def _raises(fn) -> bool:
    try:
        fn()
    except Exception:                    # noqa: BLE001
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?",
                    choices=["list", "add", "done", "migrate"])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--name", default="")
    ap.add_argument("--url", default="")
    ap.add_argument("--maker", default="")
    ap.add_argument("--release", default="")
    ap.add_argument("--reason", default="")
    ap.add_argument("--queue-id", default="")
    ap.add_argument("--machine-id", default="")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if args.selftest:
        return selftest()
    if args.cmd == "migrate":
        if not os.path.exists(STORE):
            print("待ち行列がまだありません")
            return 0
        got = _sj.read_json(STORE, expect=dict)
        if got.get("schema") == SCHEMA:
            print("すでに新しい形（v2）です")
            return 0
        if got.get("schema") != SCHEMA_V1:
            print(f"★知らない形です: {got.get('schema')!r}★")
            return 1
        new = migrate_v1(got)
        print(f"{len(got.get('items') or {})}件 → {len(new['items'])}件")
        for it in due(new):
            print("  %-8s %-11s %-34s %s" % (
                it["queue_id"], it["state"], it["name"][:32],
                it.get("identity_url") or ("（旧: " + str(
                    it.get("legacy_url") or "")[-24:] + "）")))
        if not args.apply:
            print(chr(10) + "★下見です（--apply で書き換えます）★")
            return 0
        save(new)
        print(chr(10) + "移しました: " + STORE)
        return 0
    data = load()
    if args.cmd == "add":
        it = add(data, args.name, args.url, args.maker, args.release,
                 args.reason, source_machine_id=args.machine_id)
        save(data)
        print(f"待ち行列に入れました: {it['queue_id']} {args.name}")
    elif args.cmd == "done":
        if done(data, args.queue_id):
            save(data)
            print("外しました")
        else:
            print("待ち行列にありません")
    else:
        items = due(data)
        print(f"待っている新台: {len(items)} 件")
        for it in items:
            print(f"  {it['queue_id']} [{it['state']}] {it['release']} "
                  f"{it['name'][:34]}"
                  f"（{waited_days(it)}日待ち・{it['tries']}回試した）")
            if it.get("last_reason"):
                print(f"    理由: {it.get('last_reason', '')[:90]}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except (PendingError, _sj.SafeJsonError) as e:
        print(f"★待ち行列を扱えません: {e}★")
        raise SystemExit(1)
    except Exception as e:                # noqa: BLE001
        print(f"★想定外の失敗 {type(e).__name__}: {e}★")
        raise SystemExit(1)
