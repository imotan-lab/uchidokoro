#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""grow_machine.py — 新台経路の機種を「育てて」検索に載せる専用の書き込み口。

★何のための道具か（2026-08-05）★
  新台は公開できるようになったが、材料が少ないうちは `AUTO_PENDING`＝
  **検索に載らない**（noindex・sitemap未掲載）。未確認の箱が埋まって
  品質ラインを越えたら `AUTO_INDEXABLE` へ上げる必要があるが、
  その経路がどのタスクにも繋がっていなかった。

★新規公開の経路を流用しない★（Codex100回目の助言）
  `publish_new_machine.py` は「新しく作る」専用で、既にあるファイルには触らない。
  上書きの経路を混ぜると、新規作成の安全策（既存を消さない）が緩む。
  ここは**上書き専用**として分け、条件を別に持つ。

★上げてよい条件（すべてAND・1つでも欠けたら何も書かない）★
  1. 育てる対象である（`grow_scope_problem` が唯一の判定箇所）
     ＝`AUTO_PENDING`、または `AUTO_INDEXABLE` で**空の欄が残っている**
  2. 検索方針が `normal`（緊急スイッチが入っていない）
  4. 公式（または同じ公式の一覧カード）で**本人性を確かめ直せる**
     ＝名前・メーカー・型式・登場年月が登録済みのものと**変わっていない**
  5. 材料は**増えるだけ**（既に確認済みの事実が消えたり変わったら中止）
  6. 作り直した記事・判定書・ページ・sitemap が**同時に**揃う
  7. 途中で1つでも失敗したら**全部元に戻す**

使い方:
    python scripts/grow_machine.py                 # 対象を探すだけ
    python scripts/grow_machine.py --slug xxx      # 下見（書き込まない）
    python scripts/grow_machine.py --slug xxx --apply
    python scripts/grow_machine.py --selftest
"""
from __future__ import annotations

import argparse
import datetime as _dt
import io
import inspect
import json
import re
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import build_new_article as _ba          # noqa: E402
import confirmed_values as _cv           # noqa: E402
import owner_questions as _oq             # noqa: E402
import page_decision as _pdz
import page_probe as _pp             # noqa: E402
import publish_new_machine as _pub       # noqa: E402
import safe_json as _sj                  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MACHINES = os.path.join(BASE, "assets", "data", "machines.json")
DETAILS = os.path.join(BASE, "assets", "data", "machine-details")
SITEMAP = os.path.join(BASE, "sitemap.xml")


class GrowError(Exception):
    pass


def _log(msg: str) -> None:
    print(msg)


# ★見に行く間隔★（2026-08-13・台帳#346）
#   毎朝すべての新台をフル確認すると1機種8分×機種数かかる。
#   実測: 2026-08-13の更新タスクは45分で、その大半が「変化なし」の確認だった。
#   11月導入機を80日間毎日見ても、解析サイトはまだ「準備中」で空振りが確定する。
#   ★コード側に既定値を持ち、設定ファイルで上書きする★
#     設定が壊れても全機種の確認が止まらないようにするため
#     （壊れていたら設定を丸ごと捨てて既定値で続け、必ず知らせる）。
FREQ_PATH = os.path.join(BASE, "assets", "data", "grow-machine-frequency.json")
FREQ_DEFAULT = {
    "schema_version": 1,
    "default_interval_days": 7,
    "month_interval_days": 3,
    "ranges": [
        {"from_days": -36500, "to_days": -31, "interval_days": 7},
        {"from_days": -30, "to_days": -8, "interval_days": 3},
        {"from_days": -7, "to_days": -1, "interval_days": 1},
        {"from_days": 0, "to_days": 30, "interval_days": 1},
        {"from_days": 31, "to_days": 60, "interval_days": 3},
        {"from_days": 61, "to_days": 36500, "interval_days": 7},
    ],
}
_FREQ_KEYS = {"schema_version", "default_interval_days", "month_interval_days",
              "ranges"}
_RANGE_KEYS = {"from_days", "to_days", "interval_days"}


def freq_problems(conf) -> list:
    """設定の壊れ方を並べる（★1つでもあれば設定ごと捨てる★）。"""
    ng = []
    if not isinstance(conf, dict):
        return ["設定が辞書ではありません"]
    if conf.get("schema_version") != 1:
        ng.append(f"schema_version が 1 ではありません: "
                  f"{conf.get('schema_version')!r}")
    for k in conf:
        if k.startswith("_"):
            continue                       # 覚え書きは自由
        if k not in _FREQ_KEYS:
            ng.append(f"知らない項目です: {k}")
    for k in ("default_interval_days", "month_interval_days"):
        v = conf.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 7:
            ng.append(f"{k} は1〜7の整数で書きます: {v!r}")
    rs = conf.get("ranges")
    if not isinstance(rs, list) or not rs:
        return ng + ["ranges がありません"]
    seen = []
    for r in rs:
        if not isinstance(r, dict):
            ng.append("ranges の中身が辞書ではありません")
            continue
        for k in r:
            if not k.startswith("_") and k not in _RANGE_KEYS:
                ng.append(f"ranges に知らない項目があります: {k}")
        a, b = r.get("from_days"), r.get("to_days")
        iv = r.get("interval_days")
        if not all(isinstance(x, int) and not isinstance(x, bool)
                   for x in (a, b, iv)):
            ng.append(f"ranges の値が整数ではありません: {r}")
            continue
        if a > b:
            ng.append(f"範囲が逆です: {a}〜{b}")
        if not 1 <= iv <= 7:
            ng.append(f"interval_days は1〜7で書きます: {iv}")
        seen.append((a, b))
    seen.sort()
    for i in range(1, len(seen)):
        if seen[i][0] <= seen[i - 1][1]:
            ng.append(f"範囲が重なっています: {seen[i - 1]} と {seen[i]}")
        elif seen[i][0] != seen[i - 1][1] + 1:
            ng.append(f"範囲に隙間があります: {seen[i - 1]} と {seen[i]}")
    if not any(a <= 0 <= b for a, b in seen):
        ng.append("導入日当日（0日）がどの範囲にも入っていません")
    return ng


def load_freq() -> dict:
    """設定を読む。★壊れていたら丸ごと捨てて既定値で続ける★"""
    try:
        with open(FREQ_PATH, encoding="utf-8") as f:
            got = json.load(f)
    except FileNotFoundError:
        # ★消えたことに気づけるように知らせる★（依頼181のP2）
        print(f"★間隔の設定がありません（既定値で続けます）: {FREQ_PATH}★")
        return FREQ_DEFAULT
    except Exception as e:                # noqa: BLE001
        print(f"★間隔の設定を読めません（既定値で続けます）: {e}★")
        return FREQ_DEFAULT
    bad = freq_problems(got)
    if bad:
        print("★間隔の設定が壊れています（既定値で続けます）★")
        for b in bad:
            print("  -", b)
        return FREQ_DEFAULT
    return got


def parse_release(release: str):
    """導入日を読む → (年月日, 精度) か (None, "") 。

    ★カレンダーに無い日付で落ちない★（2026-08-13・依頼181のP1）
      「2026-02-30」は正規表現には通るが date() が例外を投げる。
      以前はここで**候補列挙そのものが止まって**いた。
      読めない値は「不明」として扱う（新台と推測しない・必ず見に行く）。
    """
    m = re.match(r"^(\d{4})-(\d{2})(?:-(\d{2}))?$", str(release or "").strip())
    if not m:
        return None, ""
    try:
        if m.group(3):
            return _dt.date(int(m.group(1)), int(m.group(2)),
                            int(m.group(3))), "day"
        return _dt.date(int(m.group(1)), int(m.group(2)), 1), "month"
    except ValueError:
        return None, ""


def has_unconfirmed(slug: str, detail: dict | None = None) -> bool:
    """★その記事に、まだ中身の無い欄が残っているか★（2026-09-21・台帳#702）

    ★★判定は `_pending_check` の1か所★★（2026-09-21・Codexの指摘）＝
    ★直す前は決まり文句を3つ書き写していた★。ところが記事を作る側は
    表のセルに `"確認中"` とも書くし、`_units` は
    「値が確認できていないため掲載していません」「出典で食い違い」なども
    ★あとで埋まってよい欄★として扱う。
    ＝その形だけが残った機種は、★育成から永久に外れる★。
    ★実測（2026-09-21・16機種）★＝本物の判定へ替えても答えは全部同じ。

    ★空文字は数えない★＝`_pending_check("")` は True を返すので、
    そのまま数えると**どの記事も永久に空欄あり**になる。
    """
    if detail is None:
        path = os.path.join(DETAILS, f"{slug}.json")
        if not os.path.exists(path):
            return False
        try:
            detail = _sj.read_json(path, expect=dict)
        except Exception:                                    # noqa: BLE001
            return False

    def _walk(o) -> bool:
        if isinstance(o, str):
            return bool(o.strip()) and _pending_check(o)
        if isinstance(o, dict):
            return any(_walk(v) for v in o.values())
        if isinstance(o, (list, tuple)):
            return any(_walk(v) for v in o)
        return False

    return _walk(detail)


def retry_with_calendar(vo: dict, url: str, near: str, again, lookup=None) -> dict:
    """★機種ページが「未定」で本人性が止まったら、DMMの導入カレンダーの日付で1回だけ確かめ直す★

    （2026-11-11・運営者の判断「2A」）＝カレンダーの日付で公開した機種が、機種ページに日付が載るまで毎朝止まらないように。
    カレンダーで見つからなければ（延期で4か月より先・読めない月がある）今までどおり止まって2AIへ問いが出る。
    """
    import add_machine_run as _amr_c
    import dmm_machine as _dm_c
    if not any(_dm_c.RELEASE_UNDECIDED_MARK in str(p) for p in (vo or {}).get("problems") or []):
        return vo
    mid = _amr_c._dmm_machine_id(url)
    cal = (lookup or _amr_c.calendar_lookup)(mid, near) if mid else ""
    # ★★カレンダーの日付は、2AIが「その日付で正しい」と決めたときだけ使う★★（2026-12-20・運営者の判断「A」＝
    #   受け取るかは use_calendar_day が release_verdict を見て決める）。使えなければ候補を問いへ渡す
    # ★候補が空でも呼ぶ★（前に受け取った日付をここで消す・Codex review421）
    if mid and _dm_c.use_calendar_day(mid, cal):
        _log(f"  機種ページは未定なので、DMMの導入カレンダーの日付（{cal}・2AIが正しいと確かめ済み）で確かめ直します")
        return again()
    if cal and mid:
        return dict(vo, calendar_candidate={"machine_id": mid, "day": cal})
    return vo


def grow_scope_problem(m: dict) -> str:
    """★育てる対象か★を決める**唯一の場所**（空文字＝対象）

    ★★2026-09-21に広げた（台帳#702）★★＝直す前は
    「区分がちょうど `AUTO_PENDING`」だけだった。
    ＝★検索に載った瞬間に、この処理が見なくなる★。
    ところが記事直し（更新タスクのSTEP 1）は**消す・言い換えるだけ**で、
    空の欄を埋められない。
    ＝★載ったあとは、どの自動タスクからも中身を足せなかった★
    （実測＝13機種・空の欄が合計91件）。

    ★いまの決まり★＝
      ・`AUTO_PENDING`   … 対象（検索に載せるのが目的）
      ・`AUTO_INDEXABLE` … ★空の欄が残っているあいだは対象★
      ・それ以外（旧形式）… 対象外（`grow_legacy` の担当）
    ★空の欄が無くなったら外れる★＝際限なく見に行かないため。
    ★★ただし導入前と新台期間（導入後30日まで）は、空の欄が無くても対象★★（2026-11-10）＝
      朝の点検（STEP 1）は新台期間の機種を「育成が毎日見ているから」と候補から外している。
      空の欄が無くなった新台はどちらからも見られず、新しい解析や訂正が入らなかった
      （書く3欄を埋められるようにしたので、これから起きやすくなる）。
    """
    try:
        cls = _pdz.machine_class(m)
    except _pdz.DecisionError as e:
        return f"いまの判定書が壊れています: {e}"
    if cls == "AUTO_PENDING":
        return ""
    if cls == "AUTO_INDEXABLE":
        if has_unconfirmed(str(m.get("slug") or "")):
            return ""
        if in_new_window(str(m.get("release_date") or ""), _dt.date.today()):
            return ""
        # ★★確定値が変わった新台は、空欄が無くても育てる★★（2026-11-10・Codexの5回目の洗い出し）＝
        #   担当の点検表（STEP 1-T）で値を直すときは確定値へ記録して育成に任せるので、ここで断ると
        #   全欄が埋まった新台では訂正が記事へ届かなかった。読めないときも育てる側へ倒す（confirmed_drift と同じ）
        try:
            if confirmed_drift(str(m.get("slug") or "")):
                return ""
        except Exception:                 # noqa: BLE001
            return ""
        return "育てる対象ではありません（中身の無い欄が残っていません・確定値も変わっていません）"
    return f"育てる対象ではありません（いまの区分: {cls}）"


def interval_days(release: str, today, conf=None) -> int:
    """その機種を何日おきに見るか。

    ★月までしか分からない導入日は、日を勝手に補わない★
      月初を仮の日付にすると、最大30日早く「導入後」扱いになる。
      月精度は専用の間隔（既定3日）で見る。
    """
    conf = conf or load_freq()
    day, prec = parse_release(release)
    if not day:
        return int(conf.get("default_interval_days") or 7)
    if prec == "month":
        return int(conf.get("month_interval_days") or 3)
    off = (today - day).days
    for rg in conf.get("ranges") or []:
        if int(rg["from_days"]) <= off <= int(rg["to_days"]):
            return int(rg["interval_days"])
    return int(conf.get("default_interval_days") or 7)


NEW_MACHINE_DAYS = 30             # ★新台と呼ぶのは導入後この日数まで★


def is_new_machine(release: str, today, days: int = NEW_MACHINE_DAYS) -> bool:
    """いま「新台期間」か（導入日当日を0日目として days 日目まで）。

    ★これは「新台タスクが面倒を見る範囲」★（2026-08-13・運営者の方針）
      新台期間のあいだは新台タスクが育て、過ぎたら更新タスクの通常ローテへ回す。
      そうしないと新台が優先の上位に居座り続け、既存機種が永久に回らない。

    ★月までしか分からない導入日は、日を勝手に補わない★
      「2026-09」に月初を当てると最大30日早く終わってしまう。
      月全体を導入されうる期間として扱い、**月末＋30日**までを新台期間とする
      （月末を導入日として保存するわけではない。判定のときだけ使う）。

    ★導入前は新台期間に入れない★＝そちらは公開と育成の担当。
      ここは「導入後に人手で厚くする番が来るか」を決めるための線。
    """
    start, prec = parse_release(release)
    if not start:
        return False                       # 読めない＝新台と推測しない
    if prec == "day":
        end = start + _dt.timedelta(days=days)
    else:
        nxt = _dt.date(start.year + (start.month == 12),
                       (start.month % 12) + 1, 1)
        end = (nxt - _dt.timedelta(days=1)) + _dt.timedelta(days=days)
    return start <= today <= end


def in_new_window(release: str, today) -> bool:
    """★導入前か、新台期間（is_new_machine）か★＝育成が空の欄が無くても見続ける範囲（2026-11-10）

    ★導入日が読めなければ False★（新台と推測しない＝今までどおり空の欄で決める）。
    """
    start, _prec = parse_release(release)
    if not start:
        return False
    return today < start or is_new_machine(release, today)


def due(slug: str, release: str, today, state: dict, conf=None) -> bool:
    """今日その機種を見るか（★前に見た日が分からなければ見る★）。"""
    seen, prec = parse_release(str((state or {}).get(slug) or ""))
    if not seen or prec != "day":
        return True                        # 記録が無い・壊れている＝見る
    return (today - seen).days >= interval_days(release, today, conf)


# ★見に行った日の控えは、共有の state.json とは別に持つ★
#   （2026-08-13・依頼181のP0）以前は state.json 全体を読んで書き戻していたので、
#   ★一時的に読めなかっただけで、他タスクの履歴をまとめて消す★恐れがあった
#   （読めない＝空扱い → そこへ自分の分だけ足して全体を上書き）。
#   この控えは消えても再確認が増えるだけなので、専用ファイルに分ける。
import os as _os_lp                 # noqa: E402
import sys as _sys_lp               # noqa: E402
_sys_lp.path.insert(0, _os_lp.path.dirname(_os_lp.path.abspath(__file__)))
import local_paths as _lp           # noqa: E402
STATE_PATH = _lp.doc("grow_check.json")
# ★★2AIが「この内容は落としてよい」と決めた控え★★（2026-10-02）
LOSS_STORE = _lp.doc("grow_loss_accepted.json")
MIN_LOSS_WHY = 15


PROBE_STATE = _lp.doc("grow_sources.json")


def _probe_state() -> dict:
    """機種ごとに「前回見た出典URL」を持つ（軽い様子見に使う）。"""
    try:
        with open(PROBE_STATE, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except Exception:                     # noqa: BLE001
        return {}


def remember_sources(slug: str, urls: list) -> bool:
    """見た出典URLを控える。★読めないときは書かない★"""
    if not urls:
        return False
    try:
        got = {}
        if os.path.exists(PROBE_STATE):
            try:
                with open(PROBE_STATE, encoding="utf-8") as f:
                    got = json.load(f)
                if not isinstance(got, dict):
                    got = {}
            except Exception as e:        # noqa: BLE001
                print(f"  出典の控えを読めません（書きません）: {e}")
                return False
        # ★★指紋はここでは触らない★★（2026-09-06・Codexの指摘1）
        #   ★ここは下見でも、あとで失敗しても通る場所★なので、
        #   ここで指紋を控えると★記事は古いままなのに「反映済み」★になる
        #   （実害＝下見しただけの prskkm に指紋が入っていた）。
        #   指紋を控えるのは `remember_confirmed()`＝書けたときだけ。
        #   ★前に控えた指紋は消さない★（消すと毎日やり直しになる）
        _was = got.get(slug) if isinstance(got.get(slug), dict) else {}
        got[slug] = {"urls": sorted(set(str(u) for u in urls))}
        if _was.get("cv"):
            got[slug]["cv"] = _was["cv"]
            got[slug]["rules"] = _was.get("rules") or ""
        if _was.get("gone"):
            got[slug]["gone"] = _was["gone"]     # ★見送った項目の印も残す★（remember_gone）
        tmp = f"{PROBE_STATE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, indent=1)
        os.replace(tmp, PROBE_STATE)
        return True
    except Exception as e:                # noqa: BLE001
        print(f"  出典を控えられません（続けます）: {e}")
        return False


def remember_confirmed(slug: str, fp: str = "") -> bool:
    """★2AIの確定値を「記事に反映できた」と控える★（2026-09-06）

    ★呼んでよいのは、実際に書けた／読み比べて足すものが無いと
      分かったときだけ★。
    ★下見や失敗のあとに呼ぶと、記事が古いまま「反映済み」になる★。

    ★★`fp` は「記事に使った指紋」を渡す★★（2026-09-06・Codexの指摘2）
      ★直す前はここで最新を取り直していた★ので、
      書き込み検査のあとに確定値が更新されると
      ★記事には古い値・控えには新しい指紋★になり、
      その分が二度と反映されなかった。
      ★渡されなければ控えない★（取り直さない＝fail-closed）。
    """
    fp = str(fp or "")
    if not fp:
        # ★分からないときは控えない★＝次回も「変わった」として働く
        return False
    try:
        got = {}
        if os.path.exists(PROBE_STATE):
            with open(PROBE_STATE, encoding="utf-8") as f:
                got = json.load(f)
            if not isinstance(got, dict):
                got = {}
        _row = got.get(slug) if isinstance(got.get(slug), dict) else {}
        _row = dict(_row)
        _row["cv"] = fp
        _row.pop("gone", None)      # ★見送った項目の印は、書けた回に外す★（remember_gone）
        # ★どの決まりで書いたかも残す★（決まりを変えたら調べ直すため）
        _row["rules"] = GROW_RULES_VERSION
        got[slug] = _row
        tmp = f"{PROBE_STATE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, indent=1)
        os.replace(tmp, PROBE_STATE)
        return True
    except Exception as e:                # noqa: BLE001
        print(f"  確定値の控えを書けません（続けます）: {e}")
        return False


def confirm_and_remember(rows: list, slug: str) -> bool:
    """★読み比べたページの基準を進める★（2026-09-06）

    ★★確定値の指紋とは分けた★★（2026-09-06・Codexの指摘4）＝
    以前はここで指紋も控えていたが、この関数は `probe_rows` が要る。
    ★軽い様子見をしていない日は、記事を正しく書いても控えられず★、
    次回もう一度ぜんぶやり直していた（説明と実装が食い違っていた）。
    指紋は `remember_after_write()` が担当する。
    """
    return _pp.confirm(rows)


def remember_gone(slug: str, gone) -> bool:
    """★出典から記録した文が消えて見送った項目を、次回まで覚える★（2026-11-24・Codexの7回目の指摘2）

    ★下見でも書く★＝「次回も確かめ直す」の印なので、書いても記事は変わらない。
    外すのは remember_confirmed（記事に反映できた回）だけ。読めない・書けないときは続ける。
    """
    gone = sorted({str(g) for g in (gone or []) if g})
    if not gone:
        return False
    try:
        got = {}
        if os.path.exists(PROBE_STATE):
            with open(PROBE_STATE, encoding="utf-8") as f:
                got = json.load(f)
            if not isinstance(got, dict):
                got = {}
        _row = dict(got.get(slug) if isinstance(got.get(slug), dict) else {})
        _row["gone"] = gone
        got[slug] = _row
        tmp = f"{PROBE_STATE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, indent=1)
        os.replace(tmp, PROBE_STATE)
        return True
    except Exception as e:                # noqa: BLE001
        print(f"  見送った項目を控えられません（続けます）: {e}")
        return False


def remember_after_write(slug: str, cv_used: str) -> bool:
    """★書けたときに、確定値の指紋を控える★（2026-09-06）

    ★`probe_rows` の有無に関係なく控える★＝
    「実際に書けた」「読み比べて足すものが無い」と分かった時に呼ぶ。
    ★渡す指紋は、記事を組み立てるときに実際に読んだもの★（競合よけ）。
    """
    return remember_confirmed(slug, cv_used)


def last_checked() -> dict:
    """slug → 最後に見に行った日（YYYY-MM-DD）。"""
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            got = json.load(f)
        got = (got or {}).get("last_checked")
        return got if isinstance(got, dict) else {}
    except Exception:                     # noqa: BLE001
        return {}


def mark_checked(slug: str, today) -> bool:
    """今日見たことを控える。★書けなくても処理は止めない★

    控えられなければ、その機種は翌日また見に行くだけ（安全側）。
    ★一時ファイルの名前を重ねない★＝同時に走っても互いを壊さない。
    """
    try:
        got = {}
        if os.path.exists(STATE_PATH):
            try:
                with open(STATE_PATH, encoding="utf-8") as f:
                    got = json.load(f)
                if not isinstance(got, dict):
                    got = {}
            except Exception as e:        # noqa: BLE001
                # ★読めないときは書かない★（消してしまわないため）
                print(f"  見に行った日の控えを読めません（書きません）: {e}")
                return False
        got.setdefault("_why", "★育てる処理を見に行った日★（2026-08-13・台帳#346）"
                               "。導入日からの距離で間隔を変えるために使う。"
                               "消えても困らない（その機種を翌日また見るだけ）")
        got.setdefault("last_checked", {})[slug] = today.isoformat()
        tmp = f"{STATE_PATH}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_PATH)
        return True
    except Exception as e:                # noqa: BLE001
        print(f"  見に行った日を控えられません（続けます）: {e}")
        return False


def last_tried() -> dict:
    """slug → 最後に --apply を試した日（書けたかどうかに関係なく）。読めなければ空。"""
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            got = json.load(f)
        got = (got or {}).get("last_tried")
        return got if isinstance(got, dict) else {}
    except Exception:                     # noqa: BLE001
        return {}


def mark_tried(slug: str, today) -> bool:
    """★--apply を試した日を控える★（2026-11-25・Codexの指摘＝先に見る組の中の順番に使う）

    先に見る組（見送り・2AIの新しい答え）の中で、前の日に試した機種を後ろへ回し、
    詰まった機種が毎朝先頭を占めて、まだ試していない答えに届かなくなるのを防ぐ。
    ★書けなくても処理は止めない★（順番が機種一覧の並びに戻るだけ）。
    """
    try:
        got = {}
        if os.path.exists(STATE_PATH):
            try:
                with open(STATE_PATH, encoding="utf-8") as f:
                    got = json.load(f)
                if not isinstance(got, dict):
                    got = {}
            except Exception as e:        # noqa: BLE001
                print(f"  試した日の控えを読めません（書きません）: {e}")
                return False
        got.setdefault("last_tried", {})[slug] = today.isoformat()
        tmp = f"{STATE_PATH}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_PATH)
        return True
    except Exception as e:                # noqa: BLE001
        print(f"  試した日を控えられません（続けます）: {e}")
        return False


def targets(rows: list, today=None, state: dict = None,
            conf=None, broken: list = None, tried: dict = None) -> list:
    """育てる対象（`AUTO_PENDING` の機種のうち、今日見る日のもの）。

    ★外したものを `broken` に入れて返す★（2026-08-27・Codexの指摘13）
      ★直す前は黙って飛ばしていた★ので、判定書が壊れた機種は
      **永久に候補から消え、全体は exit 0 のまま**だった。
      ＝誰も気づけない（★飛ばしたことを黙らない★）。
    ★★前回見送った項目がある機種・2AIの確定値が変わった機種は、間隔を待たずに先頭で見る★★
      （2026-11-25・運営者「見送られたことは次優先的に処理」「順番回ってくるまで放置とかないように」）＝
      直す前は、書けた日に見た日を控えるので、見送った項目（gone）や翌日の2AIの答えがあっても
      導入から61日を過ぎた機種は7日後まで候補に出なかった（実例＝ssb1 が11/19に天井4件を見送り、次は11/26）。
      判定は confirmed_drift の1か所（見送りの印・確定値の指紋・育て方の決まりの版）。読めなければ先に見る側へ倒す。
      ★先に見る組の中は、最後に試した日（tried）の古い順★（Codexの指摘＝詰まった機種が毎朝先頭を占めない・
      まだ試していない機種が先。同じ日なら機種一覧の並び）。
    """
    first, out = [], []
    for m in rows:
        prob = grow_scope_problem(m)
        if prob:
            if broken is not None and "判定書が壊れています" in prob:
                broken.append(f"{m.get('slug')}: {prob[:70]}")
            continue                       # 壊れているものは別途 audit が拾う
        if today is not None:
            try:
                _drift = confirmed_drift(m["slug"])
            except Exception:              # noqa: BLE001
                _drift = True
            if _drift:
                first.append(m["slug"])
                continue
            if not due(m["slug"], str(m.get("release_date") or ""),
                       today, state or {}, conf):
                continue
        out.append(m["slug"])
    _tr = tried or {}
    first.sort(key=lambda s: str(_tr.get(s) or ""))
    return first + out


# ★育てても持ち越す控え★（2026-08-16・依頼213の指摘2／台帳#376）
#   ここに無いものは、育てるたびに identity を作り直す過程で落ちる。
_CARRY_PLAIN = ("_legacy_evidence_ref", "_legacy_official_product_url")
#   ★型式名は「今の材料と食い違わないこと」を確かめてから持ち越す★
_CARRY_CODE = (("regulatory_model_code", "_model_code_sources"),
               ("observed_model_code", "_observed_model_code_sources"))


def _carry_identity(old: dict, new: dict) -> list:
    """★確かめ済みの控えを、育てたあとの identity へ持ち越す★

    ★なぜ要るのか（2026-08-16・台帳#376）★
      規約でP-WORLDと一撃を出典から外したので、**当時2つの出典で
      確かめた型式名が、いま集め直すと1つ以下しか出てこない**
      （実データ: 5機種がこの形）。作り直しに任せると
      「型式名が取れなくなりました」で育てられなくなる。

    ★当時の確認は本物★（Codexも検定番号について同じ結論）なので値は残す。
    ★ただし黙って上書きしない★＝
      **いま集めた材料が別の値を出したら止める**（URLの使い回し・別機種の
      ページに変わった、という本当に危ない形はここで捕まえる）。
      材料が黙っているとき（出典が読めなくなった）だけ持ち越す。
    """
    ng = []
    if not isinstance(new, dict) or not isinstance(old, dict):
        return ng
    for k in _CARRY_PLAIN:
        if old.get(k):
            new[k] = old[k]

    def _code(d):
        """★型式名は採用値と観測値のどちらかに入る★（欄をまたいで見る）

        （2026-08-16・依頼214の指摘1）
        欄ごとに比べていたので、**昔の採用値Aと今の観測値B**が
        別々の欄に同居して素通りしていた（逆向きも同じ）。
        型式名は機種に1つなので、欄ではなく**値**で比べる。
        """
        for k, s in _CARRY_CODE:
            if d.get(k):
                return k, d[k], s
        return "", "", ""

    ok_key, want, want_src = _code(old)
    if not want:
        return ng
    new_key, got, _ = _code(new)
    import claim_identity as _ci
    if got and _ci.normalize_core(got) != _ci.normalize_core(want):
        # ★別の型式名が出てきた＝別機種のページに変わった疑い★
        ng.append(f"型式名が変わっています（{want!r} → {got!r}）"
                  "／★別機種のページに変わった疑い★")
        return ng
    if got:
        # ★同じ値（書き方の違いは吸収）★
        #   ★昔と同じ欄・同じ書き方に寄せる★（2026-08-16・依頼215の指摘1）
        #   ここで今の欄（観測値）に置き換えると、
        #   そのあとの identity_same が「採用値が取れなくなりました」で
        #   止める（実測で再現）。同じ値なのだから、昔の採用をそのまま保つ。
        for k, _s in _CARRY_CODE:
            new.pop(k, None)
            if k != ok_key:
                new.pop(_s, None)
        new[ok_key] = want
        if old.get(want_src):
            new[want_src] = old[want_src]
        if old.get("identity_tier"):
            new["identity_tier"] = old["identity_tier"]
        return ng
    # 材料が黙っている（出典が読めなくなった晩）＝昔の採用を維持する
    new[ok_key] = want
    if old.get(want_src):
        new[want_src] = old[want_src]
    for k, s in _CARRY_CODE:
        if k != ok_key:
            new.pop(k, None)
            new.pop(s, None)
    # ★当時の確からしさも維持する★（2026-08-16・依頼214の指摘2）
    #   いま集め直すと独立2出典がそろわないので、作り直した identity は
    #   必ず CATALOG_BOUND に落ちる。**型式名だけ戻して段だけ落とす**のは
    #   当時の確認を半分否定することになるので、段も一緒に戻す。
    #   ★下げないのではなく「当時の採用をそのまま維持する」★
    if old.get("identity_tier"):
        new["identity_tier"] = old["identity_tier"]
    return ng


def release_refined(old: str, new: str) -> bool:
    """★「月だけ」→「日まで」は食い違いではない★（2026-08-21・台帳#441）

    ★なぜ1か所にまとめたか★
      同じ判断が2か所に要るのに、片方（verify のあと）にしか入っていなかった。
      そのため identity の不変検査（identity_same）が
      「登場年月が変わっています（'2026-08' → '2026-08-17'）」で止め、
      ★garei_zero_re が育てられないままだった★（実データで再現）。
      ＝★同じ規則を2か所に書かない★。

    ★見るのは形だけ★＝新しい値が古い値の続きになっているか。
      意味の判断（本当に同じ導入日か）はしていない。
      月が変わっていれば続きにならないので通らない。

    ★片側だけの細分化しか認めない★＝「日まで」→「月だけ」は通さない
      （分かっていたことが分からなくなるのは、ただの後退）。
    """
    o, n = str(old or ""), str(new or "")
    return len(o) == 7 and n.startswith(o + "-") and len(n) == 10


def month_of_confirmed_day(day: str, page: str, url: str, verdict=None, lookup=None) -> bool:
    """★機種ページが年月まで（page）で、登録の日付（day）を2AIが確かめ済みか★（2026-12-27・朝の更新タスク）

    DMMの機種ページが「2027年01月下旬予定」のように日を書かない新台は、2AIが確かめたカレンダーの日付（1月25日）で
    公開する。育成は機種ページの「2027-01」と比べて「登場年月が変わっています」と止まり、日が載るまで何も育たなかった（dmm_5172）。
    ★通すのは次が全部そろうときだけ★＝page が年月・day がその月の日付・その機種の番号と日付への判断が CONFIRM
    （判断の読み方は夜の新台と同じ release_verdict.month_verdict の1か所。UNDECIDED・判断なし・読めないときは通さない）。
    ★そのうえで、いまの導入カレンダーも同じ日付を出していること★（Codexの指摘）＝判断の CONFIRM は切れないので、
    カレンダーだけが別の日に変わったとき（延期）に、前の日付のまま育て続けないように。読めない・見つからないときも通さない。
    """
    d, p = str(day or ""), str(page or "")
    if not re.fullmatch(r"20\d\d-\d\d", p) or not re.fullmatch(r"20\d\d-\d\d-\d\d", d) or not d.startswith(p + "-"):
        return False
    import add_machine_run as _amr_md
    mid = _amr_md._dmm_machine_id(url)
    if not mid:
        return False
    if verdict is None:
        import release_verdict as _rv_md
        verdict = _rv_md.month_verdict
    if verdict(mid, d, p) != "CONFIRM":
        return False
    return (lookup or _amr_md.calendar_lookup)(mid, d) == d


# ★★本人性の段の強さ★★（2026-10-29）＝型式名が独立2出典で採れると BOUND → CODE_MATCHED に上がる。
#   ★上がるのは確認が強くなっただけ★なので止めない（落ちるのは今までどおり止める）。
#   ゴジラ対エヴァ2（dmm_5119）が段が上がっただけで育成が止まっていた（10/29）
_TIER_RANK = {"CATALOG_BOUND": 1, "CATALOG_CODE_MATCHED": 2}
# ★★2AIが「同じ機種の表記の変化」と決めたら受け取ってよい項目★★（2026-10-29）
#   ★URL・型式名・移行前の記録は受け取らない★（変われば別の機種を疑う）
#   ★★導入日（market_release_date）は受け取る★★（2026-11-10・運営者「更新されないページ他にもないの？」）＝
#     直す前は導入日が延期されると育成が「自動では直しません」で止まり、問いも出ず、
#     古い導入日のまま「近日導入」や新台の札が出続けた。同じDMMの機種ページで日付だけ変わったなら
#     延期かを2AIが決め、受け取ったら新しい導入日で記事と機種行を作り直す（DMMの値が正＝決まり）。
IDENTITY_ACCEPTABLE = ("manufacturer_id", "announced_name", "market_release_date")
IDENTITY_STORE = _lp.doc("grow_identity_accepted.json")
MIN_IDENTITY_WHY = 15


def identity_change_problems(dec) -> list:
    """★本人性の表記の変化を受け取る決定の形★（言うだけでは通さない）"""
    if not isinstance(dec, dict):
        return ["決定ファイルが辞書ではありません"]
    ng = []
    if not re.fullmatch(r"[a-z0-9_]+", str(dec.get("slug") or "")):
        ng.append("slug が英小文字・数字・下線ではありません")
    if dec.get("field") not in IDENTITY_ACCEPTABLE:
        ng.append(f"field は {'・'.join(IDENTITY_ACCEPTABLE)} のどれかです（URL・型式名は受け取りません）")
    if dec.get("field") == "market_release_date":
        for k in ("before", "after"):
            if not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", str(dec.get(k) or "")):
                ng.append(f"導入日の {k} は YYYY-MM か YYYY-MM-DD で書きます")
    for k in ("before", "after"):
        if not isinstance(dec.get(k), str) or not dec.get(k).strip():
            ng.append(f"{k}（変わる前／後の値そのまま）が空です")
    if dec.get("before") == dec.get("after"):
        ng.append("before と after が同じです")
    if _cv.judges_exact(dec.get("by")) is not True:
        ng.append("判断者は claude,codex（代役なら claude-agent-a,claude-agent-b）の組だけです")
    if len(str(dec.get("why") or "").strip()) < MIN_IDENTITY_WHY:
        ng.append(f"理由（why）が{MIN_IDENTITY_WHY}字に足りません")
    return ng


def identity_accepted(slug: str, store: str = "") -> frozenset:
    """★その機種で2AIが受け取った表記の変化★＝{(項目, 前, 後)}（★読むたびに同じ条件を確かめる★）

    ★控えが読めなければ例外★（呼ぶ側は何も受け取らない＝止める側へ倒す）
    """
    st = store or IDENTITY_STORE
    if not os.path.isfile(st):
        return frozenset()
    with open(st, encoding="utf-8") as f:
        got = json.load(f)
    rows = (got.get(slug) if isinstance(got, dict) else None) or []
    out = set()
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and not identity_change_problems(dict(r, slug=slug)):
            out.add((r["field"], r["before"], r["after"]))
    return frozenset(out)


def accept_identity(path: str, store: str = "") -> int:
    """★2AIの「同じ機種の表記の変化」を控える★（--accept-identity <決定ファイル>）"""
    try:
        dec = _sj.read_json(path, expect=dict)
    except Exception as e:                # noqa: BLE001
        print(f"★決定ファイルが読めません: {e}★")
        return 1
    ng = identity_change_problems(dec)
    if ng:
        for x in ng:
            print("  ✗ " + x)
        return 1
    st = store or IDENTITY_STORE
    try:
        with open(st, encoding="utf-8") as f:
            got = json.load(f)
        got = got if isinstance(got, dict) else {}
    except FileNotFoundError:
        got = {}
    rows = [r for r in (got.get(dec["slug"]) or []) if isinstance(r, dict)]
    if dec["field"] == "market_release_date":
        # ★★導入日は新しい受け取りで前の受け取りを差し替える★★（2026-11-10・Codexの指摘＝実害）＝
        #   延期が2回あり、1回目を当てる前に2回目を受け取ると、後の値が2つになって accepted_release が
        #   どちらとも決められず、同じ問いが繰り返された。導入日は「いちばん新しい2AIの決定」が正。
        rows = [r for r in rows if not (r.get("field") == "market_release_date"
                                        and r.get("before") == dec["before"])]
    rows.append({"field": dec["field"], "before": dec["before"], "after": dec["after"],
                 "by": dec["by"], "why": dec["why"],
                 "at": _dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")})
    got[dec["slug"]] = rows
    tmp = st + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(got, f, ensure_ascii=False, indent=1)
    os.replace(tmp, st)
    _log(f"育成: {dec['slug']} の本人性の表記の変化を受け取りました（{dec['field']}: {dec['before']} → {dec['after']}・{dec['by']}）")
    print(f"控えました: {dec['slug']} {dec['field']}（{dec['before']} → {dec['after']}）。次の育成で止めません")
    return 0


def identity_same(old: dict, new: dict, accepted=frozenset()) -> list:
    """本人性が変わっていないか（★変わっていたら育てない★）。

    ★例外は2つだけ★＝段が上がった（確認が強くなった）／2AIが受け取った表記の変化（accepted）
    """
    ng = []
    for k, jp in (("manufacturer_id", "メーカー"),
                  ("regulatory_model_code", "型式名"),
                  ("announced_name", "公式の機種名"),
                  ("official_product_url", "公式URL"),
                  # ★登場年月も不変★（2026-08-05・Codex102回目の指摘3。
                  #   仕様に書いていたのに比べていなかった＝公式の誤抽出や
                  #   一時的な表記変更で「打てる時期」を書き換えられた）
                  ("market_release_date", "登場年月"),
                  # ★1出典しか無い型式の観測値も不変★（2026-08-16・依頼213）
                  #   記事には出ないが同定の手がかり。育てるたびに
                  #   落ちると、確かめ直せない機種の唯一の材料が消える。
                  ("observed_model_code", "観測した型式名"),
                  # ★確からしさの段も不変★（2026-08-16・依頼214の指摘2）
                  #   型式名だけ戻して段が落ちると、当時の確認を半分否定する。
                  ("identity_tier", "本人性の段"),
                  # ★移行前に確かめた記録も不変★（台帳#376）
                  #   ★検定番号はDMMには無い★ので、これが唯一の記録。
                  ("_legacy_evidence_ref", "移行前に確かめた記録"),
                  ("_legacy_official_product_url", "移行前の機種ページURL")):
        a, b = (old or {}).get(k), (new or {}).get(k)
        if a and b and a != b:
            # ★月だけ→日まで、は食い違いにしない★（台帳#441）
            if k == "market_release_date" and release_refined(a, b):
                continue
            if k == "identity_tier" and _TIER_RANK.get(b, 0) > _TIER_RANK.get(a, 99):
                continue
            if (k, a, b) in accepted:
                continue
            ng.append(f"{jp}が変わっています（{a!r} → {b!r}）")
        if a and not b:
            ng.append(f"{jp}が取れなくなりました（登録済み: {a!r}）")
    return ng


def apply_accepted_identity(name: str, maker: str, accepted) -> tuple:
    """★2AIが受け取った表記の変化を当てた (機種名, メーカー)★（前の値が登録と完全一致するときだけ）

    ★1回だけ当てる・続けて当てない★（Codex review c299 の1）＝「A→B」を当てたあとに「B→A」も受け取っていると、
    続けて当てて元へ戻り、確かめ直しで止まり続けた。★見るのは登録の値だけ★。
    同じ前の値に後の値が2つ以上あれば、どれとも決められないので当てない（確かめ直しで止まり、問いが出る）
    """
    out = {"manufacturer_id": maker, "announced_name": name}
    for fld, cur in (("manufacturer_id", maker), ("announced_name", name)):
        afters = {a for f, b, a in (accepted or ()) if f == fld and b == cur}
        if len(afters) == 1:
            out[fld] = afters.pop()
    return out["announced_name"], out["manufacturer_id"]


def maker_change_questions(slug: str, maker: str, problems) -> list:
    """★DMMの確かめ直しで「メーカーが食い違います」となったら、受け取るかを2AIへ問う★

    ★前と後の値をそのまま書く★＝受け取りの控えは (manufacturer_id, 前, 後) の完全一致でだけ効く。
    後の値は機種ページの表示名に「dmm:」を付けたもの（名簿に無い社の登録の形・dmm_discover.maker_conf）
    """
    import re as _re
    out = []
    for x in problems or []:
        m = _re.search(r"メーカーが食い違います（期待: .*? / 機種ページ: (.+?)）", str(x))
        if not m or not maker:
            continue
        after = "dmm:" + m.group(1).strip()
        if after == maker:
            continue
        out.append({"kind": "grow_identity", "slug": slug, "text":
                    f"★DMMの機種ページのメーカー表記が変わりました★（登録 {maker!r} / 機種ページ {m.group(1).strip()!r}）"
                    "／DMMの機種ページを読み、★同じ機種のメーカー表記の変化か★を2AIで決めてください（型式名・導入日・機種名が同じか）"
                    f"／同じ機種なら決定ファイル（slug={slug}・field=manufacturer_id・before={maker}・after={after}・by・why 15字以上）"
                    "を書いて python scripts/grow_machine.py --accept-identity <決定ファイル>"
                    "／★別の機種の疑いがあれば受け取らない★（育成は止まったまま・記事は無傷）"})
    return out


def accepted_release(old_release: str, accepted) -> str:
    """★2AIが受け取った導入日の変化を当てた導入日★（前の値が登録と完全一致し、後の値が1つに決まるときだけ）"""
    afters = {a for f, b, a in (accepted or ()) if f == "market_release_date" and b == old_release}
    return afters.pop() if len(afters) == 1 else old_release


def release_change_questions(slug: str, old_release: str, problems) -> list:
    """★DMMの導入日が登録と違って止まったら、延期として受け取るかを2AIへ問う★（2026-11-10）

    拾う形は2つ＝確かめ直しの「登場年月が機種ページと違います（機種ページ=X / 渡された値=Y）」と、
    同じ月の中の「登場年月が変わっています（A → B）」。★前の値は登録の導入日（old_release）そのまま★
    （受け取りの控えは (market_release_date, 前, 後) の完全一致でだけ効く）。
    """
    import re as _re
    out = []
    for x in problems or []:
        s = str(x)
        m = (_re.search(r"登場年月が機種ページと違います（機種ページ=(\d{4}-\d{2}(?:-\d{2})?) /", s)
             or _re.search(r"登場年月が変わっています（\S+ → (\d{4}-\d{2}(?:-\d{2})?)）", s))
        if not m or not old_release or m.group(1) == old_release:
            continue
        after = m.group(1)
        out.append({"kind": "grow_identity", "slug": slug, "text":
                    f"★DMMの機種ページの導入日が変わりました★（登録 {old_release} / 機種ページ {after}）"
                    "／DMMの機種ページを読み、★同じ機種の導入日の変更（延期・前倒し・日付の確定）か★を2AIで決めてください"
                    "（機種名・メーカー・型式名が同じか）"
                    f"／同じ機種なら決定ファイル（slug={slug}・field=market_release_date・before={old_release}・after={after}・by・why 15字以上）"
                    "を書いて python scripts/grow_machine.py --accept-identity <決定ファイル>"
                    "／★別の機種の疑いがあれば受け取らない★（育成は止まったまま・記事は無傷）"})
    return out


def release_undecided_questions(slug: str, old_release: str, problems, calendar=None) -> list:
    """★機種ページが「未定」で、導入カレンダーでも今の導入日を確かめられずに止まったら2AIへ問う★（2026-11-11・Codexの指摘）

    直す前は問いが出ず、育成が黙って止まり続けた（未定の失敗には段階の印が無く、導入日の変化の問いは変更後の日付を要する）。
    ★カレンダーに日付があるのに2AIの判断がまだ無い（calendar＝{machine_id, day}）ときは、その日付が正しいかを問う★
    （2026-12-20・運営者の判断「A」・release_verdict）。2AIが「未定」と決めた日付なら今までどおりの問い
    """
    import dmm_machine as _dmq
    import release_verdict as _rvq
    if not any(_dmq.RELEASE_UNDECIDED_MARK in str(x) for x in problems or []):
        return []
    _c = calendar if isinstance(calendar, dict) else {}
    if _c.get("machine_id") and _c.get("day"):
        if _rvq.verdict(_c["machine_id"], _c["day"]) != "UNDECIDED":
            return [{"kind": "grow_identity", "slug": slug,
                     "text": _rvq.question_text(slug, str(_c["machine_id"]), str(_c["day"]))
                     + f"／延期で別の日付が分かれば、今までどおり --accept-identity（slug={slug}・field=market_release_date）でも受け取れます"}]
        # ★カレンダーには日付があるが、2AIが「未定」と決めた★（Codex review420＝「カレンダーでも見つかりません」と書いていた）
        return [{"kind": "grow_identity", "slug": slug, "text":
                 f"★DMMの機種ページの導入日が「未定」です★（登録 {old_release or '不明'}）／導入カレンダーは {_c['day']} ですが、"
                 "2AIが「未定（延期など）」と判断済みです"
                 "／DMMの機種ページ・導入カレンダー（登録の月より先も）・なな徹などを2AIで読み、★延期・中止か・今の導入日はいつか★を決めてください"
                 f"／同じ機種の新しい導入日が見つかれば決定ファイル（slug={slug}・field=market_release_date・before={old_release}・after=新しい日・by・why 15字以上）"
                 "を書いて python scripts/grow_machine.py --accept-identity <決定ファイル>"
                 "／見つからなければ育成は止まったまま（記事は無傷・毎朝この問いが出る）"}]
    return [{"kind": "grow_identity", "slug": slug, "text":
             f"★DMMの機種ページの導入日が「未定」で、導入カレンダーでも見つかりません★（登録 {old_release or '不明'}）"
             "／DMMの導入カレンダー（登録の月より先も）と機種ページを2AIで読み、★延期・中止か・今の導入日はいつか★を決めてください"
             f"／同じ機種の新しい導入日が見つかれば決定ファイル（slug={slug}・field=market_release_date・before={old_release}・after=新しい日・by・why 15字以上）"
             "を書いて python scripts/grow_machine.py --accept-identity <決定ファイル>（次の朝、カレンダーをその月から探し直す）"
             "／見つからなければ育成は止まったまま（記事は無傷・毎朝この問いが出る）"}]


def identity_change_questions(slug: str, problems) -> list:
    """★表記の変化で止まったら、2AIへの問いにする★（受け取れる項目のときだけ）"""
    out = []
    for x in problems or []:
        if str(x).startswith(("メーカーが変わっています", "公式の機種名が変わっています")):
            out.append({"kind": "grow_identity", "slug": slug, "text":
                        f"★本人性の表記が変わりました★（{x}）／DMMの機種ページを読み、★同じ機種の表記の変化か★を2AIで決めてください"
                        "／同じ機種なら決定ファイル（slug・field＝manufacturer_id か announced_name・before・after＝括弧内の値そのまま・"
                        "by・why 15字以上）を書いて python scripts/grow_machine.py --accept-identity <決定ファイル>"
                        "／★別の機種の疑いがあれば受け取らない★（育成は止まったまま・記事は無傷）"})
    return out


def claims_grew(old_decision: dict, material: dict, accepted=()) -> list:
    """材料が「増えるだけ」か（★減る・変わるのは中止★）。

    ★これだけでは足りない★（2026-08-05・Codex102回目）
      claim ID は「天井のゲーム数」までしか表さないので、
      **800G → 999G の書き換えは同じIDのまま通ってしまう**。
      値そのものは `text_kept()` で見る（前に載っていた文が消えないこと）。

    ★★比べる相手を変えた（2026-08-23・台帳#461）★★
      前は「昔の濃さ一覧」と「今夜の濃さ一覧」を比べていた。
      濃さ一覧は**2AIが確定した値を意図的に外す**ので、
      ★2AIで確定させるほど「事実が消えた」と判定される★状態だった
      （実測: 喰霊-零-Re は6件確定させた晩に「3件消えた」で止まった）。

      いまは **「昔に裏取りできていたもの」が「今夜知っていること」に
      残っているか** を見る。左は濃さ一覧（＝当時ちゃんと裏が取れた分だけ）、
      右は回帰用の射影（＝2AIの確定値も含む）。
      ★左右で意味が違うのは意図的★＝濃さ一覧 ⊆ 知っていること なので、
      「当時確かめられた事実が今夜どこにも無い」ときだけ止まる。
      ★今夜の判定書どうしを比べてはいけない★（Codexの指摘）。

    ★もう作らない claim は損失に数えない★（RETIRED_CLAIMS）＝
      外した直後に「型式名が消えた」で全機種が止まるのを防ぐ。
    """
    old = [c for c in ((old_decision or {}).get("claims") or [])
           if c not in _pdz.RETIRED_CLAIMS]
    new = _pdz.regression_claims_from_material(material)
    lost = [c for c in old if c not in new]
    # ★★2AIが「落としてよい」と決めた事実は、消えても止めない★★（2026-10-19）
    #   ★1件の承認で1件だけ★（text_kept と同じ数え方）。控えの照合は
    #   accepted_lost_claims（記事の指紋・判断者・理由）が済ませてから渡す。
    _ok = {}
    for _x in (accepted or ()):
        _ok[_x] = _ok.get(_x, 0) + 1
    _rest = []
    for c in lost:
        if _ok.get(c, 0) > 0:
            _ok[c] -= 1
            continue
        _rest.append(c)
    lost = _rest
    # ★★書けるものは「消えた」ことにしない★★（2026-08-27・運営者の判断）
    #   ★ここには何も書かない★＝設定別の値から範囲を作れるかどうかは
    #   page_decision.derived_payout_range が決め、その結果は上の
    #   regression_claims_from_material に既に入っている。
    #   ★直す前は、記事の側だけで作っていたので、判定書が
    #     「基本スペックは未確認」と言うのに記事が書く食い違いになった★
    if lost:
        return [f"確認済みだった事実が消えます: {', '.join(sorted(lost)[:5])}"]
    return []


def confirmed_count(detail: dict) -> int:
    """確定して載っている中身の数（未確定の印は数えない）。"""
    def _n(x) -> int:
        # ★入れ子を最後までたどる★（表→行→欄→部分）
        if isinstance(x, tuple):
            body = x[1:] if (x and x[0] == CELL) else x
            return sum(_n(y) for y in body)
        return 0 if x == ANY else 1

    return sum(_n(u) for u in _units(detail))


_NAME_MARK = "\uE001"        # ★機種名の入る場所の目印★（本文に出ない字）


def confirmed_fingerprint(slug: str) -> str:
    """★2AIが確定させた値の「いまの姿」の指紋★（2026-09-05）

    ★何に使うか★＝出典が変わっていない日でも、
    **2AIが答えて記録した**なら、それは「変わった」。
    ★読めないときは空を返す★＝呼ぶ側は「変わった扱い」にする
    （fail-closed＝答えを取りこぼすより、余計に働くほうが安全）。
    """
    try:
        got = _cv.for_slug(slug)
    except Exception:                     # noqa: BLE001
        return ""
    if not isinstance(got, dict) or not got:
        return "empty"
    import hashlib as _hl
    # ★★控えの中身を丸ごと見る★★（2026-09-06・Codexの指摘3）
    #   ★直す前は 項目名・decided_at・value だけ★を見ていた。
    #   `merge_into()` は出典URLなども材料へ反映するのに、
    #   `decided_at` は日付までなので、★同じ日に値はそのままで
    #   出典URLだけ直すと指紋が変わらず、古い出典のまま見送られた★。
    #   ★並べ替えて書き出す★＝鍵の順番が違うだけで別物にしない。
    try:
        blob = json.dumps(got, ensure_ascii=False, sort_keys=True,
                          default=str)
    except Exception:                     # noqa: BLE001
        return ""                         # ★書き出せないなら「分からない」★
    return _hl.sha256(blob.encode("utf-8")).hexdigest()


# ★★育て方の決まりの版★★（2026-09-06・Codexの指摘）
#   ★決まりを変えたら、この日付を上げる★＝控えが一度無効になり、
#   すべての機種が次の回に調べ直される。
#   ★なぜ要るか★＝古い決まりで「書かずに指紋だけ控えた」機種は、
#   見送りの分岐で早期に戻るので `machine_row_drift()` まで届かず、
#   ★判定書が古いまま永久に見送られる★。
#   人が控えを消して回るのではなく、機械が気づくようにする。
GROW_RULES_VERSION = "2026-10-02"   # ★裏付けが強まって名乗りが外れる更新を通すようにした★


def has_confirmed(slug: str) -> bool:
    """★その機種に2AIの確定値が1件でもあるか★（2026-09-06・Codexの指摘3）

    ★`confirmed_drift()` と混ぜない★＝あちらは「前に書いたときから
    変わったか」。控えがまだ一度も無い機種は**変わった扱い**になるので、
    ★答えが1件も無い機種にも「答えが反映できていません」と出ていた★。
    ★読めないときは False★＝無い方に倒す（余計な警告を出さない）。
    """
    try:
        got = _cv.for_slug(slug)
    except Exception:                     # noqa: BLE001
        return False
    return bool(isinstance(got, dict) and got)


def confirmed_drift(slug: str, with_gone: bool = True) -> bool:
    """★前に書いたときから、2AIの確定値が変わったか★（2026-09-05）

    ★なぜ要るか（Codexの指摘1・自分で確かめた）★＝
    見送りの分岐は質問を出した直後に return するが、
    確定値を材料へ足す `merge_into` は**その約120行後**にある。
    ＝2AIが答えて記録しても、翌日も同じ分岐で戻るので★永久に届かない★。
    「質問する→答える→反映する」の輪が閉じていなかった。

    ★控えが無い／読めないときは True★（fail-closed＝働くほうへ倒す）。
    """
    now = confirmed_fingerprint(slug)
    if not now:
        return True
    _row = _probe_state().get(slug) or {}
    # ★★育て方の決まりが変わっていたら、必ず調べ直す★★（2026-09-06）
    #   ★これが無いと、古い決まりで控えた機種を人が消して回るしかない★
    if str(_row.get("rules") or "") != GROW_RULES_VERSION:
        return True
    # ★★前回、出典から記録した文が消えて見送った項目があれば、必ず確かめ直す★★
    #   （2026-11-24・Codexの7回目の指摘2＝控えが同じだと、出典が戻っても来なかった）
    #   ★with_gone=False は「書く理由」用★（Codexの9回目の指摘2＝見送りの印は
    #   確かめ直しに来る理由であって、記事を書き直す理由ではない）
    if with_gone and _row.get("gone"):
        return True
    return str(_row.get("cv") or "") != now


def template_drift(machine: dict, old_detail: dict) -> list:
    """★いまのひな型なら別の文になる箇所★（2026-09-03・Codexの指摘3）

    ★見るのは導入文だけ★＝機種名と登場時期をはめ込んだ定型文で、
    **新しい事実を持たない**（だから `_units` の比較からも外してある）。
    ここがずれているのは「ひな型を変えたのに記事が追いついていない」状態。

    ★これを書く理由として数える★＝数えないと、
    ひな型を直した日に既存の記事が**永久に古いまま**残る
    （育成は材料が増えたときしか書かないため）。
    実測（2026-09-03）＝書き出しを直した日、10機種が取り残された。

    ★★機種名では比べない★★＝育成が使う機種名は2AIの確定値で
    上書きされることがあり（`vo["identity_name"]`）、
    こちらで組み立てると**別物と誤判定**する。
    ★ひな型の「名前より後ろ」だけを見る★＝
    ひな型そのものから切り出すので、次にひな型を変えても自動で追随する。

    ★登場時期は機種の一覧から取る★＝`release_date` と
    `identity.market_release_date` は同じ値（実測13機種すべて一致）。
    食い違うときは `identity_same` が別に止める。
    """
    if not isinstance(old_detail, dict) or not old_detail:
        return []
    # ★ゲームの流れの結びが古い行も、ひな型のずれとして数える★（2026-10-15）
    #   数えないと、言い切りの行（「へ進みます」）が永久に残る。
    if _old_gameplay_lines(old_detail):
        return ["ゲームの流れの言い回しが、いまのひな型と違います"]
    got = str(old_detail.get("lead") or "")
    if not got:
        return []
    m = machine or {}
    rel = str(m.get("release_date")
              or (m.get("identity") or {}).get("market_release_date") or "")
    if rel:
        whole = _ba.LEAD_TEMPLATE.format(name=_NAME_MARK,
                                         release=_ba._fmt_release(rel))
    else:
        whole = _ba.LEAD_NO_DATE.format(name=_NAME_MARK)
    tail = whole.split(_NAME_MARK, 1)[-1]
    if tail and not got.endswith(tail):
        return ["書き出しの言い回しが、いまのひな型と違います"]
    return []


# ★毎回変わるので、差として数えない欄★（数えると毎日書き直しになる）
_VOLATILE_DECISION_KEYS = ("decided_at",)


def machine_row_drift(old_row: dict, new_machine: dict) -> list:
    """★機種の一覧の側に、書くべき変化があるか★（2026-09-06・Codexの指摘）

    ★なぜ要るか★＝`nothing_new()` は claim の件数と記事本文しか見ない。
    ★本文に出ない確定値★（`machine_profile` など）はどちらも増やさないので、
    「育てるものがありません」と判断され、書かずに指紋だけ控えて
    ★判定書が古いまま永久に検索へ載らない★。
    実例＝prskkm は claim 4件を持ち、止まっている理由は
    `MACHINE_PROFILE_UNKNOWN` だけ。型が確定してもここに落ちる。

    ★毎回変わる欄は外す★＝数えると毎日書き直しになる。
    ★新しい行が作れていないときは何も言わない★（判断材料が無い）。
    """
    if not isinstance(new_machine, dict) or not new_machine:
        return []
    out = []

    def _pd(d):
        pd = dict((d or {}).get("page_decision") or {})
        for k in _VOLATILE_DECISION_KEYS:
            pd.pop(k, None)
        return pd

    if _pd(old_row) != _pd(new_machine):
        out.append("判定書が変わります（検索に載せるかの判断が変わりました）")
    for _k, _why in (("checker", "早見表の材料"), ("identity", "機種の身元")):
        if (old_row or {}).get(_k) != new_machine.get(_k):
            out.append(f"{_why}が変わります")
    # ★★狙い目の表示の指紋も書く理由に数える★★（2026-10-15）＝
    #   数えないと、2AIが線を決めたあと「ほかに増えた中身が無い」機種は
    #   ★狙い目が永久に記事へ出ない★（pw_10523 で実際に起きた）。
    import target_projection as _tp
    if str((old_row or {}).get(_tp.KEY) or "") != str(new_machine.get(_tp.KEY) or ""):
        out.append("狙い目の表示が変わります")
    # ★検索向けの題名の変化も書く理由に数える★（2026-11-10）＝数えないと、既にある新台の題名が直らない
    if ((old_row or {}).get("seo") or {}).get("title") != (new_machine.get("seo") or {}).get("title"):
        out.append("検索向けの題名が変わります")
    return out


def seo_title_drift(cur: dict, detail: dict) -> bool:
    """★いまの題名が、狙い目が出ているかと食い違っているか★（見送りの判定用・材料は読まない）

    狙い目が出ているのに「天井・狙い目」でない／出ていないのに「天井・狙い目」、のどちらか。
    天井だけの違いは材料が変わった日に直る（見送られない）ので、ここでは見ない。
    """
    import target_projection as _tp
    name = (cur or {}).get("name") or ""
    t = ((cur or {}).get("seo") or {}).get("title")
    full = _ba.seo_title(name, True, True)
    try:
        shown = _tp.synced(cur or {}, detail or {})
    except Exception:                     # noqa: BLE001
        return False
    return (t != full) if shown else (t == full)


def set_seo_title(machine: dict, detail: dict, mat: dict) -> None:
    """★機種行の題名を、載っている中身から決め直す★（決まりは build_new_article.seo_title の1か所）"""
    import target_projection as _tp
    ceil = bool(((mat or {}).get("ceilings") or {}).get("adopted"))
    machine.setdefault("seo", {})["title"] = _ba.seo_title(
        machine.get("name") or "", ceil, _tp.synced(machine, detail))


def content_changed(old_detail: dict, new_detail: dict) -> bool:
    """★記事の中身が変わったか★（「最終更新」の日付 `updated` は見ない）"""
    if new_detail is None:
        return False

    def _c(d):
        return json.dumps({k: v for k, v in (d or {}).items() if k != "updated"},
                          ensure_ascii=False, sort_keys=True)
    return _c(old_detail) != _c(new_detail)


def growth_reasons(nn: list, machine: dict, old_detail: dict,
                   new_machine: dict = None, new_detail: dict = None,
                   cv_changed: bool = False) -> list:
    """★今日この機種でやることがあるか★（2026-09-03・切り出した理由は下記）

    引数の `nn` は `nothing_new()` の答え
    （空＝材料が増えた／中身があれば「育てるものがありません」）。

    ★ひな型のずれも「やること」に数える★＝
    数えないと、ひな型を直した日に既存の記事が**永久に古いまま**残る
    （育成は材料が増えたときしか書かないため）。
    実測（2026-09-03）＝書き出しを直した日、13機種が取り残された。

    ★中身の守りは何も緩めない★＝
    「前に載っていた内容が消えていないか」（`text_kept`）は
    呼び出し側で既に通っている。ここは**書く理由**を決めるだけ。

    ★★関数に切り出した理由★★＝`plan_one` の中に埋めていたら、
    壊し方の道具が「この守りは試験で守られていません」と言った
    （そこへ届くには通信して記事を作るところまで行く必要がある）。
    """
    if nn and template_drift(machine, old_detail):
        return []
    # ★★機種の一覧の側の変化も「書く理由」に数える★★
    #   （2026-09-06・Codexの指摘）★数えないと、本文に出ない確定値
    #   （型など）は永久に反映されない★＝書かずに指紋だけ控えるため。
    if nn and machine_row_drift(machine, new_machine):
        return []
    # ★★確定値が変わり、記事の中身も変わったなら書く★★（2026-11-10・代役の指摘）
    #   ★直す前★＝値を差し替える訂正（97.5%→98.0%）は確定した中身の件数が増えないので
    #   「育てるものがありません」になり、しかも確定値の指紋だけ控えて二度と見に行かなかった。
    #   ★両方が要る★＝確定値が変わっていないのに記事だけ違うのは、作り方の揺れであって訂正ではない。
    if nn and cv_changed and content_changed(old_detail, new_detail):
        return []
    return list(nn or [])


def nothing_new(old_dec: dict, new_dec: dict,
                old_detail: dict, new_detail: dict) -> list:
    """育てるものがあるか（★事実の数だけで見ない★）。

    ★2026-08-05・Codex107回目の指摘★
      claim ID は「CZ-Aがある」までしか表さないので、
      **そのCZの継続G数や期待度が新たに確定しても増えない**。
      claim の数だけを条件にしていたため、
      いちばんやりたい「未確認の欄を埋める更新」が永久に通らなかった。
      載っている確定内容が増えていれば、育てる価値がある。
    """
    grew_claims = len(list((new_dec or {}).get("claims") or [])) >         len(list((old_dec or {}).get("claims") or []))
    grew_text = confirmed_count(new_detail) > confirmed_count(old_detail)
    if grew_claims or grew_text:
        return []
    return ["育てるものがありません（確定した中身が増えていません）"]


ANY = "\uE000"          # ★この欄は何が来てもよい（まだ確定していない）★


CELL = ""        # ★これは「欄」だという印★（表の構造と混ぜない）


def _cell(text: str, pending) -> tuple:
    """1つの欄を、確定した部分と未確定の部分に分ける。

    ★2026-08-05・Codex105回目★
      CZの欄は「継続10 ／ 期待度は出典で書き方が異なります」のように
      **1つの欄に確定と未確定が同居する**。欄ごと「何が来てもよい」に
      していたので、確定していた「継続10」の書き換えを見逃していた。
      区切りで分け、未確定の部分だけを自由にする。
    """
    parts = [p.strip() for p in str(text).split("／")]
    return (CELL,) + tuple(ANY if pending(p) else p for p in parts)


def _same(a, b) -> bool:
    """未確定の印（ANY）は何にでも一致する、という比べ方。

    ★欄の中は「増えてよい」★（2026-08-05・Codex106回目）
      1つの欄には複数の事実が並ぶ（継続・期待度）。後から
      **もう1つ確定して増える**のが正しい更新なので、欄の中だけは
      「前にあった確定分が残っていること」を見る（増えるのは自由）。
      表の行や列の数は従来どおり厳密に比べる（緩めると構造が守れない）。
    """
    if a == ANY:
        return True
    a_cell = isinstance(a, tuple) and a and a[0] == CELL
    b_cell = isinstance(b, tuple) and b and b[0] == CELL
    if a_cell or b_cell:
        if not (a_cell and b_cell):
            return False
        from collections import Counter
        have = Counter(b[1:])
        for x in (x for x in a[1:] if x != ANY):
            if have[x] > 0:
                have[x] -= 1
                continue
            return False
        return True
    if isinstance(a, tuple) and isinstance(b, tuple):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _unit_same(old_u, n) -> bool:
    """単位が同じか（★2026-10-14：読者向けの名乗りを付けなくなったので、
    「名乗りが外れただけ」を同じとみなす扱いは外した★）。"""
    return (len(n) == len(old_u) and bool(old_u) and n[0] == old_u[0]
            and all(_same(x, y) for x, y in zip(old_u, n)))


def _match(old_u, new_units) -> bool:
    """未確定の欄を除いて、同じ単位が新しい側にあるか。"""
    return any(_unit_same(old_u, n) for n in new_units)


# ★★言い換えた表のラベル★★（2026-08-23）
#   ★なぜ要るか★＝表のラベルは `_pending()` を通らず、比較の**鍵そのもの**。
#   ラベルを変えた瞬間、既存記事は「前に載っていた表が消えた」と判定され、
#   ★その機種は永久に更新できなくなる★（実測2件: garei_zero_re / prskkm）。
#   ★なぜ変えたか★＝DMM単独確認の値が1件でも混ざると
#   「出典2件で確認できた」が嘘になるため、表題を中立にした（台帳#443と同じ型）。
#   ★同じ表を指す言い換えだけを書く★（意味の違うラベルを混ぜない）
RENAMED_TABLE_LABELS = {
    "出典2件で確認できたCZ": "確認できたCZ",
}

# ★★もう出さないことにした決まり文句★★（2026-09-01・台帳#538）
#   ★1か所にまとめる理由★＝言い換えるたびに書き忘れて、
#   その文を持つ既存記事が**永久に育たなくなる**。
#   実害＝2026-08-26の言い換えで新しい方を足し忘れ、
#   prskkm と ssb1 が毎朝「内容が消えた」と判定されて止まっていた。
#   ★完全一致だけ★＝箱ごと免除しない（本物の本文は今までどおり守る）。
#   ★足すのは「いまの生成処理が二度と作らない文」だけ★
#   （読者に情報を与える文は入れない）。
RETIRED_BOILERPLATE = (
    # 2026-08-12・運営者決定で廃止
    "出典2件で一致した内容だけを載せています。",
    # 2026-08-26・「どこから採ったかを書かない」に伴う言い換えで廃止
    #   （言い換え先も、その後まもなく生成をやめた）
    "確認が取れた内容だけを載せています。",
)

# ★登場時期の行の頭★（2026-08-23・台帳#461）
#   `build_new_article` が書く形と揃える。★ズレたら試験が落ちる★
#   （_release_line_tests が実際に生成させて頭を確かめる）。
RELEASE_LINE_PREFIX = "**登場時期**："


def _pending_check(t: str) -> bool:
    """その文が「あとで埋まってよい欄」として扱われるか。

    ★試験から本物の判定を通すための入口★（手作りの写しで採点しない）。
    """
    d = {"sections": [{"title": "ゲーム性", "body": [t]}]}
    return not [x for x in _units(d) if x[2] == t]


def retired_boilerplate_problems(phrases=None) -> list:
    """★廃止した決まり文句が、いま本当に作られていないか★（台帳#538）

    ★これが要る理由★＝免除に足すのは「生成処理が二度と作らない文」だけ。
    まだ作っている文を免除すると、★本物の情報が消えても気づかない★。
    ★逆に、作らなくなった文を免除し忘れると、その文を持つ既存記事が
      永久に育たない★（実害2件: prskkm / ssb1）。
    """
    import glob as _g
    out, src = [], ""
    here = os.path.dirname(os.path.abspath(__file__))
    mine = os.path.basename(os.path.abspath(__file__))
    for p in sorted(_g.glob(os.path.join(here, "*.py"))):
        if os.path.basename(p) == mine:
            continue
        try:
            with open(p, encoding="utf-8") as f:
                src += f.read()
        except OSError:
            continue
    for t in (RETIRED_BOILERPLATE if phrases is None else phrases):
        if t in src:
            out.append(f"★まだ作っている文を免除しています★: {t}")
    return out


SPEC_TITLE = "基本スペック"
_SPEC_LINE = None


def spec_row(text: str):
    """基本スペックの本文 `**項目**：値` を (項目, 値) にする。形が違えば None。

    ★表にしても止まらないようにするため★（2026-09-01・Codexの指摘）＝
    本文と表を**同じ形**にしてから比べる。
    ★太字の形だけ★＝太字でない行は文章と区別できない
    （`tableize_spec` と同じ線。my_juggler_v で実際に踏んだ）。
    """
    global _SPEC_LINE
    if _SPEC_LINE is None:
        import re as _re5
        _SPEC_LINE = _re5.compile(r"\A\*\*([^*]+)\*\*：(.*)\Z", _re5.S)
    m = _SPEC_LINE.match(str(text or ""))
    if not m:
        return None
    lab, val = m.group(1), m.group(2)
    if not lab.strip() or not val.strip():
        return None
    return lab, val


def _cell_plain(c):
    """比べる用に包んだセルから、素の文字を取り出す（未確定を含めば None）。"""
    if isinstance(c, tuple) and c and c[0] == CELL:
        parts = c[1:]
        if any(p == ANY for p in parts):
            return None
        return "".join(str(p) for p in parts)
    if c == ANY:
        return None
    return str(c)


def _units(detail: dict) -> list:
    """読者に出ている中身を、比べられる単位に分ける。

    ★段落だけでは足りない★（2026-08-05・Codex103回目の指摘2）
      CZの継続G数や設定別の数値は `tables` にあるので、
      段落だけ比べると「表の値だけ書き換える」改ざんが素通りした。
      factTable（型式名・機械割）も同じ。

    ★「未確認」の行は数えない★（同・指摘3）
      箱ごとの決まり文句（PENDING_TEXT）だけでなく、
      項目ごとの「未確認（確認でき次第掲載します）」（PENDING_ITEM）も除く。
      ここを数えると、**未確認を埋める正しい更新まで拒否**してしまう。
    """
    out = []
    if not isinstance(detail, dict):
        return out

    def _pending(t: str) -> bool:
        """まだ確定していない書き方か（★あとで埋まってよい欄★）。

        ★決まり文句は1種類ではない★（2026-08-05・Codex104回目）
          CZの値が採れないときは「確認中」、値が採れていない設定があるときは
          注記に「値が確認できていないため掲載していません」と出る。
          これらを「確定した内容」として数えると、
          **後から埋まった正しい更新を「消えた」と誤判定**してしまう。
        """
        # ★もう出さないことにした決まり文句★（名簿は RETIRED_BOILERPLATE）
        #   既に公開した記事には入っているので、消えても「内容が減った」と
        #   判定しない（読者に情報を与える文ではない）。
        if t in RETIRED_BOILERPLATE:
            return True
        # ★同じ日に廃止したもう1つ＝空の噂の箱★（2026-08-23・台帳#461）
        #   「噂の箱は中身があるときだけ出す」と決めた（2026-08-12・運営者判断）
        #   ので、いまの生成器はこの文を**二度と出さない**。
        #   ★これが無いと8/12より前の3記事は永久に育たない★
        #   （garei_zero_re 08-07 / prskkm 08-10 / ssb1 08-11・実測）。
        #   ★完全一致だけ★＝箱ごと免除しない。実際の噂の本文が同居していても
        #   そちらは今までどおり守られる（Codexの指摘を狭い側で満たす）。
        if t == _ba.RUMOR_SECTION["body"][0]:
            return True
        return (t == _ba.PENDING_TEXT) or (_ba.PENDING_ITEM in t) \
            or (t == getattr(_ba, "PENDING_TEXT_OLD", "\0")) \
            or (t.strip() == "確認中") or ("確認できていない" in t) \
            or ("出典で食い違い" in t) or ("書き方が異なります" in t)

    for s in detail.get("sections") or []:
        title = str(s.get("title"))
        for b in (s.get("body") or []):
            t = str(b).strip()
            if t.startswith(RELEASE_LINE_PREFIX):
                # ★登場時期はここで比べない★（2026-08-23・台帳#461）
                #   ★同じ規則を2か所に書かない★＝登場年月は
                #   `identity_same()`（不変）と `release_refined()`
                #   （「月だけ」→「日まで」だけ許す）が既に守っている。
                #   ここは**その値を文にした写し**なので、書き方を変えた日に
                #   （2026-08-12「2026年8月（公式確認）」→
                #    「2026年8月17日 導入」）**再現できない文**になり、
                #   ★中身は前より正確なのに更新が永久に止まった★（実測）。
                continue
            # ★★基本スペックは、本文でも表でも同じ形で数える★★
            #   （2026-09-01・Codexの指摘）＝形式を変えただけで
            #   「内容が消えた」と判定されると、その機種は永久に育たない。
            _sr = spec_row(t) if title == SPEC_TITLE else None
            if _sr:
                if _sr[0].strip() == "登場時期":
                    continue          # ★登場時期はここで比べない★（上と同じ理由）
                if not _pending(_sr[1]):
                    out.append(("spec-row", _sr[0].strip(), _sr[1].strip()))
                continue
            if t and not _pending(t):
                out.append(("body", title, t))
        for tb in (s.get("tables") or []):
            label = str((tb or {}).get("label") or "")
            # ★言い換えたラベルは同じ表として比べる★（上の説明を参照）
            label = RENAMED_TABLE_LABELS.get(label, label)
            headers = tuple(str(x) for x in ((tb or {}).get("headers") or []))
            for row in ((tb or {}).get("rows") or []):
                # ★未確定の欄だけを「何が来てもよい」にする★
                #   （2026-08-05・Codex104回目の指摘3。行ごと捨てていたので、
                #     同じ行の**確定済みの欄**まで比べられなくなっていた）
                cells = tuple(_cell(x, _pending) for x in (row or []))
                # ★★基本スペックの2列表は、本文と同じ形にそろえる★★
                #   （2026-09-01・Codexの指摘）
                if title == SPEC_TITLE and len(cells) == 2 \
                        and headers == ("項目", "内容"):
                    _lab = _cell_plain(cells[0])
                    _val = _cell_plain(cells[1])
                    if _lab is None:
                        continue      # 項目名が未確定なら比べない
                    if _lab.strip() == "登場時期":
                        continue      # ★登場時期はここで比べない★
                    if _val is not None:
                        out.append(("spec-row", _lab.strip(), _val.strip()))
                    continue      # ★登場時期はここで比べない★
                    if cells[1] != ANY:
                        out.append(("spec-row", _lab,
                                    str(cells[1]).strip()))
                    continue
                out.append(("table", title, label, headers, cells))
            note = str((tb or {}).get("note") or "").strip()
            if note and not _pending(note):
                out.append(("note", title, label, note))
    for row in (detail.get("factTable") or []):
        cells = tuple(str(x) for x in (row or []))
        if not any(_pending(c) for c in cells):
            out.append(("fact",) + cells)
    for box in (detail.get("summaryBoxes") or []):
        lab = str((box or {}).get("label") or "")
        val = str((box or {}).get("value") or "")
        if val and not _pending(val):
            out.append(("box", lab, val))
    # ★導入文もここでは比べない★（2026-08-23・台帳#461）
    #   導入文は機種名と登場時期だけをはめ込んだ定型文
    #   （LEAD_TEMPLATE / LEAD_NO_DATE）で、独自の事実を持たない。
    #   機種名は `identity_same()` の announced_name が、
    #   登場時期は `release_refined()` が守っている。
    #   ★ここで比べると、上の登場時期と同じ理由で二重に止める★
    #   （実測: 「…登場時期は2026年8月（公式発表を確認済み）。」が
    #     いまの生成器では二度と出ない）。
    return out


def _ceiling_note_may_go(old_detail: dict, new_detail: dict) -> bool:
    """★天井の断り書きが消えてよい更新か★（2026-08-12・依頼161）

    断り書きは「ほかにも天井があるかもしれない」という**読者への断り**。
    これが消えるのは、天井が全部そろったときだけであるべき。
    ★消えたこと自体を見逃すのではなく、「天井の箱が実際に増えた」
      ことを条件にする★（無条件に外すと、材料が増えていないのに
      断り書きだけ消える更新を誰も止められない）。
    """
    note = _ba.CEILING_PARTIAL_NOTE

    def lines(d):
        for sec in (d.get("sections") or []):
            if not isinstance(sec, dict) or sec.get("title") != "天井・恩恵":
                continue
            return [str(x).strip() for x in (sec.get("body") or [])
                    if str(x).strip() and str(x).strip() != note]
        return []

    was, now = lines(old_detail), lines(new_detail)
    if len(now) > len(was) and all(x in now for x in was):
        return True
    # ★「一覧は同じまま、これで全部だと確認できた」も正しい更新★
    #   （2026-08-12・依頼162のP1。行数が増えたときしか許さないと、
    #     網羅性だけ確かめた更新が永久に公開できない）
    #   ★真偽値の真だけ★＝文字列の "true" では許さない。
    return (new_detail.get("ceilings_complete") is True
            and now == was)


def detail_sha(detail) -> str:
    """★記事データの指紋★（落としてよいと決めた時の記事と同じかを見る）。"""
    import hashlib
    return hashlib.sha256(json.dumps(detail or {}, ensure_ascii=False, sort_keys=True)
                          .encode("utf-8")).hexdigest()


def _json_or_none(x):
    """試験用：JSONとして読めなければ None（壊れた版で試験ごと落ちないため）。"""
    try:
        return json.loads(x)
    except Exception:                     # noqa: BLE001
        return None


def _unit_label(u) -> str:
    """消えた内容を人と2AIに見せる形（★切らない★＝落としてよい控えも、この全文で照合する）。

    ★60字で切っていた★（Codex review210）＝先頭が同じ長文どうしが同じ文字になり、
    片方だけ認めると、もう片方まで消えてよいことになった。
    """
    # ★要素の区切りを保つ★（Codex review211）＝空白でつなぐと ("A B","C") と ("A","B C") が同じ文字になる
    return json.dumps([str(x).replace(ANY, "（未確定）") for x in u], ensure_ascii=False)


def accepted_losses(slug: str, old_detail: dict, store: str = "") -> frozenset:
    """★2AIが落としてよいと決めた内容★（いまの記事が決めたときと同じときだけ効く）。

    ★記事が変われば無効★＝古い判断で、別の内容が消えるのを通さない。
    ★読めない・壊れているときは何も認めない★（今までどおり止まる側）。
    """
    try:
        with open(store or LOSS_STORE, encoding="utf-8") as f:
            got = json.load(f)
    except Exception:                     # noqa: BLE001
        return frozenset()
    rec = got.get(slug) if isinstance(got, dict) else None
    if not isinstance(rec, dict):
        return frozenset()
    # ★記事の指紋は accept_loss_problems の1か所で見る★（同じ検査を2か所に書かない）
    # ★★読むたびに、受け取るときと同じ検査をかける★★（Codex review210）＝
    #   控えを直接書き換えて判断者や理由を抜いても効かない。
    if accept_loss_problems(dict(rec, slug=slug), old_detail):
        return frozenset()
    return tuple(str(x) for x in (rec.get("lose") or []) if str(x).strip())


def accepted_lost_claims(slug: str, old_detail: dict, store: str = "") -> tuple:
    """★2AIが落としてよいと決めた「確認済みの事実」★（2026-10-19）

    `accepted_losses` と同じ控え・同じ検査を通ったときだけ、`lose_claims` を返す。
    ★記事が変われば無効／読めない・壊れているときは何も認めない★
    """
    try:
        with open(store or LOSS_STORE, encoding="utf-8") as f:
            got = json.load(f)
    except Exception:                     # noqa: BLE001
        return ()
    rec = got.get(slug) if isinstance(got, dict) else None
    if not isinstance(rec, dict):
        return ()
    _ng = accept_loss_problems(dict(rec, slug=slug), old_detail)
    if _ng:
        return ()
    return tuple(str(x) for x in (rec.get("lose_claims") or []) if str(x).strip())


def accept_loss_problems(dec, old_detail) -> list:
    """★落としてよいという決定を受け取れるか★（言うだけでは通さない）。"""
    if not isinstance(dec, dict):
        return ["決定ファイルが辞書ではありません"]
    ng = []
    if not re.fullmatch(r"[a-z0-9_]+", str(dec.get("slug") or "")):
        ng.append("slug が英小文字・数字・下線ではありません")
    lose = dec.get("lose")
    if not isinstance(lose, list) or not lose or not all(
            isinstance(x, str) and x.strip() for x in lose):
        ng.append("lose（消えてよい内容の逐語）が空です")
    # ★確認済みの事実の名前は、問いに出た名前をそのまま★（任意・あれば形を見る）
    lc = dec.get("lose_claims")
    if lc is not None and (not isinstance(lc, list) or not all(
            isinstance(x, str) and re.fullmatch(r"[^\s,]+", x) for x in lc)):
        ng.append("lose_claims は『確認済みだった事実が消えます』に並んだ名前の配列です")
    if not _cv.judges_exact(dec.get("by")):
        ng.append("判断者は claude,codex（代役なら claude-agent-a,claude-agent-b）の組だけです")
    if len(str(dec.get("why") or "").strip()) < MIN_LOSS_WHY:
        ng.append(f"理由（why）が{MIN_LOSS_WHY}字に足りません")
    if dec.get("old_sha256") != detail_sha(old_detail):
        ng.append("記事が、決めたときから変わっています（指紋が違う）。見直してください")
    return ng


def accept_loss(path: str, store: str = "") -> int:
    """★2AIの「落としてよい」を控える★（`--accept-loss <決定ファイル>`）。"""
    try:
        dec = _sj.read_json(path, expect=dict)
    except Exception as e:                # noqa: BLE001
        print(f"★決定ファイルが読めません: {e}★")
        return 1
    slug = str(dec.get("slug") or "")
    dp = _detail_path(slug) if re.fullmatch(r"[a-z0-9_]+", slug) else ""
    old = _sj.read_json(dp, expect=dict) if dp and os.path.isfile(dp) else {}
    ng = accept_loss_problems(dec, old)
    if ng:
        for x in ng:
            print("  ✗ " + x)
        return 1
    st = store or LOSS_STORE
    try:
        with open(st, encoding="utf-8") as f:
            got = json.load(f)
        got = got if isinstance(got, dict) else {}
    except FileNotFoundError:
        got = {}
    got[slug] = {"old_sha256": dec["old_sha256"], "lose": list(dec["lose"]),
                 "lose_claims": list(dec.get("lose_claims") or []),
                 "by": dec["by"], "why": dec["why"],
                 "at": _dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")}
    tmp = st + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(got, f, ensure_ascii=False, indent=1)
    os.replace(tmp, st)
    _log(f"育成: {slug} の『落としてよい』を控えました（{len(dec['lose'])}件・{dec['by']}）")
    print(f"控えました: {slug}（{len(dec['lose'])}件）。次の育成で、この内容が消えても止めません")
    return 0


def _drop_generated_target(units: list, old_detail: dict) -> list:
    """★生成器が持つ狙い目の欄・箱は、比べる対象から外す★（2026-10-04・Codex review221 の9）

    ★外すのは前の記事に狙い目の指紋があるときだけ★＝そのときの「当サイトの狙い目」の本文と
    role:target の箱は target_projection が線から作ったもの（関所 audit_site 57 が照合済み）。
    線が変われば書き換わる・線を取り消せば消えるのが正しいので、消失として止めない。
    ★ほかの本文・箱は今までどおり★（人や材料が書いたものの消失は止める）。
    """
    import target_projection as _tp
    if not str((old_detail or {}).get(_tp.KEY) or ""):
        return units
    gen_boxes = {(str(b.get("label")), str(b.get("value")))
                 for b in ((old_detail or {}).get("summaryBoxes") or [])
                 if isinstance(b, dict) and b.get("role") == "target"}
    out = []
    for u in units:
        if u[0] == "body" and len(u) >= 3 and u[1] == _tp.SECTION_TITLE:
            continue
        if u[0] == "box" and len(u) >= 3 and (str(u[1]), str(u[2])) in gen_boxes:
            continue
        out.append(u)
    return out


def _old_gameplay_lines(detail: dict) -> list:
    """★古い結びのまま残っているゲームの流れの行★（ゲーム性の節の本文だけ）"""
    out = []
    for sec in (detail or {}).get("sections") or []:
        if not isinstance(sec, dict) or sec.get("title") != "ゲーム性":
            continue
        for x in sec.get("body") or []:
            if isinstance(x, str) and _ba.upgrade_gameplay_line(x) != x:
                out.append(x)
    return out


def _upgrade_gameplay(detail: dict) -> dict:
    """★比べる前に、古い結びの行をいまの結びへ直した写し★（元は変えない）

    ★言い回しが変わっただけで「前に載っていた内容が消えた」と止めないため★。
    直すのは結びだけなので、流れの中身（何から何へ）が変われば今までどおり止まる。
    """
    if not _old_gameplay_lines(detail):
        return detail
    d = json.loads(json.dumps(detail, ensure_ascii=False))
    for sec in d.get("sections") or []:
        if isinstance(sec, dict) and sec.get("title") == "ゲーム性":
            sec["body"] = [_ba.upgrade_gameplay_line(x) if isinstance(x, str) else x
                           for x in sec.get("body") or []]
    return d


def _strip_counter(u):
    """★天井の行に機械が足す「液晶ゲーム数／実ゲーム数」の書き方だけを外した単位★（build_new_article の書く形と同じ）"""
    import mode_grid as _mg
    # ★天井の行（見出し・表の項目名に「天井」）だけ★（Codex review378 の6＝CZの「100G（実ゲーム数）で抽選」まで許した）
    #   ★文中に「天井」があるだけでは外さない★（review379 の5）＝本文は太字の見出しに「天井」・表は項目名に「天井」
    _kind = u[0] if isinstance(u, (tuple, list)) and u else ""
    if _kind == "body":
        _ok = len(u) > 2 and isinstance(u[2], str) and bool(re.match(r"^\*\*[^*]*天井[^*]*\*\*[：:]", u[2]))
    elif _kind in ("fact", "spec-row"):
        _ok = len(u) > 1 and isinstance(u[1], str) and "天井" in u[1]
    else:
        _ok = False
    if not _ok:
        return u
    out = []
    for x in u:
        if not isinstance(x, str):
            out.append(x)
            continue
        x, _sep, _tail = x.partition(" ／ 恩恵：")     # ★恩恵の欄は外さない★（review380 の4）
        for w in _mg.COUNTERS:
            x = (x.replace(f"の{w}を数えます）", "を数えます）").replace(f"（{w}を数えます）", "")
                  .replace(f"・{w}）", "）").replace(f"（{w}）", ""))
        out.append(x + _sep + _tail)
    return type(u)(out) if isinstance(u, tuple) else out


def text_kept(old_detail: dict, new_detail: dict, accepted=frozenset()) -> list:
    """★前に載っていた文が、そのまま残っているか★（値の書き換えを止める）

    2026-08-05・Codex102回目の指摘2。claim ID の比較では
    「800G・AT当選」→「999G・CZ当選」を止められない。
    そこで**確認済みとして既に出ている文**を1つでも失う更新は拒否する
    （足すのは自由・消す/変えるのは不可＝本当の意味での単調追加）。
    """
    old_detail = _upgrade_gameplay(old_detail)
    old, new = _units(old_detail), _units(new_detail)
    # ★天井の断り書きは「天井が実際に増えたとき」だけ消えてよい★
    #   （2026-08-12・依頼161。無条件に比較から外すと、
    #     網羅性が未確認のまま断り書きだけ消える更新を止められない）
    if _ceiling_note_may_go(old_detail, new_detail):
        note = _ba.CEILING_PARTIAL_NOTE
        old = [u for u in old if not (u[0] == "body" and u[-1] == note)]
    old = _drop_generated_target(old, old_detail)
    old = _drop_reverted_written(old, new_detail)
    old = _drop_uncarried_added(old, old_detail, new_detail)
    rest = list(new)
    gone = []
    # ★認めた内容は、認めた件数だけ消えてよい★（同じ文が2つあれば2つ書く）
    _ok = {}
    for _x in accepted:
        _ok[_x] = _ok.get(_x, 0) + 1
    for u in old:
        hit = next((n for n in rest if _match(u, [n])), None)
        if hit is None:
            # ★★液晶ゲーム数／実ゲーム数を書き足しただけの行は、同じ行として扱う★★（2026-12-09・Codex review372 の1）
            #   ＝確定値に但し書きを足すと天井の行・基本情報表・設定変更後の天井の行が変わり、育成が止まっていた。
            #   ★外すのは新しい行の側だけ★＝前の行に2語があれば照合は合わず、液晶→実の書き換えは今までどおり止まる
            hit = next((n for n in rest if _match(u, [_strip_counter(n)])), None)
        if hit is None:
            if _ok.get(_unit_label(u), 0) > 0:
                _ok[_unit_label(u)] -= 1   # ★2AIが落としてよいと決めた内容★
                continue
            gone.append(_unit_label(u))
        else:
            rest.remove(hit)               # ★同じ物を二重に使わない（数も見る）★
    if not gone:
        return []
    return [f"前に載っていた内容が消える/変わる更新です: {' ／ '.join(gone[:10])}"]


def carry_rumor_section(old_detail: dict, detail: dict) -> bool:
    """★噂の欄（rumor_verdict が書く）を、作り直した記事へ持ち越す★（2026-11-10・洗い出し4回目）

    ★なぜ★＝育成は材料から記事を作り直し、噂の欄を作らない。新台にも噂を書くようにしたので
    （STEP 1-T・人気の新台）、持ち越さないと翌朝消えて「前に載っていた内容が消える」で止まる。
    作り直した記事に噂の欄があればそちら。無ければ前の記事の欄を末尾（決まった位置）に置く。
    """
    if not isinstance(old_detail, dict) or not isinstance(detail, dict):
        return False
    secs = detail.get("sections")
    if not isinstance(secs, list):
        return False
    title = "噂・未確定情報"
    if any(isinstance(x, dict) and x.get("title") == title for x in secs):
        return False
    prev = next((x for x in (old_detail.get("sections") or [])
                 if isinstance(x, dict) and x.get("title") == title and x.get("type") == "rumor"), None)
    if prev is None:
        return False
    secs.append(json.loads(json.dumps(prev)))
    return True


def _added_numbers_ok(sec: dict, detail: dict, row: dict, slug: str, confirmed=None, gone=()) -> bool:
    """★足した欄の数字が、作り直した記事・機種行・いまの確定値（照合済みの値）にまだ在るか★

    （2026-11-10・洗い出し4回目＝根拠3欄と同じく、土台の数字が変わったら古い数字の欄を持ち越さない）
    """
    import add_items as _ai
    import derived_sections as _ds
    import decide_now as _dn
    texts = [sec.get("title") or ""] + [b for b in (sec.get("body") or []) if isinstance(b, str)]
    # ★★足したときに確定値から来た数字は、今の名指しした確定値に在ること★★（2026-11-10・Codexの指摘＝
    #   記事のほかの欄に同じ数字があると、確定値が直っても古い数字の欄が持ち越されていた）。控えが無ければ今までどおり
    srcs, fields = added_basis(slug, sec.get("title"))
    # ★★名指しした確定値が出典から消えた（gone）なら持ち越さない★★（Codex review310 の3＝別の欄に同じ数があると通っていた）
    if set(fields) & {str(g) for g in (gone or ())}:
        return False
    for tb in (sec.get("tables") or []):
        if isinstance(tb, dict):
            texts += [h for h in (tb.get("headers") or []) if isinstance(h, str)]
            texts += [c for r in (tb.get("rows") or []) if isinstance(r, list) for c in r if isinstance(c, str)]
            texts += [tb.get(k) for k in ("note", "label") if isinstance(tb.get(k), str)]
    pool = _ai.number_pool(detail, row or {})   # ★足すときと同じく空白をそろえて読む★（Codex review320 の1）
    rec = set()
    try:
        conf = _cv.for_slug(slug) if confirmed is None else confirmed
    except Exception:                     # noqa: BLE001
        conf = {}
    # ★★出典から記録した文が消えた項目（gone）は、2AIが答えるまで数えない★★（2026-11-27・Codex review309 の4＝
    #   消えた値を使った足した欄が、そのまま持ち越されていた）
    _gone = {str(g) for g in (gone or ())}
    conf = {f: r0 for f, r0 in (conf or {}).items() if f not in _gone}
    for f, r0 in (conf or {}).items():
        if _cv.base_field(f) == _ai.ITEM_FIELD:
            continue                      # ★数をばらして使わない★（下の item_strings が表示値まるごとで見る）
        try:
            for st in _ai.record_strings(f, (r0 or {}).get("value")):
                for tok, _u in _dn.numbers_with_unit(st):
                    rec.add(tok)
                    rec.add(_ai._canon(tok))
        except Exception:                 # noqa: BLE001
            continue
    if srcs:
        import decide_now as _dn1
        # ★★足したときと同じ数え方で照らす★★（2026-11-10・代役の指摘＝設定の番号〈設定1〜6〉や導入日は
        #   ここで数えておらず、確定値が変わらなくても足した欄が毎朝落ちていた）
        try:
            frec, _miss = _ai._record_pool(slug, fields, conf or {})
        except Exception:                 # noqa: BLE001
            return False
        # ★名指しした確定値が取り消された（控えに無い・形が壊れた）なら持ち越さない★（Codex review311 の3）
        if _miss:
            return False
        rec |= set(frec)
        _items_now = set(_ai.item_strings(fields, conf or {}))
        for sv in srcs:
            # ★項目名に「|」があっても読み違えない★（Codex review316 の2）＝「表示値|item:項目名」は最初の「|item:」で分ける
            if "|item:" in str(sv):
                num, _, _fld = str(sv).partition("|item:")
                src = "item:" + _fld
            else:
                num, _, src = str(sv).rpartition("|")
            if src == "item" or src.startswith("item:"):
                # ★足したときに照合した表示値が、いまの控えにも在ること★（訂正されたら持ち越さない＝Codex review311 の3）
                # ★項目が控えてあれば、その項目の控えに在ること★（別の項目の同じ値で訂正を隠さない＝Codex review315 の3）
                _in = set(_ai.item_strings([src[5:]], conf or {})) if src.startswith("item:") else _items_now
                if num not in _in:
                    return False
                continue
            if src == "fields":
                toks = [nu[0] for nu in _dn1.numbers_with_unit(num)]
                if not toks or not any(tk in frec or _ai._canon(tk) in frec for tk in toks):
                    return False
    # ★item_values の数は、表示値がまるごと在るときだけ★（add_items と同じ照合・Codex review309 の1）
    return not _ai._numbers_ok(texts, pool, frozenset(rec), _ai.item_strings(fields, conf or {}))


def added_basis(slug: str, title, basis=None) -> tuple:
    """★add_items の控えから、その欄を最後に足したときの数字の出どころと名指しした確定値★ → (出どころ, 項目名)"""
    try:
        import add_items as _ai
        basis = _ai._read_json_or(_ai.BASIS, [], list) if basis is None else basis
    except Exception:                     # noqa: BLE001
        return [], []
    for b in reversed(basis or []):
        if not isinstance(b, dict) or b.get("slug") != slug:
            continue
        for a in b.get("additions") or []:
            if isinstance(a, dict) and a.get("op") == "add_section" and a.get("title") == title:
                return list(a.get("_number_sources") or []), list(a.get("fields") or [])
    return [], []


def carry_added_sections(old_detail: dict, detail: dict, slug: str, titles=None, row: dict = None,
                         confirmed=None, gone=()) -> list:
    """★大手と比べて2AIが足した欄（add_items）を、作り直した記事へ持ち越す★（2026-11-10・運営者の指示）

    ★なぜ★＝育成は材料から記事を作り直すので、足した欄が翌朝消える（「前に載っていた内容が消える」で止まる）。
    ★持ち越すのは add_items の控えに載った欄の名前だけ★（それ以外の欄は今までどおり材料から作る）。
    作り直した記事に同じ名前の欄があれば（材料から作れた）そちらを使う。位置は前の記事と同じ並び（噂の欄の前）。
    控えが読めなければ持ち越さない（消えたことは text_kept が止める＝黙って消えない）。戻り値は持ち越した欄の名前。
    """
    if not isinstance(old_detail, dict) or not isinstance(detail, dict):
        return []
    secs = detail.get("sections")
    if not isinstance(secs, list):
        return []
    if titles is None:
        try:
            titles = set(_ba.added_section_titles(slug))   # ★リポジトリの中の一覧（add_items が書く）★
        except Exception:                 # noqa: BLE001
            return []
    have = {sx.get("title") for sx in secs if isinstance(sx, dict)}
    out = []
    for prev in (old_detail.get("sections") or []):
        if not isinstance(prev, dict) or prev.get("title") not in titles or prev.get("title") in have:
            continue
        # ★★数字が今のデータに無くなった欄は持ち越さない★★（翌朝の STEP 1-T の gap が書き直す。消失は text_kept が数えない）
        if not _added_numbers_ok(prev, detail, row or {}, slug, confirmed, gone):
            _log(f"{slug}: 足した欄「{prev.get('title')}」の数字が今のデータに無いので持ち越しません")
            continue
        names = [sx.get("title") if isinstance(sx, dict) else "" for sx in secs]
        pos = names.index("噂・未確定情報") if "噂・未確定情報" in names else len(secs)
        secs.insert(pos, json.loads(json.dumps(prev)))
        out.append(prev["title"])
    return out


def carry_mode_section(old_detail: dict, detail: dict) -> None:
    """★モード・ゾーンの欄を、作り直した記事へ持ち越す★（2026-10-28）

    ★なぜ★＝この欄を入れる・差し替える・消すのは mode_apply（朝の STEP 1-M）だけで、
    育成の材料には入っていない（`mode_corpus` を作る側が無い）。持ち越さないと、
    欄を入れた新台は毎朝「前に載っていた内容が消える」と数えられ、
    3回目で運営者へメールが飛んでいた（pw_10503・10/27に欄を入れた翌朝）。
    ★育成は欄の中身を判断しない★＝前の記事の欄をそのまま、基本スペックの次へ置く。
    作り直した記事に既に欄があれば（控えから作れた）そちらを使う。
    """
    if not isinstance(old_detail, dict) or not isinstance(detail, dict):
        return
    secs = detail.get("sections")
    if not isinstance(secs, list):
        return
    title = _ba.MODE_TITLE
    if any(isinstance(s, dict) and s.get("title") == title for s in secs):
        return
    prev = next((s for s in (old_detail.get("sections") or [])
                 if isinstance(s, dict) and s.get("title") == title), None)
    if prev is None:
        return
    titles = [s.get("title") if isinstance(s, dict) else "" for s in secs]
    pos = next((p for ti, p in _ba.OPTIONAL_SECTIONS if ti == title), 2)
    if "基本スペック" in titles:
        pos = titles.index("基本スペック") + 1
    detail["sections"] = secs[:pos] + [json.loads(json.dumps(prev))] + secs[pos:]


def carry_machine_meta(old_row: dict, new_row: dict) -> None:
    """★2AIが決めた通称（aliases）とタイプ（info）を、作り直した機種行へ持ち越す★（2026-11-10）

    ★なぜ★＝build_machine は通称を空・タイプを空で作る（未確認のことを固定値で書かない）。
    持ち越さないと、2AIが machine_meta で書いても翌朝の育成で空に戻る（洗い出し2回目で見つかった）。
    ★作り直した行に値があればそちらが勝つ★（いまは常に空）。
    """
    if not isinstance(old_row, dict) or not isinstance(new_row, dict):
        return
    for k in ("aliases", "info"):
        if not new_row.get(k) and old_row.get(k):
            new_row[k] = json.loads(json.dumps(old_row[k]))
    # ★シリーズ名も持ち越す★（2026-11-11）＝「""」（シリーズ無しと決めた）も決めた印なので鍵ごと持ち越す
    if "series" in old_row and "series" not in new_row:
        new_row["series"] = old_row["series"]


def written_basis(detail: dict) -> list:
    """★書く3欄が拠って立つ欄の中身★（並び順どおり・比べるためだけ）

    天井・恩恵／当サイトの狙い目／朝一・リセット情報／モード・ゾーン（欄ごと）。
    """
    import derived_sections as _ds
    return _ds.written_basis(detail)   # ★決まりは derived_sections の1か所（mode_apply と共有）★


def carry_written_sections(old_detail: dict, detail: dict, row: dict = None) -> None:
    """★2AIが書いた「狙い目の根拠」「ヤメ時の判断」「立ち回りのコツ」を持ち越す★（2026-11-10）

    ★なぜ★＝この3欄は build_detail が必ず「未確認」で作る（材料から作れない・書くのは
    derived_sections）。持ち越さないと、書いた翌朝の育成で「未確認」に戻るか、
    「前に載っていた内容が消える」と数えられて育成が止まる。
    ★育成は欄の中身を判断しない★＝作り直した欄が「未確認」で、前の欄に中身があるときだけ前の欄を使う。
    ★★ただし、書いた土台が変わったら持ち越さない★★（2026-11-10・Codexの指摘＝実害）＝
      狙い目の線が600G→700Gに変わっても「狙い目の根拠」に600Gが残り、どの検査も通っていた。
      ①3欄が拠って立つ欄（FACT_TITLES＝天井・恩恵／当サイトの狙い目／朝一・リセット情報／モード・ゾーン）の
        どれかが変わった → ★3欄すべて★持ち越さない
        （★「狙い目の根拠」だけにすると、同じ数字が記事のほかの場所にあるとき「立ち回りのコツ」に
          古い狙い目が残った＝Codexの2回目の指摘・pw_10543 で再現）
      ②文の数値が、作り直した記事と機種行にもう無い（derived_sections と同じ数え方）
      のどちらかなら「未確認」のまま残す＝翌朝の STEP 0-K が書き直す対象に戻る
      （消えたことは text_kept が止めない＝_drop_reverted_written）。
    """
    import derived_sections as _ds
    import decide_now as _dn
    if not isinstance(old_detail, dict) or not isinstance(detail, dict):
        return
    secs = detail.get("sections")
    if not isinstance(secs, list):
        return
    prev = {s.get("title"): s for s in (old_detail.get("sections") or [])
            if isinstance(s, dict) and s.get("title") in _ds.TITLES}
    if written_basis(old_detail) != written_basis(detail):
        return
    pairs, toks = _ds.number_pool(detail, row or {})
    for i, s in enumerate(secs):
        if not isinstance(s, dict) or s.get("title") not in _ds.TITLES:
            continue
        old = prev.get(s.get("title"))
        if old is None or not _ds.is_pending(s) or _ds.is_pending(old):
            continue
        nums = [nu for b in (old.get("body") or []) if isinstance(b, str)
                for nu in _dn.numbers_with_unit(b)]
        if not all(nu in pairs or (nu[1] == "" and nu[0] in toks) for nu in nums):
            continue
        secs[i] = json.loads(json.dumps(old))


def _drop_reverted_written(units: list, new_detail: dict) -> list:
    """★持ち越さなかった（土台が変わった）書く欄は、消失として数えない★（2026-11-10）

    ★外すのは「作り直した記事でその欄が未確認」のときだけ★＝持ち越せた欄は今までどおり比べる。
    """
    import derived_sections as _ds
    reverted = {s.get("title") for s in ((new_detail or {}).get("sections") or [])
                if isinstance(s, dict) and s.get("title") in _ds.TITLES and _ds.is_pending(s)}
    return [u for u in units
            if not (u[0] == "body" and len(u) >= 3 and u[1] in reverted)]


def _drop_uncarried_added(units: list, old_detail: dict, new_detail: dict) -> list:
    """★持ち越さなかった（数字が古くなった）足した欄は、消失として数えない★（2026-11-10）

    ★外すのは added-sections.json に載った欄で、作り直した記事に無いものだけ★。
    """
    try:
        added = set(_ba.added_section_titles((old_detail or {}).get("slug")))
    except Exception:                     # noqa: BLE001
        return units
    have = {s.get("title") for s in ((new_detail or {}).get("sections") or []) if isinstance(s, dict)}
    gone = added - have
    # ★節に属する単位（本文・表・注記）だけを外す★（Codexの指摘＝基本情報表の項目名・要約のラベルと名前が同じだと巻き込んだ）
    return [u for u in units if not (u[0] in ("body", "table", "note") and len(u) >= 2 and u[1] in gone)]


def _carry_meta_tests(t) -> None:
    """★2AIが決めた通称・タイプは作り直しで空に戻らない★（2026-11-10）"""
    _old_a = {"sections": [{"title": "天井・恩恵", "body": ["a"]}, {"title": "有利区間", "body": ["足した欄"]},
                           {"title": "勝手な欄", "body": ["控えに無い"]}, {"title": "噂・未確定情報", "body": ["噂"]}]}
    _new_a = {"sections": [{"title": "天井・恩恵", "body": ["a"]}, {"title": "噂・未確定情報", "body": ["噂"]}]}
    _got_a = carry_added_sections(_old_a, _new_a, "zzz_a", titles={"有利区間"}, confirmed={})
    t("★★大手と比べて足した欄（add_items の控えにある名前）を、作り直した記事へ持ち越す（噂の欄の前）★★",
      _got_a == ["有利区間"] and [x["title"] for x in _new_a["sections"]] == ["天井・恩恵", "有利区間", "噂・未確定情報"])
    _old_r = {"sections": [{"title": "天井・恩恵", "body": ["a"]},
                           {"title": "噂・未確定情報", "type": "rumor", "body": ["噂です。"]}]}
    _new_r = {"sections": [{"title": "天井・恩恵", "body": ["a"]}]}
    t("★★噂の欄を、作り直した記事へ持ち越す（新台にも噂を書く）★★",
      carry_rumor_section(_old_r, _new_r) is True and _new_r["sections"][-1]["body"] == ["噂です。"])
    t("　（配線）育成が噂の欄を持ち越している",
      "carry_rumor_section(old_detail, detail)" in inspect.getsource(plan_one))
    _old_n = {"sections": [{"title": "天井・恩恵", "body": ["通常時の天井は999Gです。"]},
                           {"title": "有利区間", "body": ["有利区間は最大3000Gまでです。"]}]}
    _new_n = {"sections": [{"title": "天井・恩恵", "body": ["通常時の天井は999Gです。"]}]}
    t("★★足した欄の数字が、記事にも確定値にももう無ければ持ち越さない★★（根拠3欄と同じ）",
      carry_added_sections(_old_n, _new_n, "zzz_a", titles={"有利区間"}, confirmed={}) == []
      and len(_new_n["sections"]) == 1)
    _conf_n = {"ceiling#yuuri": {"value": {"kind": "GAME", "amount": "3000", "unit": "G", "benefit": "終わり"}}}
    _keep_ast = _ba.added_section_titles
    try:
        _ba.added_section_titles = lambda slug, path=None: ["有利区間"]
        _units_d = [("body", "有利区間", "古い文"), ("fact", "有利区間", "3000G"), ("box", "有利区間", "x")]
        _kept_d = _drop_uncarried_added(_units_d, {"slug": "zzz_a"}, {"sections": []})
    finally:
        _ba.added_section_titles = _keep_ast
    t("★持ち越さなかった足した欄の免除は、節の本文・表・注記だけ（同じ名前の基本情報表・要約は今までどおり比べる）★（Codexの指摘）",
      _kept_d == [("fact", "有利区間", "3000G"), ("box", "有利区間", "x")])
    _keep_ab = globals()["added_basis"]
    try:
        globals()["added_basis"] = lambda s, ti, basis=None: (["50%|fields"], ["payout_rate"])
        _old_f = {"sections": [{"title": "天井・恩恵", "body": ["機械割は50%です。"]},
                               {"title": "有利区間", "body": ["有利区間の割合は50%です。"]}]}
        _new_f = {"sections": [{"title": "天井・恩恵", "body": ["機械割は50%です。"]}]}
        _got_f = carry_added_sections(_old_f, _new_f, "zzz_a", titles={"有利区間"},
                                      confirmed={"payout_rate": {"value": {"1": "60%"}}})
    finally:
        globals()["added_basis"] = _keep_ab
    t("★★確定値から来た数字は、記事のほかの欄に同じ数字があっても、今の確定値に無ければ持ち越さない★★（Codexの指摘）",
      _got_f == [])
    t("　確定値にまだ在れば持ち越す",
      carry_added_sections(_old_n, _new_n, "zzz_a", titles={"有利区間"}, confirmed=_conf_n) == ["有利区間"])
    try:
        globals()["added_basis"] = lambda s, ti, basis=None: (["114.9%|fields", "6|fields"], ["payout_rate"])
        _old_s = {"sections": [{"title": "天井・恩恵", "body": ["a"]},
                               {"title": "高設定の機械割", "body": ["設定6は114.9%です。"]}]}
        _new_s = {"sections": [{"title": "天井・恩恵", "body": ["a"]}]}
        _got_s = carry_added_sections(_old_s, _new_s, "zzz_a", titles={"高設定の機械割"},
                                      confirmed={"payout_rate": {"value": {"1": "97.7%", "6": "114.9%"}}})
    finally:
        globals()["added_basis"] = _keep_ab
    t("★★設定ごとの確定値から来た設定の番号（設定6）も、足したときと同じ数え方で照らす★★（代役の指摘＝毎朝落ちていた）",
      _got_s == ["高設定の機械割"])
    t("　（配線）育成が足した欄を持ち越している（出典から消えた項目も渡す）",
      "carry_added_sections(old_detail, detail, slug, row=machine, gone=_rv_gone)" in inspect.getsource(plan_one))
    # ★★出典から記録した文が消えた項目（gone）の数字で足した欄は持ち越さない★★（2026-11-27・Codex review309 の4）
    # ★★item_values の数は、表示値がまるごと在るときだけ★★（Codex review309 の1）
    _conf_iv = {"item_values#red": {"value": {"values": ["1/8192"]}}}
    _old_iv = {"sections": [{"title": "天井・恩恵", "body": ["a"]},
                            {"title": "赤BB直撃", "type": "table",
                             "tables": [{"headers": ["項目", "確率"], "rows": [["赤BB直撃", "1/8192"]]}]}]}
    try:
        globals()["added_basis"] = lambda s, ti, basis=None: (["1/8192|article"], ["item_values#red"])
        _new_iv1 = {"sections": [{"title": "天井・恩恵", "body": ["a"]}]}
        _got_iv1 = carry_added_sections(_old_iv, _new_iv1, "zzz_a", titles={"赤BB直撃"}, confirmed=_conf_iv)
        _new_iv2 = {"sections": [{"title": "天井・恩恵", "body": ["a"]}]}
        _got_iv2 = carry_added_sections(_old_iv, _new_iv2, "zzz_a", titles={"赤BB直撃"}, confirmed=_conf_iv,
                                        gone=["item_values#red"])
        _old_iv3 = json.loads(json.dumps(_old_iv))
        _old_iv3["sections"][1]["tables"][0]["rows"] = [["赤BB直撃", "1/819255"]]
        _new_iv3 = {"sections": [{"title": "天井・恩恵", "body": ["a"]}]}
        _got_iv3 = carry_added_sections(_old_iv3, _new_iv3, "zzz_a", titles={"赤BB直撃"}, confirmed=_conf_iv)
    finally:
        globals()["added_basis"] = _keep_ab
    t("★★item_values の表示値で足した欄を持ち越す★★", _got_iv1 == ["赤BB直撃"])
    t("　出典から記録した文が消えた項目（gone）の数字なら持ち越さない", _got_iv2 == [])
    t("　表示値の続きに数がある（1/819255）なら持ち越さない", _got_iv3 == [])
    # ★★名指しした確定値が gone なら、記事の別の欄に同じ数があっても持ち越さない★★（Codex review310 の3）
    try:
        globals()["added_basis"] = lambda s, ti, basis=None: (["1/8192|article"], ["item_values#red"])
        _new_iv4 = {"sections": [{"title": "天井・恩恵", "body": ["赤BB直撃は1/8192です。"]}]}
        _got_iv4 = carry_added_sections(_old_iv, _new_iv4, "zzz_a", titles={"赤BB直撃"}, confirmed=_conf_iv,
                                        gone=["item_values#red"])
    finally:
        globals()["added_basis"] = _keep_ab
    t("★★名指しした確定値が出典から消えたら、別の欄に同じ数があっても持ち越さない★★", _got_iv4 == [])
    # ★★名指しした確定値を訂正・取り消したら、別の欄に同じ数があっても持ち越さない★★（Codex review311 の3）
    try:
        globals()["added_basis"] = lambda s, ti, basis=None: (["1/8192|item", "1/8192|article"], ["item_values#red"])
        _new_iv5 = {"sections": [{"title": "天井・恩恵", "body": ["赤BB直撃は1/8192です。"]}]}
        _got_iv5 = carry_added_sections(_old_iv, _new_iv5, "zzz_a", titles={"赤BB直撃"},
                                        confirmed={"item_values#red": {"value": {"values": ["1/4096"]}}})
        _new_iv6 = {"sections": [{"title": "天井・恩恵", "body": ["赤BB直撃は1/8192です。"]}]}
        _got_iv6 = carry_added_sections(_old_iv, _new_iv6, "zzz_a", titles={"赤BB直撃"}, confirmed={})
        _new_iv7 = {"sections": [{"title": "天井・恩恵", "body": ["a"]}]}
        _got_iv7 = carry_added_sections(_old_iv, _new_iv7, "zzz_a", titles={"赤BB直撃"}, confirmed=_conf_iv)
    finally:
        globals()["added_basis"] = _keep_ab
    t("★★名指しした item_values を訂正したら、別の欄に同じ数があっても持ち越さない★★", _got_iv5 == [])
    t("　名指しした確定値を取り消したら持ち越さない", _got_iv6 == [])
    t("　訂正も取り消しも無ければ持ち越す（対照）", _got_iv7 == ["赤BB直撃"])
    # ★★別の項目に同じ値があっても、訂正した項目の値で照らす★★（Codex review315 の3）
    _conf_two = {"item_values#red": {"value": {"values": ["1/4096"]}},
                 "item_values#blue": {"value": {"values": ["1/8192"]}}}
    try:
        globals()["added_basis"] = lambda s, ti, basis=None: (
            ["1/8192|item:item_values#red", "1/8192|item:item_values#blue"], ["item_values#red", "item_values#blue"])
        _new_iv9 = {"sections": [{"title": "天井・恩恵", "body": ["a"]}]}
        _got_iv9 = carry_added_sections(_old_iv, _new_iv9, "zzz_a", titles={"赤BB直撃"}, confirmed=_conf_two)
    finally:
        globals()["added_basis"] = _keep_ab
    t("★★別の項目の同じ値が、訂正した項目の訂正を隠さない★★", _got_iv9 == [])
    # ★★項目名に「|」があっても、その項目の控えで照らす★★（Codex review316 の2）
    try:
        globals()["added_basis"] = lambda s, ti, basis=None: (
            ["1/8192|item:item_values#赤BB|通常", "1/8192|article"], ["item_values#赤BB|通常", "item_values#blue"])
        _new_iv10 = {"sections": [{"title": "天井・恩恵", "body": ["赤BB直撃は1/8192です。"]}]}
        _got_iv10 = carry_added_sections(_old_iv, _new_iv10, "zzz_a", titles={"赤BB直撃"},
                                         confirmed={"item_values#赤BB|通常": {"value": {"values": ["1/4096"]}},
                                                    "item_values#blue": {"value": {"values": ["1/8192"]}}})
    finally:
        globals()["added_basis"] = _keep_ab
    t("　項目名に「|」があっても読み違えず、訂正を見る", _got_iv10 == [])
    try:
        globals()["added_basis"] = lambda s, ti, basis=None: (["1/8192|article"], ["item_values#red"])
        _new_iv8 = {"sections": [{"title": "天井・恩恵", "body": ["赤BB直撃は1/8192です。"]}]}
        _got_iv8 = carry_added_sections(_old_iv, _new_iv8, "zzz_a", titles={"赤BB直撃"}, confirmed={})
    finally:
        globals()["added_basis"] = _keep_ab
    t("　名指しした確定値が取り消されたら、出どころが記事の数でも持ち越さない", _got_iv8 == [])
    # ★出どころの控えが無い古い記録でも、名指しした項目が gone なら持ち越さない★（壊し方 1586 だけが捕まえる形）
    try:
        globals()["added_basis"] = lambda s, ti, basis=None: ([], ["item_values#red"])
        _new_iv11 = {"sections": [{"title": "天井・恩恵", "body": ["赤BB直撃は1/8192です。"]}]}
        _got_iv11 = carry_added_sections(_old_iv, _new_iv11, "zzz_a", titles={"赤BB直撃"}, confirmed=_conf_iv,
                                         gone=["item_values#red"])
    finally:
        globals()["added_basis"] = _keep_ab
    t("　出どころの控えが無くても、名指しした項目が出典から消えたら持ち越さない", _got_iv11 == [])
    # ★名指ししていない確定値でも、gone なら数の出どころに数えない★（壊し方 1580 だけが捕まえる形）
    try:
        globals()["added_basis"] = lambda s, ti, basis=None: ([], [])
        _new_iv12 = {"sections": [{"title": "天井・恩恵", "body": ["通常時の天井は999Gです。"]}]}
        _got_iv12 = carry_added_sections(_old_n, _new_iv12, "zzz_a", titles={"有利区間"}, confirmed=_conf_n,
                                         gone=["ceiling#yuuri"])
        _new_iv13 = {"sections": [{"title": "天井・恩恵", "body": ["通常時の天井は999Gです。"]}]}
        _got_iv13 = carry_added_sections(_old_n, _new_iv13, "zzz_a", titles={"有利区間"}, confirmed=_conf_n)
    finally:
        globals()["added_basis"] = _keep_ab
    t("　名指ししていない確定値でも、出典から消えたら数の出どころに数えない（対照つき）",
      _got_iv12 == [] and _got_iv13 == ["有利区間"])
    t("　（配線）持ち越した欄があれば、項目に結び付かない問題（公式URLが別の機種）でも書かない（Codex review312 の3）",
      '    if _carried_f:\n        _bad_c += [x for x in (_rv.get("invalid_global") or [])'
      in inspect.getsource(plan_one).replace("\r\n", "\n"))
    _src_po = inspect.getsource(plan_one)
    t("　（配線）持ち越した欄が名指しした確定値を確かめ直せなければ書かない（Codex review311 の4）",
      '_bad_c = [x for f in _carried_f for x in ((_rv.get("invalid_fields") or {}).get(f) or [])' in _src_po
      and '    if _bad_c:\n        out["problems"] += [f"控えを確かめ直せません: {x}" for x in _bad_c]\n        return out'
      in _src_po.replace("\r\n", "\n"))
    t("　（配線）持ち越した欄が名指しした確定値も、書く直前の確かめ直し（late_gone）の対象に入れる",
      "for f in added_basis(slug, ti)[1]}" in inspect.getsource(plan_one)
      and "| set(_carried_f))" in inspect.getsource(plan_one))
    _new = {"aliases": [], "info": ""}
    carry_machine_meta({"aliases": ["リコリコ"], "info": "スマスロAT"}, _new)
    t("★★2AIが決めた通称とタイプを、作り直した機種行へ持ち越す★★",
      _new == {"aliases": ["リコリコ"], "info": "スマスロAT"})
    _new2 = {"aliases": ["新しい"], "info": "スマスロBT"}
    carry_machine_meta({"aliases": ["古い"], "info": "スマスロAT"}, _new2)
    t("　作り直した行に値があればそちらが勝つ", _new2 == {"aliases": ["新しい"], "info": "スマスロBT"})
    # ★★検索向けの題名を、載っている中身に合わせる★★（2026-11-10）
    import target_projection as _tpx
    _orig = _tpx.synced
    try:
        _tpx.synced = lambda m, d: True
        _m1 = {"name": "機Z", "seo": {"title": "機Z スペック・基本情報"}}
        set_seo_title(_m1, {}, {"ceilings": {"adopted": [{"v": 1}]}})
        _tpx.synced = lambda m, d: False
        _m2 = {"name": "機Z", "seo": {"title": "機Z 天井・狙い目"}}
        set_seo_title(_m2, {}, {"ceilings": {"adopted": [{"v": 1}]}})
        _m3 = {"name": "機Z"}
        set_seo_title(_m3, {}, {})
    finally:
        _tpx.synced = _orig
    t("★★狙い目が出ていれば題名を「天井・狙い目」に上げる★★（直す前は作ったときのまま）",
      _m1["seo"]["title"] == "機Z 天井・狙い目")
    t("　狙い目が出ていなければ「狙い目」と名乗らない（天井だけなら「天井・スペック」）",
      _m2["seo"]["title"] == "機Z 天井・スペック")
    t("　天井も狙い目も無ければ「スペック・基本情報」", _m3["seo"]["title"] == "機Z スペック・基本情報")
    # ★ページを作る側も、狙い目が出ていなければ「狙い目」と名乗らない／説明文に「（公式確認）」を書かない★
    import build_machine_pages as _bmpx
    _mc = _bmpx._pd.machine_class
    try:
        _bmpx._pd.machine_class = lambda m: "AUTO_PENDING"
        _tpx.synced = lambda m, d: False
        _tt, _dd = _bmpx.build_title_desc(
            {"name": "機Z", "seo": {"title": "機Z 天井・狙い目"}, "release_date": "2026-11-02"}, False, {})
        _tpx.synced = lambda m, d: True
        _tt2, _dd2 = _bmpx.build_title_desc(
            {"name": "機Z", "seo": {"title": "機Z 天井・狙い目"}, "release_date": "2026-11-02"}, False, {})
    finally:
        _bmpx._pd.machine_class = _mc
        _tpx.synced = _orig
    t("★★ページの題名：狙い目が出ていない日は「天井・スペック」に下げる★★",
      _tt == "機Z 天井・スペック" and _dd.startswith("機Zの天井・スペック。"))
    t("　狙い目が出ていれば「天井・狙い目」のまま・説明文も同じ中身を名乗る",
      _tt2 == "機Z 天井・狙い目" and _dd2.startswith("機Zの天井・狙い目。"))
    t("　説明文に「（公式確認）」を書かない（導入日はDMMの値）",
      "公式確認" not in _dd and "11月2日" in _dd)
    # ★★育成：機種ページが「未定」で止まったら、カレンダーの日付で1回だけ確かめ直す★★（2026-11-11・運営者の判断「2A」）
    import dmm_machine as _dm_rt
    _keep_rt = dict(_dm_rt._CALENDAR_DAYS)
    _calls_rt = []
    import release_verdict as _rv_rt
    import tempfile as _tf_rt
    _keep_rv_rt = _rv_rt.STORE
    _rv_rt.STORE = os.path.join(_tf_rt.mkdtemp(prefix="uchi_rv_grow_"), "release_verdicts.json")
    try:
        _dm_rt._CALENDAR_DAYS.clear()
        _und = {"problems": ["IDENTITY_FAILED " + _dm_rt.RELEASE_UNDECIDED_MARK + ": 未定"]}
        # ★★2AIの判断が無いカレンダーの日付では確かめ直さず、候補として問いへ渡す★★（2026-12-20・運営者の判断「A」）
        _r0 = retry_with_calendar(_und, "https://p-town.dmm.com/machines/5118", "2026-12-07",
                                  lambda: (_calls_rt.append(0), {"problems": [], "release": "2026-12-07"})[1],
                                  lambda mid, near: "2026-12-07" if mid == "5118" else "")
        _ruq0 = release_undecided_questions("zzz", "2026-12-07", _r0["problems"], _r0.get("calendar_candidate"))
        _rv_rt.apply({"machine_id": "5118", "day": "2026-12-07", "decision": "UNDECIDED", "by": ["claude", "codex"],
                      "why": "機種ページが未定で名鑑も別の日付・延期とみられる"})
        _ruq_u = release_undecided_questions("zzz", "2026-12-07", _r0["problems"], _r0.get("calendar_candidate"))
        _rv_rt.apply({"machine_id": "5118", "day": "2026-12-07", "decision": "CONFIRM", "by": ["claude", "codex"],
                      "why": "カレンダーとなな徹が同じ日付で導入日として正しい"})
        _r1 = retry_with_calendar(_und, "https://p-town.dmm.com/machines/5118", "2026-12-07",
                                  lambda: (_calls_rt.append(1), {"problems": [], "release": "2026-12-07"})[1],
                                  lambda mid, near: "2026-12-07" if mid == "5118" else "")
        _h1 = dict(_dm_rt._CALENDAR_DAYS)
        _r2 = retry_with_calendar(_und, "https://p-town.dmm.com/machines/5118", "2026-12-07",
                                  lambda: (_calls_rt.append(2), {})[1], lambda mid, near: "")
        _r3 = retry_with_calendar({"problems": ["別の理由"]}, "https://p-town.dmm.com/machines/5118", "2026-12-07",
                                  lambda: (_calls_rt.append(3), {})[1], lambda mid, near: "2026-12-07")
    finally:
        _dm_rt._CALENDAR_DAYS.clear()
        _dm_rt._CALENDAR_DAYS.update(_keep_rt)
    t("★★育成：2AIの判断が無いカレンダーの日付では確かめ直さず、その日付が正しいかを2AIへ問う★★（2026-12-20・運営者の判断「A」）",
      _r0.get("calendar_candidate") == {"machine_id": "5118", "day": "2026-12-07"} and _r0["problems"] == _und["problems"]
      and len(_ruq0) == 1 and "release_verdict.py --apply" in _ruq0[0]["text"] and "day=2026-12-07" in _ruq0[0]["text"])
    t("★★育成：2AIが「未定」と決めた日付は「カレンダーでも見つかりません」と書かず、判断済みと書いて延期先を問う★★（Codex review420 の3）",
      len(_ruq_u) == 1 and "2AIが「未定（延期など）」と判断済み" in _ruq_u[0]["text"]
      and "見つかりません" not in _ruq_u[0]["text"] and "--accept-identity" in _ruq_u[0]["text"])
    t("★★育成：機種ページが「未定」なら、2AIが正しいと決めたカレンダーの日付を渡して1回だけ確かめ直す★★",
      _r1 == {"problems": [], "release": "2026-12-07"} and _h1 == {"5118": "2026-12-07"})
    # ★★見送りの前の導入日確認も、機種ページが「未定」ならカレンダーを見る★★（2026-11-11・Codexの指摘）
    import add_machine_run as _amr_rn
    _keep_f, _keep_l = _dm_rt.fetch, _amr_rn.calendar_lookup

    def _tbd_f(mid, get=None):
        raise _dm_rt.ReleaseUndecided(_dm_rt.RELEASE_UNDECIDED_MARK + ": 未定")
    try:
        _dm_rt.fetch = _tbd_f
        _amr_rn.calendar_lookup = lambda mid, near: "2027-01-12" if (mid, near) == ("5118", "2026-12-07") else ""
        _rn_no = dmm_release_now({"release_date": "2026-12-07",
                                  "identity": {"official_product_url": "https://p-town.dmm.com/machines/5118"}})
        _rv_rt.apply({"machine_id": "5118", "day": "2027-01-12", "decision": "CONFIRM", "by": ["claude", "codex"],
                      "why": "カレンダーとなな徹が同じ日付で延期後の導入日として正しい"})
        _rn = dmm_release_now({"release_date": "2026-12-07",
                               "identity": {"official_product_url": "https://p-town.dmm.com/machines/5118"}})
        _amr_rn.calendar_lookup = lambda mid, near: ""
        _rn2 = dmm_release_now({"release_date": "2026-12-07",
                                "identity": {"official_product_url": "https://p-town.dmm.com/machines/5118"}})
        # ★★前に受け取った日付が残っていても、初回の読みで使わない★★（Codex review422 の2）

        def _cal_f(mid, get=None):
            if _dm_rt._CALENDAR_DAYS.get(str(mid)):
                return {"release_date": _dm_rt._CALENDAR_DAYS[str(mid)]}
            raise _dm_rt.ReleaseUndecided(_dm_rt.RELEASE_UNDECIDED_MARK + ": 未定")
        _dm_rt.fetch = _cal_f
        _rv_rt.apply({"machine_id": "5118", "day": "2026-12-07", "decision": "CONFIRM", "by": ["claude", "codex"],
                      "why": "カレンダーとなな徹が同じ日付で導入日として正しい"})
        _dm_rt._CALENDAR_DAYS["5118"] = "2026-12-07"
        _rn3 = dmm_release_now({"release_date": "2026-12-07",
                                "identity": {"official_product_url": "https://p-town.dmm.com/machines/5118"}})
    finally:
        _dm_rt._CALENDAR_DAYS.pop("5118", None)
        _dm_rt.fetch, _amr_rn.calendar_lookup = _keep_f, _keep_l
        _rv_rt.STORE = _keep_rv_rt
    t("★★見送りの前の導入日確認：機種ページが未定なら、2AIが正しいと決めたカレンダーの日付で延期に気づく★★"
      "（判断が無ければ「確かめられない」＝2026-12-20・運営者の判断「A」）",
      _rn_no == RELEASE_UNCONFIRMED and _rn == "2027-01-12" and _rn2 == RELEASE_UNCONFIRMED)
    t("　前に受け取ったカレンダーの日付が残っていても、初回の読みで使わずに探し直す（Codex review422 の2）",
      _rn3 == RELEASE_UNCONFIRMED)
    t("　（配線）育成の初回の確かめの前にも、前に受け取った日付を消す",
      "_dm_v.use_calendar_day(_amr_v._dmm_machine_id(url), \"\")\n    vo = verify(" in inspect.getsource(plan_one))
    _rdu = release_drift({"release_date": "2026-12-07"}, {}, lambda c: RELEASE_UNCONFIRMED, _dt.date(2026, 11, 20))
    t("　カレンダーでも確かめられなければ見送らない（Codexの再指摘）", "確かめられません" in _rdu)
    _ruq = release_undecided_questions("zzz", "2026-12-07", ["IDENTITY_FAILED " + _dm_rt.RELEASE_UNDECIDED_MARK + ": 未定"])
    t("★★未定のまま止まったら、2AIへ問いを出す（黙って止まり続けない・Codexの指摘）★★",
      len(_ruq) == 1 and "before=2026-12-07" in _ruq[0]["text"]
      and release_undecided_questions("zzz", "2026-12-07", ["別の理由"]) == [])
    t("　（配線）本人性で止まったときの問いに入っている",
      "out[\"questions\"] += release_undecided_questions(slug, old_release, vo[\"problems\"], vo.get(\"calendar_candidate\"))"
      in inspect.getsource(plan_one))
    t("　カレンダーで見つからなければ止まったまま・未定以外の失敗では探さない",
      _r2 is _und and _r3 == {"problems": ["別の理由"]} and _calls_rt == [1])
    # ★昔の機種も載っている中身だけを名乗る★（2026-11-11・運営者の判断）＝判定はチェッカーのデータだけ
    _set = {"unit": "G", "modes": [{"key": "normal", "label": "設定狙い"}],
            "normal": {"good": 99999, "caution": 99999, "excellent": 99999}}
    _lg = {"unit": "G", "modes": [{"key": "normal", "label": "通常"}],
           "normal": {"good": 600, "caution": 500, "excellent": 700}}
    _la = [_bmpx.legacy_about({"checker": _set}),
           _bmpx.legacy_about({"checker": _set, "tenjo_games": 999}),
           _bmpx.legacy_about({"checker": None, "tenjo_display": "通常時1000G+α"}),
           _bmpx.legacy_about({}),
           _bmpx.legacy_about({"checker": _lg}),
           _bmpx.legacy_about({"checker": {**_set, "normal": {**_set["normal"], "ceiling": 800}}})]
    t("★★昔の機種の題名：設定狙いだけなら「設定判別」・チェッカーが無ければ「スペック」・狙い目があれば今までどおり★★",
      _la == ["設定判別・スペック", "天井・設定判別", "天井・スペック", "設定判別・スペック",
              "天井・狙い目・やめどき", "天井・設定判別"])
    # ★関連機種のリンクは最初からHTMLに書く★（2026-11-19・Googleに登録されない対策）
    _mc3 = _bmpx._pd.machine_class
    try:
        _bmpx._pd.machine_class = lambda m: "AUTO_PENDING" if m.get("slug") == "r_pend" else "LEGACY_COMPLETE"
        _rr = [{"slug": "r_a", "name": "A"}, {"slug": "r_b", "name": "B ジャグラー"},
               {"slug": "r_pend", "name": "P ジャグラー"}, {"slug": "r_c", "name": "C"},
               {"slug": "r_d", "name": "D"}, {"slug": "r_e", "name": "E ジャグラー"}]
        _rel = [s for s, _n in _bmpx.related_slugs({"slug": "r_b", "name": "B ジャグラー"}, _rr)]
        _tm = ('<x><div class="article-block is-hidden" id="relatedBlock">\n      <h2 class="block-label">▶ 関連機種</h2>\n'
               '      <div id="relatedList" class="related-list"></div>\n    </div></x>')
        _fh = _bmpx.fill_related(_tm, {"slug": "r_b", "name": "B ジャグラー"}, _rr)
        _fh2 = _bmpx.fill_related(_tm, {"slug": "r_b", "name": "B ジャグラー"}, _rr[:2])
    finally:
        _bmpx._pd.machine_class = _mc3
    t("★★関連機種：同じシリーズが先・残りは一覧で近い順・検索に載せない機種と自分は入れない★★",
      _rel == ["r_e", "r_a", "r_c", "r_d"])
    t("　箱は見える形でリンクを書く（隠したままにしない）",
      'href="/machines/r_e/"' in _fh and "is-hidden" not in _fh)
    t("★★保存済みのページと比べるときは関連機種の箱を伏せる（夜の新台公開を止めない）★★",
      _bmpx.mask_related(_fh) == _bmpx.mask_related(_fh2) and _fh != _fh2)
    t("　（配線）ページの一致検査が伏せてから比べている",
      "mask_related(out.read_text(encoding=\"utf-8\")) != mask_related(h)" in inspect.getsource(_bmpx.stale_pages))
    _mc2 = _bmpx._pd.machine_class
    try:
        _bmpx._pd.machine_class = lambda m: "LEGACY_COMPLETE"
        _lt, _ld =_bmpx.build_title_desc({"name": "機J", "checker": _set, "strategy": "設定狙い主体・天井なし"}, True)
        _lt2, _ld2 = _bmpx.build_title_desc({"name": "機K", "checker": _lg, "strategy": "5.6枚 通常600G〜"}, False)
    finally:
        _bmpx._pd.machine_class = _mc2
    t("　設定狙いだけの昔の機種は「天井・狙い目」と名乗らない（題名も説明文も）",
      _lt == "機J 設定判別・スペック｜小役カウンター ポチポチくん対応"
      and "狙い目" not in _ld and _ld.startswith("機Jの設定判別・スペックを解説。"))
    t("　狙い目のある昔の機種は今までどおり", _lt2 == "機K 天井・狙い目・やめどき｜期待値・立ち回りガイド")
    t("★題名が変わることも、書く理由に数える★（数えないと既にある新台の題名が直らない）",
      "検索向けの題名が変わります" in machine_row_drift(
          {"seo": {"title": "機Z スペック・基本情報"}}, {"seo": {"title": "機Z 天井・狙い目"}}))
    t("　（対照）同じ題名なら理由にしない",
      "検索向けの題名が変わります" not in machine_row_drift(
          {"seo": {"title": "a"}}, {"seo": {"title": "a"}}))
    # ★★導入日が変わって書けたら、Xの訂正告知を投稿待ちへ入れる★★（2026-11-10）
    _q = []
    _r1 = queue_release_correction("zzz_x", "2026-11-04", "2026-12-01", add=lambda m, s: _q.append((m, s)))
    _r2 = queue_release_correction("zzz_x", "2026-11-04", "2026-11-04", add=lambda m, s: _q.append((m, s)))
    _r3 = queue_release_correction("zzz_x", "", "2026-12-01", add=lambda m, s: _q.append((m, s)))
    t("★★導入日が変わったら、Xの訂正告知（数値なし）を投稿待ちに入れる★★"
      "（直す前は延期しても、導入日を書いた告知が直らないまま残った）",
      _r1 is True and _q == [("correction", "zzz_x")])
    t("　導入日が同じ・前の導入日が無いなら入れない", _r2 is False and _r3 is False and len(_q) == 1)
    t("　（配線）書けたあとに呼んでいる",
      "queue_release_correction(slug, got.get(\"old_release\")" in inspect.getsource(apply_one))
    try:
        _tpx.synced = lambda m, d: True
        _d1 = seo_title_drift({"name": "機Z", "seo": {"title": "機Z 天井・スペック"}}, {})
        _d2 = seo_title_drift({"name": "機Z", "seo": {"title": "機Z 天井・狙い目"}}, {})
        _tpx.synced = lambda m, d: False
        _d3 = seo_title_drift({"name": "機Z", "seo": {"title": "機Z 天井・狙い目"}}, {})
        _d4 = seo_title_drift({"name": "機Z", "seo": {"title": "機Z 天井・スペック"}}, {})
    finally:
        _tpx.synced = _orig
    t("★★題名が狙い目の表示と食い違っていれば、見送らない★★（Codexの指摘＝既にある新台の題名が直らなかった）",
      _d1 and not _d2 and _d3 and not _d4)
    t("　（配線）見送りの判定が題名の食い違いを見ている",
      "and not _td" in inspect.getsource(plan_one))
    t("　（配線）育成が題名を決め直している（狙い目の指紋を付けたあと）",
      "set_seo_title(machine, detail, mat)" in inspect.getsource(plan_one))


def _carry_written_tests(t) -> None:
    """★2AIが書いた3欄は作り直しで「未確認」に戻らない★（2026-11-10）"""
    P = _ba.PENDING_TEXT
    old = {"sections": [{"title": "天井・恩恵", "body": ["a"]},
                        {"title": "狙い目の根拠", "body": ["書いた根拠"]},
                        {"title": "ヤメ時の判断", "body": [P]}]}
    new = {"sections": [{"title": "天井・恩恵", "body": ["a"]},
                        {"title": "狙い目の根拠", "body": [P]},
                        {"title": "ヤメ時の判断", "body": [P]}]}
    carry_written_sections(old, new)
    t("★★2AIが書いた欄を、作り直した記事へ持ち越す★★（直す前は翌朝「未確認」に戻った）",
      new["sections"][1]["body"] == ["書いた根拠"] and new["sections"][2]["body"] == [P]
      and new["sections"][0]["body"] == ["a"])
    new2 = {"sections": [{"title": "狙い目の根拠", "body": ["材料から作れた中身"]}]}
    carry_written_sections(old, new2)
    t("　作り直した欄に中身があれば、そちらを使う（古い欄で上書きしない）",
      new2["sections"][0]["body"] == ["材料から作れた中身"])
    # ★★書いた土台が変わったら持ち越さない★★（2026-11-10・Codexの指摘＝狙い目600G→700Gで根拠に600Gが残った）
    _tgt = lambda g: {"title": "当サイトの狙い目", "body": [f"狙い目は、通常{g}G〜です。"]}
    _ceil = {"title": "天井・恩恵", "body": ["天井は850Gです。"]}
    o3 = {"sections": [_ceil, _tgt(600),
                       {"title": "狙い目の根拠", "body": ["天井850Gなので600Gからを目安にしています。"]},
                       {"title": "立ち回りのコツ", "body": ["天井850Gまでの残りを数えて打つ機種です。"]}]}

    def _n3(g):
        return {"sections": [_ceil, _tgt(g), {"title": "狙い目の根拠", "body": [P]},
                             {"title": "立ち回りのコツ", "body": [P]}]}
    n_same = _n3(600)
    carry_written_sections(o3, n_same, {})
    t("　（対照）土台が変わらなければ持ち越す",
      n_same["sections"][2]["body"] == o3["sections"][2]["body"]
      and n_same["sections"][3]["body"] == o3["sections"][3]["body"])
    n_moved = _n3(700)
    carry_written_sections(o3, n_moved, {})
    t("★★狙い目の欄が変わったら、3欄すべて持ち越さない（未確認に戻して書き直させる）★★"
      "（Codexの2回目の指摘＝根拠だけ戻すと、立ち回りに古い狙い目が残った）",
      n_moved["sections"][2]["body"] == [P] and n_moved["sections"][3]["body"] == [P])
    # ★土台の欄の変化だけが効く材料★（文の数値は別の欄にも残っている＝数値の守りでは捕まらない・罠④）
    o4 = json.loads(json.dumps(o3))
    o4["sections"].append({"title": "ゲーム性", "body": ["BIG後700Gまで見る機種で、600Gでも当選します。"]})
    o4["sections"][3]["body"] = ["BIG後の狙い目は600Gからです。"]
    n_moved4 = _n3(700)
    n_moved4["sections"].append(json.loads(json.dumps(o4["sections"][-1])))
    carry_written_sections(o4, n_moved4, {})
    t("★★同じ数字が記事のほかの欄に残っていても、狙い目の欄が変われば立ち回りも持ち越さない★★",
      n_moved4["sections"][3]["body"] == [P])
    # ★数値の守りだけが効く材料★（土台の欄は同じ・ゲーム性の数値だけ変わる）
    o5 = json.loads(json.dumps(o3))
    o5["sections"].append({"title": "ゲーム性", "body": ["CZ後32Gまでが引き戻しの区切りです。"]})
    o5["sections"][3]["body"] = ["CZ後32Gまでを見てから区切る機種です。"]
    n5 = _n3(600)
    n5["sections"].append({"title": "ゲーム性", "body": ["CZ後40Gまでが引き戻しの区切りです。"]})
    carry_written_sections(o5, n5, {})
    t("★★文の数値が記事から消えたら持ち越さない★★（ゲーム性の32G→40Gで、立ち回りの32Gが残らない）",
      n5["sections"][3]["body"] == [P] and n5["sections"][2]["body"] == o5["sections"][2]["body"])
    n_ceil = _n3(600)
    n_ceil["sections"][0] = {"title": "天井・恩恵", "body": ["天井は999Gです。"]}
    carry_written_sections(o3, n_ceil, {})
    t("★★天井の欄が変わったら持ち越さない★★（天井850G→999G）",
      n_ceil["sections"][3]["body"] == [P])
    t("★★持ち越さなかった書く欄は「消えた」と数えない（育成が止まらない）★★",
      not any("天井850Gまでの残り" in x or "600Gからを目安" in x for x in text_kept(o3, n_ceil))
      and not any("600Gからを目安" in x for x in text_kept(o3, n_moved)))
    t("　（対照）ほかの欄の消失は今までどおり止める",
      bool(text_kept(o3, n_ceil)))


def _counter_kept_tests(t) -> None:
    """★液晶ゲーム数／実ゲーム数を書き足しただけの作り直しは止めない★（2026-12-09・Codex review372 の1）"""
    def _d(body, facts):
        return {"sections": [{"title": "天井・恩恵", "body": body}], "factTable": facts}
    old = _d(["**ゲーム数天井**：600G（AT間を数えます） ／ 恩恵：AT"], [["ゲーム数天井", "600G"]])
    new = _d(["**ゲーム数天井**：600G（AT間の液晶ゲーム数を数えます） ／ 恩恵：AT"],
             [["ゲーム数天井", "600G（液晶ゲーム数）"]])
    t("★★天井の行と基本情報表に液晶ゲーム数を書き足すだけなら止めない★★", text_kept(old, new) == [])
    r_old = {"sections": [{"title": "朝一・リセット情報", "body": ["**設定変更後の天井**：300G"]}]}
    r_new = {"sections": [{"title": "朝一・リセット情報", "body": ["**設定変更後の天井**：300G（実ゲーム数）"]}]}
    t("★設定変更後の天井に実ゲーム数を書き足すだけなら止めない★", text_kept(r_old, r_new) == [])
    swap = _d(["**ゲーム数天井**：600G（AT間の実ゲーム数を数えます） ／ 恩恵：AT"], [["ゲーム数天井", "600G（実ゲーム数）"]])
    t("★★液晶→実の書き換えは今までどおり止める★★", text_kept(new, swap) != [])
    num = _d(["**ゲーム数天井**：700G（AT間の液晶ゲーム数を数えます） ／ 恩恵：AT"], [["ゲーム数天井", "700G（液晶ゲーム数）"]])
    t("　（対照）書き足しと一緒に数が変われば止める", text_kept(old, num) != [])
    cz_old = {"sections": [{"title": "確認できたCZ", "body": ["CZは100Gで抽選します。"]}]}
    cz_new = {"sections": [{"title": "確認できたCZ", "body": ["CZは100G（実ゲーム数）で抽選します。"]}]}
    t("★★天井の行でない文（CZ）に液晶／実を足す書き換えは止める★★（Codex review378 の6）", text_kept(cz_old, cz_new) != [])
    cz2_old = {"sections": [{"title": "確認できたCZ", "body": ["天井とは別に、CZは100Gで抽選します。"]}]}
    cz2_new = {"sections": [{"title": "確認できたCZ", "body": ["天井とは別に、CZは100G（実ゲーム数）で抽選します。"]}]}
    t("★★文中に「天井」があっても、天井の見出しの行でなければ止める★★（review379 の5）", text_kept(cz2_old, cz2_new) != [])
    bf_old = _d(["**ゲーム数天井**：600G ／ 恩恵：AT"], [])
    bf_new = _d(["**ゲーム数天井**：600G ／ 恩恵：AT（実ゲーム数）"], [])
    t("★★天井の行でも、恩恵の欄への液晶／実の書き足しは止める★★（review380 の4）", text_kept(bf_old, bf_new) != [])


def _carry_mode_tests(t) -> None:
    """★モード・ゾーンの欄は作り直しで消えない★（2026-10-28）"""
    import inspect
    box = {"title": _ba.MODE_TITLE, "type": "table",
           "tables": [{"headers": ["ゾーン"], "rows": [["100G"]], "note": _ba.MODE_NOTE}]}
    old = {"sections": [{"title": "天井・恩恵", "body": ["a"]}, {"title": "基本スペック", "body": ["b"]},
                        box, {"title": "当サイトの狙い目", "body": ["c"]}]}
    new = {"sections": [{"title": "天井・恩恵", "body": ["a"]}, {"title": "基本スペック", "body": ["b"]},
                        {"title": "当サイトの狙い目", "body": ["c"]}]}
    carry_mode_section(old, new)
    t("★★前の記事のモード・ゾーンの欄を、基本スペックの次へ持ち越す★★（直す前は毎朝「消える」と数えた）",
      [s["title"] for s in new["sections"]] == ["天井・恩恵", "基本スペック", _ba.MODE_TITLE, "当サイトの狙い目"]
      and new["sections"][2] == box
      and not text_kept(old, new, {}))
    t("★前の記事に欄が無ければ何も足さない★",
      (lambda n: (carry_mode_section({"sections": []}, n), n)[1])(
          {"sections": [{"title": "基本スペック", "body": ["b"]}]})["sections"]
      == [{"title": "基本スペック", "body": ["b"]}])
    t("★★育成の本体（plan_one）が持ち越しを呼んでいる★★（呼び出しを外すと関数だけの試験は緑のまま）",
      "carry_mode_section(old_detail, detail)" in inspect.getsource(plan_one))


def _carry_full_tests(t) -> None:
    """★材料側に同じ欄があっても、2AIの注記・回数の行・交換率ごとの値を持ち越す★"""
    old = {"slug": "zzz", "checker": {"unit": "G",
           "modes": [{"key": "normal", "label": "通常"}, {"key": "suru", "label": "スルー", "hasSuru": True}],
           "normal": {"ceiling": 900, "good": 400, "note": "2AIの注記です。", "byRate": {"eq56": {"good": 380}}},
           "suru": {"suru": [{"count": 0, "good": 500}, {"count": 1, "good": 300}]}}}
    new = {"slug": "zzz", "checker": {"unit": "G",
           "modes": [{"key": "normal", "label": "通常"}, {"key": "suru", "label": "スルー"}],
           "normal": {"ceiling": 900, "coinRate": 32}, "suru": {"ceiling": 5}}}
    carry_checker(old, new, [])
    nc = new["checker"]
    t("★★材料側に同じ欄があっても、2AIの注記・交換率ごとの値を持ち越す★★（直す前は毎朝消えた）",
      nc["normal"].get("note") == "2AIの注記です。"
      and nc["normal"].get("byRate") == {"eq56": {"good": 380}}
      and nc["normal"].get("good") == 400)
    t("★★回数の行と回数の印も持ち越す★★",
      nc["suru"].get("suru") == [{"count": 0, "good": 500}, {"count": 1, "good": 300}]
      and [m for m in nc["modes"] if m["key"] == "suru"][0].get("hasSuru") is True)


def _generated_target_tests(t) -> None:
    """★生成器が持つ狙い目の欄は書き換え・取り消しを許し、ほかは今までどおり止める★"""
    import target_projection as _tp
    def _d(body, boxes, pid):
        return {"sections": [{"title": _tp.SECTION_TITLE, "body": body},
                             {"title": "天井・恩恵", "body": ["天井は900Gです。"]}],
                "summaryBoxes": boxes, **({_tp.KEY: pid} if pid else {})}
    b1 = [{"label": "狙い目", "value": "通常400G〜", "role": "target"}]
    old = _d(["狙い目は、通常400G〜です。"], b1, "aaaa")
    new = _d(["狙い目は、通常450G〜です。"],
             [{"label": "狙い目", "value": "通常450G〜", "role": "target"}], "bbbb")
    t("★★線が変わって狙い目の欄・箱が書き換わるのは止めない★★", text_kept(old, new) == [])
    gone = _d([_ba.PENDING_TEXT], [], "")
    t("★★線を取り消して未確認・箱なしに戻るのも止めない★★", text_kept(old, gone) == [])
    t("★★指紋の無い前の記事（人や材料が書いた狙い目）が消えるのは今までどおり止める★★",
      bool(text_kept(_d(["狙い目は、通常400G〜です。"], b1, ""), gone)))
    lost = _d(["狙い目は、通常450G〜です。"],
              [{"label": "狙い目", "value": "通常450G〜", "role": "target"}], "bbbb")
    lost["sections"][1]["body"] = ["天井は999Gです。"]
    t("　狙い目の欄以外の文が変わるのは今までどおり止める", bool(text_kept(old, lost)))
    _gp = lambda body: {"sections": [{"title": "ゲーム性", "body": body}]}
    t("★★ゲームの流れの結びが変わっただけなら止めない★★（2026-10-15）",
      text_kept(_gp(["通常時は**周期抽選**から**CZ**へ進みます"]),
                _gp(["通常時は**周期抽選**から**CZ**へ進む流れがあります"])) == [])
    t("　流れの中身（何から何へ）が変われば今までどおり止める",
      bool(text_kept(_gp(["通常時は**周期抽選**から**CZ**へ進みます"]),
                     _gp(["通常時は**周期抽選**から**AT**へ進む流れがあります"]))))
    t("★★古い結びの行が残っていれば、ひな型のずれとして書く理由になる★★",
      bool(template_drift({}, _gp(["**A**から**B**へ進みます"])))
      and not template_drift({}, _gp(["**A**から**B**へ進む流れがあります"])))


# ★★2AIで何回まで粘るか★★（2026-08-27・運営者の指示）
#   「2AIで結論出して。人に頼らないで。本当にどうしてもの場合だけメール」
STUCK_ASK_LIMIT = 3


def _stuck_state() -> dict:
    """控えを丸ごと読む（★読めないときは空★）。"""
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except Exception:                     # noqa: BLE001
        return {}


def _stuck_save(got: dict) -> bool:
    """控えを書く（★書けなくても処理は止めない★）。"""
    try:
        tmp = f"{STATE_PATH}.{os.getpid()}.stuck.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_PATH)
        return True
    except Exception as e:                # noqa: BLE001
        print(f"  行き詰まりの回数を控えられません（続けます）: {e}")
        return False


def _stuck_count(slug: str, add: int = 0, today: str = "") -> int:
    """その機種で「決まらなかった」回数（★機種ごとに数える★）。

    ★別の機種の失敗を持ち越さない★／★うまく育った日は0に戻す★。
    置き場は「見に行った日」の控えと同じファイル。
    ★控えを書けなかったときは1回目扱い★＝いきなり人へ報告しない。
    """
    # ★★同じ日に何度動いても1回と数える★★
    #   （2026-08-27・Codexの5回目の指摘5）
    #   ★直す前は「行き詰まりを見つけた回数」だった★ので、
    #   下見や再起動で同じ晩に3回動くと、
    #   ★2AIが2回検討していなくても人へ回った★。
    #   数えたいのは「2AIが別の日に考え直しても決まらなかった」回数。
    got = _stuck_state()
    book = got.setdefault("grow_stuck", {})
    rec = book.get(slug)
    if not isinstance(rec, dict):         # ★古い形（数だけ）から移す★
        rec = {"n": int(rec or 0), "day": ""}
    today = today or _dt.date.today().isoformat()
    if add and rec.get("day") != today:
        # ★ほかの欄（読めていない日の数 u）を消さない★（2026-10-12）
        rec = dict(rec, n=int(rec.get("n") or 0) + add, day=today)
        book[slug] = rec
        if not _stuck_save(got):
            return min(rec["n"], 1)
    return int(rec.get("n") or 0)


# ★★読めていない出典がある日が、これだけ続いたら運営者へ回す★★（2026-10-12）
#   ★3回に数えない★だけだと、ずっと読めない出典が1つある機種は運営者に永久に届かない
#   （Codex review226 のP2・実害＝別の出典の訂正で消える場合も黙ったまま）。
#   控えが一時的に切れた程度なら、2AIが数日のうちに付け直して解ける。
STUCK_UNREAD_LIMIT = 7


def _stuck_unread_days(slug: str, today: str = "") -> int:
    """読めていない出典があって数えなかった日の数（★同じ日は1回★）。"""
    got = _stuck_state()
    book = got.setdefault("grow_stuck", {})
    rec = book.get(slug)
    if not isinstance(rec, dict):
        rec = {"n": int(rec or 0), "day": ""}
    today = today or _dt.date.today().isoformat()
    if rec.get("uday") != today:
        rec = dict(rec, u=int(rec.get("u") or 0) + 1, uday=today)
        book[slug] = rec
        if not _stuck_save(got):
            return min(rec["u"], 1)
    return int(rec.get("u") or 0)


def _stuck_clear(slug: str) -> None:
    """うまく育ったので、その機種の回数を0に戻す。"""
    got = _stuck_state()
    if (got.get("grow_stuck") or {}).pop(slug, None) is not None:
        _stuck_save(got)


# ★育成が運営者へ回す質問の題★（ledger_once の呼び出しと、解けたときに閉じる側で同じものを使う）
STUCK_TITLE = "確認済みだった内容を再現できません（育てる処理を止めています）"
DEMOTE_TITLE = "作り直すと検索から外れるので書けません（育てる処理を止めています）"


def _close_stuck_questions(slug: str) -> list:
    """★★育成が書き込みまで通ったので、その機種について運営者へ回した「育てる処理を止めています」の質問を閉じる★★（2026-11-12）

    なぜ＝朝のタスクが2AIで片づけて育成が通るようになっても質問は開いたままで、番人が答えようのない古い質問を
    運営者へ3回メールした（dmm_5086・garei_zero_re）。★閉じるのは育成が出した2つの題だけ★（題の完全一致）。
    ★呼ぶのは `--apply` が通った2か所だけ★（書けた／最後まで読み比べて足すものが無かった＝内容は再現できている）。
    ★下見（--apply なし）・見送り（出典に変化なし）では閉じない★（Codexの指摘＝書き込み前に閉じると、その後失敗しても閉じたまま）。
    閉じられなくても育成は止めない（ログに残す）。返すのは閉じた番号。
    """
    closed = []
    for _title in (STUCK_TITLE, DEMOTE_TITLE):
        try:
            _ids = _oq.close_resolved(_oq.STORE, f"{slug}: {_title}",
                                      "育成が書き込みまで通った（詰まりが解けた）", "grow_machine")
        except BaseException as e:            # noqa: BLE001
            _log(f"  運営者への質問を閉じられませんでした: {type(e).__name__}: {e}")
            continue
        if _ids:
            _log(f"  運営者への質問 #{'・#'.join(str(i) for i in _ids)} を閉じました（{slug} の育成が通った）")
            closed += _ids
    return closed


# ★足りない理由を、読者に分かる言葉へ★（★機械が決めた符丁のまま渡さない★）
#   ★これは表示の言い換えであって、採否も可否も決めていない★
#   ★知らない符丁はそのまま出す★（黙って捨てない）
_LACK_WORDS = {
    "MACHINE_PROFILE_UNKNOWN": "機種の型（AT機かボーナス機か）",
    "CLAIMS_LT_3": "確認できた事実が3件に足りない",
    "CATEGORIES_LT_2": "確認できた話題が2種類に足りない",
    "NO_UNIQUE_GAMEPLAY": "その機種ならではのゲーム性（AT・CZ）",
    "NO_BONUS_PROB": "設定ごとのボーナス確率",
}

# ★その理由に対応する控えの項目★（2026-09-07・Codexの指摘1）
#   ★なぜ要るか★＝機種一覧の行は**実際に記事を書けた時にしか書き換わらない**。
#   そのため答え済みでも古い理由が残り、
#   ★「型を答えたのに、型が足りない」と言い続けていた★（実機のログで確認）。
#   ★対応する項目が無い理由（事実が3件に足りない等）はそのまま残す★
#   （そちらは本当にまだ足りない）。
_LACK_FIELD = {
    "MACHINE_PROFILE_UNKNOWN": "machine_profile",
    "CEILING_STATE_UNKNOWN": "ceiling_state",
    "NO_BONUS_PROB": "bonus_prob",
}

# ★★判定書に直に載っている「まだ決まっていない欄」★★
#   （2026-09-05・Codexの指摘3＝自分で確かめた）
#   ★なぜ理由コードで見ないか★＝`CEILING_STATE_UNKNOWN` は
#   page_decision が**一度も出さない**（実測0か所）。
#   理由コードだけを見ていると★天井の有無は永久に聞けない★。
#   実測（prskkm）＝`ceiling_state: UNKNOWN` なのに
#   理由コードは `MACHINE_PROFILE_UNKNOWN` だけだった。
#   ここは「未回答の欄を2AIへ渡す」だけで、意味は判定していない。
_UNKNOWN_FIELDS = (
    # (判定書の欄, 記録する項目名, 聞く文, 書き方の例)
    ("machine_profile", "machine_profile",
     "★この機種の型を判断してください★"
     "（AT_CZ＝ATまたはCZを持つ／BONUS＝完全告知などのボーナスタイプ）"
     "／★決まらないと検索に載せられません★。",
     '{"profile": "BONUS"}'),
    ("ceiling_state", "ceiling_state",
     "★この機種に天井があるかを判断してください★"
     "（PRESENT＝ある／NONE＝ない）"
     "／★「ボーナスタイプだから天井なし」と決めないでください★"
     "＝別々に確かめること。",
     '{"state": "PRESENT"}'),
)


def _material_state(mat: dict, key: str) -> str:
    """★材料から、いまの型／天井の有無を読む★（2026-09-06）

    ★判定書を作るのと同じ関数を使う★＝同じ規則を2か所に書かない。
    ★読めないときは空★＝呼ぶ側は機種一覧の値に戻る（聞く方へ倒す）。
    """
    if not isinstance(mat, dict):
        return ""
    try:
        if key == "machine_profile":
            return str(_pdz.profile_from_material(mat) or "")
        if key == "ceiling_state":
            return str(_pdz.ceiling_state_from_material(mat) or "")
    except Exception:                     # noqa: BLE001
        return ""
    return ""


def already_answered(mat: dict, slug: str, key: str) -> bool:
    """★その項目は、もう答えてもらっているか★（2026-09-06）

    ★★実機で分かったこと★★＝質問を出す処理は、
    **確定値を材料に足すより前**に走っている。
    そのため「材料を見る」だけでは、答えた直後にまた聞いてしまう
    （2026-09-06朝の本番ログで実際に起きていた）。
    ★控えを直接見る★＝処理の順番に関係なく正しく答えられる。

    ★材料も見る★＝機械が自力で採れたときは、そちらで答え済み。
    ★読めないときは False★＝聞く方へ倒す（聞き逃すより聞きすぎ）。
    """
    _st = _material_state(mat, key) if mat is not None else ""
    if _st and _st != "UNKNOWN":
        return True
    # ★★材料に入っている答えも数える★★（2026-09-07・Codexの指摘1）
    #   ★直す前は型と天井の有無しか材料から読まなかった★ので、
    #   材料にボーナス確率があっても控えに無ければ「未回答」となり、
    #   ★質問は出ないのに「足りないもの」にだけ残る★という
    #   今日直した型と同じ矛盾が起きた。
    #   ★行き先は `adopted`★（`merge_into` が入れる場所と同じ）。
    if isinstance(mat, dict):
        if ((mat.get("adopted") or {}).get(key) or {}).get("value"):
            return True
    try:
        rec = (_cv.for_slug(slug) or {}).get(key) or {}
    except Exception:                     # noqa: BLE001
        return False
    return bool(rec.get("value"))


def indexed_gap_questions(slug: str, complete: bool = False, urls=None,
                          detail: dict = None) -> list:
    """★検索に載っている新台の、空いている箱を埋める問い★（2026-11-10）

    記事に「未確認」の箱が残っていれば、その欄の名前と読む先を渡す
    （天井などの問い＝checker_questions は pending_questions が載っていても出す）。
    ★「狙い目の根拠・ヤメ時・立ち回り」は出さない★＝外の出典ではなく記事の事実から
    書く欄なので、朝の STEP 0-K（derived_sections）の持ち物。
    ★決めるのは2AI／ここは「どこを読めばよいか」を渡すだけ★（pending_questions と同じ）。
    """
    import derived_sections as _ds
    out = []
    if detail is None:
        try:
            dp = _detail_path(slug)
            detail = _sj.read_json(dp, expect=dict) if os.path.isfile(dp) else {}
        except Exception:                 # noqa: BLE001
            detail = {}
    # ★「当サイトの狙い目」も出さない★＝チェッカーの線から作る欄で、線の問いは target_line_questions が出す
    import target_projection as _tp
    boxes = []
    for s in (detail.get("sections") or []):
        if not isinstance(s, dict) or s.get("title") in _ds.TITLES \
                or s.get("title") == _tp.SECTION_TITLE:
            continue
        if _ds.is_pending(s):
            boxes.append(str(s.get("title")))
        # ★★欄の一部だけが「確認中」の表・行も問いに入れる★★（2026-11-10・洗い出し2回目）＝
        #   直す前は欄まるごと未確認のときしか聞かず、表のセルの「確認中」は誰も埋めなかった
        #   （検索に載った新台18機種・24セル）。判定は has_unconfirmed と同じ（_pending_check）。
        elif has_unconfirmed(slug, {"sections": [s]}):
            rows = [str(r[0]) for tb in (s.get("tables") or []) if isinstance(tb, dict)
                    for r in (tb.get("rows") or [])
                    if isinstance(r, list) and r and has_unconfirmed(slug, {"sections": [{"tables": [
                        {"rows": [r[1:]]}]}]})]
            boxes.append(f"{s.get('title')}（一部が未確認" + (": " + "・".join(rows) if rows else "") + "）")
    if boxes:
        links = [str(u) for u in (urls or []) if u]
        scope = "読む先は全部です" if complete else \
            "読む先は全部ではありません（下位ページを含めて、その機種のページを一通り見てください）"
        out.append({
            "kind": "grow_read_sources", "slug": slug, "urls": links, "boxes": boxes,
            "text": ("★検索に載っている機種ですが、空いている欄があります★ " + str(slug)
                     + "／空いている欄: " + " ／ ".join(boxes)
                     + "／★機械では取り出せなかったので、出典の原文を自分で読んで決めてください★"
                     + ("／" + scope + ": " + " ".join(links) if links else "")
                     + "／決めたら confirmed_values.py --record で記録（逐語引用が要ります）"
                     + "／★出典が「無い」と明記していれば、--field cz_state（CZ）・reset_state（朝一・リセット）・"
                       "ceiling_state（天井）を {\"state\": \"NONE\"} で記録（独立2出典）＝欄に「〜はありません」と出る★"
                     + "／★まだどこにも載っていなければ記録しない（未確認のままでよい）★")})
    return out


def pending_questions(cur: dict, mat: dict = None, slug: str = "",
                     complete: bool = False,
                      urls=None) -> list:
    """★まだ検索に載っていない機種は、2AIが原文を読んで埋める★

    ★運営者の指示（2026-09-05）★＝
    「機械的なのやめれば？ 2AIが天井の情報を取りに行けばいいじゃん」

    ★なぜ要るか★＝機械（抽出器）が「天井の記述はあるが採れませんでした」で
    止まると、そのまま「材料が増えていません」で終わり★誰にも回らなかった★。
    実測＝新台14機種のうち0件しか検索に載っておらず、
    12機種で天井=0件、7機種は型が UNKNOWN のままだった。

    ★決めるのは2AI／ここは「どこを読めばよいか」を渡すだけ★。
    ★もう載っている機種には聞かない★（答える意味がないので）。
    """
    out = []
    # ★★狙い目の線は、検索に載っているかに関わらず聞く★★（2026-09-18）
    #   ★運営者の指示★＝「チェッカーの編集も撮ってきた情報で修正あるならやってね」
    #   ★実測★＝新台経路の16機種は**1件も線を持っていなかった**
    #   （`good` が在る機種 0／16・一覧の文も全部が空）＝
    #   ★看板である狙い目チェッカーが、自動で作った機種では動いていなかった★。
    #   ★下の「載っていれば聞かない」より前に置く★＝
    #   線が無いことと検索に載っているかは別の話で、
    #   あとに置くと★載った瞬間に聞かれなくなり、永久に空のまま★になる。
    import checker_verdict as _ckv
    for _q in _ckv.target_line_questions(cur):
        out.append({"text": str(_q), "kind": "grow_checker", "slug": slug})
    pd = (cur or {}).get("page_decision") or {}
    # ★★検索に載っている機種でも、空いている欄は埋める★★（2026-11-10・運営者「更新されないページ他にもないの？」）
    #   ★直す前はここで返していた★＝検索に載った瞬間に、天井の問い（checker_questions）も
    #   「原文を読んで埋めて」の問いも出なくなり、天井が空のまま導入日を迎える新台があった
    #   （検索に載った23機種のうち、天井・恩恵が空4・朝一7・ゲーム性7・CZ7）。
    #   ★載っているかで止めてよいのは「検索に載せるための問い」（型・判定書の UNKNOWN・足りないもの）だけ★。
    #   ＝天井などの問い（下の checker_questions）は載っていても出し、空いている箱の問いを足してから返す。
    # ★★控えを重ねた「写し」で質問を作らせる★★（2026-09-07・Codexの指摘）
    #   ★「答えがあるから聞かない」では駄目★＝早見表の天井は、
    #   保存済みの答えが**いまの候補に無い**とき、わざと聞き直す作り。
    #   一律に落とすと★その聞き直しまで消え、早見表が永久に空になる★。
    #   写しを渡せば、答え済みは向こうが聞かなくなり、
    #   「答えはあるが今は合わない」ものは向こうが聞き直す。
    #   ★本物の材料は変えない★（このあとの処理が使うため）。
    mat2 = mat
    if mat is not None:
        try:
            import copy as _cp_q
            mat2 = _cp_q.deepcopy(mat)
            _cv.merge_into(mat2, slug)
        except Exception:                 # noqa: BLE001
            mat2 = mat                    # ★重ねられないなら元のまま（聞く側へ）★
        for q in _ba.checker_questions(mat2):
            out.append({"text": str(q), "kind": "grow_pending", "slug": slug})
    if pd.get("indexable"):
        return out + indexed_gap_questions(slug, complete=complete, urls=urls)
    # ★★判定書に「まだ決まっていない」と書いてある欄は、必ず聞く★★
    #   （2026-09-05）★材料が無い日（見送り）でも聞ける★のがここの値打ち。
    #   ★★同じ項目を二重に聞かない★★（実機で型・天井が2つずつ出た）＝
    #   記録するコマンドは必ず `--field <項目名>` を含むので、
    #   ★すでにその項目を聞いている質問があるなら足さない★
    #   （文字の意味は読まない。コマンドの形を見るだけ）。
    for _key, _field, _ask, _example in _UNKNOWN_FIELDS:
        # ★★まず材料を見る★★（2026-09-06・本番ログで見つけた）
        #   ★機種一覧の行は、実際に記事を書けた時にしか書き換わらない★ので、
        #   品質ラインに届かない機種は古い「UNKNOWN」のまま残る。
        #   そこだけ見ていたため、★答えた直後に同じことをまた聞いていた★。
        #   ★判定に使うのと同じ関数で読む★＝判定書と食い違わない。
        # ★★もう答えてもらっているなら聞かない★★（2026-09-07）
        #   ★見るのは「控えを重ねた写し」と控えそのもの★＝
        #   この処理は確定値を材料に足すより前に走るため。
        if already_answered(mat2, slug, _key):
            continue
        if str(pd.get(_key) or "UNKNOWN") != "UNKNOWN":
            continue
        if any(f"--field {_field} " in str(q.get("text") or "") for q in out):
            continue
        out.append({
            "kind": "grow_pending", "slug": slug, "field": _field,
            "text": _ask + _ba._record_howto(_field, _example)})
    # ★★足りないものを名指しして、出典を読んでもらう★★
    # ★★答え済みの理由は並べない★★（2026-09-07・Codexの指摘1）
    lack = [_LACK_WORDS.get(r, r) for r in (pd.get("reason_codes") or [])
            if not (_LACK_FIELD.get(r)
                    and already_answered(mat2, slug, _LACK_FIELD[r]))]
    if lack:
        _u = [str(u) for u in (urls or []) if u]
        out.append({
            "kind": "grow_read_sources", "slug": slug, "urls": _u,
            "text": ("★この機種はまだ検索に載っていません★ " + str(slug)
                     + "／足りないもの: " + " ／ ".join(lack)
                     + "／★機械では取り出せなかったので、出典の原文を"
                       "自分で読んで決めてください★"
                     # ★切らない★（2026-09-08・Codexの指摘2/4）
                     #   ★直す前は先頭4本だけ★＝下位ページが一度も出なかった。
                     # ★★「全部」と書けないときは書かない★★
                     #   （2026-09-08・Codexの指摘1）
                     #   ★下位ページを集める前の経路から呼ばれることがある★。
                     #   そこで「全部」と書くと**嘘になる**。
                     + (("／読む先"
                         + ("（全部）" if complete else
                            "（★全部ではありません★下位ページを含めて"
                            "その機種のページを一通り見てください）")
                         + ": " + " ".join(_u)) if _u else "")
                     + "／決めたら confirmed_values.py --record で記録"
                       "（逐語引用が要ります）")})
    # ★★項目名だけで一律に落とす形はやめた★★（2026-09-07・Codexの指摘）
    #   ★「答えがある」と「いまも有効」は別★＝早見表の天井は、
    #   保存済みの答えがいまの候補に無いとき、わざと聞き直す。
    #   一律に落とすとその聞き直しまで消え、早見表が永久に空になる。
    #   いまは「控えを重ねた写し」を渡して、向こうに判断させている。
    # ★同じ文の質問はまとめる★（材料からの質問と、判定書からの質問が重なる）
    seen, uniq = set(), []
    for q in out:
        _t = str(q.get("text") or "")
        if _t in seen:
            continue
        seen.add(_t)
        uniq.append(q)
    return uniq


def grow_result(slug: str, ok: bool, why: str = "",
                today: str = "", count: bool = True) -> dict:
    """★育てた結果を受けて、次にどうするかを決める★（2026-08-27）

    ★ここに切り出した理由★＝判断が処理の中に埋まっていると、
    通しで動かさないと試験できない＝★その守りを一度も確かめられない★。
    （CLAUDE.md「奥の層は、手前を通さずに直接呼んで試す」）

    ok=True  … うまく育った → 回数を0に戻す
    ok=False … 行き詰まった → 1〜2回目は2AIに聞く／3回目で人へ報告
    """
    if ok:
        _stuck_clear(slug)
        return {"do": "ok"}
    # ★★読めていない出典がある日は、3回に数えない★★（2026-10-12）
    #   ★直す前★＝名鑑ページの本文が少し変わっただけで2AIの「使ってよい」の控えが
    #   切れ、材料が減って「前の内容を再現できない」と数えた。3日続いて運営者へ
    #   質問が届いたが、同じ朝に2AIが控えを付け直して解消していた
    #   （見える子ちゃん 10/08・モグモグ風林火山 10/05＝どちらも届いた時には古い質問）。
    #   ★読めていないのは2AIが解ける話★（読み直す・控え直す）なので人へは回さない。
    #   聞くことは毎日聞く。前の内容を消さない守りはそのまま。
    if not count:
        n = _stuck_count(slug)
        u = _stuck_unread_days(slug, today=today)
        if u >= STUCK_UNREAD_LIMIT:
            # ★読めていない日が続いた＝一時的な切れではない★→ 運営者へ
            return {"do": "ledger", "round": n,
                    "detail": (why + f"／★読めていない出典がある日が{u}日続き、"
                               "2AIでも解けませんでした★／旧い内容は公開されたままです。")}
        return {"do": "ask", "round": n,
                "text": ("★2AIで決めてください★ " + slug
                         + " で、前に載せた内容を今夜の材料で再現できません: "
                         + why
                         + "／★読めていない出典があります★＝まずその出典を読み直す・"
                         "使ってよいかを決め直してください（読めていない日は"
                         "運営者へ回す回数に数えません）")}
    n = _stuck_count(slug, add=1, today=today)
    if n < STUCK_ASK_LIMIT:
        return {"do": "ask", "round": n,
                "text": ("★2AIで決めてください★ " + slug
                         + " で、前に載せた内容を今夜の材料で再現できません: "
                         + why
                         + "／出典を取り直すか、別の出典を当たるか、"
                         "その内容を落とすかを決めてください。"
                         "★落とすなら★決定ファイル（slug・lose＝上の『消える/変わる』に並んだ文を"
                         "そのまま・『確認済みだった事実が消えます』が出ていれば lose_claims＝そこに並んだ名前・"
                         "by＝claude,codex・why＝15字以上・old_sha256＝上の記事の指紋）を書き、"
                         "python scripts/grow_machine.py --accept-loss <そのファイル> で控える"
                         f"（{n}回目・{STUCK_ASK_LIMIT}回で報告します）")}
    return {"do": "ledger", "round": n,
            "detail": (why + f"／★2AIで{STUCK_ASK_LIMIT}回試しても"
                       "決まりませんでした★／出典の一時的な不調かもしれません。"
                       "旧い内容は公開されたままです。")}


def ledger_once(slug: str, title: str, detail: str,
                severity: str = "MATERIAL", round_=None) -> None:
    """★2AIで3回決まらなかったときだけ、運営者への質問として届ける★

    （2026-10-01・台帳の廃止で、台帳ではなく `owner_questions` へ）
    確認済みだった内容が再現できなくなった時、毎日同じ理由で止まるだけだと
    **誰も気づかないまま古い内容が公開され続ける**。
    ★機械が回数を数える★＝`grow_result()` が積み上げた控えで3回に届いていなければ届けない
    （呼ぶ側が「3回目です」と言うだけでは通らない）。
    """
    _n = _stuck_count(slug)
    # ★読めていない日が続いた機種も届ける★（2026-10-12・数えるのは機械＝控えの u）
    _rec_u = ((_stuck_state().get("grow_stuck") or {}).get(slug) or {})
    _u = int(_rec_u.get("u") or 0) if isinstance(_rec_u, dict) else 0
    if _n < STUCK_ASK_LIMIT and _u < STUCK_UNREAD_LIMIT:
        try:
            _log(f"  ★運営者へは回しません★（{slug}／控えでは{_n}回目・"
                 f"{STUCK_ASK_LIMIT}回で報告します）")
        except Exception:                                    # noqa: BLE001
            pass
        return
    try:
        _oq.add(_oq.STORE, f"{slug}: {title}", detail)
    except BaseException as e:            # noqa: BLE001
        _log(f"  運営者への質問を控えられませんでした: {type(e).__name__}: {e}")
        return
    # ★★運営者へ回したら、回数を0に戻す★★（2026-10-14）
    #   ★直す前★＝回数が3以上のまま残り、運営者の答えのあとも詰まるたびに1日目から
    #   すぐ運営者へ回っていた（見える子ちゃんは5回・転生王女は3回のまま。
    #   今朝の質問2件は、どちらも同じ朝のうちに2AIが自分で解いていた）。
    #   ★戻したあとは、また2AIが別の日に3回試してから回す★。
    _stuck_reset(slug)


def _stuck_reset(slug: str) -> None:
    """運営者へ回したので、その機種の回数（n）と読めていない日数（u）を0に戻す。"""
    got = _stuck_state()
    book = got.setdefault("grow_stuck", {})
    rec = book.get(slug)
    if isinstance(rec, dict) and (rec.get("n") or rec.get("u")):
        book[slug] = dict(rec, n=0, u=0)
        _stuck_save(got)






def _read_rows() -> list:
    return _sj.read_rows(MACHINES)


def _detail_path(slug: str) -> str:
    return os.path.join(DETAILS, f"{slug}.json")


def find_sources(machine: dict) -> list:
    """いまの出典の顔ぶれ（URL）を数え直す。★軽い工程★

    ★なぜ要るか★（2026-08-14・依頼185のP1）
      既知ページの中身だけを見て見送ると、**別の名鑑に新しく記事が出ても
      永久に気づかない**。顔ぶれが変わっていないことも確かめてから見送る。
      失敗したら空を返す＝呼ぶ側は「見送らない」（fail-closed）。
    """
    try:
        import directory_index as _di
        ident = machine.get("identity") or {}
        name = ident.get("announced_name") or machine.get("name") or ""
        if not name:
            return []
        import add_machine_run as _amr_fs
        fr = _di.find(name)
        # ★材料集めと同じ決め方★（顔ぶれが食い違うと、毎朝の見送り判定が狂う）
        _amr_fs.settle_own_dmm_page(fr.get("results"), str(machine.get("slug") or ""))
        return [str(u) for u in _di.found_urls(fr) if u]
    except Exception:                     # noqa: BLE001
        return []


def _deliver_read(out: dict, src: dict | None) -> None:
    """★型のついた読み取り失敗を、問いの列へ移す★（2026-09-10・CodexのP0）

    ★問いは必ず辞書で足す★（表示側が辞書として読む）。
    ★二重に足さない★
    """
    have = {str((q or {}).get("text") if isinstance(q, dict) else q)
            for q in (out.get("questions") or [])}
    for q in ((src or {}).get("read_questions") or []):
        s = str(q)
        if s and s not in have:
            out.setdefault("questions", []).append(
                {"text": s, "kind": "read_failure",
                 "slug": str(out.get("slug") or "")})
            have.add(s)


# ★機種ページが「未定」で、カレンダーでも今の導入日を確かめられなかった印★（見送らない理由になる）
RELEASE_UNCONFIRMED = "?unconfirmed"


def dmm_release_now(cur: dict) -> str:
    """★その機種のDMMの機種ページに、いま書いてある導入日★（読めない・未定・DMMの機種ページでなければ空）"""
    import dmm_machine as _dmr
    ident = (cur or {}).get("identity") or {}
    m = re.match(r"^https://p-town\.dmm\.com/machines/([0-9]+)/?$", str(ident.get("official_product_url") or ""))
    if not m:
        return ""
    try:
        _dmr.use_calendar_day(m.group(1), "")     # ★前に受け取ったカレンダーの日付を消してから読む★（Codex review422）
        return str(_dmr.fetch(m.group(1)).get("release_date") or "")
    except _dmr.ReleaseUndecided:
        # ★★機種ページが「未定」なら、DMMの導入カレンダーの日付を見る★★（2026-11-11・Codexの指摘＝実害）＝
        #   出典が変わらない日は見送りで、カレンダーだけの延期に気づけなかった
        import add_machine_run as _amr_r
        # ★カレンダーでも確かめられなければ「確かめられない」の印を返す★（Codexの再指摘＝空だと見送りに落ちた）
        # ★★カレンダーの日付は、2AIが「その日付で正しい」と決めたときだけ使う★★（2026-12-20・運営者の判断「A」）
        import release_verdict as _rv_r
        _cal_r = _amr_r.calendar_lookup(m.group(1), str((cur or {}).get("release_date") or ""))
        return _cal_r if _cal_r and _rv_r.calendar_ok(m.group(1), _cal_r) else RELEASE_UNCONFIRMED
    except Exception:                     # noqa: BLE001
        return ""


def release_drift(cur: dict, accepted, release_probe=None, today=None) -> str:
    """★見送ってはいけない導入日の変化★（理由の文 か 空）（2026-11-10・Codexの指摘＝実害）

    出典が変わらない日は「今日は見送り」で、導入日を確かめる手前で戻っていた＝DMMだけが延期を載せても気づけない。
    ①2AIが受け取った導入日の変化がまだ当たっていない ②導入前・新台期間の機種で、DMMの導入日が登録と違う
    のどちらかなら見送らない（このあとの確かめ直しが問いを出す・受け取りを当てる）。
    """
    old = str((cur or {}).get("release_date") or "")
    if not old:
        return ""
    if accepted_release(old, accepted) != old:
        return "2AIが受け取った導入日の変化がまだ当たっていません"
    if not in_new_window(old, today or _dt.date.today()):
        return ""
    now = (release_probe or dmm_release_now)(cur)
    if now == RELEASE_UNCONFIRMED:
        return "DMMの機種ページが未定で、導入カレンダーでも今の導入日を確かめられません"
    if now and now != old and not release_refined(old, now):
        return f"DMMの導入日が登録と違います（{old} → {now}）"
    return ""


def plan_one(slug: str, gather=None, verify=None, probe=None,
             find=None, release_probe=None, cv_skip=()) -> dict:
    """育てられるか調べて、新しい機種データ・記事を作る（★書き込まない★）。

    ★指紋は「読む前」に取る★（2026-08-05・Codex103回目の指摘1）
      以前は計画が終わってから指紋を取っていたので、
      **計画中に別の処理が書き換えると、その新しい姿を指紋にしてしまい**、
      古い計画で相手の追加を消せた。読む前に取れば必ず食い違って止まる。
    """
    import release_verdict as _rv_fp
    out = {"slug": slug, "problems": [], "machine": None, "detail": None,
           "was": None, "now": None, "checked": False, "unchanged": False,
           # ★お知らせは「問題」に入れない★（2026-08-14・依頼190のP1）
           #   「出典の顔ぶれが変わりました／いつもどおり調べます」を
           #   problems に入れていたため、**その文自身が更新を止めていた**。
           "notes": [], "nothing_new_only": False, "cv_used": "",
           # ★2AIへ聞くこと★（2026-08-26）＝材料集めが出した質問を
           #   ここまで持ってくる。★読まないと誰も答えられない★
           "questions": [],
           # ★読む入力は全部指紋に入れる★（2026-08-11・依頼148の指摘2）
           #   2AIの確定値を読むようにしたのに、そこだけ監視の外だった。
           #   計画のあと・書き込みの前に確定値を取り消しても、
           #   古い計画のまま公開できてしまう。
           #   ★無い状態も指紋に入れる★（後から現れた場合も食い違わせる）
           # ★導入カレンダーの日付への2AIの判断も入れる★（Codex review423＝計画のあとに CONFIRM が取り消されても気づかなかった）
           "fingerprint": {p: (_file_sha(p) if os.path.isfile(p) else "")
                           for p in (_detail_path(slug), _pub._page_path(slug),
                                     MACHINES, SITEMAP, _cv.STORE, _rv_fp.STORE)}}
    rows = _read_rows()
    cur = next((m for m in rows if m.get("slug") == slug), None)
    if cur is None:
        out["problems"].append("その機種は一覧にありません")
        return out
    try:
        out["was"] = _pdz.machine_class(cur)
        out["old_release"] = str((cur or {}).get("release_date") or "")
    except _pdz.DecisionError as e:
        out["problems"].append(f"いまの判定書が壊れています: {e}")
        return out
    _scope = grow_scope_problem(cur)
    if _scope:
        out["problems"].append(_scope)
        return out
    mode = (_pdz.load_policy() or {}).get("mode")
    if mode != "normal":
        out["problems"].append(f"検索方針が通常ではありません（{mode}）")
        return out
    left = _pub.unfinished()
    if left:
        out["problems"].append(
            f"前回の公開が途中で終わっています（{left.get('slug')}）")
    if out["problems"]:
        return out

    # ★★軽い様子見★★（2026-08-13・台帳#346・運営者の採用）
    #   前回見た出典が1つも変わっていなければ、その日は何もしない。
    #   ★これは「今日は書かなくてよいか」の判定にだけ使う★
    #   ＝「変わっていないから前の材料を使い回して書く」は絶対にしない
    #     （出典が消えたり書き換わったりしても古い値を出し続けるため）。
    #   ★確かめられなかったページは「変化なし」に数えない★（fail-closed）
    #   ★新しい出典を探す工程は省かない★＝ここは既知のURLしか見ない。
    # ★見送ってよいのは「出典の顔ぶれも中身も同じ」ときだけ★
    #   （2026-08-14・依頼185のP1）以前は既知URLだけを見て見送っていたので、
    #   ★別の名鑑に新しく記事が出ても永久に気づかなかった★
    #   （「新しい出典を探す工程は省かない」と書いておきながら省いていた）。
    #   いまは先に**いまの出典の顔ぶれ**を数え直し、前回と同じで、
    #   かつ既知ページが全部同じときだけ見送る。
    out["probe_rows"] = []
    if probe is not False:
        _known = sorted((_probe_state().get(slug) or {}).get("urls") or [])
        if _known:
            _now = sorted((find or find_sources)(cur) or [])
            if _now and _now == _known:
                _pr = (probe or _pp.check_all)(_known)
                out["probe_rows"] = _pr.get("rows") or []
                # ★★ひな型がずれていたら見送らない★★
                #   （2026-09-03・Codexの指摘3）＝出典が変わらなくても、
                #   こちらのひな型を変えた日は記事を追いつかせる必要がある。
                #   ★③と同じ関数・同じ材料で見る★＝食い違うと
                #   「毎日調べ直すが毎日書かない」を繰り返す。
                _dp0 = _detail_path(slug)
                _od0 = (_sj.read_json(_dp0, expect=dict)
                        if os.path.isfile(_dp0) else {})
                # ★★導入日の変化があれば見送らない★★（2026-11-10・Codexの指摘）＝
                #   試験で通信の差し替え（probe）を渡したときは、release_probe も渡したときだけ確かめる（通信しない）
                _rd = ""
                if _pr.get("skip") and (probe is None or release_probe is not None):
                    try:
                        _rd = release_drift(cur, identity_accepted(slug), release_probe)
                    except Exception as e:        # noqa: BLE001
                        _rd = f"導入日の変化を確かめられません（{type(e).__name__}）"
                    if _rd:
                        out.setdefault("notes", []).append(f"見送りません: {_rd}")
                # ★★題名が中身と食い違っていれば見送らない★★（2026-11-10・Codexの指摘＝既にある新台の題名が直らなかった）
                _td = seo_title_drift(cur, _od0)
                if _pr.get("skip") and _td:
                    out.setdefault("notes", []).append("見送りません: 検索向けの題名が中身と食い違っています")
                if (_pr.get("skip") and not template_drift(cur, _od0)
                        and not confirmed_drift(slug) and not _rd and not _td):
                    out["problems"].append(
                        "出典の顔ぶれも中身も前回から変わっていません"
                        "／2AIの確定値も増えていません（今日は見送ります）")
                    out["unchanged"] = True
                    # ★★見送る日でも、載っていないなら聞く★★（2026-09-05）
                    #   ★直す前★＝ここで戻っていたので、質問に到達しなかった
                    #   （実測：パリピ孔明は材料が足りているのに永久に沈黙）。
                    #   ★出典が変わっていなくても、機械が読めていないだけで
                    #   原文には書いてある★のだから、2AIが読めば決まる。
                    # ★ここは下位ページを集める前★（2026-09-08・Codexの指摘1）
                    #   ＝「全部」とは書けない。嘘をつかない。
                    out["questions"] += pending_questions(
                        cur, None, slug, urls=_known)
                    return out
            elif _now and _now != _known:
                # ★これは「調べる理由」であって「できない理由」ではない★
                #   （2026-08-14・依頼190のP1）problems に入れると
                #   後段の `if out["problems"]: return` で必ず止まり、
                #   それでも main は新しい顔ぶれを控えるので、
                #   ★新しい出典を見つけた日だけ書けず、翌日は見送る★
                #   という逆流ができていた。
                out["notes"].append(
                    f"出典の顔ぶれが変わりました（{len(_known)}件→{len(_now)}件）"
                    "／いつもどおり調べます")

    ident = cur.get("identity") or {}
    name = ident.get("announced_name") or cur.get("name")
    maker = ident.get("manufacturer_id") or ""
    url = ident.get("official_product_url") or ""
    # ★★2AIが受け取った表記の変化を、DMMでの確かめ直しの前に当てる★★（2026-10-29・Codex review 9fe1f3b5 の1）＝
    #   確かめ直しは登録済みのメーカーで照合するので、控えを後で読むと、その前で必ず止まっていた。
    #   当てた値は機種行の作り直しにも流れ、identity_same が (項目, 前, 後) を受け取り済みとして通す。
    #   ★控えが読めなければ止める★（文言に「本人性」を入れない＝書く直前の見直しで捨てられないように）
    try:
        _id_ok = identity_accepted(slug)
    except Exception as e:                # noqa: BLE001
        out["problems"].append(f"表記の変化の控え（grow_identity_accepted.json）を読めません（{type(e).__name__}）")
        return out
    name, maker = apply_accepted_identity(name, maker, _id_ok)
    # ① 本人性を確かめ直す（同定はDMMの機種ページで行う）
    #   ★以前ここで一覧カード用の下ごしらえをしていた★（`_ensure_list`）。
    #   メーカー公式の巡回は 2026-08-16（台帳#377）に仕組みごと消したので、
    #   呼び出しだけが残って **毎朝 NameError で落ちていた**（2026-08-17に発覚）。
    import add_machine_run as _amr
    verify = verify or _amr.verify_official
    # ★登録済みの登場年月を渡して照合させる★（空だと検査ごと素通りする）
    old_release = str(cur.get("release_date") or "")
    if old_release and str(ident.get("market_release_date") or "") != old_release:
        out["problems"].append(
            f"登録済みの登場年月が食い違っています（一覧 {old_release!r} / "
            f"identity {ident.get('market_release_date')!r}）")
        return out
    # ★★新台の範囲（導入月）は当てない★★（2026-10-01・更新タスクの自己修正）
    #   ここは公開済みの機種の本人性を確かめ直すだけ。★当てていた★ので、
    #   導入2か月目から毎朝「新台の範囲外」で止まり、何も育てられなかった。
    # ★★自機種のタグも渡す★★（2026-11-09・更新タスクの自己修正）＝名前にスマスロ・Lが無く info も空の機種は、
    #   DMMの見出しに「スマスロ」が付いた日から「タイトルはスマスロ版だが自機種はスマスロではない」で毎朝止まった
    #   （pw_10523・pw_10501）。型式名（DMMで確かめた L…）からスマスロと分かれば smart を足す。
    import claim_identity as _ci_v
    import functools as _ft_v
    verify = _ft_v.partial(verify, my_tags=_ci_v.verify_tags(cur, name))
    # ★★2AIが受け取った導入日の変化（延期など）を当てて確かめ直す★★（2026-11-10）＝
    #   当てた導入日は機種行の作り直し（vo["release"]）に流れ、identity_same が (項目, 前, 後) を受け取り済みとして通す
    _chk_release = accepted_release(old_release, _id_ok)
    # ★前に受け取ったカレンダーの日付を、初回の確かめの前に消す★（Codex review422＝前の CONFIRM のまま確かめて、探し直しまで進まなかった）
    import add_machine_run as _amr_v
    import dmm_machine as _dm_v
    _dm_v.use_calendar_day(_amr_v._dmm_machine_id(url), "")
    vo = verify(name, url, maker, _chk_release, require_recent=False)
    # ★★機種ページが「未定」のままなら、DMMの導入カレンダーで日付を探し直して1回だけ確かめ直す★★
    #   （2026-11-11・運営者の判断「2A」＝カレンダーの日付で公開した機種が、毎朝ここで止まらないように。延期にも追いつく）
    vo = retry_with_calendar(vo, url, _chk_release or old_release,
                             lambda: verify(name, url, maker, _chk_release, require_recent=False))
    if vo.get("problems"):
        out["problems"] += [f"本人性を確かめ直せません: {p}" for p in vo["problems"]]
        # ★★DMMのメーカー表記が変わったときは、受け取るかを2AIへ問う★★（Codex review 9fe1f3b5 の1）
        out["questions"] += maker_change_questions(slug, maker, vo["problems"])
        # ★★DMMの導入日が変わったときも、延期として受け取るかを2AIへ問う★★（2026-11-10）
        out["questions"] += release_change_questions(slug, old_release, vo["problems"])
        # ★★機種ページが未定で、カレンダーでも確かめられずに止まったときも問う★★（2026-11-11・Codexの指摘）
        out["questions"] += release_undecided_questions(slug, old_release, vo["problems"], vo.get("calendar_candidate"))
        # ★★型のついた失敗は、必ず問いにして返す★★（2026-09-10・CodexのP0）
        #   ★直す前はここで戻っていた★ので、
        #   ★育成レーンで毎朝止まる機種の問いが、どこにも出なかった★。
        _deliver_read(out, vo)
        return out
    # ★機種ページが年月までで、登録の日付を2AIが確かめ済みなら、その日付のまま進む★（2026-12-27）
    #   ★登録の日付を変えない時だけ★（受け取り済みの別の日付への変更は、今までどおりの道に任せる＝Codexの指摘）
    if _chk_release == old_release and month_of_confirmed_day(_chk_release, vo.get("release"), url):
        vo = dict(vo, release=_chk_release)
    if old_release and vo.get("release") and vo["release"] != old_release:
        # ★★「月だけ」→「日まで」は食い違いではない★★（2026-08-21・台帳#383）
        #   2026-08-16 に公開済み機種の身元を DMM へ移した（台帳#377）。
        #   移す前は「2026-08」のように月だけだった機種があり、DMM は日まで持つ。
        #   ★同じ月をより細かく言っているだけ★なので、止める理由がない。
        #   直す前は、この形で**育てるレーンが全機種止まっていた**
        #   （2026-08-17に garei_zero_re / prskkm / ssb1 の3件が全部これ）。
        #
        #   ★見るのは形だけ★＝新しい値が古い値の続きになっているか
        #   （「2026-08」+「-」で始まるか）。意味の判断はしていない。
        #   ★release_date は勝手に書き換えない★＝ここでは通すだけ。
        #   細かくするかどうかは別の判断（値を作る話になるため）。
        if not release_refined(old_release, vo["release"]) and vo["release"] != _chk_release:
            out["problems"].append(
                f"登場年月が変わっています（{old_release} → {vo['release']}）"
                "／自動では直しません")
            # ★★延期などは2AIが受け取れる★★（2026-11-10＝直す前は問いも出ず、古い導入日のまま止まった）
            out["questions"] += release_change_questions(slug, old_release, out["problems"][-1:])
            return out
        # ★★日が分かったことを「予定」として返す（★ここでは書かない★）★★
        #   （2026-08-29・運営者の指示／Codexの指摘を受けて作り直した）
        #   ★ここで書いてはいけない理由★
        #     ①このあと指紋を取るので、書くと `apply_one` が
        #       「計画後に変わった」で必ず止まる
        #     ②下見（--apply なし）でも書いてしまう
        #     ③鍵の外なので、同時に走る処理の更新を消しうる
        #   ★書くのは呼び出し側（--apply のとき・鍵の中・計画の前）★
        out["release_refine"] = {"old": old_release, "new": vo["release"]}
    # ② 材料を集め直す
    gather = gather or _amr.gather
    # ★★機種を名乗って材料を集める★★（2026-08-20・Codex依頼239）
    #   ★穴だったところ★＝slug を渡していなかったので、
    #   `maker_material_decision` が**機種ごとの控えを引かず**、
    #   2AIが「このページは使わない」と決めた分が
    #   更新経路では効いていなかった。名簿の変更でそのページが
    #   MATCH になった瞬間、拒否を無視して材料に戻せた。
    #   （新台経路は最初から渡している。更新経路だけ抜けていた）
    got = gather(name, maker, slug=slug,
                 machine_name=vo.get("identity_name") or name,
                 release_date=str(vo.get("release") or ""))
    # ★★集めた材料を、手を加える前に控える★★（2026-10-25・更新タスクの自己修正）
    #   書く直前の再確認（apply_one）が、取り直さずに同じ材料で見直すため。
    out["_gathered"] = _copy_gathered(got)
    # ★次回の「軽い様子見」に使うため、見た出典URLを控える★
    #   （2026-08-13・台帳#346）ここで初めて確定するので、
    #   材料を集めたあとに控える。書けなくても処理は止めない。
    out["source_urls"] = list(got.get("urls") or [])
    # ★★材料が集まらなくても質問は受け取る★★（2026-08-26）
    #   ★止まる理由そのものが質問になっている★ことが多い
    #   （同定で外れたページを使ってよいか、等）。
    #   材料が無いときに捨てると、**止まった機種が永久に解けない**。
    out["questions"] += [q for q in (got.get("maker_questions") or [])]
    # ★★「同じ出どころか」の問いも受け取る★★（2026-09-18）
    #   ★メーカー表記の問いとは記録先が違う★ので別の入れ物で持ち回る。
    #   ★ここで受け取らないと、育成レーンでは黙って消える★（罠③）。
    out["questions"] += [q for q in (got.get("lineage_questions") or [])]
    # ★★型のついた読み取り失敗も受け取る★★（2026-09-10・CodexのP0）
    _deliver_read(out, got)
    # ★材料が返っても「書いてはいけない理由」があれば止める★
    #   （2026-08-05・Codex102回目の指摘1。転載の疑いなどは
    #     material が作られても新台側では公開を止めている）
    # ★★「読めなかった出典がある」は、止める・止めないに関わらず聞く★★
    #   （2026-09-18・★既定は2AI★へ切り替えたとき）
    #   ★直す前は下の `if blk:` の中にしか無かった★ので、
    #   止める理由の名簿から外した項目（名鑑の一覧が読めない・
    #   メーカー欄を読めない等）では、★いちばん読めていない機種で
    #   問いが1つも出なくなった★＝聞かれないので永久に解けない。
    #   ★止まらなくなったぶん、聞く側へ必ず回す★のが対になる。
    # ★★問いは必ず辞書で持ち回る★★（2026-09-08・Codexの指摘）
    #   ★直す前は文字列のまま足していた★ので、表示のところが
    #   `_q.get(...)` を呼んで**実際に走らせると落ちた**。
    for _q in _ba.unresolved_questions(
            got.get("problems") or [],
            got.get("all_urls") or got.get("urls"),
            complete=bool(got.get("all_urls_complete"))):
        out["questions"].append({"text": str(_q),
                                 "kind": "grow_unresolved",
                                 "slug": slug})
    blk = _amr.blocking_problems(got.get("problems") or [])
    if blk:
        out["problems"] += [f"止めました: {p}" for p in blk]
        # ★★止めるときこそ、2AIに聞く★★（2026-09-08・Codexの指摘）
        #   ★直す前はここで返していた★ので、名鑑の一覧が読めない等で
        #   止まった機種は、★いちばん読めていないのに問いが1つも出ない★。
        #   ＝新台側（run_one）は直したのに、育成側だけ残っていた。
        out["questions"] += pending_questions(
            cur, got.get("material"), slug,
            complete=bool(got.get("all_urls_complete")),
            urls=got.get("all_urls") or got.get("urls"))
        return out
    mat = got.get("material")
    if not mat:
        # ★★材料が集まらなくても、2AIの確定値だけで進む★★
        #   （2026-09-06・Codexの指摘1。★私は「直せない」と判断したが
        #     間違いだった★＝`merge_into({})` は空の辞書を受け取り
        #     `setdefault()` で箱を作る（実測＝prskkm で3項目・
        #     at_specs / czs の箱ができた）。記事の骨組み
        #     （機種名・メーカー・公式URL・導入日）は `mat` ではなく
        #     既存行と本人性確認から渡している）。
        #   ★安全網はそのまま★＝あとの `claims_grew()` / `text_kept()` が
        #   「前に載っていた内容を再現できない」なら止める。
        if not has_confirmed(slug):
            out["problems"].append("材料を集められません: "
                                   + " / ".join(got.get("problems")
                                                or [])[:200])
            # ★★材料が集まらない日でも、決まっていないことは聞く★★
            #   （2026-09-05・Codexの指摘3）★ここで戻ると、
            #   出典が1つしか無い機種などは**永久に沈黙する**。
            out["questions"] += pending_questions(
                cur, None, slug,
                complete=bool(got.get("all_urls_complete")),
                urls=got.get("all_urls") or got.get("urls"))
            return out
        out["notes"].append(
            "材料を集められませんでしたが、2AIの確定値だけで進みます"
            "（" + " / ".join(got.get("problems") or [])[:160] + "）")
        mat = {}
        got["material"] = mat
    # ★ここまで来たら「実際に見に行けた」★（依頼181のP1）
    #   本人性の確認や材料集めに失敗した機種を「確認済み」にしない。
    out["checked"] = True
    # ★★まだ検索に載っていないなら、決められないことを必ず聞く★★
    #   （2026-09-05）★ここに置く理由★＝後段（記事の組み立て・
    #   消失の判定）がどう転んでも、載っていない機種には聞くべきだから。
    #   材料が増えなかった回ほど、この質問が要る。
    out["questions"] += pending_questions(
        cur, mat, slug,
        complete=bool(got.get("all_urls_complete")),
        urls=got.get("all_urls") or got.get("urls"))
    # ★★「読み取りに失敗したものも聞く」は、材料集めの直後へ移した★★
    #   （2026-09-18）＝ここに在ったものと**同じ問い**を、
    #   `blocking_problems` を見る手前で、止める・止めないに関わらず作る。
    #   ★移した理由★＝止める理由の名簿から項目を外したので、
    #   ここまで来ない機種（早く返る道）で問いが1つも出なくなった。
    #   ★元の記録★＝実測（2026-09-07・過去7日）で
    #   「天井の記述はあるが採れませんでした」が145回、誰にも聞かれずに
    #   捨てられ、事実が3件に届かないまま永久に検索へ載らなかった。
    # ★2AIで確定した値も材料に足す★（2026-08-11・台帳#316）
    #   足す場所が add_machine_run の中の1か所にしか無かったので、
    #   **確定値を載せた機種はここで「前に載っていた内容が再現できない」**
    #   と判定され、育てる処理が毎日止まっていた（パリピ孔明・ガレイゼロ）。
    #   ＝「読む側を1か所しか繋いでいなかった」型の穴。
    #   ★読めないことを黙って「無い」にしない★（例外は理由として残す）
    # ★★記事に使う指紋は、この時点のものを持ち回る★★
    #   （2026-09-06・Codexの指摘2）＝あとで取り直すと、
    #   書き込み検査のあとに確定値が更新されたとき
    #   ★記事には古い値・控えには新しい指紋★になり、その分が消える。
    out["cv_used"] = confirmed_fingerprint(slug)
    try:
        # ★★合流の前に確かめる★★（2026-11-24・Codexの2回目の指摘1）＝
        #   引用か根拠がページから消えた項目（gone）は合流させない＝2AIが答えるまで新しく載せない。
        #   ★前に載せた値だった場合★は、作り直した記事からその値が消えるので
        #   「前に載せた内容を再現できない」で書かずに止まり、2AIへの問い（下の review）が出る
        #   ＝公開中の記事は前の値のまま・2AIが記録し直せば翌朝に通る。
        #   ★確定値が無い機種は reverify の中で何もせず返る★（取りに行かない）
        _rv = _cv.reverify(slug, name=vo.get("identity_name") or name,
                           official_url=url, detail=True)
        # ★cv_skip＝書く直前の確認で、最初の計画が見送った項目★（Codexの7回目の指摘1）＝
        #   書くのは最初の計画なので、その項目は再計画でも合流させない（使っていない項目の
        #   取得失敗で止まらないように）
        _rv_gone = sorted(set(_rv.get("gone") or []) | set(cv_skip or ()))
        out["cv_gone"] = sorted(_rv.get("gone") or [])   # ★書く直前の確認で比べる★（apply_one）
        _added = _cv.merge_into(mat, slug, skip=_rv_gone, rows=_rv.get("rows"))
        out["cv_added"] = sorted(_added or [])   # ★記事に実際に合流した項目★（late_gone）
        if _rv_gone:
            # ★見送った値がある回は、控え全体の指紋を「反映済み」として控えない★
            #   （Codexの6回目の指摘2＝控えると、出典が戻っても控えが同じなので
            #   二度と確かめ直しに来ず、見送った値が記事に入らない）
            out["cv_used"] = ""
            # ★見送った項目を次回まで覚えておく★（Codexの7回目の指摘2＝前に控えた指紋が
            #   今と同じだと確かめ直しに来ない）。書けた回（remember_confirmed）で外れる
            remember_gone(slug, _rv_gone)
        # ★止める理由は、実際に合流させた項目の問題だけ★（Codexの6回目・7回目の指摘1）＝
        #   今回は使わない控えの問題は止めずにお知らせに出す（関係ない更新まで止まった）
        _rv_bad = _cv.used_invalid(_rv, _added)
        _rv_unused = [m for m in (_rv.get("invalid") or []) if m not in _rv_bad]
        if _rv_unused:
            out["notes"] += [f"今回は使わない確定値の控えに問題があります: {x}"
                             for x in _rv_unused[:3]]
        _rv = dict(_rv, invalid=_rv_bad)
        if _rv_gone:
            _log("  出典から記録した文が消えた値は、2AIが答えるまで載せません: "
                 + " / ".join(_rv_gone))
        if _added or _rv_gone:
            if _added:
                _log("  2AIで確定した値を材料に足しました: " + " / ".join(_added))
            # ★★育てる側も、出典を取り直して確かめる★★
            #   （2026-08-24・Codexの17回目）
            #   ★新台側だけ再確認を通していた★＝
            #   出典が変わっても、控えを手で書き換えられても、
            #   **育てる経路だけは値を公開できた**。
            #   ＝「record も load も grow も緑。繋ぐと再確認が抜ける」型。
            #   ★★止めるものと、2AIへ回すものを分ける★★
            #     （2026-09-08・台帳#585・運営者の承認）
            #     引用も根拠もページに在るのに、無関係な場所が変わっただけで
            #     止めていた＝確かめた値が1日で使えなくなっていた。
            #   ★取り直しは合流の前（上）で済ませている★
            for _q in (_rv.get("review") or []):
                # ★消さずに2AIへ★（判断は人でも機械でもなく2AI）
                out["questions"].append(
                    {"text": ("出典のページが変わっています（引用の周りが変わった／"
                              "記録した引用や同定の根拠が見当たらない）。"
                              "いまのページを読んで、この値の根拠として"
                              "まだ成り立つか判断してください（成り立つなら今のページの文で"
                              "confirmed_values.py --record し直す・成り立たなければ、"
                              "下の行の末尾にある命令でその項目だけ取り消す"
                              f"＝--field を省くと機種の確定値が全部消える）: {_q}"),
                     "kind": "source_context_changed", "slug": slug})
            if _rv.get("invalid"):
                out["problems"] += [
                    f"控えを確かめ直せません: {x}"
                    for x in (_rv.get("invalid") or [])]
                return out
    except Exception as e:                    # noqa: BLE001
        out["problems"].append(
            f"2AIの確定値を読めません: {type(e).__name__}: {e}")
        return out
    release = vo.get("release") or (cur.get("release_date") or "")
    machine = _ba.build_machine(
        slug, vo.get("identity_name") or name, maker, url, release, mat,
        identity_binding=ident.get("identity_binding", ""),
        identity_evidence_ref=ident.get("identity_evidence_ref", ""))
    # ★育てても消えてはいけない控え★（2026-08-16・依頼213の指摘2）
    #   identity は毎回作り直すので、明示的に引き継がないと落ちる。
    #   ★検定番号はDMMには無い★＝移行前の記録が唯一の記録になる。
    out["problems"] += _carry_identity(ident, machine.get("identity"))
    # ★2AIが決めた狙い目の線も持ち越す★（2026-09-26・台帳#716）
    out["problems"] += carry_checker(cur, machine, out["questions"])
    # ★2AIが決めた通称・タイプも持ち越す★（2026-11-10・machine_meta）
    carry_machine_meta(cur, machine)
    detail = _ba.build_detail(slug, vo.get("identity_name") or name, release, mat,
                              machine_row=machine)
    # ★★記事と機種行の両方に同じ指紋を書く★★（2026-10-04・target_projection）＝
    #   ページは2つが等しいときだけ狙い目の4表示を出す。そろっていなければ両方から消す。
    import target_projection as _tp
    if detail.get(_tp.KEY):
        machine[_tp.KEY] = detail[_tp.KEY]
    else:
        machine.pop(_tp.KEY, None)
    out["problems"] += _tp.sync_problems(machine, detail)
    # ★★検索向けの題名を、載っている中身に合わせる★★（2026-11-10・洗い出し2回目）＝
    #   作ったときの「スペック・基本情報」のまま、狙い目が出ても変わらなかった
    set_seo_title(machine, detail, mat)
    # ③ 本人性が変わっていないか
    _id_ng = identity_same(ident, machine.get("identity") or {}, _id_ok)
    out["problems"] += _id_ng
    # ★★表記の変化で止まったら2AIへ問う★★（2026-10-29・受け取る口が無く「技術的に残ったもの」になっていた）
    out["questions"] += identity_change_questions(slug, _id_ng)
    # ④ 材料は増えるだけか（IDの増減と、載っている文の両方で見る）
    #   ★右は「今夜の判定書」ではなく「今夜の材料」★（2026-08-23・台帳#461）
    dp = _detail_path(slug)
    old_detail = _sj.read_json(dp, expect=dict) if os.path.isfile(dp) else {}
    # ★モード・ゾーンの欄は mode_apply の持ち物なので持ち越す★（2026-10-28）
    carry_mode_section(old_detail, detail)
    # ★噂の欄（rumor_verdict）を持ち越す★（2026-11-10・新台にも噂を書くようにした）
    carry_rumor_section(old_detail, detail)
    # ★大手と比べて2AIが足した欄（add_items）も持ち越す★（2026-11-10）＝噂の欄の前へ
    _carried = carry_added_sections(old_detail, detail, slug, row=machine, gone=_rv_gone)
    # ★★持ち越した欄が名指しした確定値も「書く中身に使った項目」に数える★★（2026-11-27・Codex review310 の3＝
    #   書く直前の確かめ直しで初めて消えた項目を late_gone が見られるように。item_values は材料に合流しない）
    _carried_f = sorted({f for ti in (_carried or []) for f in added_basis(slug, ti)[1]})
    out["cv_added"] = sorted(set(out.get("cv_added") or [])
                             | set(_carried_f))
    # ★★持ち越した欄が名指しした確定値を確かめ直せなかったら書かない★★（Codex review311 の4＝item_values は材料に合流しないので、
    #   合流した項目だけを見る used_invalid の対象に入っていなかった）
    _bad_c = [x for f in _carried_f for x in ((_rv.get("invalid_fields") or {}).get(f) or [])
              if x not in (_rv.get("invalid") or [])]
    # ★項目に結び付かない問題（公式URLが別の機種など）も、持ち越した欄が確定値を名指ししていれば止める★（Codex review312 の3）
    if _carried_f:
        _bad_c += [x for x in (_rv.get("invalid_global") or []) if x not in (_rv.get("invalid") or []) and x not in _bad_c]
    if _bad_c:
        out["problems"] += [f"控えを確かめ直せません: {x}" for x in _bad_c]
        return out
    # ★2AIが書いた「狙い目の根拠・ヤメ時・立ち回り」は derived_sections の持ち物なので持ち越す★（2026-11-10）
    carry_written_sections(old_detail, detail, machine)
    out["problems"] += claims_grew(cur.get("page_decision"), mat,
                                   accepted_lost_claims(slug, old_detail))
    lost = text_kept(old_detail, detail, accepted_losses(slug, old_detail))
    out["problems"] += lost
    # ★ここまで問題ゼロなら「最後まで読み比べられた」★（依頼190のP1④）
    #   その上で nothing_new だけが立つ＝「調べたが足すものが無い」。
    #   このときは基準を進めてよい（次回の様子見が効く）。
    _clean = not out["problems"]
    _nn = nothing_new(cur.get("page_decision"), machine.get("page_decision"),
                      old_detail, detail)
    # ★★やることがあるかの判断は `growth_reasons` の1か所★★
    #   （2026-09-03。★ここに埋めていたら、壊し方の道具が
    #     「この守りは試験で守られていません」と言った★）
    _nn = growth_reasons(_nn, cur, old_detail, machine, detail,
                         confirmed_drift(slug, with_gone=False))
    out["problems"] += _nn
    out["nothing_new_only"] = bool(_clean and _nn)
    # ★「前に載っていた内容が再現できない」は人へ回す★（黙って止め続けない）
    #
    # ★★ただし、まだ導入されていない機種では積まない★★
    #   （2026-08-21・台帳#452）
    #   ★なぜか★＝導入前の機種は、名鑑がまだ「調査中・準備中」の段階で、
    #   ★日によって載ったり載らなかったりする★。
    #   一度は載っていた機械割が今日は消えている、というのは
    #   出典側の都合で普通に起こる。
    #   ＝★人が出典を見に行っても「まだ載っていない」としか分からない★
    #     （CLAUDE.md の実例＝L転生王女は導入1か月半前で
    #       どの出典も「調査中・準備中」だった）。
    #
    #   実測（2026-08-21）＝新台経路10機種のうち★8機種が導入前★。
    #   このまま積むと、毎朝この案件が増えて台帳が埋まる。
    #
    #   ★導入日を過ぎても再現できないなら、それは本当に人が読む話★なので積む。
    #   ★止めること自体は変わらない★＝積まないだけで、
    #     「消える更新は書かない」という守りはそのまま働く。
    if lost or any("消えます" in p for p in out["problems"]):
        _rel = str((cur or {}).get("release_date") or "")
        _today_ymd = _dt.datetime.now().strftime("%Y-%m-%d")
        # ★「まだ導入されていない」と言い切れるときだけ見送る★
        #   月だけ（2026-09）なら、その月の末日までは導入前とみなす。
        _not_yet = False
        if len(_rel) == 10 and _rel > _today_ymd:
            _not_yet = True
        elif len(_rel) == 7 and _rel > _today_ymd[:7]:
            _not_yet = True
        if _not_yet:
            out.setdefault("notes", []).append(
                f"まだ導入されていないので運営者へは回しません（登場 {_rel}）")
        else:
            # ★★人ではなく2AIへ回す★★（2026-08-27・運営者の指示）
            #   ★直す前は、その場で台帳へ積んでいた★＝人が来るまで止まったまま。
            #   1〜2回目は2AIに聞く。3回目でどうしても決まらなければ報告する。
            _why = " / ".join(
                lost + [p for p in out["problems"] if "消えます" in p])[:900] \
                + f"／記事の指紋={detail_sha(old_detail)}"
            _act = grow_result(slug, False, _why,
                               count=bool(got.get("all_urls_complete")))
            if _act["do"] == "ask":
                out.setdefault("questions", []).append({
                    "text": _act["text"], "kind": "grow_stuck",
                    "slug": slug, "round": _act["round"]})
                out.setdefault("notes", []).append(
                    f"2AIに聞きます（{_act['round']}回目・運営者へは回しません）")
            else:
                ledger_once(slug, STUCK_TITLE, _act["detail"], round_=_act["round"])
    if out["problems"]:
        return out
    try:
        out["now"] = _pdz.machine_class(machine)
    except _pdz.DecisionError as e:
        out["problems"].append(f"新しい判定書が壊れています: {e}")
        return out
    # ★★すでに検索に載っている機種を、降ろさない★★（2026-09-21・台帳#702）
    #   ★載ったあとも育てるようにしたので、ここが要る★＝
    #   直す前は対象が `AUTO_PENDING` だけで、上がることしか起きなかった。
    #   いまは載っている機種も書き直すので、★作り直した結果が品質ラインを
    #   割ったら、読者から見えていた記事が黙って検索から消える★。
    #   ★材料は増えるだけ（条件5）なので普通は起きない★が、
    #   起きたときに気づけないのがいちばん悪いので、書く前に止める。
    if out["was"] == "AUTO_INDEXABLE" and out["now"] != "AUTO_INDEXABLE":
        _dwhy = (f"作り直すと検索から外れます（{out['was']} → {out['now']}）"
                 "／★載っている記事を降ろさない★")
        out["problems"].append(_dwhy)
        # ★★止めるだけで終わらせない★★（2026-09-21・Codexの指摘）
        #   ★直す前はここで戻るだけ★だった＝毎日おなじ理由で止まり続け、
        #   ★2AIにも台帳にも届かなかった★（`grow_result` を通らないため）。
        #   ★通す道は、内容が消える更新とまったく同じ★
        #   ＝1〜2回目は2AIに聞き、3回目で人へ報告する。
        _act = grow_result(slug, False, _dwhy[:900])
        if _act["do"] == "ask":
            out.setdefault("questions", []).append({
                "text": (_dwhy + "／★どちらが正しいか決めてください★"
                         "＝いまの区分: " + str(out["was"])
                         + " ／ 作り直すと: " + str(out["now"])),
                "kind": "grow_demote", "slug": slug, "round": _act["round"]})
            out.setdefault("notes", []).append(
                f"2AIに聞きます（{_act['round']}回目・運営者へは回しません）")
        else:
            ledger_once(slug, DEMOTE_TITLE, _act["detail"], round_=_act["round"])
        return out
    # ★★うまく育ったので、行き詰まりの回数を0に戻す★★（2026-08-27）
    #   ★昔の失敗をいつまでも数えない★（数え続けると、次に1回詰まっただけで
    #   すぐ人への報告になってしまう）。
    grow_result(slug, True)
    out["machine"], out["detail"] = machine, detail
    return out


def _replace_row(rows: list, machine: dict) -> list:
    return [machine if m.get("slug") == machine["slug"] else m for m in rows]


def _row_fingerprint(slug: str) -> str:
    """いまの一覧に入っているその機種の姿（計画時と変わっていないか見る）。"""
    import hashlib
    cur = next((m for m in _read_rows() if m.get("slug") == slug), None)
    return hashlib.sha256(
        json.dumps(cur, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _file_sha(path: str) -> str:
    import hashlib
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def verdict_unchanged(got: dict) -> bool:
    """★計画の指紋のうち、導入カレンダーの日付への2AIの判断（release_verdict）が今も同じか★（Codex review424）"""
    import release_verdict as _rv_u
    fp = (got or {}).get("fingerprint") or {}
    if _rv_u.STORE not in fp:
        return False
    now = _file_sha(_rv_u.STORE) if os.path.isfile(_rv_u.STORE) else ""
    return fp[_rv_u.STORE] == now


def refine_release_date(slug: str, old: str, new: str,
                        machines_path: str = None) -> tuple:
    """★導入日が「月だけ」→「日まで」になったら、登録も直す★
       （2026-08-29・運営者の指示）

    ★返すもの★＝(直したか, 理由)

    ★値を作らない★＝DMMが持っている値をそのまま写すだけ。
    ★同じ月の中で細かくなるときだけ★（`release_refined` が形を見る）。
    ★逆（日まで→月だけ）は通さない★＝分かっていたことが分からなくなる。

    ★★呼ぶ側の約束★★（Codexの指摘・2026-08-29）
      ・`--apply` のときだけ呼ぶ（★下見では呼ばない★）
      ・`apply_one` と同じ鍵の中で呼ぶ（同時に走る処理の更新を消さない）
      ・★計画（plan_one）より前に呼ぶ★＝あとで呼ぶと、
        計画時の指紋と食い違って `apply_one` が必ず止まる

    ★★なぜ育成とは別にやるのか★★
      育成の中にも日を細かくする経路はあるが、
      ★育成が最後まで成功したときしか通らない★。
      実測（2026-08-29）＝ssb1 は「名鑑の個別ページが1件しか無い」で
      手前で止まるため、★何日経っても日付が入らない★。
      その間ずっと「3日おき」で、
      ★いちばん解析が出る時期に確認が3分の1になっていた★。
    """
    if not release_refined(old, new):
        return False, ""
    path = machines_path or MACHINES
    try:
        rows = _sj.read_json(path, expect=list)
    except Exception as e:                          # noqa: BLE001
        return False, f"機種一覧を読めません: {type(e).__name__}"
    hit = [m for m in rows
           if isinstance(m, dict) and m.get("slug") == slug]
    if len(hit) != 1:
        return False, f"機種一覧に {slug} が1件だけありません（{len(hit)}件）"
    if str(hit[0].get("release_date") or "") != old:
        # ★読んだあとに変わっていたら触らない★
        return False, "確かめたときと登録が違います"
    # ★★導入日は2か所ある。両方そろえる★★（2026-08-29・Codexの2回目の指摘）
    #   ★片方だけ書くと、次の計画が
    #     「登録済みの登場年月が食い違っています」で★必ず止まる★★
    #   （実際にそうしてしまい、ssb1 が止まる状態になった）。
    ident = hit[0].get("identity")
    if not isinstance(ident, dict):
        return False, "身元の記録がありません"
    if str(ident.get("market_release_date") or "") != old:
        return False, (f"身元の記録の登場年月が違います"
                       f"（{ident.get('market_release_date')!r}）")
    hit[0]["release_date"] = new
    ident["market_release_date"] = new
    try:
        _pub.write_atomic(path, json.dumps(rows, ensure_ascii=False,
                                           indent=1) + "\n")
    except Exception as e:                          # noqa: BLE001
        return False, f"機種一覧を書けません: {type(e).__name__}"
    return True, f"導入日を細かくしました（{old} → {new}）"


# ★2AIだけが決める欄★＝`checker_verdict` が書く（材料からは作れない）
_VERDICT_LINES = ("caution", "good", "excellent", "target")
# ★★線と一緒に持ち越すもの★★（2026-10-04・Codex review221 の10）＝材料側に同じ欄があると
#   直す前は線の4つしか持ち越さず、2AIが書いた注記・回数の行・交換率ごとの値が毎朝消えた。
_VERDICT_EXTRA = ("note", "byRate", "suru", "cycle")
_MODE_FLAGS = ("hasSuru", "hasCycle")


def carry_checker(old: dict, new: dict, ask: list = None) -> list:
    """★2AIが決めた狙い目の線を、育てたあとの機種行へ持ち越す★
    （2026-09-26・台帳#716）

    ★なぜ要るか★＝`build_machine` は機種行を**材料から作り直す**ので、
    `checker_verdict` が書いた線（狙い目・手前帯・強め・目安）は材料に無く、
    ★育てるたびに消えていた★（実測＝彼女、お借りします。
    いまは sitemap の不具合で書き込みまで届いていなかったので隠れていた）。
    ★線は2AIの判断★なので、機械の作り直しに道を譲らせない
    （材料の値より2AIの控えが勝つ＝`confirmed_values.merge_into` と同じ考え方）。

    ★持ち越すもの★
      ・線（狙い目・手前帯・強め・目安）・★欄の呼び名★・★その欄の天井★
        ＝いつも2AIの側を使う
      ・2AIが足した欄 … ★丸ごと★（材料からは作れない）
    ★50枚あたりG数は毎回材料から作り直す★（機械が読める事実）。

    ★★天井も2AIが勝つ理由★★（2026-09-26・Codexの指摘・実データで確かめた）＝
      材料の天井は「1つに絞れた天井」でしかなく、★どの欄の天井かを持っていない★
      （`build_checker` は中身に関係なく `normal` へ入れる）。
      2AIは欄ごとに決めている（BIG後1000／REG後800）ので、材料の値で上書きすると
      ★別の欄の天井が、この欄の天井として入る★。
      しかも線がその値より浅ければ（700 ≦ 800）、下の完成形の検査も通ってしまう。
      ★食い違ったら2AIへ問いを出す★（`ask`）＝どちらが正しいかは機械には決められない。
    ★線と天井が食い違ったら、書かずに2AIへ回す★＝どちらが正しいかは
    機械には決められない。判定は `checker_verdict.merged_problems` の1か所。
    """
    ng: list = []
    if not isinstance(old, dict) or not isinstance(new, dict):
        return ng
    ock = old.get("checker")
    if not isinstance(ock, dict):
        return ng
    omd = ock.get("modeData") if isinstance(ock.get("modeData"), dict) else {}
    olabel, lines, whole, oflags = {}, {}, {}, {}
    for m in (ock.get("modes") or []):
        if not isinstance(m, dict) or not m.get("key"):
            continue
        k = str(m["key"])
        olabel[k] = str(m.get("label") or "")
        oflags[k] = {f: m[f] for f in _MODE_FLAGS if f in m}
        conf = omd.get(k) if isinstance(omd.get(k), dict) else ock.get(k)
        if not isinstance(conf, dict):
            continue
        got = {x: conf[x] for x in _VERDICT_LINES + _VERDICT_EXTRA if x in conf}
        if got:
            lines[k], whole[k] = got, conf
    if not lines:
        return ng                          # ★線がもとから無い＝何もしない★
    nck = new.get("checker")
    if not isinstance(nck, dict):
        # ★材料から作れなかった晩でも、2AIの線は捨てない★
        nck = {"unit": str(ock.get("unit") or "G"), "modes": []}
        new["checker"] = nck
    nmodes = list(nck.get("modes") or [])
    have = {str(m.get("key") or "") for m in nmodes if isinstance(m, dict)}
    for k in lines:
        if k not in have:
            # ★2AIが足した欄は丸ごと持ち越す★（材料からは作れない）
            nmodes.append({"key": k, "label": olabel.get(k, ""), **oflags.get(k, {})})
            have.add(k)
            nck[k] = dict(whole[k])
            continue
        # ★欄の呼び名も2AIの側を使う★（材料の「通常」で上書きしない）
        for m in nmodes:
            if isinstance(m, dict) and str(m.get("key") or "") == k:
                if olabel.get(k):
                    m["label"] = olabel[k]
                m.update(oflags.get(k, {}))     # ★回数の印も2AIの側★
        # ★★書き込み先は読む側と同じ順で決める★★（`modeData` が先）
        nmd = nck.get("modeData") if isinstance(nck.get("modeData"), dict) else None
        in_md = nmd is not None and isinstance(nmd.get(k), dict)
        conf = dict((nmd.get(k) if in_md else nck.get(k)) or {})
        conf.update(lines[k])
        # ★その欄の天井も2AIの側を使う★（材料はどの欄の天井かを知らない）
        if "ceiling" in whole[k]:
            if conf.get("ceiling") not in (None, whole[k]["ceiling"]):
                if ask is not None:
                    ask.append({
                        "text": "★狙い目チェッカーの天井が食い違っています★"
                                f"／欄「{olabel.get(k) or k}」は2AIが "
                                f"{whole[k]['ceiling']}G と決めましたが、"
                                f"いまの材料からは {conf['ceiling']}G が出ています"
                                "／★材料の天井は「どの欄のものか」を持っていません★"
                                "＝別の欄の天井かもしれません。出典を読んで、"
                                "この欄の天井がどちらか決めてください"
                                "／★決めたら、材料の側もそろえてください★"
                                "＝2AIの値が正しいなら confirmed_values.py --record "
                                "--field checker_ceiling でその値を記録する"
                                "（材料がその値になり、この問いは出なくなります）／"
                                "材料の値が正しいなら checker_verdict.py --apply で"
                                "欄の天井を書き直す"
                                "／★どちらも直さないと、翌朝また同じことを聞きます★",
                        "kind": "grow_checker", "slug": str(new.get("slug") or "")})
                # ★決まるまでは2AIの値のまま★（黙って意味を入れ替えない）
            conf["ceiling"] = whole[k]["ceiling"]
        if in_md:
            nmd = dict(nmd)
            nmd[k] = conf
            nck["modeData"] = nmd
            # ★2か所にあるときは両方そろえる★（公開の関所が食い違いで止める）
            if isinstance(nck.get(k), dict):
                nck[k] = dict(conf)
        else:
            nck[k] = conf
    nck["modes"] = nmodes
    import checker_verdict as _ckv_cc
    for p in _ckv_cc.merged_problems(new):
        ng.append(f"2AIが決めた狙い目の線と、いまの材料が合いません: {p}"
                  "／★2AIで決め直してください★")
    return ng


def sitemap_after(sm: str, slug: str, indexable: bool) -> tuple:
    """★育てた結果に合わせて sitemap をそろえる★（2026-09-26・更新タスクの自己修正）

    戻り値＝(書いたあとの sitemap, 「1件だけ増えた」を確かめるか)。

    ★★すでに検索に載っている機種は、行をそのまま残す★★
      2026-09-21（台帳#702）から検索に載った機種も育てるようにしたが、
      書く段は「載せるなら1行足す」しか無く、既にある行で
      `add_to_sitemap` が例外を投げて★書き込みが全部取り消されていた★
      ＝検索に載った機種は、どれだけ材料が増えても記事に入らなかった
      （実例＝2026-09-26 彼女、お借りします の天井）。
    ★行があるかは <loc> で見る★（書き方の違う既存の行に2行目を足さない）。
    """
    if indexable:
        if f"{_pub.SITE_ORIGIN}/machines/{slug}/" in _pub._sitemap_locs(sm):
            return sm, False
        return _pub.add_to_sitemap(sm, slug), True
    return _pub.remove_from_sitemap(sm, slug), False


def _copy_gathered(got):
    """集めた材料の写し（★計画の途中で手が加わる前の姿★）。写せなければ None。"""
    import copy
    try:
        return copy.deepcopy(got)
    except Exception:                      # noqa: BLE001
        return None


def _regather(plan: dict):
    """★書く直前の再確認に渡す「材料集め」★（2026-10-25・更新タスクの自己修正）

    ★取り直さない★＝計画のときに控えた材料（`_gathered`）の写しを返すだけ。
    控えが無ければ、今までどおり材料なし（2AIの確定値だけ）で見直す。
    ★直す前★＝いつも材料なしで見直していたので、名鑑から読んだ値を
    載せた機種は「確認済みだった事実が消えます」で書く直前に必ず止まった。
    """
    snap = (plan or {}).get("_gathered")

    def _g(*a, **k):
        if isinstance(snap, dict):
            import copy
            return copy.deepcopy(snap)
        return {"material": None, "problems": []}
    return _g


def new_questions(before, after) -> list:
    """★2回目の計画で新しく出た問いだけ返す★（1回目に出したものは二度出さない）"""
    def _key(q):
        return str((q or {}).get("text") if isinstance(q, dict) else q)
    seen = {_key(q) for q in (before or [])}
    out = []
    for q in (after or []):
        if _key(q) not in seen:
            seen.add(_key(q))
            out.append(q)
    return out


def late_gone(first: dict, again: dict) -> list:
    """★書く直前の確認で初めて「出典から記録した文が消えた」項目★（2026-11-24・Codexの3回目の指摘1）"""
    #   ★最初の計画で実際に合流した項目だけ★（Codexの5回目の指摘1＝機械が採った項目や
    #   合流しなかった項目が消えても、書く中身は変わらないので止めない）
    return sorted((set((again or {}).get("cv_gone") or [])
                   - set((first or {}).get("cv_gone") or []))
                  & set((first or {}).get("cv_added") or []))


def apply_one(got: dict) -> dict:
    """育てた結果を書き込む（★全部そろうか、何も残さないか★）。

    ★書く直前にもう一度確かめる★（2026-08-05・Codex102回目の指摘4）
      計画してから書くまでの間に取得を挟むので、その間に別の処理が
      同じ機種を書き換えていることがある。古い計画で上書きしないよう、
      **一覧の中身・検索方針・台帳・途中の目印**を書く直前に見直す。

    ★同時に2つ走らせない★＝新規公開と同じ鍵（`publish_new_machine` のロック）
    ★途中で落ちても分かるように目印を残す★＝`.publish-in-progress.json`
    """
    slug = got["slug"]
    machine, detail = got["machine"], got["detail"]
    out = {"slug": slug, "problems": [], "wrote": [], "was": got["was"],
           "now": got["now"], "questions": [], "notes": []}
    # ★指紋が無い計画では何もしない★（先に断る＝無駄な描画もしない）
    if not got.get("fingerprint"):
        out["problems"].append("計画時の指紋がありません（書きません）")
        return out
    # ★先に一度そろえて見る★（本番の判定は鍵の中でもう一度やる。
    #   ここで落とすのは「明らかに古い計画」を早く断るため）
    # ★「無い」も指紋のうち★（後から現れた／消えたのどちらも食い違わせる）
    stale = [p for p, want in got["fingerprint"].items()
             if (_file_sha(p) if os.path.isfile(p) else "") != want]
    if stale:
        out["problems"].append(
            "計画したときから中身が変わっています: "
            + ", ".join(os.path.relpath(x, BASE) for x in stale[:3]))
        return out
    indexable = got["now"] == "AUTO_INDEXABLE"
    html = _pub.render(slug, machine, detail)
    # ★書く前の検査（新規公開と同じものを使う）★
    out["problems"] += _pub.check_detail(slug, detail)
    out["problems"] += _pub.check_machine(slug, machine)
    out["problems"] += _pub.check_page(slug, html, expect_noindex=not indexable,
                                       detail=detail)
    out["problems"] += _pub.check_only_allowed_values(slug, machine, detail, html)
    out["problems"] += _pub.run_site_audit()
    if out["problems"]:
        return out

    page = _pub._page_path(slug)
    dp = _detail_path(slug)
    hubs_dst = [os.path.join(BASE, rel) for rel in _pub.HUB_FILES]
    watch = [page, dp, MACHINES, SITEMAP] + hubs_dst

    with _pub._OnlyOne():                  # ★同時に2つ走らせない★
        # ── 書く直前の再確認
        before_fp = got["fingerprint"]
        for p, want in before_fp.items():
            if (_file_sha(p) if os.path.isfile(p) else "") != want:
                out["problems"].append(
                    f"計画したときから中身が変わっています: "
                    f"{os.path.relpath(p, BASE)}")
        # ★★計画のときにDMMで確かめた導入日を引き継ぐ★★（2026-11-10・Codexの指摘＝実害）＝
        #   空で渡すと古い導入日で作り直し、導入日だけが変わる（延期を受け取った）日は
        #   「育てるものがありません」で必ず止まって書けなかった。
        _planned_release = str((machine or {}).get("release_date") or "")
        # ★確定値の出典は取り直す★（Codexの8回目の指摘2＝最初の計画で取ったページを
        #   使い回すと、その間に消えた引用に気づかない）
        _cv.forget_cached_sources(slug)
        again = plan_one(slug, gather=_regather(got),
                         verify=lambda *a, **k: {"problems": [], "release": _planned_release},
                         cv_skip=got.get("cv_gone") or ())
        # ↑ 取得はやり直さない。前提（区分・方針・台帳・目印）だけ見直す
        #   ★材料は計画のときの控えを渡す★（2026-10-25）＝空にすると、
        #   名鑑から読んだ値が「消える」と判定され、書く直前で必ず止まった
        for p in again["problems"]:
            if "材料を集められません" in p or "本人性" in p:
                continue
            out["problems"].append(f"書く直前の確認で止めました: {p}")
        # ★★書く直前の確認で新しく出た2AIへの問いも返す★★（2026-11-24・Codexの指摘2）＝
        #   引用・根拠が消えたものを止めずに2AIへ回すようにしたので、ここで捨てると
        #   書く直前に初めて消えた引用が誰にも聞かれないまま書かれる
        out["questions"] = new_questions(got.get("questions"), again.get("questions"))
        # ★書く直前に見送った項目も結果に載せる★（Codexの8回目の指摘3＝CLI が書けた回に
        #   反映済みの指紋を控えると、付けたばかりの見送りの印が消えた）
        out["cv_gone"] = sorted(set(got.get("cv_gone") or [])
                                | set(again.get("cv_gone") or []))
        # ★書く直前に初めて出たお知らせも返す★（Codexの6回目の指摘3）
        out["notes"] = [n for n in (again.get("notes") or [])
                        if n not in (got.get("notes") or [])]
        # ★★書く直前に初めて、出典から記録した文が消えた値があれば書かない★★
        #   （2026-11-24・Codexの3回目の指摘1）＝書くのは最初の計画の中身なので、
        #   そのまま書くと、合流させないはずの値が初めて載りうる。問いは上で返す。
        _late_gone = late_gone(got, again)
        if _late_gone:
            out["problems"].append(
                "書く直前の確認で、出典から記録した文が消えた値が見つかりました"
                f"（{' / '.join(_late_gone)}）＝2AIが答えるまで書きません")
        if out["problems"]:
            return out

        keep = {}
        for p in watch:
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    keep[p] = f.read()

        def _restore() -> list:
            bad = []
            for p, b in keep.items():
                try:
                    _pub.write_atomic(p, b.decode("utf-8"))
                except Exception as e:    # noqa: BLE001
                    bad.append(f"{os.path.relpath(p, BASE)}（{e}）")
            return bad

        # ★戻し方つきの目印★（電源が落ちても残る・新規公開と同じ場所）
        _pub.mark_start(slug, machine,
                        {p: b.decode("utf-8") for p, b in keep.items()})
        try:
            rows = _replace_row(_read_rows(), machine)
            _pub.write_atomic(dp, json.dumps(detail, ensure_ascii=False,
                                             indent=1) + "\n")
            _pub.write_atomic(page, html)
            # ★indent=1★ 他の書き手（publish_new_machine 等）と必ずそろえる。
            #   2にすると中身が同じでも全行が書き換わり、実際の差分が埋もれる
            _pub.write_atomic(MACHINES,
                              json.dumps(rows, ensure_ascii=False, indent=1) + "\n")
            sm = keep[SITEMAP].decode("utf-8")
            sm2, _check_added = sitemap_after(sm, slug, indexable)
            if sm2 != sm:
                _pub.write_atomic(SITEMAP, sm2)
            # ★早見表も実際に書き直す★（2026-08-05・Codex102回目の指摘5。
            #   `build_hubs()` は描くだけで書かないのに、返り値の problems を
            #   見て終わりにしていた＝一覧が古いまま残る）
            built = _pub.build_hubs()
            for rel, page_html in built.items():
                full = os.path.join(BASE, rel)
                if not os.path.isfile(full) or \
                        open(full, encoding="utf-8").read() != page_html:
                    _pub.write_atomic(full, page_html)
                    out["wrote"].append(full)
            # ★書いたあとにもう一度そろっているか見る★
            # ★自分が置いた「途中」の目印は、この監査では無視する★
            #   （目印はまさに今この処理が付けたもの。ここで拾うと必ず失敗する）
            after = (_pub.run_site_audit(ignore_in_progress=True)
                     + _pub.check_hubs_untouched())
            if _check_added:
                after += _pub.check_sitemap_added(sm, slug)
            elif indexable:
                # ★改行をそろえてから比べる★（比べる相手は文字で読むので
                #   CRLF が LF になる。この機械は core.autocrlf=true）
                after += _pub.check_sitemap_kept(sm.replace("\r\n", "\n"))
            if after:
                raise GrowError(" / ".join(after)[:300])
            out["wrote"] = [dp, page, MACHINES] + \
                ([SITEMAP] if sm2 != sm else []) + out["wrote"]
        except BaseException as e:        # noqa: BLE001
            bad = _restore()
            out["problems"].append(f"書き込みを取り消しました: {e}")
            out["wrote"] = []
            if bad:
                out["problems"].append("★元に戻せなかったファイルがあります: "
                                       + " / ".join(bad)
                                       + "／目印は残します★")
                return out                # ★戻せていないので目印を消さない★
            _pub.mark_done()
            return out
        _pub.mark_done()                   # ★全部そろってから消す★
        out["x_queued"] = queue_release_correction(slug, got.get("old_release"),
                                                   (machine or {}).get("release_date"))
    return out


def queue_release_correction(slug: str, old_release, new_release, add=None) -> bool:
    """★導入日が変わって書けたら、Xの訂正告知を投稿待ちの控えへ入れる★（2026-11-10・洗い出し2回目）

    なぜ＝新台の告知は導入日を書いて投稿し（Xは直せない）、延期しても誰も知らせなかった。
    ★本文に数値は書かない★（post_update_to_x の correction＝サイトへの誘導だけ）。
    ★失敗しても育成は止めない★（書けた記事は正しい）。前の導入日が無い・同じなら何もしない。
    """
    o, n = str(old_release or ""), str(new_release or "")
    if not o or not n or o == n:
        return False
    try:
        if add is None:
            import x_post_queue as _xq
            add = _xq.add
        add("correction", slug)
        _log(f"{slug}: 導入日が {o} → {n} に変わったので、Xの訂正告知を投稿待ちに入れました")
        return True
    except Exception as e:                # noqa: BLE001
        _log(f"{slug}: Xの訂正告知を投稿待ちに入れられません: {type(e).__name__}: {e}")
        return False


# ------------------------------------------------------------------ selftest

def selftest() -> int:
    ok, ran = True, [0]
    _pub.selftest_marks_on()            # ★この試験で置く目印は試験用の札つき★

    # ★★自己テストは本番の台帳に書かない★★（2026-08-11・台帳#310/#311/#320）
    #   ここは plan_one を偽の材料で呼ぶので、必ず「前に載っていた内容が消える」
    #   判定になり、そのたび ledger_once が**本番の台帳へ登録**していた
    #   （実際にごみが3件入った: s9 / s8 / garei_zero_re）。
    #   ★呼ぶ側が読んでいる実体を差し替える★＝このファイルを直接動かすと
    #   自分は __main__ になるため、名前で取り直す。
    import tempfile
    _keep_ledger, _tmp_dir = _oq.STORE, tempfile.mkdtemp()
    _oq.STORE = _oq.Path(_tmp_dir) / "owner_questions.json"
    # ★★行き詰まりの控えも一時の置き場へ向ける★★
    #   （2026-09-08・Codexの指摘3）
    #   ★直す前は本番の grow_check.json を書き換えていた★＝
    #   無人タスクと同時に走ると、丸ごと読んで書き戻す作りなので
    #   本番の更新が消える。★試験は本番の状態を触らない★。
    #   ★向け直しは、一時の置き場を作るところと片づけるところの対にする★
    #   （途中で戻すと、そのあとの試験が本番を読んで順番が崩れる）。
    _keep_state_path = globals()["STATE_PATH"]
    # ★名前は本番と同じにする★（別の試験が「名前が grow_check.json か」を見る）
    globals()["STATE_PATH"] = os.path.join(_tmp_dir, "grow_check.json")

    # ★★自己試験は外へ出ない★★（2026-08-21・台帳#419／CIが2回落ちた原因）
    #   `plan_one` は `find` を渡さないと `find_sources()` を呼び、
    #   その先で `directory_index.find` → `new_machine_watch._get` と進んで
    #   **本物の名鑑を取りに行く**（取得間隔の待ちで止まる）。
    #   ★CI（通信できない）では必ず落ちる★／★手元では数分待たされて完走しない★。
    #   `plan_one` の呼び出しが9か所あり、毎回 `find=` を書くのは漏れるので、
    #   ★出どころの `find_sources` 自体を試験の間だけ差し替える★。
    #   ★本番の姿は変えていない★（この関数を抜けたら必ず元へ戻す）。
    _keep_find = globals()["find_sources"]
    # ★★見送りを決める前の「出典の顔ぶれ」も、自分のDMMのページを数える★★
    #   （2026-12-28・Codexの指摘）材料集めだけを直すと、顔ぶれが毎朝食い違うか、
    #   「前回と同じ」で見送って、直した材料集めまで届かない。
    import directory_index as _di_fs
    _fs_own = "https://p-town.dmm.com/machines/9999"
    _fs_real = _di_fs.find
    try:
        _di_fs.find = lambda n, c=None: {"results": {
            "nana-press": {"state": "FOUND", "url": "https://nana-press.com/kaiseki/machine/1/",
                           "candidates": []},
            "dmm-ptown": {"state": "AMBIGUOUS_CANDIDATES", "url": None, "why": "候補が 2 件あります",
                          "candidates": [_fs_own, "https://p-town.dmm.com/machines/312"]}}}
        _fs_got = find_sources({"slug": "dmm_9999", "name": "L試験機"})
        _fs_other = find_sources({"slug": "dmm_8888", "name": "L試験機"})
    finally:
        _di_fs.find = _fs_real
    globals()["find_sources"] = lambda machine: []

    def _ceil_box(lines):
        return {"slug": "zzz",
                "sections": [{"title": "天井・恩恵", "body": lines}]}

    def t(name, cond):
        nonlocal ok
        ran[0] += 1
        print(("✅ " if cond else "❌ ") + name)
        ok = ok and bool(cond)

    t("★★見送り判定の「出典の顔ぶれ」に、自分のDMMのページが入る（同じ名前の昔の機種がいても）★★",
      sorted(_fs_got) == ["https://nana-press.com/kaiseki/machine/1/", _fs_own])
    t("　候補に自分の番号が無ければ、今までどおり入れない",
      _fs_other == ["https://nana-press.com/kaiseki/machine/1/"])

    # ★右は「今夜の材料」★（2026-08-23・台帳#461で引数の意味を変えた）
    _RNG = {"value": {"low": 97, "high": 110}}
    _G50 = {"value": {"games": 36.1}}
    _MAT_A = {"adopted": {"payout_range": _RNG}}
    _MAT_AB = {"adopted": {"payout_range": _RNG, "games_per_50": _G50}}
    t("★★確認済みの事実が消える更新は拒否する★★",
      claims_grew({"claims": ["payout_range", "games_per_50"]}, _MAT_A)
      and "消えます" in claims_grew(
          {"claims": ["payout_range", "games_per_50"]}, _MAT_A)[0])
    t("　増えていれば通る",
      not claims_grew({"claims": ["payout_range"]}, _MAT_AB))
    # ★★型式名は消えても止めない★★（2026-08-23・台帳#461）
    #   ★これが無いと、型式名を濃さから外した翌朝に全機種が止まる★
    t("★★もう作らない claim（型式名）の消失だけでは止めない★★",
      not claims_grew({"claims": ["model_code", "payout_range"]}, _MAT_A))
    t("　型式名以外が消えていれば、やはり止める",
      claims_grew({"claims": ["model_code", "games_per_50"]}, _MAT_A))
    # ★★2AIで確定させた値は「消えた」にならない★★
    #   ★直す前の姿★＝濃さ一覧どうしを比べていたので、
    #   2AIが確定させるほど「事実が消えた」と判定された（喰霊-零-Reの実例）。
    _MAT_CV = {"adopted": {"payout_range": {**_RNG,
                                            "_from": "confirmed_values"}}}
    t("★★2AIの確定値しか無くても「消えた」とは言わない★★",
      not claims_grew({"claims": ["payout_range"]}, _MAT_CV))
    t("　★根拠が刻まれていなければ数えない★（白名簿・印だけでは通さない）",
      _pdz.index_claims_from_material(_MAT_CV) == [])
    # ★★書けるものは「消えた」ことにしない★★（2026-08-27・運営者の判断）
    #   確認済みの設定別の値から範囲を書けるなら、その事実は失われていない。
    _MAT_RATE = {"adopted": {"payout_rate": {"value": {"1": "97.0%",
                                                       "6": "109.4%"}}}}
    t("★★設定別の値から範囲を書けるなら「消えた」と言わない★★",
      not claims_grew({"claims": ["payout_range"]}, _MAT_RATE))
    t("　書けないとき（値が1つだけ）は、いままでどおり止める",
      claims_grew({"claims": ["payout_range"]},
                  {"adopted": {"payout_rate": {"value": {"1": "97.0%"}}}}))
    # ★★2AIが「落としてよい」と決めた事実は、消えても止めない★★（2026-10-19）
    #   ★直す前★＝控えは記事の文（text_kept）にしか効かず、同じ消失を見るもう1つの
    #   関所（ここ）には答える口が無かった。出典の書き方が割れて2AIが「載せない」と
    #   決めても毎朝止まり、3回目で運営者へ質問が飛んでいた（dmm_5086 の 50枚あたり）。
    def _cg(old, mat, acc=()):
        try:
            return claims_grew(old, mat, acc)
        except TypeError:                 # ★受け取る口が無い＝直す前の姿★
            return ["受け取る口がありません"]
    t("★★2AIが落としてよいと決めた事実は、消えても止めない★★",
      not _cg({"claims": ["payout_range", "games_per_50"]}, _MAT_A, ("games_per_50",)))
    t("　決めていない事実が消えたら、今までどおり止める",
      bool(_cg({"claims": ["payout_range", "games_per_50"]}, {"adopted": {}},
               ("games_per_50",))))
    # ── 前に載っていた内容が消える/変わる更新を止める（Codex102/103回目）
    OLD = {"lead": "この機種の紹介です。",
           "factTable": [["型式名", "L機/1"], ["機械割", "97.0%〜110.0%"]],
           "summaryBoxes": [{"label": "天井", "value": "800G"}],
           "sections": [
               {"title": "基本スペック", "body": [
                   "**型式名**：L機/1",
                   f"**50枚あたりのゲーム数**：{_ba.PENDING_ITEM}"]},
               {"title": "確認できたCZ", "tables": [
                   {"label": "出典2件で確認できたCZ",
                    "headers": ["CZ", "継続", "契機"],
                    "rows": [["喰霊チャンス", "10G", "レア役"]]}]},
               {"title": "天井・恩恵", "body": [_ba.PENDING_TEXT]}]}

    def _mod(f):
        import copy
        d = copy.deepcopy(OLD)
        f(d)
        return d

    t("　同じ内容なら通る", not text_kept(OLD, _mod(lambda d: None)))
    # ★★2AIが「落としてよい」と決めた内容は、消えても止めない★★（2026-10-02）
    _NEW_L = _mod(lambda d: d["sections"][0]["body"].__setitem__(0, "**型式名**：L機/2"))
    _all_l = frozenset(_unit_label(u) for u in _units(OLD))
    t("★★2AIが落としてよいと決めた内容は、消えても止めない★★"
      "（直す前は答える口が無く、同じ問いが毎朝くり返された）",
      text_kept(OLD, _NEW_L) and not text_kept(OLD, _NEW_L, _all_l))
    t("　決めていない内容が消えたら、今までどおり止める",
      bool(text_kept(OLD, _NEW_L, frozenset({"無関係の文"}))))
    import tempfile as _tfl
    _ls = os.path.join(_tfl.mkdtemp(), "loss.json")
    with open(_ls, "w", encoding="utf-8") as _f:
        json.dump({"x_machine": {"old_sha256": detail_sha(OLD), "lose": ["A文"]}}, _f)
    with open(_ls, "w", encoding="utf-8") as _f:
        json.dump({"x_machine": {"old_sha256": detail_sha(OLD), "lose": ["A文"],
                                 "by": "claude,codex", "why": "出典が記述を取り下げたので落とす"}}, _f)
    t("★★控えは、記事が決めたときと同じときだけ効く★★（古い判断で別の内容を消さない）",
      accepted_losses("x_machine", OLD, _ls) == ("A文",)
      and accepted_losses("x_machine", _NEW_L, _ls) == frozenset()
      and accepted_losses("other", OLD, _ls) == frozenset())
    with open(_ls, "w", encoding="utf-8") as _f:
        json.dump({"x_machine": {"old_sha256": detail_sha(OLD), "lose": ["A文"]}}, _f)
    t("★★控えを直接書いて判断者や理由を抜いても効かない★★（読むたびに同じ検査・Codex review210）",
      accepted_losses("x_machine", OLD, _ls) == frozenset())
    # ★★事実の名前（lose_claims）も同じ控え・同じ検査で効く★★（2026-10-19）
    with open(_ls, "w", encoding="utf-8") as _f:
        json.dump({"x_machine": {"old_sha256": detail_sha(OLD), "lose": ["A文"],
                                 "lose_claims": ["games_per_50"],
                                 "by": "claude,codex", "why": "出典の書き方が割れたので載せない"}}, _f)
    t("★★控えの事実の名前は、記事が決めたときと同じときだけ効く★★",
      accepted_lost_claims("x_machine", OLD, _ls) == ("games_per_50",)
      and accepted_lost_claims("x_machine", _NEW_L, _ls) == ()
      and not claims_grew({"claims": ["payout_range", "games_per_50"]}, _MAT_A,
                          accepted_lost_claims("x_machine", OLD, _ls)))
    with open(_ls, "w", encoding="utf-8") as _f:
        json.dump({"x_machine": {"old_sha256": detail_sha(OLD), "lose": ["A文"],
                                 "lose_claims": ["games_per_50"]}}, _f)
    t("　判断者や理由の無い控えでは、事実の消失も通さない",
      accepted_lost_claims("x_machine", OLD, _ls) == ())
    # ★★本番の入口が控えを渡しているか★★（Codex selfrepair 2026-10-19 の指摘2）＝
    #   単体の試験だけだと、plan_one の第3引数を外しても緑のまま（罠③）。
    import ast as _ast_lc
    import inspect as _insp_lc
    _calls_lc = [n for n in _ast_lc.walk(_ast_lc.parse(_insp_lc.getsource(plan_one)))
                 if isinstance(n, _ast_lc.Call)
                 and getattr(n.func, "id", "") == "claims_grew"]
    t("★★本番の入口（plan_one）が、2AIの控えを事実の消失の関所へ渡している★★",
      bool(_calls_lc) and all(
          len(c.args) >= 3 and isinstance(c.args[2], _ast_lc.Call)
          and getattr(c.args[2].func, "id", "") == "accepted_lost_claims"
          for c in _calls_lc))
    _lab = [_unit_label(u) for u in _units(OLD)]
    t("★★照合の文字は切らない★★（先頭が同じ長文を取り違えない・Codex review210）",
      all((lambda x, u: (lambda v: v == [str(y).replace(ANY, "（未確定）") for y in u])(
          _json_or_none(x)))(x, u) for x, u in zip(_lab, _units(OLD))))
    t("★★区切りの位置が違う別の文を、同じ文字にしない★★（Codex review211）",
      _unit_label(("body", "A B", "C")) != _unit_label(("body", "A", "B C")))
    _DUP = {"sections": [{"title": "基本スペック", "body": ["**純増**：2.8枚", "**純増**：2.8枚"]}]}
    _DUP1 = {"sections": [{"title": "基本スペック", "body": []}]}
    _dl = [_unit_label(u) for u in _units(_DUP)]
    t("★★同じ文が2つ消えるなら、2つ認めないと通さない★★（1件の承認で全部を免除しない）",
      bool(_dl) and bool(text_kept(_DUP, _DUP1, (_dl[0],)))
      and not text_kept(_DUP, _DUP1, tuple(_dl)))
    _dec = {"slug": "x_machine", "lose": ["A文"], "by": "claude,codex",
            "why": "出典が恩恵の記述を取り下げたため落とす", "old_sha256": detail_sha(OLD)}
    t("★★落としてよいという決定は、判断者2人・理由・記事の指紋がそろえば受け取る★★",
      accept_loss_problems(_dec, OLD) == [])
    t("　判断者が1人なら受け取らない（言うだけでは通さない）",
      bool(accept_loss_problems(dict(_dec, by="claude"), OLD)))
    t("　理由が短ければ受け取らない", bool(accept_loss_problems(dict(_dec, why="落とす"), OLD)))
    t("　記事が変わっていたら受け取らない", bool(accept_loss_problems(_dec, _NEW_L)))
    t("　中身を足すのは通る",
      not text_kept(OLD, _mod(lambda d: d["sections"][0]["body"].append("**純増**：2.8枚"))))
    t("★★段落の値を書き換えたら止める★★",
      text_kept(OLD, _mod(lambda d: d["sections"][0]["body"].__setitem__(
          0, "**型式名**：L機/2"))))
    t("★★表の値だけ書き換えても止める★★（Codex103回目・段落だけ見ていた）",
      text_kept(OLD, _mod(lambda d: d["sections"][1]["tables"][0]["rows"]
                          .__setitem__(0, ["喰霊チャンス", "20G", "レア役"]))))
    t("★★factTableの値を書き換えても止める★★",
      text_kept(OLD, _mod(lambda d: d["factTable"].__setitem__(
          1, ["機械割", "99.0%〜115.0%"]))))
    t("★★まとめ箱の書き換えは止める★★",
      text_kept(OLD, _mod(lambda d: d["summaryBoxes"][0].__setitem__(
          "value", "999G"))))
    # ★★導入文はここでは比べない★★（2026-08-23・台帳#461で変更）
    #   ★守りを外したのではなく、守る場所を1つにした★＝
    #   導入文は「機種名」と「登場時期」をはめ込んだ定型文で、
    #   独自の事実を持たない。両方とも下の2つが止めるので、
    #   ここで比べると**書き方を変えた日に二重に止める**だけになる。
    t("　導入文の文言そのものは、ここでは止めない",
      not text_kept(OLD, _mod(lambda d: d.__setitem__(
          "lead", "別の紹介文。登場時期は2026年8月17日です。"))))
    t("★★その代わり、機種名が変わったら本人性の検査が止める★★",
      identity_same({"announced_name": "Lパチスロ A"},
                    {"announced_name": "Lパチスロ B"}))
    t("★★登場年月が変わったら止まる（細かくなるのだけ許す）★★",
      release_refined("2026-08", "2026-08-17")
      and not release_refined("2026-08", "2026-09-01")
      and not release_refined("2026-08-17", "2026-08"))
    # ★★導入日が「月だけ」→「日まで」になったら、登録も直す★★
    #   （2026-08-29・運営者の指示）
    #   ★これが無くて、いちばん解析が出る時期に確認が3分の1になっていた★
    #   （月精度は3日おき／日が入れば毎日）。
    import tempfile as _tf_rr
    _d_rr = _tf_rr.mkdtemp()
    _p_rr = os.path.join(_d_rr, "machines.json")

    def _mk_rr(rel, ident_rel=None):
        io.open(_p_rr, "w", encoding="utf-8").write(json.dumps(
            [{"slug": "a", "release_date": rel,
              "identity": {"market_release_date":
                           rel if ident_rel is None else ident_rel}},
             {"slug": "b", "release_date": "2026-07-01",
              "identity": {"market_release_date": "2026-07-01"}}],
            ensure_ascii=False))

    def _rel_rr(slug="a"):
        rows = json.load(io.open(_p_rr, encoding="utf-8"))
        return [r for r in rows if r["slug"] == slug][0].get("release_date")

    def _idt_rr(slug="a"):
        rows = json.load(io.open(_p_rr, encoding="utf-8"))
        r = [r for r in rows if r["slug"] == slug][0]
        return (r.get("identity") or {}).get("market_release_date")

    _mk_rr("2026-09")
    _ok_rr, _ = refine_release_date("a", "2026-09", "2026-09-07", _p_rr)
    t("★★日が分かったら、登録も日まで直す★★"
      "／★直らないと『新台期間は毎日確認』が効かない★",
      _ok_rr and _rel_rr() == "2026-09-07")
    t("★★導入日は2か所ある。両方そろえる★★"
      "／★片方だけ書くと、次の計画が食い違いで必ず止まる★"
      "（実際にそうしてしまった）",
      _idt_rr() == "2026-09-07")
    t("　★他の機種は触らない★",
      _rel_rr("b") == "2026-07-01" and _idt_rr("b") == "2026-07-01")
    _mk_rr("2026-09", ident_rel="2026-08")
    _o_mis, _w_mis = refine_release_date("a", "2026-09", "2026-09-07", _p_rr)
    t("★★2か所が食い違っていたら、1文字も書かない★★",
      _o_mis is False and "身元の記録の登場年月が違います" in _w_mis
      and _rel_rr() == "2026-09" and _idt_rr() == "2026-08")
    _mk_rr("2026-09-07")
    t("★★日まで→月だけ、は通さない★★（分かっていたことが分からなくなる）",
      refine_release_date("a", "2026-09-07", "2026-09", _p_rr)[0] is False
      and _rel_rr() == "2026-09-07")
    _mk_rr("2026-09")
    t("★★月が変わる書き換えは通さない★★（別の日付を作らない）",
      refine_release_date("a", "2026-09", "2026-10-07", _p_rr)[0] is False
      and _rel_rr() == "2026-09")
    _mk_rr("2026-09")
    _o6, _w6 = refine_release_date("a", "2026-08", "2026-08-17", _p_rr)
    t("★★確かめたときと登録が違えば、触らない★★"
      "（読んだあとに変わっていた場合）",
      _o6 is False and "登録が違います" in _w6 and _rel_rr() == "2026-09")
    _o7, _w7 = refine_release_date("zzz", "2026-09", "2026-09-07", _p_rr)
    t("　★一覧に無い機種は触らない★",
      _o7 is False and "1件だけありません" in _w7)

    # ★★Codexの指摘3件を塞いだことを、形で確かめる★★（2026-08-29）
    #   ★1回目の作りは、下見で本番データを書き換えた★（実際にやった）
    _src_plan = inspect.getsource(plan_one)
    _src_main = inspect.getsource(_main)
    _before = _src_main.split("refine_release_date")[0][-500:]
    t("★★計画は書かない（予定を返すだけ）★★"
      "／★書くと計画時の指紋と食い違い、育成が必ず止まる★",
      "release_refine" in _src_plan
      and "refine_release_date" not in _src_plan)
    t("★★下見では書かない★★／★1回目の作りは本番データを書き換えた★",
      "a.apply" in _before)
    t("★★書くのは鍵の中★★（同時に走る処理の更新を消さない）",
      "_OnlyOne" in _before)
    import shutil as _sh_rr
    _sh_rr.rmtree(_d_rr, ignore_errors=True)

    t("★★項目ごとの「未確認」を埋める更新は通す★★（Codex103回目・正しい更新を拒んでいた）",
      not text_kept(OLD, _mod(lambda d: d["sections"][0]["body"].__setitem__(
          1, "**50枚あたりのゲーム数**：約32G"))))
    t("　箱の「未確認です」を中身に差し替えるのも通る",
      not text_kept(OLD, _mod(lambda d: d["sections"][2]["body"].__setitem__(
          0, "通常時800Gで天井に到達します。"))))
    t("★★同じ表の行が減ったら止める★★",
      text_kept(OLD, _mod(lambda d: d["sections"][1]["tables"][0]
                          .__setitem__("rows", []))))
    # ★★2026-08-12に廃止した書き方（台帳#461）★★
    #   ★これが無いと8/12より前の3記事は永久に育たない★
    _RUMOR_LINE = _ba.RUMOR_SECTION["body"][0]
    _with_rumor = _mod(lambda d: d["sections"].append(
        {"title": "噂・未確定情報", "type": "rumor", "body": [_RUMOR_LINE]}))
    t("★★空の噂の箱の決まり文句は、消えてよい★★",
      not text_kept(_with_rumor, OLD))
    t("★★本物の噂の本文が消えるのは、今までどおり止める★★",
      text_kept(_mod(lambda d: d["sections"].append(
          {"title": "噂・未確定情報", "type": "rumor",
           "body": ["**噂・公式未確認**：設定6は毎ゲームBGM変化との噂があります。"]})),
          OLD))
    t("　似ているだけの文は免除しない（完全一致だけ）",
      text_kept(_mod(lambda d: d["sections"].append(
          {"title": "噂・未確定情報", "type": "rumor",
           "body": [_RUMOR_LINE.replace("掲載しません", "掲載しません。※追記")]})),
          OLD))
    # ★登場時期の書き方が変わっても止めない★（中身は前より正確になっている）
    _old_rel = _mod(lambda d: d["sections"][0]["body"].insert(
        0, "**登場時期**：2026年8月（公式確認）"))
    _new_rel = _mod(lambda d: d["sections"][0]["body"].insert(
        0, "**登場時期**：2026年8月17日"))
    t("★★登場時期の書き方が変わっただけでは止めない★★",
      not text_kept(_old_rel, _new_rel))
    # ★★頭がズレたら気づく★★（build_new_article が書く形と揃っているか）
    _spec = [s for s in _ba.build_detail(
        "zzz", "試験機", "2026-08-17",
        {"adopted": {}, "ceilings": {"adopted": []},
         "at_specs": {"adopted": []}, "czs": {"adopted": []},
         "setting_hints": {"adopted": []}}).get("sections", [])
        if s.get("title") == "基本スペック"]
    # ★2026-09-01に基本スペックを表へ変えた★ので、表の行で見る
    def _spec_rows_of(sec):
        out = []
        for tb in (sec.get("tables") or []):
            if [str(x) for x in (tb.get("headers") or [])] == ["項目", "内容"]:
                out += [r for r in (tb.get("rows") or [])
                        if isinstance(r, (list, tuple)) and len(r) == 2]
        return out

    t("★★登場時期の行が、実際の生成物にある★★",
      bool(_spec) and any(str(r[0]).strip() == "登場時期"
                          for r in _spec_rows_of(_spec[0])))
    # ★★比べない、と決めた前提そのものを固定する★★（2026-08-23・Codexの指摘）
    #   ★なぜ要るか★＝登場時期の行と導入文を比較から外した根拠は
    #   「どちらも機種名と登場時期しか入っていない定型文だから」。
    #   ★将来その行に別の事実が足されたら、根拠が崩れるのに誰も気づかない★
    #   （頭の一致だけを見る試験では通ってしまう）。
    #   ＝**中身が定型どおりであること**を毎回確かめる。
    def _built(rel):
        return _ba.build_detail(
            "zzz", "試験機", rel,
            {"adopted": {}, "ceilings": {"adopted": []},
             "at_specs": {"adopted": []}, "czs": {"adopted": []},
             "setting_hints": {"adopted": []}})

    def _rel_lines(d):
        """登場時期の行（★表になったので、本文と同じ形に直して返す★）。"""
        for s in (d.get("sections") or []):
            if s.get("title") != "基本スペック":
                continue
            out = [str(b) for b in (s.get("body") or [])
                   if str(b).startswith(RELEASE_LINE_PREFIX)]
            for r in _spec_rows_of(s):
                if str(r[0]).strip() == "登場時期":
                    out.append(f"{RELEASE_LINE_PREFIX}{r[1]}")
            return out
        return []

    # ★★期待する文は、生成する側の定数から作らない★★（2026-08-23）
    #   ★対照実験で判明した★＝はじめ `_ba.LEAD_TEMPLATE.format(...)` と
    #   比べていたので、**テンプレートに事実を足すと両辺が一緒に動いて**
    #   試験が絶対に落ちなかった（導入文に「天井は999Gです。」を足しても
    #   終了コード0・❌0件）。＝自分で自分を採点していた。
    #   ★実際の文字列をここに書く★＝文言を変えたらここも落ちるので、
    #   「比べないと決めた前提がまだ成り立つか」を人が見直すことになる。
    _WANT = {
        "2026-08-17": ("**登場時期**：2026年8月17日",
                       "試験機の機種情報ページです。登場時期は2026年8月17日です。"),
        "2026-08": ("**登場時期**：2026年8月頃",
                    "試験機の機種情報ページです。登場時期は2026年8月頃です。"),
    }
    _ok_rel = True
    _ok_lead = True
    for _rel, (_want_line, _want_lead) in _WANT.items():
        _d = _built(_rel)
        if _rel_lines(_d) != [_want_line]:     # ★1行だけ・中身もそのまま★
            _ok_rel = False
        if _d.get("lead") != _want_lead:
            _ok_lead = False
    t("★★登場時期の行は1行だけで、登場時期しか入らない★★", _ok_rel)
    t("★★導入文は機種名と登場時期だけ（別の事実が混ざっていない）★★", _ok_lead)
    t("　登場時期が無いときの導入文も定型どおり",
      _built("").get("lead")
      == "試験機のページです。登場時期は当サイトでは確認できていません。")
    # ── ★本物の build_detail で、暫定表現が埋まる更新を通す★（Codex104回目）
    def _stamp_basis(m):
        """★試験の材料に根拠を足す★（2026-08-24）

        ★ここの試験が見ているのは「育てる判断」であって根拠ではない★。
        本番の材料は抽出器が必ず根拠を入れる（adoption_basis の通し試験が
        本物の抽出器4つで確かめている）ので、ここでは形だけ合わせる。
        ★根拠そのものの守りは、そちらとミューテーション試験が見る★。
        """
        for box in ("ceilings", "at_specs", "czs"):
            for row in ((m.get(box) or {}).get("adopted") or []):
                if isinstance(row, dict):
                    row.setdefault("basis", "INDEPENDENT_MULTI")
                    for k in ("games", "rate"):
                        if row.get(k) not in (None, "", []):
                            row.setdefault(k + "_basis", "INDEPENDENT_MULTI")
        for k, row in ((m.get("adopted") or {}).items()):
            if isinstance(row, dict) and k not in _pdz.RETIRED_CLAIMS:
                row.setdefault("basis", "INDEPENDENT_MULTI")
        return m

    def _mat(**kw):
        m = {"adopted": {"model_code": {"value": "L機/1", "sources": ["a", "b"]}},
             "need_third": {}, "thin": {},
             "ceilings": {"adopted": [], "need_third": []},
             "at_specs": {"adopted": [], "need_third": []},
             "czs": {"adopted": [], "need_third": []},
             "setting_labels_seen": [], "setting_labels_unconfirmed": []}
        m.update(kw)
        return _stamp_basis(m)

    cz_thin = _mat(czs={"adopted": [{"name": "喰霊チャンス",
                                     "basis": "INDEPENDENT_MULTI",
                                     "sources": ["a", "b"]}], "need_third": []})
    cz_full = _mat(czs={"adopted": [{"name": "喰霊チャンス", "games": 10,
                                     "basis": "INDEPENDENT_MULTI",
                                     "games_basis": "INDEPENDENT_MULTI",
                                     "sources": ["a", "b"]}], "need_third": []})
    d_thin = _ba.build_detail("x", "L機", "2026-08", cz_thin)
    d_full = _ba.build_detail("x", "L機", "2026-08", cz_full)
    t("★★CZの「確認中」が中身に変わる更新を通す★★（Codex104回目・拒否していた）",
      not text_kept(d_thin, d_full))
    t("　逆に、確認できていた内容が「確認中」へ戻る更新は止める",
      bool(text_kept(d_full, d_thin)))
    # ★claimが増えなくても、欄の中身が確定すれば育てる★（Codex107回目・再現した）
    def _m2(**kw):
        base = {"adopted": {"model_code": {"value": "L/1", "sources": ["a", "b"]},
                            "payout_range": {"value": {"low": 97.0, "high": 110.0},
                                             "sources": ["a", "b"]}},
                "need_third": {}, "thin": {},
                "ceilings": {"adopted": [], "need_third": []},
                "at_specs": {"adopted": [{"mode": "MAIN_AT", "games": 30,
                                          "net": 2.8, "sources": ["a", "b"]}],
                             "need_third": []},
                "czs": {"adopted": [], "need_third": []},
                "setting_labels_seen": [], "setting_labels_unconfirmed": []}
        base.update(kw)
        return _stamp_basis(base)

    _thin = _m2(czs={"adopted": [{"name": "CZ-A", "sources": ["a", "b"]}],
                     "need_third": []})
    _rich = _m2(czs={"adopted": [{"name": "CZ-A", "games": 10, "rate": "50%",
                                  "sources": ["a", "b"]}], "need_third": []})
    _mt, _mr = (_ba.build_machine("x", "L機", "m", "https://e/x/", "2026-08", z)
                for z in (_thin, _rich))
    _dt, _dr = (_ba.build_detail("x", "L機", "2026-08", z)
                for z in (_thin, _rich))
    t("★★claimが増えなくても、欄の中身が確定すれば育てる★★（Codex107回目）",
      _mt["page_decision"]["claims"] == _mr["page_decision"]["claims"]
      and not nothing_new(_mt["page_decision"], _mr["page_decision"], _dt, _dr))
    t("　中身が何も増えていなければ育てない",
      bool(nothing_new(_mt["page_decision"], _mt["page_decision"], _dt, _dt)))
    t("　確定した中身が減る方向は（別の検査で）止まる", bool(text_kept(_dr, _dt)))
    # ★1つの欄に確定と未確定が同居する場合★（Codex105回目・再現した）
    cz_mix = _mat(czs={"adopted": [{"name": "CZ-A", "games": 10,
                                    "rate_disputed": True,
                                    "sources": ["a", "b"]}], "need_third": []})
    cz_changed = _mat(czs={"adopted": [{"name": "CZ-A", "games": 20,
                                        "rate": "50%",
                                        "sources": ["a", "b"]}], "need_third": []})
    cz_kept = _mat(czs={"adopted": [{"name": "CZ-A", "games": 10,
                                     "rate": "50%",
                                     "sources": ["a", "b"]}], "need_third": []})
    d_mix = _ba.build_detail("x", "L機", "2026-08", cz_mix)
    t("★★同じ欄の中でも、確定していた部分の書き換えは止める★★（継続10→20）",
      bool(text_kept(d_mix, _ba.build_detail("x", "L機", "2026-08", cz_changed))))
    t("★★同じ欄の未確定の部分だけが埋まる更新は通す★★（継続10のまま期待度が確定）",
      not text_kept(d_mix, _ba.build_detail("x", "L機", "2026-08", cz_kept)))
    def _cz(**kw):
        return _mat(czs={"adopted": [dict({"name": "CZ-A",
                                           "sources": ["a", "b"]}, **kw)],
                         "need_third": []})

    def _d(m):
        return _ba.build_detail("x", "L機", "2026-08", m)

    none_ = _cz()                                   # 確認中
    g10 = _cz(games=10)                             # 継続10
    r50 = _cz(rate="50%")                           # 期待度 50%
    both = _cz(games=10, rate="50%")                # 継続10 ／ 期待度 50%
    mix = _cz(games=10, rate_disputed=True)         # 継続10 ／ 未確定
    changed = _cz(games=20, rate="50%")             # 継続20 ／ 期待度 50%
    t("★★確認中 → 継続10 ／ 期待度50% は通る★★（Codex106回目・拒否していた）",
      not text_kept(_d(none_), _d(both)))
    t("★★継続10 → 継続10 ／ 期待度50% は通る★★（同じ欄に増えるのは正しい更新）",
      not text_kept(_d(g10), _d(both)))
    t("★★期待度50% → 継続10 ／ 期待度50% は通る★★",
      not text_kept(_d(r50), _d(both)))
    t("★★継続10 ／ 未確定 → 継続20 ／ 期待度50% は止める★★",
      bool(text_kept(_d(mix), _d(changed))))
    t("　欄の中身が減る更新は止める（継続10 ／ 期待度50% → 継続10）",
      bool(text_kept(_d(both), _d(g10))))
    set_thin = _mat(adopted={"model_code": {"value": "L機/1", "sources": ["a", "b"]},
                             "at_prob": {"value": {"1": "1/300"},
                                         "sources": ["a", "b"]}},
                    setting_labels_unconfirmed=[2])
    set_full = _mat(adopted={"model_code": {"value": "L機/1", "sources": ["a", "b"]},
                             "at_prob": {"value": {"1": "1/300", "2": "1/290"},
                                         "sources": ["a", "b"]}})
    t("★★未確認だった設定の値が載る更新を通す★★（注記が変わっても止めない）",
      not text_kept(_ba.build_detail("x", "L機", "2026-08", set_thin),
                    _ba.build_detail("x", "L機", "2026-08", set_full)))
    t("★★同じ設定の値が書き換わる更新は止める★★",
      bool(text_kept(
          _ba.build_detail("x", "L機", "2026-08", set_full),
          _ba.build_detail("x", "L機", "2026-08", _mat(
              adopted={"model_code": {"value": "L機/1", "sources": ["a", "b"]},
                       "at_prob": {"value": {"1": "1/999", "2": "1/290"},
                                   "sources": ["a", "b"]}})))))
    # ────────────────────────────────────────────────────────────
    # ★★自己試験の材料を、実データの機種に貼り付けない★★
    #   （2026-09-06・2AIで判断／罠㉙）
    #
    #   ★何が起きたか★＝2026-09-06の朝、2AIで型と天井の有無を確定して
    #   garei_zero_re を AUTO_PENDING → AUTO_INDEXABLE に上げた
    #   （＝狙いどおりの成果）。★そのデータだけのコミットで、この
    #   自己試験が赤くなった★（a97d894d は緑・990998db で赤）。
    #   原因は `plan_one()` の先頭:
    #       if out["was"] != "AUTO_PENDING": ... return out
    #   自己試験が実名で `plan_one("garei_zero_re")` を呼んでいたので、
    #   その機種が卒業した瞬間、★全部が最初の1行で返る★ようになった。
    #
    #   ★もっと悪いこと★＝同じ早期returnで**緑になる試験もあった**
    #   （「記事を1文字も作らない」は、何も試さなくても
    #     `_built` が空・machine も detail も None で合格する＝罠⑤・㉚）。
    #
    #   ★だから架空の行を作る★＝実データが正常に育っても影響されない。
    #   ★判定そのものは迂回しない★＝架空の行を**本物の**
    #   `_pdz.decide_v2` と `_pdz.machine_class` に通す
    #   （試験用の引数で区分の検査を素通りさせると、
    #     今回壊れた入口そのものを試さなくなる）。
    _ST_SLUG = "zzz_grow_selftest"
    _ST_NAME = "育成自己試験機"
    _ST_URL = "https://example.test/machines/grow-selftest"

    def _st_row(release="2026-01-01"):
        _pd = _pdz.decide_v2({"adopted": {}}, policy={"mode": "normal"},
                             decided_at="2026-01-01")
        return {"slug": _ST_SLUG, "name": _ST_NAME,
                "publication_policy": _pd["schema_version"],
                "page_decision": _pd, "release_date": release,
                "identity": {"manufacturer_id": "selftest",
                             "announced_name": _ST_NAME,
                             "official_product_url": _ST_URL,
                             "market_release_date": release}}

    import contextlib as _ctx

    @_ctx.contextmanager
    def _st_env(row=None):
        """架空の1機種だけが一覧にいる世界にする（本番の行を読まない）。"""
        _br, _bu = globals()["_read_rows"], _pub.unfinished
        globals()["_read_rows"] = lambda: [row or _st_row()]
        _pub.unfinished = lambda: None
        try:
            yield
        finally:
            globals()["_read_rows"] = _br
            _pub.unfinished = _bu

    # ★前提が崩れたら必ず赤くする★（試料が AUTO_PENDING でなくなったら）
    t("★★育成の自己試験の材料は、実データではなく架空の行★★"
      "／★実機種に貼り付けると、その機種が卒業した日に全部が"
      "『早期return』になり、何も試さず緑になる試験まで出る★",
      _pdz.machine_class(_st_row()) == "AUTO_PENDING")
    # ★★★#702 育てる対象の線★★★（2026-09-21）
    #   ★実測★＝直す前は `AUTO_PENDING` だけを見ていたので、
    #   検索に載った13機種（空の欄が合計91件）を**どの自動タスクも見なかった**。
    t("★空の欄が残っているかを、記事を作る側の言い方で見る★",
      has_unconfirmed("x", {"sections": [{"body": [
          f"**機械割**：{_ba.PENDING_ITEM}"]}]}) is True)
    t("　空の欄が無ければ False",
      has_unconfirmed("x", {"sections": [{"body": ["天井は1200Gです。"]}]})
      is False)
    t("★言い方を書き写さず、本物の判定を通す★"
      "（★書き写すと、表のセルの『確認中』だけが残った機種が"
      "永久に育成から外れる★＝Codexの指摘）",
      "_pending_check" in inspect.getsource(has_unconfirmed)
      and "PENDING_ITEM" not in inspect.getsource(has_unconfirmed)
      and "未確認（" not in inspect.getsource(has_unconfirmed))
    t("　表のセルが「確認中」だけでも空欄とみなす",
      has_unconfirmed("x", {"sections": [{"tables": [
          {"headers": ["名前", "値"], "rows": [["CZ", "確認中"]]}]}]}) is True)
    t("　空文字は数えない（数えるとどの記事も永久に空欄ありになる）",
      has_unconfirmed("x", {"sections": [{"body": ["", "  "]}]}) is False)
    # ★区分ごとの線★（`grow_scope_problem` が唯一の判定箇所）
    t("　まだ載っていない機種は対象",
      grow_scope_problem(_st_row()) == "")
    _sc_has = {"has": True}
    _sc_bak = globals()["has_unconfirmed"]
    _sc_cls = _pdz.machine_class
    _sc_cd = globals()["confirmed_drift"]
    try:
        globals()["has_unconfirmed"] = lambda *a, **k: _sc_has["has"]
        globals()["confirmed_drift"] = lambda s: False
        _pdz.machine_class = lambda m: "AUTO_INDEXABLE"
        t("★★検索に載っていても、空の欄が残っていれば対象★★"
          "（★直す前はここで外れ、中身を足す道が無くなっていた★）",
          grow_scope_problem(_st_row()) == "")
        _sc_has["has"] = False
        t("　空の欄が無くなったら外れる（際限なく見に行かない）",
          "中身の無い欄" in grow_scope_problem(_st_row()))
        # ★★導入前と新台期間は、空の欄が無くても対象★★（2026-11-10＝朝の点検は新台期間を外すので、
        #   ここで外すとどちらからも見られなかった）
        _dtm = __import__("datetime"); _td = _dtm.date.today()
        t("★★導入前の機種は、空の欄が無くても対象★★",
          grow_scope_problem(_st_row((_td + _dtm.timedelta(days=10)).isoformat())) == "")
        t("★★導入後30日までの機種は、空の欄が無くても対象★★",
          grow_scope_problem(_st_row((_td - _dtm.timedelta(days=5)).isoformat())) == "")
        t("　（対照）導入後31日を過ぎたら外れる",
          "中身の無い欄" in grow_scope_problem(_st_row((_td - _dtm.timedelta(days=31)).isoformat())))
        globals()["confirmed_drift"] = lambda s: True
        t("★★全欄が埋まって新台期間を過ぎても、確定値が変わっていれば対象（訂正を記事へ届ける）★★（Codexの指摘）",
          grow_scope_problem(_st_row((_td - _dtm.timedelta(days=31)).isoformat())) == "")
    finally:
        globals()["has_unconfirmed"] = _sc_bak
        globals()["confirmed_drift"] = _sc_cd
        _pdz.machine_class = _sc_cls
    # ★呼び出しの配線★（罠③＝関数だけ試すと、呼び出しを消しても緑）
    t("　候補を選ぶ側が、その1か所を通る",
      "grow_scope_problem(m)" in inspect.getsource(targets))
    t("　1機種を組み立てる側も、その1か所を通る",
      "grow_scope_problem(cur)" in inspect.getsource(plan_one))
    t("★★載っている記事を降ろさない★★（作り直すと外れるなら書かない）",
      'out["was"] == "AUTO_INDEXABLE" and out["now"] != "AUTO_INDEXABLE"'
      in inspect.getsource(plan_one))
    t("★降格で止まったときも、2AI→台帳の道へ乗せる★"
      "（★直す前は戻るだけで、毎日おなじ理由で止まり続けた★）",
      '"kind": "grow_demote"' in inspect.getsource(plan_one)
      and inspect.getsource(plan_one).count("grow_result(slug, False") >= 2)
    t("★★内容が消える日の数え方に、出典を全部読めたかを渡す★★"
      "（★渡さないと、控えが一時的に切れた日まで運営者への3回に数える★）",
      'count=bool(got.get("all_urls_complete"))' in inspect.getsource(plan_one))

    # ★卒業した形は「判定書の indexable を True に書き換える」では作れない★
    #   ＝`machine_class` は claims から計算し直して突き合わせるので、
    #   手書きの True は必ず弾かれる（＝そういう守りがある）。
    #   区分が AUTO_PENDING でない形なら早期returnの再現になるので、
    #   ここでは旧形式の行（publication_policy を持たない）を使う。
    _st_grad = {k: v for k, v in _st_row().items()
                if k not in ("publication_policy", "page_decision")}
    t("　（対照）育てる対象でない区分なら『育てる対象ではありません』で止まる"
      "＝早期returnの形を、試験の中で1件として持っておく",
      _pdz.machine_class(_st_grad) == "LEGACY_COMPLETE")
    with _st_env(_st_grad):
        _st_out = plan_one(_ST_SLUG,
                           gather=lambda *a, **k: {"material": None,
                                                   "problems": []},
                           verify=lambda *a, **k: {"problems": [],
                                                   "release": ""},
                           find=lambda *a, **k: [])
    # ★★機種ページが年月までの新台を、確かめ済みの日付のまま育てる★★（2026-12-27・朝の更新タスク）
    #   ★入口から通す★＝判断の控え（本物の release_verdict）を一時の置き場に書き、確かめ直しが「年月」を返す形で plan_one を呼ぶ
    import release_verdict as _rv_mt
    import contextlib as _cl_mt
    import tempfile as _tf_mt
    _mt_day = str(_st_row().get("release_date") or "")
    _mt_day = _mt_day if len(_mt_day) == 10 else _mt_day[:7] + "-25"
    _mt_mid = "9999999"
    _mt_row = _st_row()
    _mt_row["release_date"] = _mt_day
    _mt_row["identity"] = dict(_mt_row["identity"], market_release_date=_mt_day,
                               official_product_url="https://p-town.dmm.com/machines/" + _mt_mid)

    _mt_seen = []

    def _mt_gather(*a, **k):
        _mt_seen.append(str(k.get("release_date") or ""))
        return {"material": None, "problems": []}

    def _mt_run(decision, page, day=None, cal=None, near=None):
        import add_machine_run as _amr_mt
        _mt_seen.clear()
        _cl0, _amr_mt.calendar_lookup = _amr_mt.calendar_lookup, (
            lambda mid, day_: (_mt_day if cal is None else cal) if (mid, day_) == (_mt_mid, near or _mt_day) else "")
        with _tf_mt.TemporaryDirectory() as _td_mt:
            _st0, _rv_mt.STORE = _rv_mt.STORE, os.path.join(_td_mt, "release_verdicts.json")
            try:
                if decision:
                    _pm = {"page_month": page} if len(page) == 7 else {}
                    _rec = {"machine_id": _mt_mid, "day": day or _mt_day, "decision": decision, "by": ["claude", "codex"],
                            "why": "試験のために書いた、導入日を確かめた理由です"}
                    _rec.update(_pm)
                    with _cl_mt.redirect_stdout(io.StringIO()):
                        assert _rv_mt.apply(_rec) == 0, "試験の判断が控えに書けない"
                with _st_env(_mt_row):
                    return plan_one(_ST_SLUG, gather=_mt_gather,
                                    verify=lambda *a, **k: {"problems": [], "release": page}, find=lambda *a, **k: [])
            finally:
                _rv_mt.STORE = _st0
                _amr_mt.calendar_lookup = _cl0

    def _mt_stop(o):
        return any("登場年月が変わっています" in p for p in o["problems"])

    _mt_y, _mt_m = int(_mt_day[:4]), int(_mt_day[5:7])
    _mt_next = f"{_mt_y + (_mt_m == 12):04d}-{_mt_m % 12 + 1:02d}"
    _mt_ok = _mt_run("CONFIRM", _mt_day[:7])
    _mt_got = list(_mt_seen)
    _mt_none = _mt_run("", _mt_day[:7])
    t("★★機種ページが年月まででも、2AIが確かめた日付なら「導入日が変わった」と止めない★★", not _mt_stop(_mt_ok))
    t("　材料集めまで進み、登録の日付（日まで）を渡している", _mt_got == [_mt_day])
    _mt_other = _mt_day[:8] + ("11" if _mt_day[8:] != "11" else "12")
    t("★★カレンダーだけが別の日に変わったら、前の日付の判断が残っていても止める★★",
      _mt_stop(_mt_run("CONFIRM", _mt_day[:7], cal=_mt_other)) and not _mt_seen)
    _ar0 = globals()["accepted_release"]
    try:
        globals()["accepted_release"] = lambda *a, **k: _mt_other
        _mt_acc = _mt_run("CONFIRM", _mt_day[:7], day=_mt_other, cal=_mt_other, near=_mt_other)
        _mt_acc_seen = list(_mt_seen)
    finally:
        globals()["accepted_release"] = _ar0
    t("　受け取り済みの別の日付には使わない（登録の日付を変えるときは今までどおり止める）", _mt_stop(_mt_acc) and not _mt_acc_seen)
    t("　カレンダーで見つからない・読めないときも止める", _mt_stop(_mt_run("CONFIRM", _mt_day[:7], cal="")))
    t("　（対照）2AIの判断が無ければ、今までどおり止めて問う", _mt_stop(_mt_none) and bool(_mt_none["questions"]))
    t("　（対照）「未定（延期など）」と判断した日付では止める", _mt_stop(_mt_run("UNDECIDED", _mt_day[:7])))
    t("　（対照）機種ページが別の月に変わったら、確かめ済みでも止める（延期を見逃さない）", _mt_stop(_mt_run("CONFIRM", _mt_next)))
    t("　（対照）別の日付への判断では通さない",
      _mt_stop(_mt_run("CONFIRM", _mt_day[:7], _mt_day[:8] + ("11" if _mt_day[8:] != "11" else "12"))))
    # ★★本人性を確かめ直せないときも、型のついた問いが出る★★
    #   （2026-09-10・CodexのP0）★直す前はここで即座に戻っていた★ので、
    #   ★育成レーンで毎朝止まる機種の問いが、どこにも出なかった★。
    import read_failure as _rf_t
    _typed_q = _rf_t.question(_rf_t.ReadFailure(
        _rf_t.STAGE_IDENTITY_FACTS, "メーカー名と導入開始日が同じ表にある",
        requested_url="https://p-town.dmm.com/machines/5054",
        final_url="https://p-town.dmm.com/machines/5054",
        observations={"style_open": 3, "style_close": 2, "tables_found": 0},
        raw="<html>x</html>"))
    with _st_env():
        _idq = plan_one(
            _ST_SLUG,
            gather=lambda *a, **k: {"material": None, "problems": []},
            verify=lambda *a, **k: {
                "problems": ["基本情報の表（メーカー名・導入開始日）が"
                             "見つかりません"],
                "release": "", "read_questions": [_typed_q]},
            find=lambda *a, **k: [])
    _iqs = _idq.get("questions") or []
    t("★★本人性を確かめ直せないときも、型のついた問いが出る★★"
      "（★直す前はここで戻っていたので、どこにも出なかった★）",
      bool(_iqs)
      and any("IDENTITY_FACTS" in str(q.get("text") or "") for q in _iqs))
    t("　問いは辞書で足す（表示側が辞書として読む）",
      all(isinstance(q, dict) for q in _iqs))
    # ★★育成は新台の範囲（導入月）を当てずに本人性を確かめ直す★★
    #   （2026-10-01・更新タスクの自己修正）★直す前は新台を見つけるときと
    #   同じ確認を通していた★ので、導入2か月目の機種が毎朝
    #   「新台の範囲外」で止まり、何も育てられなかった
    #   （実例＝garei_zero_re / dmm_5089）。★本番と同じ呼び出し口を通す★
    _vkw = {}

    def _rec_verify(*a, **k):
        _vkw.update(k)
        return {"problems": [], "release": ""}
    with _st_env():
        plan_one(_ST_SLUG,
                 gather=lambda *a, **k: {"material": None, "problems": []},
                 verify=_rec_verify, find=lambda *a, **k: [])
    t("★★育成は本人性の確認に新台の範囲を当てない（require_recent=False）★★"
      "（★導入2か月目から育成が毎朝止まっていた★）",
      _vkw.get("require_recent") is False)
    t("★★育成は本人性の確認に自機種のタグ（型式名から読んだスマスロ）を渡す★★"
      "（★渡さないと、名前にスマスロ表記の無いL機が毎朝止まる＝pw_10523★）",
      isinstance(_vkw.get("my_tags"), set))

    # ★★止める判断のほうが先にあると、問いが1つも作られない★★
    #   （2026-09-08・Codexの指摘）★新台側は直したが育成側が残っていた★
    #   ＝いちばん読めていない機種で、2AIに何も聞かないまま終わっていた。
    with _st_env():
        _blkq = plan_one(
            _ST_SLUG,
            gather=lambda *a, **k: {
                "material": None,
                "problems": [
                    "chonborista: CATALOG_UNHEALTHY 一覧を読めません",
                    "読めなかった出典があります"
                    "（一覧を読めない・候補を決められない）: chonborista"],
                "urls": ["https://chonborista.com/slot/l-test/1/"],
                "all_urls_complete": False},
            verify=lambda *a, **k: {"problems": [], "release": ""},
            find=lambda *a, **k: [])
    t("★★名鑑の一覧が読めなくて止めるときも、2AIに聞く★★"
      "（★止める判断が先にあり、問いが1つも作られなかった★）",
      _blkq.get("questions")
      # ★★全部が辞書であること★★（2026-09-08・Codexの指摘）
      #   ★直す前は「辞書でなければそのまま」と試験の側をゆるめた★ので、
      #   ★本番が落ちる形をそのまま通していた★。
      and all(isinstance(q, dict) for q in _blkq["questions"])
      and any("取れなかった出典があります" in str(q.get("text") or "")
              for q in _blkq["questions"]))
    t("　（対照）そのとき plan_one は材料集めまで到達しない",
      any("育てる対象ではありません" in p
          for p in (_st_out.get("problems") or []))
      and _st_out.get("checked") is False)

    # ── ★指紋は一覧を読む前に取っているか★（順番そのものを見る）
    order = []
    real_sha = _file_sha
    with _st_env():
        real_rows = _read_rows      # ★架空の一覧を掴む（本番の行は読まない）★
        try:
            globals()["_file_sha"] = lambda p: (order.append("sha"),
                                                real_sha(p))[1]
            globals()["_read_rows"] = lambda: (order.append("rows"),
                                               real_rows())[1]
            # ★★試験はネットへ出ない★★（2026-08-20）
            #   出典探しだけ本物のままだったので、rate limit で待たされ
            #   **自己試験そのものがハングして誰も回せなかった**。
            plan_one(_ST_SLUG,
                     gather=lambda *a, **k: {"material": None, "problems": []},
                     verify=lambda *a, **k: {"problems": [], "release": ""},
                     find=lambda *a, **k: [])
        finally:
            globals()["_file_sha"] = real_sha
            globals()["_read_rows"] = real_rows
    t("★★指紋を取り終えてから一覧を読んでいる★★（順番が戻ったら落ちる）",
      "rows" in order and "sha" in order
      and order.index("rows") > max(i for i, x in enumerate(order) if x == "sha"))
    # ── ★2AIで確定した値を、育てる処理も必ず読む★（2026-08-11・台帳#316）
    #    足す場所が新台側の1か所にしか無く、確定値を載せた機種は
    #    「前に載っていた内容が再現できない」と判定されて毎日止まっていた。
    #    ★呼んだかどうかを見る★（文字列を探すだけでは綴り違いも通る）
    seen = []
    the_mat = {"adopted": {}}
    real_merge = _cv.merge_into
    try:
        # ★どの材料に足したかまで見る★（依頼148の指摘4）
        #   slugだけ見ていると、空の辞書へ誤って繋いでも合格してしまう。
        def _spy(mat, slug, skip=(), rows=None):
            # ★「集めた材料そのもの」に足しているか★（別の辞書ではないこと）
            seen.append((slug, mat is the_mat))
            return []
        _cv.merge_into = _spy
        with _st_env():
            _seen_out = plan_one(
                _ST_SLUG,
                gather=lambda *a, **k: {"material": the_mat, "problems": []},
                verify=lambda *a, **k: {"problems": [], "release": ""})
    finally:
        _cv.merge_into = real_merge
    # ★★「到達したこと」を合否の条件に必ず入れる★★
    #   （2026-09-06・Codexの指摘）＝早期returnだと `seen` が空なので
    #   ここは赤くなるが、下の「記事を作らない」のような
    #   **不在を見る試験は緑になってしまう**。だから全部に付ける。
    _reached = _seen_out.get("checked") is True and bool(seen)
    t("　（前提）材料集めの先まで到達している"
      "／★ここが偽なら、下の試験は何も試していない★", _reached)
    # ★★呼び出しは2回ある★★（2026-09-07）＝
    #   1回目＝質問を作るための**写し**（本物は変えない）
    #   2回目＝**集めた材料そのもの**（記事に載せるため）
    #   ★見るのは「本物にも足していること」★（1回目が写しでも構わない）
    t("★★育てる処理も2AIの確定値を読む★★"
      "（読まないと、確定値を載せた機種は毎日『再現できません』で止まる）",
      _reached and (_ST_SLUG, True) in seen)
    t("　★質問を作るときは写しを使う★（本物の材料を先に書き換えない）",
      _reached and any(x == (_ST_SLUG, False) for x in seen))
    # ★★出典の取り直しも、呼んだかどうかで見る★★（2026-08-24・Codexの18回目）
    #   ★直す前はソースに文字列があるかを見ていた★＝
    #   綴り違いでも、呼ばれない場所に書いてあっても通ってしまう。
    #   ★止まることまで確かめる★＝問題を返したら記事を作らない。
    _rvseen = []
    _real_rv = _cv.reverify
    try:
        def _rvspy(slug_, **kw):
            _rvseen.append((slug_, kw.get("name"), kw.get("official_url"),
                            kw.get("detail")))
            # ★本物と同じ形で返す★（2026-09-08・台帳#585）
            return {"invalid": [], "review": []}
        _cv.reverify = _rvspy
        _cv.merge_into = lambda mat, slug_, skip=(), rows=None: ["ceiling"]
        with _st_env():
            _rv_out = plan_one(
                _ST_SLUG,
                gather=lambda *a, **k: {"material": the_mat, "problems": []},
                verify=lambda *a, **k: {"problems": [], "release": ""})
        # ★★「空でない」ではなく「その機種の正しい名前か」を見る★★
        #   （2026-08-24・Codexの19回目）
        #   ★直す前は name が真かどうかしか見ていなかった★ので、
        #   別の機種名を渡しても通った（＝別機種の控えで照合できてしまう）。
        _want_nm = _ST_NAME
        _rv_reached = _rv_out.get("checked") is True and len(_rvseen) == 1
        t("　（前提）出典の取り直しまで到達している"
          "／★ここが偽なら、下の試験は何も試していない★", _rv_reached)
        t("★★育てる側も、出典を取り直して確かめる★★"
          "／★ここが抜けると、控えの手書きが記事に出る★",
          _rv_reached and _rvseen[0][0] == _ST_SLUG)
        t("　その機種の名前を渡している（別機種の控えで照合させない）",
          _rv_reached and _rvseen[0][1] == _want_nm)
        t("　公式URLも渡している（機種を引き直せるように）",
          _rv_reached and _rvseen[0][2] == _ST_URL)
        # ★★2AIへ回すぶんを受け取っているか★★（2026-09-08・台帳#585）
        #   ★`detail=True` で呼ばないと review が黙って消える★（罠③）＝
        #   出典ページの無関係な場所が変わっただけで確定値が使えなくなる、
        #   という状態に戻る。
        t("★出典の取り直しを `detail=True` で呼んでいる★"
          "（★2AIへ回すぶんを受け取るため★）",
          _rv_reached and _rvseen[0][3] is True)
        # ★★問題を返したら「記事そのものが作られない」ことまで見る★★
        #   ★直す前は問題文があるかしか見ていなかった★ので、
        #   記事を作ったうえで問題も返す、という形でも通った。
        _built = []
        _real_bm, _real_bd = _ba.build_machine, _ba.build_detail
        try:
            # ★★呼ばれたら本物を通す★★（2026-09-06・壊し方の検査で判明）
            #   ★直す前は None を返していた★ので、守りを壊すと
            #   `machine.get(...)` で AttributeError になり、
            #   ★「試験が❌を出した」ではなく「ただ落ちた」★になっていた
            #   （＝守りを見ている証拠にならない・罠⑤）。
            _ba.build_machine = lambda *a, **k: (_built.append("machine"),
                                                 _real_bm(*a, **k))[1]
            _ba.build_detail = lambda *a, **k: (_built.append("detail"),
                                                _real_bd(*a, **k))[1]
            _cv.reverify = lambda slug_, **kw: {
                "invalid": ["出典を確かめ直せません"], "review": []}
            with _st_env():
                _stop = plan_one(
                    _ST_SLUG,
                    gather=lambda *a, **k: {"material": the_mat,
                                            "problems": []},
                    verify=lambda *a, **k: {"problems": [], "release": ""})
        finally:
            _ba.build_machine, _ba.build_detail = _real_bm, _real_bd
        _stop_reached = _stop.get("checked") is True
        t("　（前提）止まった場所は材料集めより後"
          "／★早期returnでは、下の『作らない』が何も試さず緑になる★",
          _stop_reached)
        t("　確かめ直せなければ、その理由を返す",
          _stop_reached and any("確かめ直せません" in str(x)
                                for x in (_stop.get("problems") or [])))
        # ★★引用の周りが変わっただけなら、止めずに2AIへ回す★★
        #   （2026-09-08・台帳#585・運営者の承認）
        #   ★止めていたのが問題そのもの★＝出典ページの設置店の宣伝文に
        #   日付が入るので、確かめた値が翌日には使えなくなっていた
        #   （実測11件中6件）。
        try:
            _cv.reverify = lambda slug_, **kw: {
                "invalid": [],
                "review": ["x / ceiling: 引用の周りが変わっています"]}
            with _st_env():
                _ask = plan_one(
                    _ST_SLUG,
                    gather=lambda *a, **k: {"material": the_mat,
                                            "problems": []},
                    verify=lambda *a, **k: {"problems": [], "release": ""})
        finally:
            _cv.reverify = _rvspy
        t("★★書く直前の確認で新しく出た問いだけを返す（同じ問いは二度出さない）★★"
          "（2026-11-24・Codexの指摘2）",
          new_questions([{"text": "a"}], [{"text": "a"}, {"text": "b"}, {"text": "b"}])
          == [{"text": "b"}]
          and new_questions(None, None) == [])
        t("★★引用か根拠が消えた項目は合流させない（2AIが答えるまで新しく載せない）★★"
          "（2026-11-24・Codexの2回目の指摘1／呼ぶ引数まで見る）",
          '_added = _cv.merge_into(mat, slug, skip=_rv_gone, rows=_rv.get("rows"))' in inspect.getsource(plan_one)
          and '_rv_gone = sorted(set(_rv.get("gone") or []) | set(cv_skip or ()))'
          in inspect.getsource(plan_one))
        t("★★書く直前に初めて消えた項目だけを数える★★（Codexの3回目の指摘1）",
          late_gone({"cv_gone": ["a"], "cv_added": ["b"]}, {"cv_gone": ["a", "b"]}) == ["b"]
          and late_gone({"cv_gone": ["a"], "cv_added": ["b"]}, {"cv_gone": ["a"]}) == []
          # ★記事に合流していない項目が消えても止めない★（Codexの5回目の指摘1）
          and late_gone({"cv_gone": [], "cv_added": []}, {"cv_gone": ["b"]}) == []
          and late_gone({}, {}) == [])
        t("★★書く直前に初めて消えた項目があれば書かない（計画が gone を持ち回る）★★"
          "（呼ぶ引数まで見る）",
          "_late_gone = late_gone(got, again)" in inspect.getsource(apply_one)
          and "        if _late_gone:\n            out[\"problems\"].append(" in inspect.getsource(apply_one)
          and 'out["cv_gone"] = sorted(_rv.get("gone") or [])' in inspect.getsource(plan_one)
          and 'out["cv_added"] = sorted(_added or [])' in inspect.getsource(plan_one))
        # ★★見送った項目を覚え、次回は必ず確かめ直す・書けたら外す★★（Codexの7回目の指摘2）
        global PROBE_STATE
        _ps_keep, _cf_keep = PROBE_STATE, globals()["confirmed_fingerprint"]
        import tempfile as _tf_g
        _gd = _tf_g.mkdtemp(prefix="grow_gone_")
        try:
            PROBE_STATE = os.path.join(_gd, "grow_sources.json")
            globals()["confirmed_fingerprint"] = lambda s: "X"
            remember_confirmed("zzz_g", "X")
            _d0 = confirmed_drift("zzz_g")
            remember_gone("zzz_g", ["ceiling"])
            _d1 = confirmed_drift("zzz_g")
            remember_confirmed("zzz_g", "X")
            _d2 = confirmed_drift("zzz_g")
            remember_gone("zzz_g", ["ceiling"])
            _d3 = confirmed_drift("zzz_g", with_gone=False)
        finally:
            PROBE_STATE = _ps_keep
            globals()["confirmed_fingerprint"] = _cf_keep
            import shutil as _sh_g
            _sh_g.rmtree(_gd, ignore_errors=True)
        t("★★見送った項目があれば、控えが同じでも次回は確かめ直す／書けたら印を外す★★"
          "（Codexの7回目の指摘2）",
          _d0 is False and _d1 is True and _d2 is False
          # ★書く理由（with_gone=False）では見送りの印を数えない★（Codexの9回目の指摘2）
          and _d3 is False)
        _ap_src = inspect.getsource(apply_one)
        t("★★書く直前の確かめ直しは出典を取り直す／見送った項目を結果に載せ、"
          "その回は反映済みの指紋を控えない★★（Codexの8回目の指摘2・3）",
          "        _cv.forget_cached_sources(slug)\n        again = plan_one(" in _ap_src
          and 'out["cv_gone"] = sorted(set(got.get("cv_gone") or [])' in _ap_src
          and '        if not r.get("cv_gone"):\n            remember_after_write(' in inspect.getsource(_main))
        _pl_src = inspect.getsource(plan_one)
        t("★★見送った値がある回は、反映済みの指紋を控えない★★（Codexの6回目の指摘2）"
          "／★合流0件なら使わない控えの問題で止めない（お知らせだけ）★（6回目の指摘1）",
          '        if _rv_gone:\n            # ★見送った値がある回は' in _pl_src
          and '            out["cv_used"] = ""\n' in _pl_src
          and '        _rv_bad = _cv.used_invalid(_rv, _added)' in _pl_src
          and '        _rv = dict(_rv, invalid=_rv_bad)' in _pl_src
          and '            remember_gone(slug, _rv_gone)' in _pl_src
          and 'cv_skip=got.get("cv_gone") or ())' in inspect.getsource(apply_one))
        t("★★書く直前に初めて出たお知らせも返し、CLIが出している★★（Codexの6回目の指摘3）",
          'out["notes"] = [n for n in (again.get("notes") or [])' in inspect.getsource(apply_one)
          and 'for _n in r.get("notes") or []:' in inspect.getsource(_main))
        t("★★書く直前の問いを結果に載せ、CLIが出している★★（呼ぶ引数まで見る）",
          'out["questions"] = new_questions(got.get("questions"), again.get("questions"))'
          in inspect.getsource(apply_one)
          and 'for _q in r.get("questions") or []:' in inspect.getsource(_main))
        t("★★引用の周りが変わったら、止めずに2AIへ回す★★"
          "（★止めると、無関係な場所が動くだけで確定値が使えなくなる"
          "・台帳#585★）",
          not [x for x in (_ask.get("problems") or [])
               if "確かめ直せません" in str(x)]
          and [q for q in (_ask.get("questions") or [])
               if str(q.get("kind")) == "source_context_changed"])
        t("★★確かめ直せなければ、記事を1文字も作らない★★"
          "／★作ってから止めると、次の工程が拾える形で残る★",
          _stop_reached and not _built and _stop.get("machine") is None
          and _stop.get("detail") is None)
    finally:
        _cv.reverify = _real_rv
        _cv.merge_into = real_merge

    with _st_env():
        _fp_out = plan_one(
            _ST_SLUG,
            gather=lambda *a, **k: {"material": None, "problems": []},
            verify=lambda *a, **k: {"problems": [], "release": ""})
    t("　2AIの確定値も計画の指紋に入っている"
      "（計画のあとに取り消されたら食い違って止まる）",
      _cv.STORE in (_fp_out.get("fingerprint") or {}))
    import release_verdict as _rv_fpt
    t("　導入カレンダーの日付への2AIの判断も計画の指紋に入っている（Codex review423）",
      _rv_fpt.STORE in (_fp_out.get("fingerprint") or {}))
    _vu_keep = _rv_fpt.STORE
    try:
        import tempfile as _tf_vu
        _rv_fpt.STORE = os.path.join(_tf_vu.mkdtemp(prefix="uchi_vu_"), "release_verdicts.json")
        _vu_got = {"fingerprint": {_rv_fpt.STORE: ""}}
        _vu1 = verdict_unchanged(_vu_got)
        _rv_fpt.apply({"machine_id": "5118", "day": "2026-12-07", "decision": "UNDECIDED", "by": ["claude", "codex"],
                       "why": "機種ページが未定で名鑑も別の日付・延期とみられる"})
        _vu2 = verdict_unchanged(_vu_got)
        _vu3 = verdict_unchanged({"fingerprint": {}})
    finally:
        _rv_fpt.STORE = _vu_keep
    t("　導入日だけを細かくする経路も、計画のあとに2AIの判断が変わっていたら書かない（Codex review424 の3）",
      _vu1 is True and _vu2 is False and _vu3 is False
      and "if not verdict_unchanged(got):" in inspect.getsource(main))

    # ── ★計画後に中身が変われば、1文字も書かずに止まる★
    wrote = []
    real_write = _pub.write_atomic
    try:
        _pub.write_atomic = lambda *a, **k: wrote.append(a[0])
        bad = apply_one({"slug": _ST_SLUG, "machine": {"slug": "x"},
                         "detail": {}, "was": "AUTO_PENDING",
                         "now": "AUTO_PENDING",
                         "fingerprint": {MACHINES: "ちがう指紋"}})
    finally:
        _pub.write_atomic = real_write
    t("★★計画したときから変わっていたら、1つも書かない★★",
      not wrote and any("変わっています" in p or "計画" in p
                        for p in bad["problems"]))
    # 指紋は「計画で読む前」に取る
    with _st_env():
        got = plan_one(_ST_SLUG,
                       gather=lambda *a, **k: {"material": None,
                                               "problems": []},
                       verify=lambda *a, **k: {"problems": [], "release": ""})
    t("★★計画結果に、読む前の指紋が入っている★★（同時更新を古い計画で消さない）",
      isinstance(got.get("fingerprint"), dict) and got["fingerprint"])
    t("★★指紋が無い計画では書かない★★",
      any("指紋がありません" in p for p in
          apply_one({"slug": "x", "machine": {}, "detail": {},
                     "was": "AUTO_PENDING", "now": "AUTO_PENDING",
                     "fingerprint": {}})["problems"]))
    # ── ★★書く直前の再確認は、計画で集めた材料をそのまま使う★★
    #   （2026-10-25・更新タスクの自己修正）
    #   ★直す前★＝再確認は材料を空にして計画を作り直していたので、
    #   名鑑から読んだ値（2AIの控えに無い値）が「消える」と判定され、
    #   ★そういう値を載せた機種は書く直前で必ず止まった★
    #   （dmm_5089・dmm_5136＝機械割、pw_10510＝「育てるものがありません」）。
    _rg_fn = globals().get("_regather")
    _rg_mat = {"material": {"spec": {"payout_range": "97%〜110%"}},
               "problems": []}
    _rg_got = (_rg_fn({"_gathered": _rg_mat})("名", "社", slug="x")
               if callable(_rg_fn) else None)
    t("★★書く直前の再確認は、計画で集めた材料をそのまま使う★★"
      "（★空にすると、名鑑から読んだ値が『消える』と出て書く直前で必ず止まる★）",
      _rg_got == _rg_mat and _rg_got is not _rg_mat
      and _rg_got["material"] is not _rg_mat["material"])
    t("　計画に材料の控えが無ければ、今までどおり材料なしで見直す",
      callable(_rg_fn)
      and _rg_fn({})("名", "社") == {"material": None, "problems": []})
    # ★控えを作る側も確かめる★（Codexの指摘＝ここが None や元の辞書を返しても
    #   上の試験は手作りの控えを使うので緑のままだった）
    _cg_src = {"material": {"spec": {"payout_range": "97%〜110%"}},
               "problems": ["p"]}
    _cg = _copy_gathered(_cg_src)
    t("★★材料の控えは、取得直後の姿の深い写し★★"
      "（★None なら直す前と同じく書く直前で止まる・元の辞書なら合流後の材料が混ざる★）",
      _cg == _cg_src and _cg is not _cg_src
      and isinstance(_cg, dict) and _cg["material"] is not _cg_src["material"]
      and _cg["material"]["spec"] is not _cg_src["material"]["spec"])
    t("★★配線：書く直前の再確認が、計画の材料の控えを渡している★★",
      "gather=_regather(got)" in inspect.getsource(apply_one))
    t("★★配線：計画は、集めた材料をそのまま控える★★",
      'out["_gathered"] = _copy_gathered(got)' in inspect.getsource(plan_one))
    # ── ★★すでに検索に載っている機種を育てても、sitemap で止まらない★★
    #   （2026-09-26・更新タスクの自己修正）
    #   2026-09-21（台帳#702）から検索に載った機種も育てるようにしたが、
    #   書く段が「載せるなら1行足す」しか無く、既にある行で例外になって
    #   ★書き込みが全部取り消されていた★（彼女、お借りします の天井が入らなかった）。
    #   ★本物の sitemap は触らない★（文字列だけで確かめる）。
    _sm_has = ("<urlset>\n" + _pub.sitemap_line("zzz_grow") + "\n"
               + _pub.sitemap_line("zzz_other") + "\n</urlset>\n")
    _sm_not = "<urlset>\n" + _pub.sitemap_line("zzz_other") + "\n</urlset>\n"
    try:
        _sa_keep = sitemap_after(_sm_has, "zzz_grow", True)
    except Exception as e:                           # noqa: BLE001
        _sa_keep = ("例外", repr(e))
    t("★★検索に載っている機種を載せたまま育てるとき、sitemap はそのまま・"
      "『1件増えた』は確かめない★★",
      _sa_keep == (_sm_has, False))
    _sm_multi = ("<urlset>\n  <url>\n    <loc>" + _pub.SITE_ORIGIN
                 + "/machines/zzz_grow/</loc>\n  </url>\n</urlset>\n")
    t("★★書き方の違う既存の行（複数行の <url>）でも、2行目を足さない★★",
      sitemap_after(_sm_multi, "zzz_grow", True) == (_sm_multi, False))
    _sa_add = sitemap_after(_sm_not, "zzz_grow", True)
    t("　まだ載っていない機種が載るときは、ちょうど1行足して『増えた』を確かめる",
      _sa_add[1] is True
      and _sa_add[0].count(_pub.sitemap_line("zzz_grow")) == 1
      and _pub.sitemap_line("zzz_other") in _sa_add[0])
    _sa_rm = sitemap_after(_sm_has, "zzz_grow", False)
    t("　載せないときは、その行だけ外す",
      _sa_rm[1] is False
      and _pub.sitemap_line("zzz_grow") not in _sa_rm[0]
      and _pub.sitemap_line("zzz_other") in _sa_rm[0])
    import inspect as _insp_sa
    _ap_src = _insp_sa.getsource(apply_one)
    t("★★配線★★ 書く段は sitemap_after を通し、載せたままのときは"
      "sitemap が変わっていないことを確かめる",
      "sitemap_after(sm, slug, indexable)" in _ap_src
      and 'check_sitemap_kept(sm.replace("\\r\\n", "\\n"))' in _ap_src
      and "add_to_sitemap(" not in _ap_src)
    t("★★型式が変わったら育てない★★",
      any("型式" in x for x in identity_same(
          {"regulatory_model_code": "A/1"}, {"regulatory_model_code": "B/2"})))
    t("★★登録済みの識別子が取れなくなったら育てない★★",
      any("取れなくなりました" in x for x in identity_same(
          {"manufacturer_id": "oizumi"}, {})))
    t("　同じなら通る",
      not identity_same({"manufacturer_id": "a", "announced_name": "L機"},
                        {"manufacturer_id": "a", "announced_name": "L機"}))
    # ★★本人性の段が上がるのは止めない・下がるのは止める★★（2026-10-29・ゴジラ対エヴァ2）
    t("★★本人性の段が上がっただけなら育成を止めない★★（確認が強くなっただけ）",
      not identity_same({"identity_tier": "CATALOG_BOUND"}, {"identity_tier": "CATALOG_CODE_MATCHED"}))
    t("　段が下がれば今までどおり止める",
      bool(identity_same({"identity_tier": "CATALOG_CODE_MATCHED"}, {"identity_tier": "CATALOG_BOUND"})))
    t("　知らない段への変化も止める",
      bool(identity_same({"identity_tier": "CATALOG_BOUND"}, {"identity_tier": "X"})))
    # ★★2AIが受け取った表記の変化だけは止めない★★（2026-10-29・牙狼のメーカー表記）
    _acc = frozenset({("manufacturer_id", "dmm:サンセイR&D", "dmm:SANSEI LAB")})
    t("★★2AIが受け取った表記の変化（前と後がそのまま一致）は止めない★★",
      not identity_same({"manufacturer_id": "dmm:サンセイR&D"}, {"manufacturer_id": "dmm:SANSEI LAB"}, _acc))
    t("　受け取ったのと違う変化は止める",
      bool(identity_same({"manufacturer_id": "dmm:サンセイR&D"}, {"manufacturer_id": "dmm:別社"}, _acc)))
    t("　表記の変化で止まったら2AIへの問いが出る",
      len(identity_change_questions("zzz", ["メーカーが変わっています（'a' → 'b'）"])) == 1
      and not identity_change_questions("zzz", ["型式名が変わっています（'a' → 'b'）"]))
    _idec = {"slug": "zzz_i", "field": "manufacturer_id", "before": "dmm:サンセイR&D",
             "after": "dmm:SANSEI LAB", "by": ["claude", "codex"], "why": "DMMの機種ページで型式・導入日が同じ（試験）"}
    t("★受け取る決定の形★＝URL・型式名は受け取らない／判断者の組／理由",
      identity_change_problems(_idec) == []
      and identity_change_problems(dict(_idec, field="official_product_url")) != []
      and identity_change_problems(dict(_idec, by=["claude"])) != []
      and identity_change_problems(dict(_idec, why="同じ")) != [])
    import tempfile as _tfi
    _ist = os.path.join(_tfi.mkdtemp(prefix="gid_"), "acc.json")
    with open(_ist, "w", encoding="utf-8") as _f:
        json.dump({"zzz_i": [dict(_idec, by=["claude"], after="dmm:別社"), {"field": "manufacturer_id"}, None,
                             {k: _idec[k] for k in ("field", "before", "after", "by", "why")}]}, _f)
    t("★★受け取った表記の変化は、DMMでの確かめ直しの前に当てる★★（Codex review 9fe1f3b5 の1）",
      apply_accepted_identity("L牙狼", "dmm:サンセイR&D", _acc) == ("L牙狼", "dmm:SANSEI LAB")
      and apply_accepted_identity("L牙狼", "dmm:別社", _acc) == ("L牙狼", "dmm:別社"))
    _acc2 = _acc | {("manufacturer_id", "dmm:SANSEI LAB", "dmm:サンセイR&D")}
    t("★★受け取りは1回だけ当てる・続けて当てない★★（A→B と B→A を受け取っていても戻り直さない・Codex review c299 の1）",
      apply_accepted_identity("L牙狼", "dmm:SANSEI LAB", _acc2) == ("L牙狼", "dmm:サンセイR&D")
      and apply_accepted_identity("L牙狼", "dmm:サンセイR&D", _acc2) == ("L牙狼", "dmm:SANSEI LAB"))
    t("　同じ前の値に後の値が2つあれば当てない（決められない）",
      apply_accepted_identity("L牙狼", "dmm:サンセイR&D",
                              _acc | {("manufacturer_id", "dmm:サンセイR&D", "dmm:三共")}) == ("L牙狼", "dmm:サンセイR&D"))
    _mq = maker_change_questions("zzz", "dmm:サンセイR&D", [
        "IDENTITY_FAILED メーカーが食い違います（期待: サンセイR&D / 機種ページ: SANSEI LAB）"])
    t("★★確かめ直しで「メーカーが食い違います」なら、前と後の値をそのまま書いた問いを出す★★",
      len(_mq) == 1 and "before=dmm:サンセイR&D" in _mq[0]["text"] and "after=dmm:SANSEI LAB" in _mq[0]["text"])
    _src_pl = open(__file__, encoding="utf-8").read()
    t("　（配線）育成の入口が、確かめ直しより前に受け取りを当てている",
      _src_pl.index("name, maker = apply_accepted_identity(name, maker, _id_ok)")
      < _src_pl.index("vo = verify(name, url, maker, _chk_release, require_recent=False)"))
    # ★★導入日の変化（延期など）も2AIが受け取れる★★（2026-11-10＝直す前は止まるだけで問いも出なかった）
    _dt_mod = __import__("datetime")
    _tf_rd = __import__("tempfile")
    _rdec = {"slug": "zzz", "field": "market_release_date", "before": "2026-11-16",
             "after": "2026-12-07", "by": ["claude", "codex"], "why": "DMMの機種ページで同じ機種の延期と確かめた"}
    t("★★導入日の変化を受け取る決定は通る★★（形は YYYY-MM か YYYY-MM-DD）",
      identity_change_problems(_rdec) == []
      and identity_change_problems(dict(_rdec, after="12月7日")) != [])
    t("★★受け取った導入日を、登録の導入日が一致するときだけ当てる★★",
      accepted_release("2026-11-16", {("market_release_date", "2026-11-16", "2026-12-07")}) == "2026-12-07"
      and accepted_release("2026-11-02", {("market_release_date", "2026-11-16", "2026-12-07")}) == "2026-11-02")
    t("　後の値が2つ以上に割れていたら当てない",
      accepted_release("2026-11-16", {("market_release_date", "2026-11-16", "2026-12-07"),
                                      ("market_release_date", "2026-11-16", "2026-12-14")}) == "2026-11-16")
    _rq = release_change_questions("zzz", "2026-11-16", [
        "IDENTITY_FAILED 登場年月が機種ページと違います（機種ページ=2026-12-07 / 渡された値=2026-11-16）"])
    t("★★確かめ直しで導入日が違って止まったら、前と後の値をそのまま書いた問いを出す★★",
      len(_rq) == 1 and "before=2026-11-16" in _rq[0]["text"] and "after=2026-12-07" in _rq[0]["text"])
    _rq2 = release_change_questions("zzz", "2026-11-16", ["登場年月が変わっています（2026-11-16 → 2026-11-30）／自動では直しません"])
    t("★★同じ月の中で日付が変わって止まったときも問いを出す★★",
      len(_rq2) == 1 and "after=2026-11-30" in _rq2[0]["text"])
    t("★受け取った導入日は identity_same が通す（受け取っていなければ止める）★",
      identity_same({"market_release_date": "2026-11-16"}, {"market_release_date": "2026-12-07"},
                    {("market_release_date", "2026-11-16", "2026-12-07")}) == []
      and identity_same({"market_release_date": "2026-11-16"}, {"market_release_date": "2026-12-07"}) != [])
    # ★★出典が変わらない日でも、導入日の変化があれば見送らない★★（2026-11-10・Codexの指摘＝DMMだけの延期を見逃した）
    _today_rd = _dt_mod.date(2026, 11, 10)
    _cur_rd = {"release_date": "2026-11-16"}
    t("★★導入前の機種で、DMMの導入日が登録と違えば見送らない★★",
      "DMMの導入日" in release_drift(_cur_rd, frozenset(), lambda c: "2026-12-07", _today_rd))
    t("　（対照）同じ導入日なら見送ってよい",
      release_drift(_cur_rd, frozenset(), lambda c: "2026-11-16", _today_rd) == "")
    _called = []
    t("　導入から30日を過ぎた機種はDMMを見に行かない（通信を増やさない）",
      release_drift({"release_date": "2026-01-05"}, frozenset(),
                    lambda c: _called.append(1) or "2026-12-07", _today_rd) == "" and not _called)
    t("★★2AIが受け取った導入日がまだ当たっていなければ見送らない★★",
      "受け取った" in release_drift(_cur_rd, {("market_release_date", "2026-11-16", "2026-12-07")},
                                  lambda c: "2026-11-16", _today_rd))
    t("★★（配線）書く直前の確かめ直しに、計画でDMMから確かめた導入日を渡す★★"
      "（Codexの指摘＝空で渡すと古い導入日で作り直し、延期だけの日は書けなかった）",
      '"release": _planned_release' in inspect.getsource(apply_one)
      and '_planned_release = str((machine or {}).get("release_date") or "")' in inspect.getsource(apply_one))
    t("　（配線）見送りの判定の前に導入日の変化を見ている",
      "release_drift(cur, identity_accepted(slug), release_probe)" in _src_pl.split("def selftest", 1)[0]
      and "and not confirmed_drift(slug) and not _rd" in _src_pl.split("def selftest", 1)[0])
    # ★★導入日は新しい受け取りで前の受け取りを差し替える★★（Codexの指摘＝2回の延期で当てられなくなった）
    _ist_r = os.path.join(_tf_rd.mkdtemp(prefix="gid_r_"), "gid.json")
    _rd_dir = os.path.dirname(_ist_r)
    for _af in ("2026-12-07", "2026-12-14"):
        _df = os.path.join(_rd_dir, "d.json")
        with open(_df, "w", encoding="utf-8") as _f:
            json.dump(dict(_rdec, after=_af), _f, ensure_ascii=False)
        accept_identity(_df, _ist_r)
    _acc_r = identity_accepted("zzz", _ist_r)
    t("★★2回目の延期の受け取りが、1回目を差し替える（後の値が1つに決まる）★★",
      _acc_r == frozenset({("market_release_date", "2026-11-16", "2026-12-14")})
      and accepted_release("2026-11-16", _acc_r) == "2026-12-14")
    t("　（配線）確かめ直しで止まったら、導入日の問いも出している",
      'out["questions"] += release_change_questions(slug, old_release, vo["problems"])' in _src_pl.split(
          "def selftest", 1)[0]
      and 'out["questions"] += release_change_questions(slug, old_release, out["problems"][-1:])' in _src_pl.split(
          "def selftest", 1)[0])
    t("　（配線）確かめ直しで止まったら、メーカー表記の問いを出している",
      'out["questions"] += maker_change_questions(slug, maker, vo["problems"])' in _src_pl.split(
          "def selftest", 1)[0])
    t("★控えは読むたびに確かめる★（判断者1人・欠けた控えは効かない）",
      identity_accepted("zzz_i", _ist) == frozenset({("manufacturer_id", "dmm:サンセイR&D", "dmm:SANSEI LAB")}))
    # 区分が AUTO_PENDING でなければ育てない
    #   ★2026-09-06★＝ここは実在の旧形式機種（hokuto）を呼んでいたが、
    #   ★戻り値をどの合否にも使っていなかった★（呼ぶだけの行）。
    #   区分で止まることは、上の架空の行（_st_grad）で1件として見ている。
    # ★★2026-08-13・台帳#346（見に行く間隔）★★
    import datetime as _dtm          # ★既存の試験が _dt を別用途で使っている★
    _T = _dtm.date(2026, 8, 13)

    def _rel(off):
        return (_T - _dtm.timedelta(days=off)).isoformat()

    # ★★2026-08-13・台帳#346（軽い様子見）★★
    def _probe_run(skip, known, now=None, drift=False, cv_drift=False):
        # ★出典を探す工程も差し替える★（試験で実サイトへ出ない）
        # ★★「ひな型のずれ」も渡せるようにする★★（2026-09-03・罠㉙）
        #   ★直す前は本物の記事の書き出しを読んでいた★ので、
        #   ひな型を変えた日に**この試験だけが赤くなった**
        #   （見ている守りが2つ混ざっていた＝罠㉚）。
        #   既定は「ずれ無し」＝出典の見送りだけを見る。
        _bk = globals()["_probe_state"]
        _bf = globals()["find_sources"]
        _bd = globals()["template_drift"]
        # ★★2AIの確定値が増えたかも渡せるようにする★★（2026-09-05）
        #   ★本物の控えを読ませない★（試験が機械の書類フォルダに依存しない）
        _bc = globals()["confirmed_fingerprint"]
        globals()["confirmed_fingerprint"] = lambda sl: "FP_IMA"
        _cvv = "FP_MUKASHI" if cv_drift else "FP_IMA"
        globals()["_probe_state"] = (
            lambda: ({_ST_SLUG: {"urls": known, "cv": _cvv,
                                 "rules": GROW_RULES_VERSION}}
                     if known else {}))
        globals()["find_sources"] = (
            lambda m: list(known if now is None else now))
        globals()["template_drift"] = (
            lambda m, d: (["書き出しの言い回しが、いまのひな型と違います"]
                          if drift else []))
        try:
            # ★架空の行で見る★（2026-09-06）＝実データの pw_10523 に
            #   貼り付いていたので、その機種が卒業した日に
            #   ★何も試さず緑になる試験★（unchanged is False 等）が出た。
            with _st_env():
                return plan_one(
                    _ST_SLUG,
                    probe=lambda u: {"skip": skip, "rows": []},
                    gather=lambda *a, **k: {"urls": [], "problems": [],
                                            "material": None},
                    verify=lambda *a, **k: {"problems": [],
                                            "release": "2026-01-01"})
        finally:
            globals()["_probe_state"] = _bk
            globals()["find_sources"] = _bf
            globals()["template_drift"] = _bd
            globals()["confirmed_fingerprint"] = _bc

    t("★★出典の顔ぶれが変わったら見送らない★★（2026-08-14・依頼185のP1）"
      "／別の名鑑に新しく記事が出ても永久に気づかない状態だった",
      _probe_run(True, ["https://x.test/a"],
                 now=["https://x.test/a", "https://x.test/b"])
      .get("unchanged") is False)
    _r = _probe_run(True, ["https://x.test/a"],
                    now=["https://x.test/a", "https://x.test/b"])
    t("★★顔ぶれが変わったこと自体では更新を止めない★★（2026-08-14・依頼190）"
      "／お知らせを problems に入れていたので、その文自身が止めていた",
      any("顔ぶれが変わりました" in n for n in _r.get("notes") or [])
      and not any("顔ぶれが変わりました" in p for p in _r["problems"]))
    t("　（対照）お知らせを problems に入れると必ず止まる"
      "＝新しい出典を見つけた日だけ書けず、翌日は見送りになる",
      bool([p for p in (_r["problems"] + ["顔ぶれが変わりました"])
            if "顔ぶれが変わりました" in p]))
    # ★自分の本文を読む試験は、探す文字列を割って書く★
    #   （そのまま書くと**この試験の文自身**が数に入って自己参照になる）
    _gsrc = io.open(os.path.abspath(__file__), encoding="utf-8").read()
    _c1, _c2 = "_pp.con", "firm("
    _d1, _d2 = "def _absor", "bed()"
    _e1, _e2 = "def confirm_and_", "remember("
    _f1, _f2 = "return confirm_and_", 'remember(got[\"probe_rows\"]'
    # ★★基準を進める場所は、いまも1か所だけ★★
    #   ★2026-09-06に置き場所を変えた★＝`main()` の中の入れ子だと
    #   外から試せず「呼ばれているか」を誰も確かめられなかった（罠③）。
    #   いちばん外の高さへ出したので、その関数を直接試せる。
    t("★★見たページの基準を進めるのは「書けた」「足すものが無い」だけ★★"
      "（2026-08-14・依頼190のP1）／以前は下見でも失敗でも進んでいた",
      _gsrc.count(_c1 + _c2) == 1
      and (_d1 + _d2) in _gsrc
      # ★唯一の呼び出しは、切り出した関数の中にある★
      and _gsrc.index(_c1 + _c2) > _gsrc.index(_e1 + _e2)
      and _gsrc.index(_c1 + _c2) < _gsrc.index("def last_checked(")
      # ★そこへ行けるのは `_absorbed()` を通ったときだけ★
      #   （★文字列は割って書く★＝そのまま書くと**この試験の文自身**が
      #     数に入って、呼び出しを消しても緑のままになる）
      and (_f1 + _f2) in _gsrc
      and _gsrc.index(_d1 + _d2) > _gsrc.index("remember_sources(a.slug"))
    t("　（対照）checked だけを条件にすると、下見でも基準が進む"
      "＝いまは a.apply を必ず見ている",
      "a.apply and got.get(\"checked\") and got.get(\"probe_rows\")" in _gsrc)
    t("　顔ぶれを数え直せなかったときも見送らない（fail-closed）",
      _probe_run(True, ["https://x.test/a"], now=[]).get("unchanged") is False)
    t("★★出典が1つも変わっていなければ、その日は見送る★★（台帳#346）",
      _probe_run(True, ["https://x.test/a"]).get("unchanged") is True)
    t("★★1つでも変わった・確かめられないなら、いつもどおり調べる★★"
      "（★確かめられなかったページを『変化なし』に数えない★）",
      _probe_run(False, ["https://x.test/a"]).get("unchanged") is False)
    # ── ★「やることがあるか」の判断を直接たたく★（2026-09-03）
    #   ★`plan_one` の中に埋めていたときは、どの試験も通らなかった★
    #   （そこへ届くには通信して記事を作るところまで行く必要がある）。
    _old_lead = {"lead": "試験機の機種情報ページです。"
                         "登場時期は2026年8月17日 導入。"}
    _m_g = {"slug": "zzz", "name": "試験機", "release_date": "2026-08-17"}
    _now_lead = {"lead": _ba.LEAD_TEMPLATE.format(
        name="試験機", release=_ba._fmt_release("2026-08-17"))}
    t("★★ひな型がずれていれば「育てるものがありません」で止めない★★"
      "（2026-09-03・Codexの指摘3）",
      growth_reasons(["育てるものがありません（確定した中身が増えていません）"],
                     _m_g, _old_lead) == [])
    t("　（対照）ずれが無ければ、いつもどおり止まる"
      "＝止めなくするのは『ずれ』のときだけ",
      growth_reasons(["育てるものがありません（確定した中身が増えていません）"],
                     _m_g, _now_lead)
      == ["育てるものがありません（確定した中身が増えていません）"])
    _nnv = ["育てるものがありません（確定した中身が増えていません）"]
    _dv_old = {"lead": _now_lead["lead"], "sections": [{"title": "基本スペック", "body": ["機械割は97.5%です。"]}],
               "updated": "2026-11-01"}
    _dv_new = {"lead": _now_lead["lead"], "sections": [{"title": "基本スペック", "body": ["機械割は98.0%です。"]}],
               "updated": "2026-11-10"}
    _dv_same = dict(_dv_old, updated="2026-11-10")
    t("★★確定値が変わり記事の中身も変わったなら、件数が増えなくても書く★★（値を差し替える訂正・代役の指摘）",
      growth_reasons(_nnv, _m_g, _dv_old, None, _dv_new, True) == [])
    t("　（対照）確定値が変わっていなければ、記事が違っても書く理由にしない",
      growth_reasons(_nnv, _m_g, _dv_old, None, _dv_new, False) == _nnv)
    t("　（対照）確定値が変わっても、記事が「最終更新」の日付しか違わなければ書かない",
      growth_reasons(_nnv, _m_g, _dv_old, None, _dv_same, True) == _nnv)
    t("　材料が増えていれば、ずれの有無に関わらず通す",
      growth_reasons([], _m_g, _old_lead) == []
      and growth_reasons([], _m_g, _now_lead) == [])
    t("★ずれを理由に、別の問題まで消さない★"
      "（消してよいのは『育てるものがありません』の判断だけ）",
      growth_reasons(["育てるものがありません（確定した中身が増えていません）"],
                     _m_g, _old_lead) == []
      # ★★探す文字列は割って書く★★（2026-09-06・Codexの指摘）
      #   ★直す前★＝そのまま書いていたので**この試験の文自身**が
      #   見つかり、本番の呼び出しを消しても緑のままだった。
      #   しかも本番はもう4つ目の引数（新しい機種の行）を渡しているのに、
      #   ★探していた文字列は3つ引数の古い形★で、どこにも無かった。
      and (lambda a, b: (a + b) in io.open(
          os.path.abspath(__file__), encoding="utf-8").read())(
              "growth_reasons(_nn, cur, ", "old_detail, machine, detail,\n"
              "                         confirmed_drift(slug, with_gone=False))"))
    # ── ★ひな型のずれを見つける関数そのものを試す★（2026-09-03・罠⑤）
    #   ★上の様子見の試験は、この関数を丸ごと差し替える★ので、
    #   中の判定を空にしても緑のままだった（壊し方の道具が見つけた）。
    #   ★材料はその場で作る★＝生きているデータに貼り付けない（罠㉙）。
    _m_day = {"slug": "zzz", "name": "試験機", "release_date": "2026-08-17"}
    _m_mon = {"slug": "zzz", "name": "試験機", "release_date": "2026-08"}
    _m_non = {"slug": "zzz", "name": "試験機"}
    _now_day = _ba.LEAD_TEMPLATE.format(name="試験機",
                                        release=_ba._fmt_release("2026-08-17"))
    _now_non = _ba.LEAD_NO_DATE.format(name="試験機")
    t("★★古い書き方の書き出しは「ずれ」と分かる★★（体言止め）",
      bool(template_drift(_m_day,
                          {"lead": "試験機の機種情報ページです。"
                                   "登場時期は2026年8月17日 導入。"})))
    t("　（対照）いまのひな型で作った書き出しは、ずれない"
      "＝2回目に何も動かない（罠㉘）",
      not template_drift(_m_day, {"lead": _now_day}))
    t("　月までしか分からない機種でも見る",
      bool(template_drift(_m_mon,
                          {"lead": "試験機の機種情報ページです。"
                                   "登場時期は2026年8月頃。"}))
      and not template_drift(
          _m_mon,
          {"lead": _ba.LEAD_TEMPLATE.format(
              name="試験機", release=_ba._fmt_release("2026-08"))}))
    t("　登場時期が無い機種は、日付の無いひな型で見る",
      bool(template_drift(_m_non, {"lead": "試験機のページです。"}))
      and not template_drift(_m_non, {"lead": _now_non}))
    t("★機種名が違っても「ずれ」にしない★"
      "（2AIが機種名を確定すると別名になるため・名前より後ろだけを見る）",
      not template_drift(
          _m_day,
          {"lead": _ba.LEAD_TEMPLATE.format(
              name="ぜんぜん違う名前", release=_ba._fmt_release("2026-08-17"))}))
    t("　記事が無い・書き出しが空のときは、ずれと言わない",
      not template_drift(_m_day, {}) and not template_drift(_m_day, None)
      and not template_drift(_m_day, {"lead": ""}))
    t("　登場時期が食い違えば、ずれと分かる"
      "（ひな型の日付が本文に入るため）",
      bool(template_drift({"slug": "zzz", "name": "試験機",
                           "release_date": "2026-09-01"},
                          {"lead": _now_day})))
    t("★★ひな型がずれていたら見送らない★★（2026-09-03・Codexの指摘3）"
      "／ずれを数えないと、ひな型を直した日に既存の記事が永久に古いまま残る",
      _probe_run(True, ["https://x.test/a"], drift=True)
      .get("unchanged") is not True)
    t("　（対照）同じ材料でも、ずれが無ければ見送る"
      "＝止めているのは『ずれ』であって、他の検査ではない",
      _probe_run(True, ["https://x.test/a"], drift=False)
      .get("unchanged") is True)
    t("　前回の出典を控えていなければ、様子見せずに調べる",
      _probe_run(True, []).get("unchanged") is False)
    t("★★見送るときは材料を作らない★★"
      "（『変わっていないから前の材料を使い回す』をしないため）",
      _probe_run(True, ["https://x.test/a"]).get("machine") is None)
    t("★★カレンダーに無い日付で落ちない★★（依頼181のP1）"
      "／以前は候補を並べる処理ごと止まっていた",
      all(is_new_machine(_b, _T) is False and interval_days(_b, _T) == 7
          for _b in ("2026-02-30", "2026-13-01", "2026-11-31", "へんな値", "")))
    t("★★壊れた控えは「未確認」として必ず見に行く★★（依頼181のP1）",
      all(due("x", "2026-08-01", _T, {"x": _b}) is True
          for _b in ("2026-02-30", "こわれた", "")))
    t("★★見に行った日の控えは共有の state.json と別ファイル★★"
      "（依頼181のP0・一時的に読めないだけで他タスクの履歴を消さない）",
      "state.json" not in STATE_PATH and STATE_PATH.endswith("grow_check.json"))
    t("★★控えが読めないときは書かない★★（消してしまわないため）",
      (lambda: (lambda tmp: (
          io.open(tmp, "w", encoding="utf-8").write("{こわれたJSON"),
          globals().__setitem__("STATE_PATH", tmp),
          mark_checked("x", _T) is False
          and io.open(tmp, encoding="utf-8").read() == "{こわれたJSON",
      )[-1])(__import__("tempfile").mktemp(suffix=".json")))())
    t("★★新台期間は導入日当日から30日目まで★★（2026-08-13・運営者の方針）"
      "／31日目からは更新タスクの通常ローテへ回す",
      [is_new_machine(_rel(o), _T) for o in (-1, 0, 30, 31)]
      == [False, True, True, False])
    t("★★月までしか分からない機種は、月末＋30日まで新台期間★★"
      "（月初を仮の導入日にすると最大30日早く終わる）",
      is_new_machine("2026-07", _dtm.date(2026, 7, 1)) is True
      and is_new_machine("2026-07", _dtm.date(2026, 8, 30)) is True
      and is_new_machine("2026-07", _dtm.date(2026, 8, 31)) is False)
    t("　12月の機種でも月末を正しく出せる（年をまたぐ計算）",
      is_new_machine("2026-12", _dtm.date(2026, 12, 31)) is True
      and is_new_machine("2026-12", _dtm.date(2027, 1, 30)) is True
      and is_new_machine("2026-12", _dtm.date(2027, 1, 31)) is False)
    t("★★導入前と、読めない導入日は新台期間に入れない★★"
      "（導入前は公開と育成の担当／読めない値を新台と推測しない）",
      is_new_machine("2026-11", _T) is False
      and is_new_machine("", _T) is False
      and is_new_machine("へんな値", _T) is False)
    t("★★日が判明したら、その日からの数え方に切り替わる★★"
      "（控えを持たず毎回 release_date から出すため、訂正にも追従する）",
      is_new_machine("2026-07", _dtm.date(2026, 8, 15)) is True
      and is_new_machine("2026-07-01", _dtm.date(2026, 8, 15)) is False)
    t("★★境界値ちょうどで間隔が変わる★★（導入日当日は「導入後0日」＝毎日）",
      [interval_days(_rel(o), _T) for o in
       (-31, -30, -8, -7, -1, 0, 30, 31, 60, 61)]
      == [7, 3, 3, 1, 1, 1, 1, 3, 3, 7])
    t("★★月までしか分からない導入日は、日を補わず専用の間隔で見る★★"
      "（月初を仮の日にすると最大30日早く「導入後」になる）",
      interval_days("2026-09", _T) == 3
      and interval_days("2026-11", _T) == 3)
    t("　読めない導入日は既定の間隔",
      interval_days("", _T) == 7 and interval_days("へんな値", _T) == 7)
    t("★★前に見た日が分からなければ必ず見る★★（記録が消えても止まらない）",
      due("x", _rel(200), _T, {}) is True
      and due("x", _rel(200), _T, {"x": "こわれた日付"}) is True)
    t("　間隔ぶん経つまでは見ない／経ったら見る",
      due("x", _rel(200), _T, {"x": (_T - _dtm.timedelta(days=6)).isoformat()})
      is False
      and due("x", _rel(200), _T, {"x": (_T - _dtm.timedelta(days=7)).isoformat()})
      is True)
    t("★★設定が壊れていたら丸ごと捨てて既定値で続ける★★"
      "（全機種の確認が止まらないように）",
      all(freq_problems(_b) for _b in (
          None, {}, {"schema_version": 2},
          {"schema_version": 1, "default_interval_days": 7,
           "month_interval_days": 3, "ranges": []},
          {"schema_version": 1, "default_interval_days": 7,
           "month_interval_days": 3,
           "ranges": [{"from_days": 1, "to_days": 5, "interval_days": 1}]},
      )))
    t("　いま置いてある設定は壊れていない",
      not freq_problems(load_freq()))
    t("★★範囲の重なり・隙間・上限違反を見つける★★",
      any("重なって" in x for x in freq_problems(
          {"schema_version": 1, "default_interval_days": 7,
           "month_interval_days": 3,
           "ranges": [{"from_days": -36500, "to_days": 10, "interval_days": 1},
                      {"from_days": 5, "to_days": 36500, "interval_days": 7}]}))
      and any("隙間" in x for x in freq_problems(
          {"schema_version": 1, "default_interval_days": 7,
           "month_interval_days": 3,
           "ranges": [{"from_days": -36500, "to_days": 0, "interval_days": 1},
                      {"from_days": 5, "to_days": 36500, "interval_days": 7}]}))
      and any("interval_days" in x for x in freq_problems(
          {"schema_version": 1, "default_interval_days": 7,
           "month_interval_days": 3,
           "ranges": [{"from_days": -36500, "to_days": 36500,
                       "interval_days": 99}]})))
    # ★2026-09-06★＝ここは実在の旧形式機種（hokuto）の結果を見ていたが、
    #   実データに貼り付かないよう、架空の旧形式の行（_st_grad）に替えた。
    t("★★既存機種（判定書なし）は育てる対象にしない★★",
      any("育てる対象ではありません" in p for p in _st_out["problems"]))
    t("　知らないslugは対象にしない",
      any("一覧にありません" in p for p in plan_one("no_such_slug")["problems"]))
    # ★本番の台帳ではなく、使い捨ての台帳へ書いたことを確かめる★
    # ★その環境に本番の置き場が無くても落ちないこと★（2026-08-13）
    #   CIはLinuxなので C:/Users/... は存在しない。
    #   samefile() は存在しないパスに例外を投げるため、
    #   **自己テストがそこで落ちてCIが赤になっていた**。
    def _not_the_real_ledger() -> bool:
        if _oq.STORE == _keep_ledger:
            return False
        try:
            # 実在する時だけ「同じ場所ではない」ことも確かめる
            if _keep_ledger.exists() and _oq.STORE.exists():
                return not _keep_ledger.samefile(_oq.STORE)
        except OSError:
            pass                       # 触れない置き場なら、違う場所とみなす
        return True

    t("★★自己テストは本番の控えに書かない★★（実際にごみが3件入ったので固定する）",
      _not_the_real_ledger())
    _oq.STORE = _keep_ledger
    # ★差し替えた出典探しを必ず戻す★（試験のあとに本番が空を返さないように）
    globals()["find_sources"] = _keep_find
    import shutil
    globals()["STATE_PATH"] = _keep_state_path
    shutil.rmtree(_tmp_dir, ignore_errors=True)
    # ★断り書きだけ消す更新は止める★（2026-08-12・依頼161）
    #   無条件に比較の対象外にすると、材料が増えていないのに
    #   「ほかにも天井があるかも」の断りだけ消える更新を誰も止められない。
    _note = _ba.CEILING_PARTIAL_NOTE
    _was = _ceil_box(["**天井**：800G", _note])
    _sneak = _ceil_box(["**天井**：800G"])                     # 増えていない
    _grown = _ceil_box(["**天井**：800G", "**AT間天井**：1200G"])  # 増えた
    t("★★断り書きだけ消す更新は止める★★（網羅性は未確認のまま）",
      bool(text_kept(_was, _sneak)))
    t("★★天井が実際に増えたときは断り書きが消えてよい★★",
      not text_kept(_was, _grown))
    # ★一覧は同じまま「これで全部」と確認できた更新も通す★（依頼162のP1）
    _same = _ceil_box(["**天井**：800G"])
    _same_ok = dict(_same, ceilings_complete=True)
    _same_str = dict(_same, ceilings_complete="true")
    t("★★一覧が同じでも「これで全部」なら断り書きを消せる★★",
      not text_kept(_was, _same_ok))
    t("　文字列の \"true\" では消せない", bool(text_kept(_was, _same_str)))
    #   ★対照実験★＝昔の姿（断り書きを最初から数えない）では素通りする
    t("　（対照）断り書きを数えないと、消すだけの更新が通る",
      not text_kept(_ceil_box(["**天井**：800G"]), _sneak))

    # ★★移行した機種を育てても、確かめ済みの控えが消えないこと★★
    #   （2026-08-16・依頼213の指摘2／台帳#376）
    #   規約でP-WORLDと一撃を出典から外したので、当時2つの出典で確かめた
    #   型式名が、いま集め直すと1つ以下しか出てこない機種がある。
    #   ★実データ（移行した7機種）で確かめる★＝作り話の値では意味がない。
    import safe_json as _sj2
    _raw = _sj2.read_json(_ba.MACHINES, expect=(dict, list))
    _ms = _raw["machines"] if isinstance(_raw, dict) else _raw
    _moved = [m for m in _ms
              if "p-town" in str((m.get("identity") or {}).get(
                  "official_product_url") or "")]

    def _regrow(m):
        """育てたときと同じ道で identity を作り直す（材料は空＝出典が読めない晩）"""
        i = m.get("identity") or {}
        made = _ba.build_machine(
            m["slug"], m["name"], i.get("manufacturer_id", ""),
            i["official_product_url"], i.get("market_release_date", ""), {},
            identity_binding=i.get("identity_binding", ""),
            identity_evidence_ref=i.get("identity_evidence_ref", ""))
        ni = made.get("identity") or {}
        return i, ni, _carry_identity(i, ni)

    _lost = []
    for _m in _moved:
        _old, _new, _ng = _regrow(_m)
        if _ng or identity_same(_old, _new):
            _lost.append(_m["slug"])
    t("★★移行した機種を育てても、確かめ済みの控えが消えない★★"
      f"（実データ{len(_moved)}機種・型式名／移行前の記録／観測値）",
      len(_moved) >= 7 and not _lost)
    # ★対照実験★＝持ち越さない昔の姿では、実際に落ちることを見せる
    _would = []
    for _m in _moved:
        _i = _m.get("identity") or {}
        _made = _ba.build_machine(
            _m["slug"], _m["name"], _i.get("manufacturer_id", ""),
            _i["official_product_url"], _i.get("market_release_date", ""), {},
            identity_binding=_i.get("identity_binding", ""),
            identity_evidence_ref=_i.get("identity_evidence_ref", ""))
        if identity_same(_i, _made.get("identity") or {}):
            _would.append(_m["slug"])
    t("　（対照）持ち越さない昔の姿では、実際に型式名が落ちて育てられない",
      len(_would) >= 5)
    # ★★別の型式名が出てきたら、持ち越しではなく止める★★
    _o = {"regulatory_model_code": "L見える子ちゃんSC",
          "_model_code_sources": ["p-town.dmm.com", "p-world.co.jp"]}
    _n = {"regulatory_model_code": "L別機種XX"}
    t("★★いま集めた材料が別の型式名なら止める★★"
      "（URLが別機種に使い回された形をここで捕まえる）",
      bool(_carry_identity(dict(_o), _n))
      and _n["regulatory_model_code"] == "L別機種XX")
    _n2 = {}
    t("　材料が黙っているときだけ持ち越す（出典が読めなくなった晩）",
      not _carry_identity(dict(_o), _n2)
      and _n2["regulatory_model_code"] == "L見える子ちゃんSC"
      and _n2["_model_code_sources"] == _o["_model_code_sources"])

    # ★★2AIが決めた狙い目の線は、育てても消えない★★（2026-09-26・台帳#716）
    #   ★直す前★＝`build_machine` は機種行を材料から作り直すので、
    #   `checker_verdict` が書いた線は材料に無く、育てるたびに消えていた
    #   （実測＝彼女、お借りします。いまは sitemap の不具合のせいで
    #     書き込みまで届いていなかったので、表に出ていなかっただけ）。
    _old_ck = {"slug": "zzz_ck", "checker": {
        "unit": "G", "coinRate": 32.0,
        "modes": [{"key": "normal", "label": "通常"},
                  {"key": "big", "label": "BIG後"}],
        "normal": {"ceiling": 1000, "good": 700, "caution": 700,
                   "excellent": 770, "target": 700},
        "big": {"ceiling": 800, "good": 360, "target": 360}}}
    # 材料から作り直した姿＝線は1つも無い（機械には作れない）
    _new_ck = {"slug": "zzz_ck", "checker": {
        "unit": "G", "coinRate": 32.0,
        "modes": [{"key": "normal", "label": "通常"}],
        "normal": {"ceiling": 1000}}}
    _ng_ck = carry_checker(_old_ck, _new_ck)
    _n_conf = (_new_ck.get("checker") or {}).get("normal") or {}
    _b_conf = (_new_ck.get("checker") or {}).get("big") or {}
    t("★★育てても、2AIが決めた狙い目の線が残る★★"
      "（★直す前は材料から作り直して消えていた★）",
      not _ng_ck and _n_conf.get("good") == 700
      and _n_conf.get("caution") == 700 and _n_conf.get("excellent") == 770
      and _n_conf.get("target") == 700)
    t("★★2AIが足した欄ごと持ち越す★★（材料からは作れない欄）",
      _b_conf.get("good") == 360 and _b_conf.get("ceiling") == 800
      and [m.get("key") for m in (_new_ck["checker"].get("modes") or [])]
      == ["normal", "big"])
    t("　材料が天井を作れたときは、その値のまま（50枚あたりG数も材料から）",
      _n_conf.get("ceiling") == 1000
      and (_new_ck.get("checker") or {}).get("coinRate") == 32.0)
    # ★★天井が2つ以上ある機種では、材料は天井を決められない★★
    #   （実測＝彼女、お借りします。空のまま残ると読者の道具に天井が出ない）
    _noceil = {"slug": "zzz_ck", "checker": {
        "unit": "G", "modes": [{"key": "normal", "label": "通常"}],
        "normal": {}}}
    carry_checker(_old_ck, _noceil)
    _nc = (_noceil.get("checker") or {}).get("normal") or {}
    t("★★材料が天井を決められない機種では、2AIが決めた天井で埋める★★",
      _nc.get("ceiling") == 1000 and _nc.get("good") == 700)
    # ★★材料の天井が別の値でも、2AIが決めたその欄の天井を使う★★
    #   （2026-09-26・Codexの指摘）＝材料の天井は「どの欄のものか」を持たない。
    #   ★直す前★＝BIG後（2AI：1000）の欄に、材料の800（REG後の値）が入り、
    #   線700は800以下なので完成形の検査も素通りした。
    _other = {"slug": "zzz_ck", "checker": {
        "unit": "G", "modes": [{"key": "normal", "label": "通常"}],
        "normal": {"ceiling": 800}}}
    _ask = []
    carry_checker(_old_ck, _other, _ask)
    _oc = (_other.get("checker") or {}).get("normal") or {}
    t("★★材料の天井が2AIの値と違っても、別の欄の天井を入れない★★"
      "（★線700は800以下なので、完成形の検査では気づけない★）",
      _oc.get("ceiling") == 1000)
    t("★★食い違ったら2AIへ問いを出す★★（どちらが正しいかは機械に決められない）",
      len(_ask) == 1 and _ask[0].get("kind") == "grow_checker"
      and "1000" in _ask[0]["text"] and "800" in _ask[0]["text"])
    # ★★問いには「出口」を書く★★（2026-09-26・Codexの2回目の指摘）＝
    #   欄の天井だけ直しても材料は変わらないので、★翌朝また同じことを聞く★。
    #   材料をそろえる道（checker_ceiling の記録）も必ず案内する。
    t("★★問い文に、材料の側をそろえる道も書いてある★★"
      "（★書かないと、答えても翌朝また同じ問いが出る★）",
      "checker_ceiling" in _ask[0]["text"]
      and "checker_verdict" in _ask[0]["text"])
    _same_ask = []
    carry_checker(_old_ck, {"slug": "zzz_ck", "checker": {
        "unit": "G", "modes": [{"key": "normal", "label": "通常"}],
        "normal": {"ceiling": 1000}}}, _same_ask)
    t("　同じ天井なら問いは出さない（毎朝おなじことを聞かない）", not _same_ask)
    # ★読者に出る目安（target）も天井を超えていないか見る★
    _bad_t = {"slug": "zzz_ck", "checker": {
        "unit": "G", "modes": [{"key": "normal", "label": "通常"}],
        "normal": {"ceiling": 600}}}
    t("★★目安（target）が天井を超えたら、書かずに2AIへ回す★★",
      any("target" in x for x in carry_checker(
          {"slug": "zzz_ck", "checker": {
              "unit": "G", "modes": [{"key": "normal", "label": "通常"}],
              "normal": {"target": 900, "good": 500}}}, _bad_t)))
    _lab = {"slug": "zzz_ck", "checker": {
        "unit": "G", "modes": [{"key": "normal", "label": "通常"}],
        "normal": {"ceiling": 1000}}}
    carry_checker({"slug": "zzz_ck", "checker": {
        "unit": "G", "modes": [{"key": "normal", "label": "BIG後"}],
        "normal": {"ceiling": 1000, "good": 700}}}, _lab)
    t("　2AIが付けた欄の呼び名（BIG後）が、材料の「通常」で消えない",
      [m.get("label") for m in (_lab["checker"].get("modes") or [])] == ["BIG後"])
    # ★材料から checker を作れなかった晩でも、線を捨てない★
    _new_none = {"slug": "zzz_ck"}
    carry_checker(_old_ck, _new_none)
    t("★★材料から早見表を作れなかった晩でも、線は捨てない★★",
      (((_new_none.get("checker") or {}).get("normal") or {}).get("good")
       == 700)
      and ((_new_none.get("checker") or {}).get("big") or {}).get("ceiling")
      == 800)
    # ★2AIが天井を決めていない欄で、線が材料の天井より深ければ書かない★
    #   （2AIが天井も決めている欄では、その天井が勝つので下の別の試験で見る）
    _shallow = {"slug": "zzz_ck", "checker": {
        "unit": "G", "modes": [{"key": "normal", "label": "通常"}],
        "normal": {"ceiling": 600}}}
    t("★★材料の天井より深い線になったら、書かずに2AIへ回す★★"
      "（どちらが正しいかは機械には決められない）",
      any("2AI" in x for x in carry_checker(
          {"slug": "zzz_ck", "checker": {
              "unit": "G", "modes": [{"key": "normal", "label": "通常"}],
              "normal": {"good": 700}}}, _shallow)))
    # ★旧形式（線がもとから無い機種）では何もしない★
    _plain = {"slug": "zzz_ck", "checker": {"unit": "G", "modes": [], }}
    t("　線がもとから無ければ何もしない",
      not carry_checker({"slug": "zzz_ck", "checker": {
          "unit": "G", "modes": [{"key": "normal", "label": "通常"}],
          "normal": {"ceiling": 900}}}, _plain)
      and "normal" not in _plain["checker"])
    # ★★育てる本体が、この持ち越しを通っている★★（罠③＝呼び忘れを止める綱）
    import ast as _ast_ck
    import inspect as _ins_ck
    _calls_ck = [n for n in _ast_ck.walk(_ast_ck.parse(_ins_ck.getsource(plan_one)))
                 if isinstance(n, _ast_ck.Call)
                 and getattr(n.func, "id", "") == "carry_checker"]
    t("★★育てる本体が carry_checker を呼んでいる★★"
      "（呼び忘れると、2AIの線が毎朝静かに消える）", len(_calls_ck) == 1)

    # ★★回数の記録は、どの終わり方でもちょうど1回★★（2026-08-16・依頼223）
    #   包み（main）を消したり、finally を外したりする退行を捕まえる。
    #   ★本物のログにも通信にも触らない★＝中身とログを偽物へ差し替える。
    _keep_log = globals()["_log"]
    _keep_inner = globals()["_main"]
    _keep_argv = list(sys.argv)
    _lines = []
    try:
        globals()["_log"] = lambda m: _lines.append(str(m))

        def _count(argv, inner):
            _lines.clear()
            sys.argv = ["x"] + list(argv)
            globals()["_main"] = inner
            try:
                main()
            except Exception:                    # noqa: BLE001
                pass
            return len([x for x in _lines if "取りに行った回数" in x])

        _ok_n = _count([], lambda: 0)
        _ret_n = _count([], lambda: 3)

        class _Boom(Exception):
            pass

        _raised = {"got": None}

        def _boom():
            raise _Boom("わざと")

        _lines.clear()
        sys.argv = ["x"]
        globals()["_main"] = _boom
        try:
            main()
        except _Boom as e:
            _raised["got"] = str(e)
        _exc_n = len([x for x in _lines if "取りに行った回数" in x])
        _self_n = _count(["--selftest"], lambda: 0)
        t("★★回数の記録は、どの終わり方でもちょうど1回★★"
          "（正常・途中で返る・例外）",
          _ok_n == 1 and _ret_n == 1 and _exc_n == 1)
        t("★★例外はそのまま外へ出す★★（記録のために握りつぶさない）",
          _raised["got"] == "わざと")
        t("★★自己試験では本番の記録を書かない★★",
          _self_n == 0)
        # ★はじめに持ち分を0へ戻してから数える★（依頼223）
        #   戻さないと、前の実行のぶんが混ざって実数が分からない。
        import new_machine_watch as _nwt
        _nwt.FETCH_BUDGET["used"] = 99
        _count([], lambda: 0)
        t("★★実行のはじめに、取りに行った回数を0へ戻す★★"
          "（前の実行のぶんが混ざらない）",
          _nwt.FETCH_BUDGET["used"] == 0)

        # --- ★「月だけ」→「日まで」は食い違いにしない★（台帳#383・#441）
        # ★★本物の関数を通す★★（2026-08-21）
        #   直す前は、本体の式を試験のなかに**書き写して**いた。
        #   ＝本体を直しても試験は写しのままなので、
        #   ★同じ規則がもう1か所（identity_same）に要ることに気づけなかった★。
        #   実際、identity の不変検査は月→日の細分化で止め続けていて、
        #   garei_zero_re が育てられないままだった（実データで再現）。
        def _rel(old, new):
            return not release_refined(old, new)

        t("★★月だけ→日まで は止めない★★（DMM移行で全機種が止まっていた形）",
          _rel("2026-08", "2026-08-17") is False)
        t("　別の月なら、いままでどおり止める", _rel("2026-08", "2026-09-01"))
        t("　別の年なら止める", _rel("2026-08", "2027-08-17"))
        t("★日付が短くなる方向は止める★", _rel("2026-08-17", "2026-08"))
        t("　月の形でなければ止める（2026 のような粗い値）",
          _rel("2026", "2026-08"))
        t("　同じ値は「細分化」ではない", _rel("2026-08", "2026-08"))
        # --- ★★まだ導入されていない機種では台帳へ積まない★★
        #   （2026-08-21・台帳#452）
        #   ★導入前は名鑑が「調査中・準備中」なので、載ったり載らなかったりする★
        #   ＝人が見に行っても「まだ載っていない」としか分からない。
        #   実測（2026-08-21）＝新台10機種のうち8機種が導入前だった。

        def _not_yet(rel, today="2026-08-21"):
            rel = str(rel or "")
            if len(rel) == 10 and rel > today:
                return True
            if len(rel) == 7 and rel > today[:7]:
                return True
            return False

        t("★★導入前（来月・再来月）は台帳へ積まない★★",
          _not_yet("2026-09-07") and _not_yet("2026-10"))
        t("　今月・過ぎたものは積む", not _not_yet("2026-08")
          and not _not_yet("2026-08-03") and not _not_yet("2026-07"))
        t("　当日は積む（もう導入されている）", not _not_yet("2026-08-21"))
        # ── 2026-08-27・Codexのレビュー（指摘13）────────────────
        #   ★判定書が壊れている機種を黙って外さない★
        # ★本物の判定書を作らせる★（手書きだと形が合わず、
        #   ★壊れていない側まで壊れて見えて、対照にならない★）
        _ok_pd = _pdz.decide({"adopted": {}})
        _bad_rows = [{"slug": "zzz_broken", "publication_policy": None},
                     {"slug": "zzz_ok",
                      "publication_policy": _ok_pd["schema_version"],
                      "page_decision": _ok_pd}]
        _got_broken = []
        _tg = targets(_bad_rows, broken=_got_broken)
        t("★★判定書が壊れている機種は、黙って外さず名指しする★★"
          "／★直す前は永久に候補から消え、全体は成功に見えた★",
          _got_broken and "zzz_broken" in _got_broken[0])
        t("　壊れていない機種は今までどおり候補になる", _tg == ["zzz_ok"])
        # ★★見送った項目・2AIの新しい答えがある機種は、間隔を待たずに先頭で見る★★（2026-11-25・運営者）
        _keep_cd = globals()["confirmed_drift"]

        def _fake_cd(s, with_gone=True):
            if s == "zzz_pb":
                raise OSError("読めない")
            return s == "zzz_pc"
        _pr_rows = [dict(_bad_rows[1], slug=_s, release_date="2026-01-05")
                    for _s in ("zzz_pa", "zzz_pb", "zzz_pc", "zzz_pd")]
        _pr_day = __import__("datetime").date(2026, 11, 25)
        _pr_seen = {"zzz_pa": "2026-11-24", "zzz_pb": "2026-11-24",
                    "zzz_pc": "2026-11-24", "zzz_pd": "2026-11-10"}
        try:
            globals()["confirmed_drift"] = _fake_cd
            _tg_pr = targets(_pr_rows, _pr_day, _pr_seen)
            _tg_pr2 = targets(_pr_rows, _pr_day, _pr_seen, tried={"zzz_pb": "2026-11-24"})
        finally:
            globals()["confirmed_drift"] = _keep_cd
        t("★★前回見送った・答えが来た機種（確定値の変化）は、間隔の途中でも先頭に出る★★"
          "／読めない機種も先に見る側へ倒す／変化なしで間隔の途中の機種は今までどおり待つ",
          _tg_pr == ["zzz_pb", "zzz_pc", "zzz_pd"])
        t("★★先に見る組の中は、最後に試した日の古い順（まだ試していない機種が先）★★"
          "（Codexの指摘＝詰まった機種が毎朝先頭を占めない）",
          _tg_pr2 == ["zzz_pc", "zzz_pb", "zzz_pd"])
        _keep_sp_tr = globals()["STATE_PATH"]
        _tmp_tr = __import__("tempfile").mkdtemp()
        try:
            globals()["STATE_PATH"] = os.path.join(_tmp_tr, "grow_check.json")
            _w_tr = mark_tried("zzz_pc", _pr_day)
            _r_tr = last_tried()
        finally:
            globals()["STATE_PATH"] = _keep_sp_tr
            __import__("shutil").rmtree(_tmp_tr, ignore_errors=True)
        t("★試した日を控えて読み戻せる★（mark_tried → last_tried）",
          _w_tr is True and _r_tr == {"zzz_pc": "2026-11-25"})
        import inspect as _ins_tr
        _src_main_tr = _ins_tr.getsource(main.__wrapped__)   # ★ここでは _main が差し替え中★（本物を見る）
        _mc_lines = [i for i, ln in enumerate(_src_main_tr.splitlines()) if "mark_checked(a.slug" in ln]
        _lines_main_tr = _src_main_tr.splitlines()
        t("★★本体は対象を全部の名前で出す（先頭10件で切らない）・試した日を渡す・下見でも試した日を控える★★"
          "（Codexの指摘＝手順書は出た対象を順に処理する）",
          '" ".join(tg))' in _src_main_tr and "tried=last_tried()" in _src_main_tr
          and "mark_tried(a.slug" in _src_main_tr)
        t("★★見送った項目がある回は、見た日（mark_checked）を進めない★★（Codexの指摘4＝印が書けなくても7日待ちに戻らない）",
          len(_mc_lines) == 2 and all("cv_gone" in _lines_main_tr[i] or "cv_gone" in _lines_main_tr[i - 1]
                                       for i in _mc_lines))

        # ── 2026-08-27・行き詰まったら人ではなく2AIへ回す ────────
        #   ★運営者の指示★「2AIで結論出して。人に頼らないで。
        #     本当にどうしてもの場合だけメールで報告」
        import tempfile as _tf_s
        _keep_sp = globals()["STATE_PATH"]
        _dir_s = _tf_s.mkdtemp()
        try:
            globals()["STATE_PATH"] = os.path.join(_dir_s, "s.json")
            # ★★まだ載っていない機種には、決められないことを必ず聞く★★
            #   （2026-09-05。★これが無かったので、型が UNKNOWN のまま
            #     作られた機種は二度と聞かれず、永久に検索へ載らなかった★
            #     ＝実測14機種のうち7機種がこれ）
            _q_no = pending_questions({"page_decision": {"indexable": False}},
                                      {"adopted": {}}, "zzz_q")
            t("★★検索に載っていない機種には、決められないことを聞く★★"
              "（型が決まらないと永久に載らない）",
              len(_q_no) >= 1
              and any("型" in x["text"] for x in _q_no)
              and all(x.get("kind") == "grow_pending" for x in _q_no))
            # ★★載っている機種でも空いている欄は聞く★★（2026-11-10）＝止めるのは「載せるための問い」だけ
            _q_idx = pending_questions({"page_decision": {"indexable": True}},
                                       {"adopted": {}}, "zzz_q")
            t("　もう載っている機種には「検索に載せるための問い」（足りないもの・判定書の欄）は出さない",
              not any("まだ検索に載っていません" in x["text"] for x in _q_idx)
              and not any(x.get("field") for x in _q_idx))
            t("★★もう載っている機種でも、天井などの問い（checker_questions）は出す★★"
              "（直す前は載った瞬間に聞かれなくなり、天井が空のまま導入日を迎えた）",
              any("天井があるか" in x["text"] for x in _q_idx))
            _P = _ba.PENDING_TEXT
            _det_gap = {"sections": [{"title": "天井・恩恵", "body": [_P]},
                                     {"title": "当サイトの狙い目", "body": [_P]},
                                     {"title": "ゲーム性", "body": ["中身"]},
                                     {"title": "狙い目の根拠", "body": [_P]}]}
            _q_gap = indexed_gap_questions("zzz_q", urls=["https://example.invalid/a"],
                                           detail=_det_gap)
            t("★★載っている機種に「未確認」の欄があれば、欄の名前と読む先を渡す★★",
              len(_q_gap) == 1 and _q_gap[0]["boxes"] == ["天井・恩恵"]
              and "https://example.invalid/a" in _q_gap[0]["text"])
            t("　「狙い目の根拠」など記事の事実から書く欄と「当サイトの狙い目」（線から作る）は、ここでは聞かない",
              all("狙い目の根拠" not in x["text"] and "当サイトの狙い目" not in x["text"] for x in _q_gap))
            t("　空いている欄が無ければ聞かない",
              indexed_gap_questions("zzz_q", detail={"sections": [
                  {"title": "天井・恩恵", "body": ["中身"]}]}) == [])
            _q_cell = indexed_gap_questions("zzz_q", detail={"sections": [
                {"title": "確認できたCZ", "type": "table", "tables": [
                    {"headers": ["名前", "突入率"], "rows": [["CZ-A", "1/200"], ["CZ-B", "確認中"]]}]}]})
            t("★★欄の一部だけが「確認中」の表も問いに入れる（どの行かも渡す）★★"
              "（直す前は欄まるごと未確認のときしか聞かず、表の「確認中」は誰も埋めなかった）",
              len(_q_cell) == 1 and _q_cell[0]["boxes"] == ["確認できたCZ（一部が未確認: CZ-B）"])
            # ★★配線：載っている機種の問いに、空いている箱の問いが本当に入る★★（罠③＝関数だけの試験では
            #   呼び出し行を消しても緑）。記事の置き場だけ一時の場所へ向ける
            _keep_dp = globals()["_detail_path"]
            _dp_tmp = os.path.join(_dir_s, "zzz_q.json")
            with open(_dp_tmp, "w", encoding="utf-8") as _f:
                json.dump(_det_gap, _f, ensure_ascii=False)
            globals()["_detail_path"] = lambda s: _dp_tmp
            try:
                _q_wired = pending_questions({"page_decision": {"indexable": True}}, None, "zzz_q")
            finally:
                globals()["_detail_path"] = _keep_dp
            t("★★検索に載っている機種の問いに、空いている箱（天井・恩恵）の問いが入る★★",
              any(x.get("boxes") == ["天井・恩恵"] for x in _q_wired))
            t("　判定書がまだ無い機種にも聞く（載っていないので）",
              len(pending_questions({}, {"adopted": {}}, "zzz_q")) >= 1)

            # ★★狙い目の線が空なら、載っていても聞く★★（2026-09-18）
            #   ★ここで見るのは「配線」★＝判定そのものは
            #   `checker_verdict.py --selftest` が見る（罠③＝
            #   関数だけの試験は、呼び出し行を消しても緑のまま）。
            _cur_ck = {"slug": "zzz_q", "publication_policy": "page-decision/v1",
                       "page_decision": {"indexable": True},
                       "checker": {"modes": [{"key": "normal"}],
                                   "normal": {}}}
            _q_ck = pending_questions(_cur_ck, {"adopted": {}}, "zzz_q")
            t("★★狙い目の線が1つも無ければ、載っていても聞く★★"
              "（★実測＝新台経路16機種が全部これ。看板の道具が空だった★）",
              any(x.get("kind") == "grow_checker" for x in _q_ck)
              and all(isinstance(x, dict) for x in _q_ck))
            t("　線が入れば聞かない",
              not [x for x in pending_questions(
                  dict(_cur_ck, checker={"modes": [{"key": "normal"}],
                                         "normal": {"good": 700}}),
                  {"adopted": {}}, "zzz_q")
                  if x.get("kind") == "grow_checker"])

            # ★★足りないものを名指しして、出典を読んでもらう★★
            #   （2026-09-05・運営者の指示「2AIが天井の情報を取りに行けばいい」）
            _q_lack = pending_questions(
                {"page_decision": {"indexable": False,
                                   "reason_codes": ["CLAIMS_LT_3",
                                                    "NO_UNIQUE_GAMEPLAY"]}},
                None, "zzz_l", urls=["https://x.test/a"])
            _t_lack = " ".join(x["text"] for x in _q_lack)
            t("★★足りないものを、読める言葉で名指しする★★"
              "（機械の符丁のまま渡さない）",
              "確認できた事実が3件に足りない" in _t_lack
              and "ゲーム性" in _t_lack)
            t("　★読む先（出典URL）も渡す★（2AIが取りに行けるように）",
              "https://x.test/a" in _t_lack
              and any(x.get("urls") for x in _q_lack))
            t("　記録の仕方も伝える（逐語引用が要ること）",
              "confirmed_values" in _t_lack)

            # ★★見送る日でも、載っていないなら聞く★★（2026-09-05）
            #   ★直す前は、見送りの分岐が質問より手前で戻っていた★
            #   （実測：パリピ孔明は材料が足りているのに永久に沈黙）。
            _bk_ps2 = globals()["_probe_state"]
            _bk_fs2 = globals()["find_sources"]
            _bk_cv2 = globals()["confirmed_fingerprint"]
            globals()["confirmed_fingerprint"] = lambda sl: "FP_IMA"
            globals()["find_sources"] = lambda m: ["https://x.test/a"]

            def _skip_run(cv_now):
                globals()["_probe_state"] = (
                    lambda: {_ST_SLUG: {"urls": ["https://x.test/a"],
                                        "cv": cv_now,
                                        "rules": GROW_RULES_VERSION}})
                with _st_env():
                    return plan_one(
                        _ST_SLUG, probe=lambda u: {"skip": True, "rows": []},
                        gather=lambda *a, **k: {"urls": [], "problems": [],
                                                "material": None},
                        verify=lambda *a, **k: {"problems": [],
                                                "release": "2026-01-01"})

            try:
                _got_skip = _skip_run("FP_IMA")
                _got_ans = _skip_run("FP_MUKASHI")
            finally:
                globals()["_probe_state"] = _bk_ps2
                globals()["find_sources"] = _bk_fs2
                globals()["confirmed_fingerprint"] = _bk_cv2
            t("★★見送る日でも、まだ載っていないなら2AIに聞く★★"
              "（ここで黙ると永久に載らない）",
              _got_skip.get("unchanged") is True
              and any(x.get("kind") == "grow_read_sources"
                      for x in (_got_skip.get("questions") or [])))
            # ★★答えを記録した日は見送らない★★（2026-09-05・Codexの指摘1）
            #   ★直す前★＝見送りの分岐は質問を出した直後に戻るが、
            #   確定値を材料へ足す処理は**その約120行後**にあった。
            #   ＝2AIが答えて記録しても、翌日も同じ分岐で戻るので
            #   ★答えが永久に届かない★（輪が閉じていなかった）。
            t("★★2AIが答えて記録した日は、出典が同じでも見送らない★★"
              "（ここで見送ると、答えが永久に反映されない）",
              _got_ans.get("unchanged") is not True)
            t("　（対照）確定値も同じなら、ちゃんと見送る"
              "＝止めているのは『確定値の変化』であって、他の検査ではない",
              _got_skip.get("unchanged") is True)
            # ★指紋そのものの試験★＝値が変われば指紋も変わる
            _bk_fs3 = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = lambda sl: {
                    "machine_profile": {"value": {"profile": "AT_CZ"},
                                        "decided_at": "2026-09-05"}}
                _fp1 = confirmed_fingerprint("zzz_fp")
                globals()["_cv"].for_slug = lambda sl: {
                    "machine_profile": {"value": {"profile": "BONUS"},
                                        "decided_at": "2026-09-05"}}
                _fp2 = confirmed_fingerprint("zzz_fp")
                globals()["_cv"].for_slug = lambda sl: {}
                _fp3 = confirmed_fingerprint("zzz_fp")

                def _boom(sl):
                    raise RuntimeError("読めません")

                globals()["_cv"].for_slug = _boom
                _fp4 = confirmed_fingerprint("zzz_fp")
            finally:
                globals()["_cv"].for_slug = _bk_fs3
            t("　確定値が変われば指紋も変わる", _fp1 and _fp2 and _fp1 != _fp2)
            t("　1件も無いときは決まった印になる（毎回変わらない）",
              _fp3 == "empty")
            t("★★控えを読めないときは空を返す★★"
              "（呼ぶ側が『変わった扱い』にして働く＝答えを取りこぼさない）",
              _fp4 == "")
            # ★★「空を返す」だけでは足りない★★（2026-09-05・壊し方の検査が
            #   教えてくれた）＝呼ぶ側が**それを「変わった」と読む**ことまで
            #   見ないと、fail-open に書き換えても緑のまま通る（罠④）。
            _bk_cfp = globals()["confirmed_fingerprint"]
            _bk_pss = globals()["_probe_state"]
            try:
                globals()["_probe_state"] = (
                    lambda: {"zzz_d": {"urls": [], "cv": "FP_A",
                                       "rules": GROW_RULES_VERSION}})
                globals()["confirmed_fingerprint"] = lambda sl: ""
                _d_unread = confirmed_drift("zzz_d")
                globals()["confirmed_fingerprint"] = lambda sl: "FP_A"
                _d_same = confirmed_drift("zzz_d")
                globals()["confirmed_fingerprint"] = lambda sl: "FP_B"
                _d_new = confirmed_drift("zzz_d")
                globals()["_probe_state"] = lambda: {}
                _d_none = confirmed_drift("zzz_d")
                # ★★育て方の決まりが変わったら、必ず調べ直す★★
                #   （2026-09-06・Codexの指摘）＝古い決まりで
                #   「書かずに指紋だけ控えた」機種は、見送りの分岐で
                #   早期に戻るので★判定書が古いまま永久に見送られる★。
                #   人が控えを消して回るのではなく、機械が気づくようにする。
                globals()["_probe_state"] = (
                    lambda: {"zzz_d": {"urls": [], "cv": "FP_A",
                                       "rules": "2000-01-01"}})
                globals()["confirmed_fingerprint"] = lambda sl: "FP_A"
                _d_oldrule = confirmed_drift("zzz_d")
                globals()["_probe_state"] = (
                    lambda: {"zzz_d": {"urls": [], "cv": "FP_A"}})
                _d_norule = confirmed_drift("zzz_d")
            finally:
                globals()["confirmed_fingerprint"] = _bk_cfp
                globals()["_probe_state"] = _bk_pss
            t("★★控えを読めない日は『変わった』とみなす★★"
              "（ここを『変わっていない』にすると2AIの答えを取りこぼす）",
              _d_unread is True)
            t("　同じ指紋なら『変わっていない』", _d_same is False)
            t("　指紋が変われば『変わった』", _d_new is True)
            t("　控えが1件も無いときも『変わった』（初回は必ず働く）",
              _d_none is True)
            t("★★育て方の決まりが変わったら『変わった』★★"
              "（★これが無いと、古い決まりで控えた機種を"
              "人が消して回るしかない★）", _d_oldrule is True)
            t("　版の記録が無い古い控えも『変わった』（fail-closed）",
              _d_norule is True)
            # ★★「答えがあるか」は別の問い★★（2026-09-06・Codexの指摘3）
            #   ★直す前★＝`confirmed_drift()` で「答えがあるか」を見ていた。
            #   控えがまだ一度も無い機種は**変わった扱い**になるので、
            #   ★答えが1件も無い機種にも「答えが反映できていません」★
            #   と出ていた。
            _bk_fsx = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = lambda sl: {}
                _h_none = has_confirmed("zzz_h")
                globals()["_cv"].for_slug = lambda sl: {"machine_profile": {}}
                _h_some = has_confirmed("zzz_h")

                def _boom_h(sl):
                    raise RuntimeError("読めません")

                globals()["_cv"].for_slug = _boom_h
                _h_bad = has_confirmed("zzz_h")
            finally:
                globals()["_cv"].for_slug = _bk_fsx
            t("★★答えが1件も無ければ『無い』と答える★★"
              "（★変わったか、とは別の問い★）", _h_none is False)
            t("　1件でもあれば『ある』", _h_some is True)
            t("　読めないときは『無い』に倒す（余計な警告を出さない）",
              _h_bad is False)

            # ★★控えに指紋が実際に書かれるか★★（2026-09-05）
            #   ★直す前は誰も控えの中身を見ていなかった★＝
            #   `remember_sources` から指紋を外しても緑のままだった。
            import tempfile as _tf_rs
            _bk_probe_path = globals()["PROBE_STATE"]
            _bk_cfp2 = globals()["confirmed_fingerprint"]
            _tmp_rs = _tf_rs.mkdtemp(prefix="grow_rs_")

            def _read_rs():
                with io.open(globals()["PROBE_STATE"],
                             encoding="utf-8") as _f_rs:
                    return json.load(_f_rs)

            try:
                globals()["PROBE_STATE"] = os.path.join(_tmp_rs, "s.json")
                globals()["confirmed_fingerprint"] = lambda sl: "FP_KIROKU"
                # ①下見（出典だけ控える）
                _ok_rs = remember_sources("zzz_rs", ["https://x.test/a"])
                _s1 = _read_rs()
                # ②書けたときだけ指紋を控える（★指紋は渡す★）
                _ok_cf = remember_after_write("zzz_rs", "FP_KIROKU")
                _s2 = _read_rs()
                # ③そのあと出典を控え直しても、指紋は消えない
                remember_sources("zzz_rs", ["https://x.test/a",
                                            "https://x.test/b"])
                _s3 = _read_rs()
                # ④指紋を渡されなければ控えない（★取り直さない★）
                globals()["confirmed_fingerprint"] = lambda sl: "FP_ATARASHII"
                _ok_ng = remember_after_write("zzz_rs2", "")
                _s4 = _read_rs()
            finally:
                globals()["PROBE_STATE"] = _bk_probe_path
                globals()["confirmed_fingerprint"] = _bk_cfp2
                import shutil as _sh_rs
                _sh_rs.rmtree(_tmp_rs, ignore_errors=True)
            # ★★下見では指紋を控えない★★（2026-09-06・Codexの指摘1）
            #   ★直す前★＝出典と一緒に控えていたので、
            #   **下見しただけ・あとで失敗した**ときも「反映済み」になり、
            #   ★記事は古いままなのに次から見送られた★
            #   （実害＝下見しただけの機種に指紋が入っていた）。
            t("★★出典を控えるだけでは、指紋を控えない★★"
              "（下見や失敗のあとに『反映済み』にしない）",
              _ok_rs and "cv" not in (_s1.get("zzz_rs") or {}))
            t("　出典URLは今までどおり控える",
              (_s1.get("zzz_rs") or {}).get("urls") == ["https://x.test/a"])
            t("★★書けたときは指紋を控える★★",
              _ok_cf and (_s2.get("zzz_rs") or {}).get("cv") == "FP_KIROKU")
            # ★★版も一緒に控える★★（2026-09-06・Codexの指摘）
            #   ★これを見ていないと、版の保存だけ壊れても緑のまま★
            t("★★どの決まりで書いたかも一緒に控える★★"
              "（決まりを変えた日に調べ直すため）",
              (_s2.get("zzz_rs") or {}).get("rules") == GROW_RULES_VERSION)
            t("★★あとで出典を控え直しても、指紋は消えない★★"
              "（消すと毎日やり直しになる）",
              (_s3.get("zzz_rs") or {}).get("cv") == "FP_KIROKU"
              and len((_s3.get("zzz_rs") or {}).get("urls") or []) == 2)
            t("★★出典を控え直しても、版も残る★★"
              "（版だけ落ちると、決まりを変えていないのに毎日やり直しになる）",
              (_s3.get("zzz_rs") or {}).get("rules") == GROW_RULES_VERSION)
            # ★★渡されなければ控えない（取り直さない）★★
            #   （2026-09-06・Codexの指摘2）＝呼ばれた時点の最新を
            #   取り直すと、書き込み検査のあとに確定値が更新されたとき
            #   ★記事には古い値・控えには新しい指紋★になり、
            #   その分が二度と反映されない。
            t("★★指紋を渡されなければ控えない★★"
              "（★その場で取り直さない★＝競合で答えを飛ばさない）",
              _ok_ng is False and "zzz_rs2" not in _s4)

            # ★★「読み比べ成立 → 指紋を控える」が繋がっているか★★
            #   （2026-09-06・罠③＝関数だけ試しても
            #     「呼ばれているか」は分からない。実際に
            #     壊し方の検査が「守られていません」と教えてくれた）
            _seen_cr = []
            _bk_rc = globals()["remember_confirmed"]
            try:
                globals()["remember_confirmed"] = (
                    lambda sl, fp="": _seen_cr.append((sl, fp)) or True)
                _r_w = remember_after_write("zzz_cr", "FP_TSUKATTA")
            finally:
                globals()["remember_confirmed"] = _bk_rc
            # ★★書けたときの控えは `probe_rows` に依らない★★
            #   （2026-09-06・Codexの指摘4）＝以前は読み比べの成立を
            #   条件にしていたので、★軽い様子見をしていない日は
            #   正しく書いても控えられず、次回ぜんぶやり直していた★。
            t("★★書けたら、記事に使った指紋をそのまま控える★★"
              "（★取り直さない★＝競合で答えを飛ばさない）",
              _r_w is True and _seen_cr == [("zzz_cr", "FP_TSUKATTA")])
            # ★★呼び出しが実在するか★★（関数の中身だけ試しても、
            #   呼び出しを消されたら気づかない＝罠③）
            #   ★文字列は割って書く★＝そのまま書くとこの試験の文自身が
            #   数に入って、呼び出しを消しても緑のままになる。
            _g1, _g2 = "remember_after_", 'write(a.slug, got.get("cv_used")'
            t("★★書けたあとに、指紋を控える呼び出しが2か所ある★★"
              "（『足すものが無かった』日と『書けた』日）",
              _gsrc.count(_g1 + _g2) == 2)

            # ★★材料が無い日でも、判定書の欄から聞ける★★（2026-09-05）
            #   ★ここが、この守りの効く唯一の場所★＝材料があるときは
            #   `checker_questions` が同じ項目を聞くので、
            #   この繰り返しを消しても気づかない（罠④）。
            _q_nomat = pending_questions(
                {"page_decision": {"indexable": False, "reason_codes": [],
                                   "machine_profile": "UNKNOWN",
                                   "ceiling_state": "UNKNOWN"}},
                None, "zzz_nm")
            _t_nomat = " ".join(x["text"] for x in _q_nomat)
            t("★★材料が無い日でも、型を聞ける★★（見送りの日はここだけ）",
              "--field machine_profile " in _t_nomat)
            t("★★材料が無い日でも、天井の有無を聞ける★★"
              "（★理由コードには出ないので、ここを消すと永久に聞けない★）",
              "--field ceiling_state " in _t_nomat)
            # ★★材料で答え済みなら、もう聞かない★★
            #   （2026-09-06・★本番のログで見つけた★＝
            #     「確定した値を材料に足しました: machine_profile」の
            #     直後に「型を判断してください」と聞いていた）
            #   ★機種一覧の行は、実際に記事を書けた時にしか書き換わらない★
            #   ので、品質ラインに届かない機種は古い UNKNOWN のまま残る。
            #   ★放っておくと毎朝、答え済みの質問を出し続ける★
            _pd_old = {"page_decision": {"indexable": False,
                                         "reason_codes": [],
                                         "machine_profile": "UNKNOWN",
                                         "ceiling_state": "UNKNOWN"}}
            _mat_ans = {"adopted": {
                "machine_profile": {"value": {"profile": "AT_CZ"}},
                "ceiling_state": {"value": {"state": "NONE"}}}}
            _t_ans = " ".join(x["text"] for x in
                              pending_questions(_pd_old, _mat_ans, "zzz_ans"))
            t("★★材料で型が答え済みなら、もう聞かない★★"
              "（一覧の行は書けた時しか変わらないので、古いまま残る）",
              "--field machine_profile " not in _t_ans)
            t("★★材料で天井が答え済みなら、もう聞かない★★",
              "--field ceiling_state " not in _t_ans)
            _t_none = " ".join(x["text"] for x in
                               pending_questions(_pd_old, {"adopted": {}},
                                                 "zzz_ans2"))
            t("　（対照）材料にも答えが無ければ、今までどおり聞く"
              "＝止めているのは『材料の答え』であって、他の検査ではない",
              "--field machine_profile " in _t_none
              and "--field ceiling_state " in _t_none)
            # ★★本番と同じ形で試す★★（2026-09-06・★私の試験が甘かった★）
            #   ★本番では、質問を出す時点の材料にはまだ答えが入っていない★
            #   （確定値を材料に足すのは、そのあと）。
            #   材料に答えを入れて試していたので、
            #   ★狙った守りを一度も試していなかった★＝罠④。
            _bk_fs_q = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = lambda sl: {
                    "machine_profile": {"value": {"profile": "AT_CZ"}},
                    "ceiling_state": {"value": {"state": "NONE"}}}
                _t_rec = " ".join(x["text"] for x in pending_questions(
                    _pd_old, {"adopted": {}}, "zzz_rec"))
                globals()["_cv"].for_slug = lambda sl: {}
                _t_norec = " ".join(x["text"] for x in pending_questions(
                    _pd_old, {"adopted": {}}, "zzz_rec2"))

                def _boom_q(sl):
                    raise RuntimeError("読めません")

                globals()["_cv"].for_slug = _boom_q
                _t_bad = " ".join(x["text"] for x in pending_questions(
                    _pd_old, {"adopted": {}}, "zzz_rec3"))
            finally:
                globals()["_cv"].for_slug = _bk_fs_q
            t("★★材料がまだ空でも、控えに答えがあれば聞かない★★"
              "（★本番はこの形★＝答えた直後に聞き直していた）",
              "--field machine_profile " not in _t_rec
              and "--field ceiling_state " not in _t_rec)
            t("　（対照）控えにも答えが無ければ聞く",
              "--field machine_profile " in _t_norec
              and "--field ceiling_state " in _t_norec)
            t("　控えが読めないときは聞く（聞き逃すより聞きすぎ）",
              "--field machine_profile " in _t_bad)
            # ★★材料が無い日（見送り）は、控えの道しか通らない★★
            #   （2026-09-07・★壊し方の検査が教えてくれた★＝
            #     `_cv.for_slug` を差し替えると**本物の merge_into も
            #     それを読む**ので、写しに答えが入り、
            #     ★材料の道だけで合格していた★＝罠④）
            _bk_fs_n = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = lambda sl: {
                    "machine_profile": {"value": {"profile": "AT_CZ"}},
                    "ceiling_state": {"value": {"state": "NONE"}}}
                _t_skip = " ".join(x["text"] for x in pending_questions(
                    _pd_old, None, "zzz_skip"))
                globals()["_cv"].for_slug = lambda sl: {}
                _t_skip0 = " ".join(x["text"] for x in pending_questions(
                    _pd_old, None, "zzz_skip2"))
            finally:
                globals()["_cv"].for_slug = _bk_fs_n
            t("★★材料が無い日でも、控えに答えがあれば聞かない★★"
              "（★ここは控えの道しか通らない★＝材料に助けられない）",
              "--field machine_profile " not in _t_skip
              and "--field ceiling_state " not in _t_skip)
            t("　（対照）控えにも答えが無ければ、材料が無い日も聞く",
              "--field machine_profile " in _t_skip0
              and "--field ceiling_state " in _t_skip0)
            # ★★「答えがある」と「いまも有効」は別★★
            #   （2026-09-07・Codexの指摘）＝早見表の天井は、
            #   保存済みの答えが**いまの候補に無い**とき、わざと聞き直す。
            #   ★項目名だけで一律に落とすと、その聞き直しまで消え、
            #     早見表の天井が永久に空になる★。
            _mat_ceil = {"adopted": {}, "ceilings": {"adopted": [
                {"kind": "GAME", "amount": "1200", "unit": "G",
                 "benefit": "AT"},
                {"kind": "GAME", "amount": "1500", "unit": "G",
                 "benefit": "AT"}]}}
            # ★★本物の合流処理を通す★★（2026-09-07・Codexの指摘）
            #   ★直す前は合流も差し替えていた★ので、
            #   本物が `checker_ceiling` を取り込まなくなっても合格した。
            #   ＝「控え → 本物の合流 → 写し → 質問作り」という
            #   今回いちばん大事な接続を一度も通していなかった（罠④）。
            _bk_fs_c = globals()["_cv"].for_slug
            _ceil_ans = ["1000"]

            def _fs_c(sl):
                return {"checker_ceiling": {"value": {"games": _ceil_ans[0]}}}

            try:
                globals()["_cv"].for_slug = _fs_c
                _ceil_ans[0] = "1000"     # ★いまの候補（1200/1500）に無い★
                _t_out = " ".join(x["text"] for x in pending_questions(
                    _pd_old, _mat_ceil, "zzz_ceil"))
                _ceil_ans[0] = "1200"     # ★候補にある★
                _t_in = " ".join(x["text"] for x in pending_questions(
                    _pd_old, _mat_ceil, "zzz_ceil2"))
            finally:
                globals()["_cv"].for_slug = _bk_fs_c
            t("★★控えの答えがいまの候補に無ければ、聞き直す★★"
              "（★消すと早見表の天井が永久に空になる★・Codexの指摘）",
              "--field checker_ceiling " in _t_out)
            t("　（対照）候補にある答えなら、もう聞かない"
              "＝止めているのは『いま有効か』であって、答えの有無ではない",
              "--field checker_ceiling " not in _t_in)
            # ★★写しは「深い」ものでなければいけない★★
            #   （2026-09-07・Codexの指摘）＝浅い写しでは `adopted` や
            #   `ceilings` を**共有する**ので、★本物の材料が先に書き換わる★。
            #   すると後段の本物への合流が「追加なし」になり、
            #   ★出典の取り直しまで通らなくなる★。
            #   ★入れ子を書き換える試料で、本物が1文字も変わらないことを見る★
            import copy as _cp_t
            _mat_deep = {"adopted": {}, "ceilings": {"adopted": [
                {"kind": "GAME", "amount": "1200", "unit": "G",
                 "benefit": "AT"}]}}
            _before_deep = _cp_t.deepcopy(_mat_deep)
            _bk_fs_d = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = lambda sl: {
                    "checker_ceiling": {"value": {"games": "1200"}},
                    "machine_profile": {"value": {"profile": "AT_CZ"}}}
                pending_questions(_pd_old, _mat_deep, "zzz_deep")
            finally:
                globals()["_cv"].for_slug = _bk_fs_d
            t("★★質問を作っても、本物の材料は1文字も変わらない★★"
              "（★浅い写しだと入れ子を共有し、後段の合流が"
              "『追加なし』になって出典の取り直しまで通らない★）",
              _mat_deep == _before_deep)
            # ★★入れ子（ceilings）まで独立か★★（2026-09-07・Codexの指摘5）
            #   ★直す前の試料は `adopted` の共有しか壊していなかった★＝
            #   `adopted` だけ複製する浅い写しでも通ってしまう。
            #   ★`ceilings` へ書く控え（ceiling）を使う★
            _mat_nest = {"adopted": {}, "ceilings": {"adopted": []}}
            _before_nest = _cp_t.deepcopy(_mat_nest)
            _bk_fs_n2 = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = lambda sl: {
                    "ceiling": {"value": {"kind": "GAME", "amount": "1200",
                                          "unit": "G", "benefit": "AT"}}}
                pending_questions(_pd_old, _mat_nest, "zzz_nest")
            finally:
                globals()["_cv"].for_slug = _bk_fs_n2
            t("★★入れ子（天井の一覧）も、本物とは別のものになっている★★"
              "（`adopted` だけ複製する浅い写しを捕まえる）",
              _mat_nest == _before_nest)

            # ★★片方だけ答え済みの形を試す★★（2026-09-07・Codexの指摘2）
            #   ★直す前は型と天井を常に同時に答え済み／未回答にしていた★ので、
            #   ★項目名を取り違えて両方とも型で見ても合格した★。
            _bk_fs_a = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = lambda sl: {
                    "machine_profile": {"value": {"profile": "AT_CZ"}}}
                _t_only_p = " ".join(x["text"] for x in pending_questions(
                    _pd_old, None, "zzz_only_p"))
                globals()["_cv"].for_slug = lambda sl: {
                    "ceiling_state": {"value": {"state": "NONE"}}}
                _t_only_c = " ".join(x["text"] for x in pending_questions(
                    _pd_old, None, "zzz_only_c"))
            finally:
                globals()["_cv"].for_slug = _bk_fs_a
            t("★★型だけ答え済みなら、天井だけを聞く★★"
              "（★項目を取り違えていないか★＝両方まとめて試すと分からない）",
              "--field machine_profile " not in _t_only_p
              and "--field ceiling_state " in _t_only_p)
            t("★★天井だけ答え済みなら、型だけを聞く★★",
              "--field ceiling_state " not in _t_only_c
              and "--field machine_profile " in _t_only_c)

            # ★★控えへ渡す slug が正しいか★★（2026-09-07・Codexの指摘3）
            #   ★直す前は差し替えが `sl` を無視していた★ので、
            #   別の機種の控えを読んでいても通ってしまった。
            _slugs_seen = []
            _bk_fs_s = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = (
                    lambda sl: _slugs_seen.append(sl) or {})
                pending_questions(_pd_old, None, "zzz_slug_ok")
            finally:
                globals()["_cv"].for_slug = _bk_fs_s
            t("★★控えは、その機種の分を読む★★"
              "（別の機種の控えを読んでいても分からなかった）",
              bool(_slugs_seen) and set(_slugs_seen) == {"zzz_slug_ok"})

            # ★★ボーナス確率も通しで消えるか★★（2026-09-07・Codexの指摘4）
            #   ★控え → 本物の合流 → 写し → 質問作り★を通す。
            _mat_bp = {"adopted": {"machine_profile": {
                "value": {"profile": "BONUS"}}}}
            _bk_fs_b = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = lambda sl: {}
                _t_bp_no = " ".join(x["text"] for x in pending_questions(
                    _pd_old, _cp_t.deepcopy(_mat_bp), "zzz_bp0"))
                globals()["_cv"].for_slug = lambda sl: {
                    "bonus_prob": {"value": {
                        "1": {"big": "1/273.1", "reg": "1/439.8",
                              "total": "1/168.5"}}}}
                _t_bp_yes = " ".join(x["text"] for x in pending_questions(
                    _pd_old, _cp_t.deepcopy(_mat_bp), "zzz_bp1"))
            finally:
                globals()["_cv"].for_slug = _bk_fs_b
            t("　（前提）ボーナス機で確率が無ければ、第2の出典を探すよう聞く",
              "ボーナス確率" in _t_bp_no)
            t("★★控えにボーナス確率があれば、もう聞かない★★"
              "（控え→本物の合流→質問作り、を通しで確かめる）",
              "ボーナス確率" not in _t_bp_yes)

            # ★★答え済みのものを「足りないもの」に並べない★★
            #   （2026-09-07・Codexの指摘1＝★実機のログに出ていた★）
            #   ★機種一覧の行は、実際に記事を書けた時にしか書き換わらない★
            #   ので、答え済みでも古い理由が残り、
            #   「型を答えたのに『型が足りない』」と毎日言い続けていた。
            _pd_lack = {"page_decision": {
                "indexable": False,
                "machine_profile": "UNKNOWN", "ceiling_state": "UNKNOWN",
                "reason_codes": ["MACHINE_PROFILE_UNKNOWN", "CLAIMS_LT_3"]}}
            _bk_fs_l = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = lambda sl: {
                    "machine_profile": {"value": {"profile": "AT_CZ"}}}
                _t_lack_ans = " ".join(x["text"] for x in pending_questions(
                    _pd_lack, None, "zzz_lack"))
                globals()["_cv"].for_slug = lambda sl: {}
                _t_lack_no = " ".join(x["text"] for x in pending_questions(
                    _pd_lack, None, "zzz_lack2"))
            finally:
                globals()["_cv"].for_slug = _bk_fs_l
            t("★★答え済みの項目は「足りないもの」に並べない★★"
              "（★型を答えたのに『型が足りない』と毎日言い続けていた★）",
              "機種の型" not in _t_lack_ans)
            t("★★項目に対応しない理由は、そのまま残す★★"
              "（そちらは本当にまだ足りない）",
              "事実が3件に足りない" in _t_lack_ans)
            t("　（対照）答えが無ければ、今までどおり並べる"
              "＝止めているのは『答え済みか』であって、他の検査ではない",
              "機種の型" in _t_lack_no)

            # ★★材料に入っている答えも「足りないもの」から外す★★
            #   （2026-09-07・Codexの指摘1）＝控えに無くても、
            #   材料に入っていれば質問は出ない。それなのに
            #   ★「足りないもの」にだけ残る★という矛盾が起きていた。
            _pd_bp = {"page_decision": {
                "indexable": False,
                "machine_profile": "BONUS", "ceiling_state": "UNKNOWN",
                "reason_codes": ["NO_BONUS_PROB", "CLAIMS_LT_3"]}}
            _mat_bp2 = {"adopted": {
                "machine_profile": {"value": {"profile": "BONUS"}},
                "bonus_prob": {"value": {"1": {"big": "1/273.1",
                                               "reg": "1/439.8",
                                               "total": "1/168.5"}}}}}
            _bk_fs_m = globals()["_cv"].for_slug
            try:
                globals()["_cv"].for_slug = lambda sl: {}   # ★控えは空★
                _t_bp_mat = " ".join(x["text"] for x in pending_questions(
                    _pd_bp, _cp_t.deepcopy(_mat_bp2), "zzz_bpm"))
                _mat_bp3 = _cp_t.deepcopy(_mat_bp2)
                _mat_bp3["adopted"].pop("bonus_prob")
                _t_bp_mat0 = " ".join(x["text"] for x in pending_questions(
                    _pd_bp, _mat_bp3, "zzz_bpm2"))
            finally:
                globals()["_cv"].for_slug = _bk_fs_m
            t("★★材料に答えがあれば、控えに無くても並べない★★"
              "（★質問は出ないのに『足りないもの』にだけ残っていた★）",
              "ボーナス確率" not in _t_bp_mat)
            t("　（対照）材料からも消せば、今までどおり並べる",
              "ボーナス確率" in _t_bp_mat0)

            # ★★合流に渡す機種名も確かめる★★（2026-09-07・Codexの指摘2）
            #   ★`mat=None` の試験は合流を通らない★ので、
            #   合流だけ別の機種名に壊しても分からなかった。
            _mg_slugs = []
            _bk_mi_s = globals()["_cv"].merge_into
            try:
                globals()["_cv"].merge_into = (
                    lambda m, sl: _mg_slugs.append(sl) or [])
                pending_questions(_pd_old, {"adopted": {}}, "zzz_merge_slug")
            finally:
                globals()["_cv"].merge_into = _bk_mi_s
            t("★★写しへの合流も、その機種の分を読む★★"
              "（★別の機種の控えを重ねていても分からなかった★）",
              _mg_slugs == ["zzz_merge_slug"])
            t("　決まっている欄は聞かない（答える意味がないので）",
              "--field ceiling_state " not in " ".join(
                  x["text"] for x in pending_questions(
                      {"page_decision": {"indexable": False,
                                         "reason_codes": [],
                                         "machine_profile": "AT_CZ",
                                         "ceiling_state": "PRESENT"}},
                      None, "zzz_nm2")))

            # ★★本番の入口（plan_one）でも、質問が出ることを確かめる★★
            #   （2026-09-05。★関数だけ試験しても「呼ばれているか」は
            #     分からない★＝壊し方の検査がそれを教えてくれた・罠③）
            _bk_ps = globals()["_probe_state"]
            _bk_fs = globals()["find_sources"]
            globals()["_probe_state"] = lambda: {}
            globals()["find_sources"] = lambda m: []
            try:
                with _st_env():
                    _got_q = plan_one(
                        _ST_SLUG,
                        probe=lambda u: {"skip": True, "rows": []},
                        gather=lambda *a, **k: {"urls": [], "problems": [],
                                                "material": {"adopted": {}}},
                        verify=lambda *a, **k: {"problems": [],
                                               "release": "2026-01-01",
                                               "identity_name": "テスト機"})
            finally:
                globals()["_probe_state"] = _bk_ps
                globals()["find_sources"] = _bk_fs
            t("★★本番の入口でも、載っていない機種には質問が出る★★"
              "（関数を作っただけで繋がっていない、を防ぐ）",
              any(str(q.get("text", "")).find("型") >= 0
                  for q in (_got_q.get("questions") or [])))

            # ★★読み取りに失敗したものも、育成レーンで聞く★★
            #   （2026-09-07・★実測で145回、誰にも聞かれず捨てられていた★）
            #   `unresolved_questions` は新台を**作るとき**からしか
            #   呼ばれておらず、育てるときは一度も聞いていなかった。
            #   ＝事実が3件に届かないまま★永久に検索へ載らない★
            #   （X-300 は35日前に導入済みなのに載っていない）。
            _bk_ps5 = globals()["_probe_state"]
            _bk_fs5 = globals()["find_sources"]
            globals()["_probe_state"] = lambda: {}
            globals()["find_sources"] = lambda m: []

            # ★★試料は架空の行を使う★★（2026-09-08・Codexの指摘2）
            #   ★直す前は実在の pw_10523 を直に渡していた★。
            #   いまは AUTO_PENDING なので通るが、その機種が
            #   検索に載る／消える／判定書が変わると plan_one が
            #   材料集めの前に返り、★肯定側の試験が落ちる★。
            #   この自己試験はCIから直接動くので、
            #   ★ふつうにデータが更新されただけで自動処理が止まる★経路だった。
            #   （同じファイルの少し上に「実機種に貼り付けるな」と
            #     書いてあるのに、ここだけ守れていなかった）
            #   ★架空の行と食い違わせない★＝登場時期と機種名を
            #   `_st_row()` に合わせる（食い違うとそちらの問題で
            #   早期に止まり、聞きたいことが試せない）。
            def _unres_run(probs):
                with _st_env():
                    return plan_one(
                        _ST_SLUG,
                        probe=lambda u: {"skip": True, "rows": []},
                        gather=lambda *a, **k: {
                            "urls": ["https://x.test/a"], "problems": probs,
                            "material": {"adopted": {}}},
                        verify=lambda *a, **k: {"problems": [],
                                                "release": "2026-01-01",
                                                "identity_name": _ST_NAME})

            try:
                _got_u = _unres_run(
                    ["天井: x.test を使えませんでした"
                     "（天井の記述はあるが採れませんでした（要確認））"])
                _got_u0 = _unres_run(["型式名: 型式名がまだ載っていません"])
            finally:
                globals()["_probe_state"] = _bk_ps5
                globals()["find_sources"] = _bk_fs5
            _tu = " ".join(str(q.get("text") or "")
                           for q in (_got_u.get("questions") or []))
            _tu0 = " ".join(str(q.get("text") or "")
                            for q in (_got_u0.get("questions") or []))
            t("★★読み取りに失敗したものを、育成レーンでも2AIに聞く★★"
              "（★これが繋がっていないと、出典に書いてあるのに"
              "永久に検索へ載らない★）",
              "機械が値を取り出せませんでした" in _tu)
            t("　（対照）読み取りの失敗が無ければ、その質問は出ない"
              "＝止めているのは『読めなかったこと』であって、他ではない",
              "機械が値を取り出せませんでした" not in _tu0)

            # ★★材料が無くても、2AIの確定値だけで進む★★
            #   （2026-09-06・Codexの指摘1。★私は「直せない」と判断したが
            #     間違いだった★＝`merge_into({})` は空の辞書に箱を作る。
            #     記事の骨組みは `mat` ではなく既存行から来ている）
            _bk_ps4 = globals()["_probe_state"]
            _bk_fs4 = globals()["find_sources"]
            _bk_hc4 = globals()["has_confirmed"]
            globals()["_probe_state"] = lambda: {}
            globals()["find_sources"] = lambda m: []

            def _nomat_run(has):
                globals()["has_confirmed"] = lambda sl: has
                with _st_env():
                    return plan_one(
                        _ST_SLUG,
                        probe=lambda u: {"skip": True, "rows": []},
                        gather=lambda *a, **k: {"urls": [], "material": None,
                                                "problems":
                                                    ["名鑑が1件だけです"]},
                        verify=lambda *a, **k: {"problems": [],
                                               "release": "2026-01-01",
                                               "identity_name": "テスト機"})

            try:
                _nm_yes = _nomat_run(True)
                _nm_no = _nomat_run(False)
            finally:
                globals()["_probe_state"] = _bk_ps4
                globals()["find_sources"] = _bk_fs4
                globals()["has_confirmed"] = _bk_hc4
            t("★★材料が無くても、答えがあるなら先へ進む★★"
              "（★ここで止めると、答えが永久に反映されない★）",
              not any("材料を集められません" in p
                      for p in (_nm_yes.get("problems") or []))
              and any("確定値だけで進みます" in n
                      for n in (_nm_yes.get("notes") or [])))
            t("　（対照）答えが1件も無ければ、今までどおり止まる"
              "＝止めているのは『答えの有無』であって、他の検査ではない",
              any("材料を集められません" in p
                  for p in (_nm_no.get("problems") or [])))
            t("★★答えが無い機種に「答えが反映できていません」と言わない★★"
              "（2026-09-06・Codexの指摘3）",
              not any("答えが記事に反映できていません" in p
                      for p in (_nm_no.get("problems") or [])))
            t("　答えが無い日でも、決まっていないことは聞く",
              any(x.get("kind") == "grow_read_sources"
                  for x in (_nm_no.get("questions") or [])))

            # ★★本文に出ない確定値も「書く理由」に数える★★
            #   （2026-09-06・Codexの指摘）★直す前★＝
            #   `nothing_new()` は claim の件数と記事本文しか見ないので、
            #   `machine_profile` のように本文に出ない値は
            #   「育てるものがありません」→ 書かずに指紋だけ控える
            #   → ★判定書が古いまま永久に検索へ載らない★。
            #   実例＝prskkm（claim 4件・止まる理由は型だけ）。
            _row_old = {"slug": "zzz_r",
                        "page_decision": {"indexable": False,
                                          "machine_profile": "UNKNOWN",
                                          "reason_codes":
                                              ["MACHINE_PROFILE_UNKNOWN"],
                                          "input_digest": "aaa",
                                          "decided_at": "2026-09-05"},
                        "checker": {"unit": "G"},
                        "identity": {"a": 1}}
            _row_same = json.loads(json.dumps(_row_old))
            _row_same["page_decision"]["decided_at"] = "2026-09-06"
            _row_type = json.loads(json.dumps(_row_same))
            _row_type["page_decision"]["machine_profile"] = "AT_CZ"
            _row_type["page_decision"]["indexable"] = True
            _row_type["page_decision"]["reason_codes"] = []
            _row_ck = json.loads(json.dumps(_row_same))
            _row_ck["checker"] = {"unit": "pt"}
            _row_id = json.loads(json.dumps(_row_same))
            _row_id["identity"] = {"a": 2}
            t("★★日付しか違わないときは、書く理由にしない★★"
              "（数えると毎日ぜんぶ書き直しになる）",
              machine_row_drift(_row_old, _row_same) == [])
            t("★★型が決まったら書く理由になる★★"
              "（★本文にもclaimにも出ないので、ここで数えないと"
              "永久に検索へ載らない★）",
              any("判定書" in x
                  for x in machine_row_drift(_row_old, _row_type)))
            t("　早見表の材料が変わっても書く理由になる",
              any("早見表" in x for x in machine_row_drift(_row_old, _row_ck)))
            t("　機種の身元が変わっても書く理由になる",
              any("身元" in x for x in machine_row_drift(_row_old, _row_id)))
            t("★★狙い目の表示の指紋が付く・外れるときも書く理由になる★★"
              "（2026-10-15・ほかに増えた中身が無い機種で狙い目が出なかった）",
              any("狙い目の表示" in x for x in machine_row_drift(
                  _row_old, dict(_row_same, targetProjection="tp-x")))
              and any("狙い目の表示" in x for x in machine_row_drift(
                  dict(_row_old, targetProjection="tp-x"), _row_same))
              and not any("狙い目の表示" in x for x in machine_row_drift(
                  dict(_row_old, targetProjection="tp-x"),
                  dict(_row_same, targetProjection="tp-x"))))
            t("　新しい行が作れていないときは何も言わない",
              machine_row_drift(_row_old, None) == []
              and machine_row_drift(_row_old, {}) == [])
            # ★入口（growth_reasons）でも効いているか★（罠③）
            _nnx = ["育てるものがありません（確定した中身が増えていません）"]
            _bk_td = globals()["template_drift"]
            try:
                globals()["template_drift"] = lambda m, d: []
                _gr_same = growth_reasons(_nnx, _row_old, {}, _row_same)
                _gr_type = growth_reasons(_nnx, _row_old, {}, _row_type)
            finally:
                globals()["template_drift"] = _bk_td
            t("★★入口でも、型が決まったら止めない★★"
              "（関数を作っただけで繋がっていない、を防ぐ）", _gr_type == [])
            t("　（対照）何も変わっていなければ、今までどおり止まる"
              "＝止めているのは『一覧側の変化』であって、他の検査ではない",
              _gr_same == _nnx)

            # ★本番と同じ入口（grow_result）を通す★
            # ★日をまたいで数える★（同じ日に何度動いても1回）
            _a1 = grow_result("zzz_s", False, "理由", today="2026-08-01")
            t("　同じ日に何度動いても増えない",
              grow_result("zzz_s", False, "理由",
                          today="2026-08-01")["round"] == 1)
            _a2 = grow_result("zzz_s", False, "理由", today="2026-08-02")
            # ★★「読む先（全部）」は、全部のときだけ書く★★
            #   （2026-09-08・Codexの指摘1）
            #   ★下位ページを集める前の経路からも呼ばれる★ので、
            #   そこで「全部」と書くと嘘になる。
            _cur_q = {"slug": "zzz_q", "name": "試験機",
                      "page_decision": {"indexable": False,
                                        "reason_codes": ["CLAIMS_LT_3"]}}
            _q_all = pending_questions(
                _cur_q, None, "zzz_q", complete=True,
                urls=["https://x/1", "https://x/2"])
            _q_part = pending_questions(
                _cur_q, None, "zzz_q", complete=False, urls=["https://x/1"])
            t("★★全部そろっているときだけ『全部』と書く★★",
              any("読む先（全部）" in str(q.get("text")) for q in _q_all))
            t("★★そろっていないのに『全部』と書かない★★"
              "（★嘘をつくと、2AIが探すのをやめてしまう★）",
              not any("読む先（全部）" in str(q.get("text"))
                      for q in _q_part)
              and any("全部ではありません" in str(q.get("text"))
                      for q in _q_part))
            t("★★1〜2回目は2AIに聞く（人へ回さない）★★"
              "／★直す前は、その場で人へ回して止まったままだった★",
              _a1["do"] == "ask" and _a2["do"] == "ask"
              and "2AIで決めてください" in _a1["text"])
            # ★★3回に届かないうちは台帳へ積ませない★★
            #   （2026-09-08・運営者の承認）
            #   運営者の指示（2026-08-27）＝
            #     ＞ 2AIで結論出して。人に頼らないで。
            #     ＞ 本当にどうしてもの場合だけメールで報告
            #   ★台帳へ積む関数は誰からでも呼べた★ので、あとから足した道が
            #   3回の判断を飛ばせた＝指示が「書いた人の注意力しだい」だった。
            # ★★本番と同じ順で積んでから呼ぶ★★（2026-09-08・罠5e）
            #   ★`ledger_once` は呼ぶ側の申告を信じない★＝控えを読み直す。
            #   （Codexの指摘＝`round_=3` と書くだけで積めては、
            #     「3回の判断を通した」の証明にならない）
            _wrote = []
            _keep_add = _oq.add
            try:
                _oq.add = lambda _p, title, detail: _wrote.append(title.split(":")[0])
                grow_result("zzz_g", True)          # ★まず0に戻す★
                ledger_once("zzz_g", "題", "中身")
                t("★★行き詰まっていないうちは台帳へ積まない★★"
                  "（★呼ぶ側が積みたがっても、控えが許さない★）",
                  _wrote == [])
                for _d in range(1, STUCK_ASK_LIMIT):
                    grow_result("zzz_g", False, "理由",
                                today=f"2026-08-{_d:02d}")
                ledger_once("zzz_g", "題", "中身")
                t("★★3回に届かないうちは台帳へ積まない★★"
                  "（★1〜2回目は2AIが決める段階★）", _wrote == [])
                grow_result("zzz_g", False, "理由",
                            today=f"2026-08-{STUCK_ASK_LIMIT:02d}")
                ledger_once("zzz_g", "題", "中身")
                t("★★3回目まで行ったら積む★★"
                  "（★積まないと、古い内容が黙って公開され続ける★）",
                  _wrote == ["zzz_g"])
                t("　★申告では通らない★＝控えが0でも積めてしまわない",
                  (grow_result("zzz_g", True) or True)
                  and (ledger_once("zzz_g", "題", "中身") or True)
                  and _wrote == ["zzz_g"])
            finally:
                _oq.add = _keep_add
            # ★★育成が書き込みまで通ったら、その機種の『育てる処理を止めています』の質問を閉じる★★（2026-11-12）
            #   ★本物の控えの関数を通す★（置き場は上で一時の場所へ向けてある）
            # ★★この区間は本番の控えへ戻したあとにあるので、自分で一時の置き場へ向ける★★（2026-11-12）
            #   ★向け直さずに本番の控えへ試験の行を288件書いていた（mutation_check の写しも本番の控えを使う）★
            _real_q = _oq.STORE
            _real_q_before = _real_q.read_bytes() if _real_q.exists() else None
            _oq.STORE = _oq.Path(tempfile.mkdtemp()) / "owner_questions.json"
            _qa = _oq.add(_oq.STORE, f"zzz_q: {STUCK_TITLE}", "詰まった")
            _qb = _oq.add(_oq.STORE, f"zzz_q: {DEMOTE_TITLE}", "降りる")
            _qc = _oq.add(_oq.STORE, f"zzz_other: {STUCK_TITLE}", "別の機種")
            _qd = _oq.add(_oq.STORE, "zzz_q: 別の題", "育成以外の質問")
            grow_result("zzz_q", True)
            t("★★下見の段（grow_result）では質問を閉じない★★（Codexの指摘＝書き込み前に閉じると失敗しても閉じたまま）",
              _qa in [i["id"] for i in _oq.pending(_oq.STORE)])
            _cl = _close_stuck_questions("zzz_q")
            _open = [i["id"] for i in _oq.pending(_oq.STORE)]
            t("★★その機種の『育てる処理を止めています』の2つの題を閉じる★★（2AIで片づいたのに同じ質問が3回メールされた）",
              sorted(_cl) == sorted([_qa, _qb]) and _qa not in _open and _qb not in _open)
            t("　ほかの機種の質問・育成以外の題の質問は閉じない", _qc in _open and _qd in _open)
            _oq.STORE = _real_q
            t("★★質問を閉じる試験は本番の控えに書かない★★（2026-11-12＝288件の試験の行が本番に残り、番人のメールに載るところだった）",
              (_real_q.read_bytes() if _real_q.exists() else None) == _real_q_before)
            import inspect as _ins_q
            # ★この区間は globals()["_main"] を差し替えているので、取り込み時に控えた本物（main.__wrapped__）を見る★
            _src_main = _ins_q.getsource(main.__wrapped__)
            t("★★閉じるのは --apply が通った2か所だけ（書けた／読み比べて足すものが無い）・下見の段では呼ばない★★",
              _src_main.count("_close_stuck_questions(a.slug)   # ★読み比べて足すものが無い") == 1
              and _src_main.count("_close_stuck_questions(a.slug)       # ★書けた★") == 1
              and "_close_stuck_questions" not in _ins_q.getsource(grow_result)
              and "_close_stuck_questions" not in _ins_q.getsource(plan_one))
            # ★★読めていない出典がある日は数えない★★（2026-10-12）
            _a3u = grow_result("zzz_s", False, "理由", today="2026-08-03",
                               count=False)
            t("★★読めていない出典がある日は、3回に数えず2AIへ聞くだけ★★"
              "（控えが一時的に切れただけの日に運営者へ届いていた＝見える子ちゃん）",
              _a3u["do"] == "ask" and _a3u["round"] == 2
              and "読めていない出典" in _a3u["text"])
            # ★★ただし読めていない日が続いたら運営者へ★★（Codex review226 のP2）
            _uu = [grow_result("zzz_u", False, "理由", count=False,
                               today=f"2026-09-{d:02d}") for d in range(1, 8)]
            _uu_same = grow_result("zzz_u2", False, "理由", count=False,
                                   today="2026-09-01")
            _uu_same = grow_result("zzz_u2", False, "理由", count=False,
                                   today="2026-09-01")
            t("★★読めていない日が7日続いたら運営者へ回す★★"
              "（★ずっと読めない出典が1つある機種が、永久に届かなくなるのを防ぐ★）",
              [a["do"] for a in _uu] == ["ask"] * 6 + ["ledger"]
              and "7日続き" in _uu[-1]["detail"])
            t("　同じ日に何度動いても1日と数える", _uu_same["do"] == "ask")
            _wrote_u = []
            _keep_add_u = _oq.add
            _oq.add = lambda store, title, detail: _wrote_u.append(title)
            try:
                ledger_once("zzz_u", "題", "中身")
            finally:
                _oq.add = _keep_add_u
            t("　★運営者へ回す関数も、読めていない日の数で通す★"
              "（★回数の控えだけを見ると、7日続いても黙って届かない★）",
              _wrote_u == ["zzz_u: 題"])
            # ★★運営者へ回したら回数を0に戻す★★（2026-10-14・見える子ちゃん n=5 のまま）
            _after_u = grow_result("zzz_u", False, "理由", today="2026-09-20")
            _after_u2 = grow_result("zzz_u", False, "理由", count=False,
                                    today="2026-09-21")
            t("★★運営者へ回したら回数を0に戻し、また2AIが3回試してから回す★★"
              "（★戻さないと、答えのあとも詰まるたびに1日目からすぐ運営者へ届く★）",
              _after_u["do"] == "ask" and _after_u["round"] == 1
              and _after_u2["do"] == "ask")
            # ★実例と同じ形＝回数（n）を3日積んでから回す★（Codex review231：上の試験は n=0 のまま）
            for _dd in ("2026-09-10", "2026-09-11", "2026-09-12"):
                grow_result("zzz_n", False, "理由", today=_dd)
            _wrote_n = []
            _keep_add_n = _oq.add
            _oq.add = lambda store, title, detail: _wrote_n.append(title)
            try:
                ledger_once("zzz_n", "題", "中身")
            finally:
                _oq.add = _keep_add_n
            _next_n = grow_result("zzz_n", False, "理由", today="2026-09-13")
            t("★★回数（n）を3日積んで運営者へ回したら、翌日は1回目から数え直す★★",
              _wrote_n == ["zzz_n: 題"] and _next_n["do"] == "ask"
              and _next_n["round"] == 1)
            # ★質問を控えられなかったときは戻さない★（翌日また回す）
            for _dd in ("2026-09-10", "2026-09-11", "2026-09-12"):
                grow_result("zzz_f", False, "理由", today=_dd)

            def _fail_add(store, title, detail):
                raise OSError("書けない")
            _oq.add = _fail_add
            try:
                ledger_once("zzz_f", "題", "中身")
            finally:
                _oq.add = _keep_add_n
            t("　質問を控えられなかったときは回数を戻さない（翌日また運営者へ回す）",
              _stuck_count("zzz_f") == 3
              and grow_result("zzz_f", False, "理由", today="2026-09-13")["do"] == "ledger")
            _a3 = grow_result("zzz_s", False, "理由", today="2026-08-03")
            t("★★3回目でだけ人へ報告する★★",
              _a3["do"] == "ledger" and _a3["round"] == STUCK_ASK_LIMIT)
            t("　機種ごとに数える（よその失敗を持ち越さない）",
              grow_result("zzz_other", False, "理由",
                          today="2026-08-03")["round"] == 1)
            t("★うまく育ったら0に戻す（昔の失敗を数え続けない）★",
              grow_result("zzz_s", True)["do"] == "ok"
              and grow_result("zzz_s", False, "理由",
                              today="2026-08-04")["do"] == "ask")
        finally:
            globals()["STATE_PATH"] = _keep_sp
            import shutil as _sh_s
            _sh_s.rmtree(_dir_s, ignore_errors=True)

        t("★★登場時期が分からないときは積む（安全側）★★",
          not _not_yet(""))
        t("　日として短すぎる値は通さない", _rel("2026-08", "2026-08-1"))
        # ★★identity の不変検査も同じ規則で動く★★（台帳#441・対照実験）
        t("★★身元の検査でも、月だけ→日まで は止めない★★"
          "（ここが片側だけ残っていて garei_zero_re が育たなかった）",
          identity_same({"market_release_date": "2026-08"},
                        {"market_release_date": "2026-08-17"}) == [])
        t("　身元の検査でも、別の月なら止める",
          identity_same({"market_release_date": "2026-08"},
                        {"market_release_date": "2026-09-01"}) != [])
        t("　身元の検査でも、日付が短くなる方向は止める",
          identity_same({"market_release_date": "2026-08-17"},
                        {"market_release_date": "2026-08"}) != [])
        t("　登場年月いがいの項目は、いままでどおり食い違いで止める",
          identity_same({"manufacturer_id": "a"},
                        {"manufacturer_id": "b"}) != [])
    finally:
        globals()["_log"] = _keep_log
        globals()["_main"] = _keep_inner
        sys.argv = _keep_argv

    # ★★廃止した決まり文句の免除★★（2026-09-01・台帳#538）
    #   ★実害★＝2026-08-26に言い換えたとき新しい方を足し忘れ、
    #   その文を持つ既存記事（prskkm / ssb1）が**永久に育たなかった**。
    t("★★廃止した決まり文句は、比べる単位に数えない★★"
      "（数えると『内容が消えた』と判定され、永久に育たなくなる）",
      all(_pending_check(x) for x in RETIRED_BOILERPLATE))
    t("　ふつうの本文は今までどおり数える（箱ごと免除していない）",
      not _pending_check("天井は1200Gです"))
    # ★★基本スペックは、本文でも表でも同じに数える★★（2026-09-01・台帳）
    #   ★これが無いと★＝新台13機種を表へ移した瞬間に
    #   「前に載っていた内容が消えた」と判定され、**全部が永久に育たなくなる**
    #   （今日直した prskkm / ssb1 とまったく同じ事故）。
    _SB = {"sections": [{"title": "基本スペック", "body": [
        "**機種名**：テスト機", "**機械割**：97.9%〜112.1%",
        "**登場時期**：2026年8月3日",
        "**50枚あたりのゲーム数**：未確認（確認でき次第掲載します）"]}]}
    _ST = {"sections": [{"title": "基本スペック", "type": "table",
                         "tables": [{"headers": ["項目", "内容"], "rows": [
                             ["機種名", "テスト機"],
                             ["機械割", "97.9%〜112.1%"],
                             ["登場時期", "2026年8月3日"],
                             ["50枚あたりのゲーム数",
                              "未確認（確認でき次第掲載します）"]]}]}]}
    t("★★本文を表へ移しても、比べる単位は同じ★★"
      "（違うと13機種が永久に育たなくなる）",
      _units(_SB) == _units(_ST))
    t("　確定して載っている数も同じ",
      confirmed_count(_SB) == confirmed_count(_ST))
    t("　未確認の行は、本文でも表でも数えない",
      not any("未確認" in str(u) for u in _units(_ST)))
    t("　登場時期は、本文でも表でも比べない"
      "（identity_same と release_refined が守っている）",
      not any("登場時期" in str(u) for u in _units(_ST)))
    _ST2 = {"sections": [{"title": "基本スペック", "type": "table",
                          "tables": [{"headers": ["項目", "内容"], "rows": [
                              ["機種名", "テスト機"],
                              ["機械割", "99.9%〜112.1%"]]}]}]}
    t("★★値を1つ変えたら、今までどおり違うものとして扱う★★",
      _units(_SB) != _units(_ST2))
    t("　基本スペック以外の表は、いままでどおりの形で数える",
      any(u[0] == "table" for u in _units(
          {"sections": [{"title": "設定示唆まとめ", "type": "settei",
                         "tables": [{"label": "x", "headers": ["a", "b"],
                                     "rows": [["1", "2"]]}]}]})))
    t("　太字でない行は、基本スペックでも今までどおり本文として数える",
      any(u[0] == "body" for u in _units(
          {"sections": [{"title": "基本スペック",
                         "body": ["これは文章です。"]}]})))

    t("★まだ作っている文を免除していないか（機械が探す）★",
      retired_boilerplate_problems() == [])
    # ★★見つける側の道も通す★★（2026-09-01・壊し方の確認で判明）
    #   ★「1件も見つからない」だけを見ていると、探す処理を消しても緑★
    t("★★まだ使われている文を免除に入れたら、機械が見つける★★"
      "（見つからない側だけ試すと、探す処理を消しても緑だった）",
      retired_boilerplate_problems(["def build_detail("]) != [])
    t("　どこにも無い文なら何も言わない",
      retired_boilerplate_problems(["この文はどこにもありませんZZZ"]) == [])
    _generated_target_tests(t)
    _carry_full_tests(t)
    _carry_mode_tests(t)
    _counter_kept_tests(t)
    _carry_written_tests(t)
    _carry_meta_tests(t)

    print(f"\n{ran[0]}/{ran[0]} 合格" if ok else "\n不合格あり")
    return 0 if ok else 1


def main() -> int:
    """★取りに行った回数を、実行のどこで終わっても必ず残す★

    （2026-08-16・依頼222の指摘2）
    育てる処理は page_probe からも外へ出る。ここで戻さないと、
    **この経路で増えた回数がプロセスの終わりに消える**。
    """
    _is_selftest = "--selftest" in (sys.argv[1:] or [])
    import new_machine_watch as _nwg
    _nwg.budget_reset()
    try:
        return _main()
    finally:
        if not _is_selftest:
            _log(f"取りに行った回数: {_nwg.FETCH_BUDGET['used']} 回"
                 f"（上限 {_nwg.FETCH_BUDGET['limit']} 回 / 転送 "
                 f"{_nwg.FETCH_COUNT.get('redirect', 0)} 回 / 控えで済んだ "
                 f"{_nwg.FETCH_COUNT.get('cached', 0)} 回）")


def _main() -> int:
    ap = argparse.ArgumentParser(description="新台経路の機種を育てる")
    ap.add_argument("--slug")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--accept-loss", help="2AIの『落としてよい』の決定ファイル")
    ap.add_argument("--accept-identity", help="2AIの『同じ機種の表記の変化』の決定ファイル")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.accept_loss:
        return accept_loss(a.accept_loss)
    if a.accept_identity:
        return accept_identity(a.accept_identity)
    rows = _read_rows()
    # ★今日見る分だけを選ぶ★（2026-08-13・台帳#346）
    #   毎朝すべてをフル確認すると1機種8分×機種数かかる。
    #   導入日からの距離で間隔を変える（設定＝grow-machine-frequency.json）。
    _today = _dt.date.today()
    _seen = last_checked()
    _broken = []
    tg = targets(rows, _today, _seen, broken=_broken, tried=last_tried())
    if not a.slug:
        _all = targets(rows)
        # ★全部の名前を出す★（2026-11-25・Codexの指摘＝直す前は先頭10件だけで、手順書は「出た対象を順に処理」）
        print(f"育てる対象: {len(tg)}機種 " + " ".join(tg))
        if len(_all) > len(tg):
            print(f"（{len(_all) - len(tg)}機種は今日は見ません＝"
                  f"導入日から遠いので間隔を空けています）")
        # ★★外した機種は必ず出す★★（2026-08-27・Codexの指摘13）
        for _b in _broken:
            print("  ★判定書が壊れていて候補から外しました★ " + _b)
        # ★★機種名なしの --apply をはっきり断る★★（Codexの指摘12）
        #   ★直す前は対象を並べて exit 0★＝
        #   「やったつもりで1機種も書いていない」が成功に見えた。
        if a.apply:
            print("★機種名がありません★ --apply は1機種ずつです"
                  "（python scripts/grow_machine.py --slug <機種> --apply）")
            return 2
        return 0
    # ★試した日★（先に見る組の中の順番・targets）＝下見でも控える（Codexの2回目の指摘＝手順は下見→claim→--apply の順で、
    #   下見や受け付けで止まった機種に日付が付かず、毎朝先頭に残った）
    mark_tried(a.slug, _dt.date.today())
    got = plan_one(a.slug)
    # ★次回の様子見のための控えは「材料まで見に行けた」ときだけ★
    #   （2026-08-14・依頼185のP1）失敗した回の顔ぶれで上書きすると、
    #   一時的に一部しか見つからなかっただけで**出典の集合が縮む**。
    #   ★変化を見つけたページの基準も、ここまで来てから進める★
    #   （その場で進めると、確認に失敗しても翌日は「変化なし」になる）
    # ★★2AIに聞くことを必ず出す★★（2026-08-26）
    #   ★止まる理由そのものが質問になっている★ので、
    #   材料が集まらなかった回ほど大事。出さないと誰も答えられない。
    for _q in got.get("questions") or []:
        # ★★切らない★★（2026-09-05・Codexの指摘4）＝
        #   200字で切っていたので、★記録の書き方が丸ごと消えていた★
        #   （型の質問は335字あり `--official-url <公式URL` で切れる）。
        #   読む相手は2AIなので、長さより**欠けないこと**が大事。
        print("  ★2AIに聞くこと: " + str(_q.get("text") or _q))
        # ★読む先が本文に入っていないときだけ、別に並べる★
        #   （2026-09-08・Codexの補足）★直す前は必ず二重に出していた★＝
        #   下位ページを入れた今は80本が2回並び、長さが倍になる。
        _txt_q = str(_q.get("text") or "")
        for _u in (_q.get("urls") or []):
            if str(_u) not in _txt_q:
                print("      読む先: " + str(_u))
    for _n in got.get("notes") or []:
        print("  （お知らせ）" + _n)
    # ★★導入日が「月だけ」→「日まで」分かったら、登録も直す★★
    #   （2026-08-29・運営者の指示／Codexの指摘を受けて作り直した）
    #   ★下見では書かない★／★鍵の中で書く★／
    #   ★書いた回はそこで終わる★＝計画の指紋と食い違うため。
    #   次の実行が新しい日付で計画し直し、そこから新しい間隔で回る。
    _rr = got.get("release_refine") or {}
    if _rr and a.apply:
        with _pub._OnlyOne():              # ★書き込みは同時に2つ走らせない★
            # ★計画のあとに導入カレンダーの日付への2AIの判断が変わっていたら書かない★（Codex review424）
            if not verdict_unchanged(got):
                _ok_rr, _why_rr = False, "計画のあとに導入カレンダーの日付への2AIの判断が変わりました（もう一度動かしてください）"
            else:
                _ok_rr, _why_rr = refine_release_date(
                    a.slug, _rr.get("old") or "", _rr.get("new") or "")
        if _ok_rr:
            print("  " + _why_rr + "／次の実行から新しい間隔で見ます")
            _log(f"{a.slug}: {_why_rr}")
            return 0
        if _why_rr:
            print("  ★導入日を細かくできません★: " + _why_rr)
            _log(f"{a.slug}: 導入日を細かくできません: {_why_rr}")
            return 1
    elif _rr:
        print(f"  （下見）導入日が細かく分かっています"
              f"（{_rr.get('old')} → {_rr.get('new')}）"
              "／--apply で登録を直します")
    if got.get("checked") and got.get("source_urls"):
        remember_sources(a.slug, got["source_urls"])

    def _absorbed():
        """★見たページの基準を進めてよいか★（2026-08-14・依頼190のP1④）

        以前は「材料まで見に行けた（checked）」だけで進めていたので、
        **その後で失敗しても・下見だけでも**基準が進み、
        次の日は「変化なし」で見送れてしまった＝変化を永久に取りこぼす。
        進めてよいのは次の2つだけ。
          ・実際に書けた
          ・最後まで読み比べて「足すものが無い」と分かった
        """
        if not (a.apply and got.get("checked") and got.get("probe_rows")):
            return False
        # ★★指紋を控えるのはここだけ★★（2026-09-06・Codexの指摘1）
        #   ＝「実際に書けた」「読み比べて足すものが無い」と
        #   分かった時にしか通らない場所。
        return confirm_and_remember(got["probe_rows"], a.slug)
    # ★控えるのは「書き込む実行」で「最後まで成立した」時だけ★
    #   （2026-08-13・依頼181のP1／依頼182のP1で条件を狭めた）
    #   ・下見で控えると、書いていないのに次の予定日まで候補から外れる
    #   ・材料が増えていた機種は、実際に書けたのを見てから控える
    #     （書込み前の監査で止まった／指紋が食い違った／書いたあと戻した、
    #      のどれでも「確認できた」ことにはならない）
    #   ★変化なしで正常に終わった時は控えてよい★＝見に行けているため。
    if got["problems"]:
        if a.apply and got.get("nothing_new_only"):
            # ★調べたが足すものが無かった＝正常に終わっている★
            #   （以前の条件 `was == now` は、problems があるときは
            #     now が None のままなので**一度も成立しなかった**）
            # ★見送った項目がある回は、見た日を進めない★（2026-11-25・Codexの指摘4＝見送りの印だけ
            #   書けなかったとき、間隔の7日待ちに戻らないように）
            if not got.get("cv_gone"):
                mark_checked(a.slug, _dt.date.today())
            _absorbed()
            # ★★指紋は probe_rows の有無に関係なく控える★★
            #   （2026-09-06・Codexの指摘4）＝軽い様子見をしていない日は
            #   `_absorbed()` が False で、正しく終わっても控えられず
            #   次回もう一度ぜんぶやり直していた。
            remember_after_write(a.slug, got.get("cv_used") or "")
            _close_stuck_questions(a.slug)   # ★読み比べて足すものが無い＝内容は再現できている★
        print("できません:")
        for p in got["problems"]:
            print("  -", p)
        return 1
    print(f"{a.slug}: {got['was']} → {got['now']} "
          f"/ 事実 {len((got['machine'].get('page_decision') or {}).get('claims') or [])}件")
    if not a.apply:
        print("（下見です。書き込むには --apply）")
        return 0
    r = apply_one(got)
    # ★書く直前の確認で新しく出た問いも出す★（2026-11-24・Codexの指摘2）
    for _n in r.get("notes") or []:
        print("  （お知らせ）" + str(_n))
    for _q in r.get("questions") or []:
        print("  ★2AIに聞くこと: " + str((_q or {}).get("text") if isinstance(_q, dict) else _q))
    # ★書けたときだけ控える★（依頼182のP1）
    if not r["problems"]:
        if not r.get("cv_gone"):
            mark_checked(a.slug, _dt.date.today())   # ★見送った項目がある回は見た日を進めない★（Codexの指摘4）
        _absorbed()
        # ★★指紋は probe_rows の有無に関係なく控える★★（Codexの指摘4）
        #   ★書く直前に見送った項目がある回は控えない★（Codexの8回目の指摘3）
        if not r.get("cv_gone"):
            remember_after_write(a.slug, got.get("cv_used") or "")
        _close_stuck_questions(a.slug)       # ★書けた★
    for p in r["problems"]:
        print("  -", p)
    if r["wrote"]:
        print("書きました: " + " ".join(os.path.relpath(x, BASE).replace(os.sep, "/")
                                         for x in r["wrote"]))
    return 1 if r["problems"] else 0


# ★中身を見に来たら元の関数を返す★（2026-08-16・依頼222）
main.__wrapped__ = _main


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except _sj.SafeJsonError as e:
        print(f"★入力データが読めません: {e}★")
        raise SystemExit(1)
