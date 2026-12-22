"""add_machine_health.py — 新台追加タスクが健全に動いたかを朝いちで点検する。

★なぜ要るか★
  無人で動くので、翌朝ログを開いて自分で読むのは手間だし見落とす。
  「見るべき5点」を機械が代わりに見て、要るときだけ知らせる。

★見る6点（台帳 #176／⑥は2026-08-22追加）★
  ① 「開始★」と「終了★」が対で出ているか（片方だけならサイレント死）
  ② 各社の状態が OK 以外になっていないか（FETCH_FAILED / PARSE_SUSPECT）
  ③ 残存率が下がっていないか（一覧の作りが変わった兆候）
  ④ 「前回の公開が途中で終わっています」が出ていないか
  ⑤ ★導入3日前を過ぎても記事にできていない機種★（🔴・2026-10-02 運営者の指示）
  ⑥ ★機種ページは分かっているのに、何度やっても記事にできていない機種★
     （2026-08-22追加。5日連続で公開0件だったのに誰も気づかなかったため）

使い方:
    python scripts/add_machine_health.py             # 昨日ぶんを見る
    python scripts/add_machine_health.py --date 2026-08-01
    python scripts/add_machine_health.py --selftest
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date, timedelta

# ★★自分の出力の文字の扱いを固定する★★（2026-08-31・Codexの指摘P1）
#   ★Codexは「番人のSTEP 2.4が落ちる」と言ったが、再現しなかった★＝
#   `check_stuck()` が `publish_new_machine` を取り込み、
#   その**取り込みの副作用**で stdout が utf-8 になっていたから。
#   ＝★他人の取り込みに寄りかかっていた★ので、
#     取り込む順番が変わった日に黙って落ちる。
#   実際 `--selftest` は先に印を出すので、直す前は落ちていた。
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:              # noqa: BLE001
        pass                       # ★書けなくても点検は続ける★

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "scripts"))

LOG_DIR = os.path.join(os.path.expanduser("~"), "Documents", "uchidokoro", "logs")

# ★★導入日のこの日数前を過ぎても記事にできていなければ🔴で知らせる★★
#   （2026-10-02・運営者「導入日3日前になっても情報がない時は私にメールで」
#     「黄色じゃないよ それは赤にして」）
#   ★それより前は知らせない★＝導入前は出典に情報が無いのが当たり前。
OWNER_ALERT_DAYS = 3
# ★🔴の行の頭★＝main が見て終了コード2を返し、番兵が🔴メールにする。
RED = "🔴 "
# ★機種ページが分かっているのに作れていない回数のしきい値★（2026-08-22）
#   毎晩1回挑むので、7回＝1週間ぶん詰まっている状態。
#   ★実測（2026-08-22）★ q_0001=13回 / q_0004=20回 だった。
STUCK_TRIES = 7
# ★同じ理由で続けて止まった回数のしきい値★（2026-08-22・Codexの助言）
#   ★主監視はこちら★＝機種ごとに見るので、他の機種が公開されていても
#   「1機種だけ永久に止まっている」を見つけられる。
#   2回＝1回だと正常な未成立（名鑑にまだ載っていない等）が多すぎ、
#   3回だと夜間タスク3回ぶんを失って遅い。
BLOCKER_STREAK = 2
# ★このタスクを動かし始めた日★（それより前は「ログが無い」のが当たり前）
FIRST_RUN_DATE = "2026-07-31"


START_MARK = "★新台追加タスク 開始★"
END_MARK = "★新台追加タスク 終了★"


def spillover_ends(next_text: str) -> int:
    """★翌日のログの頭にある「終了」の数★（2026-09-03）

    新台タスクは 23:30 に始まり、明け方まで走る。
    ★その日のログだけで開始と終了を対にすると、
      23:55以降に始まった回は必ず「終了が無い」ように見える★
    （番兵が自分で気づいて報告してきた死角）。

    ★数えるのは「最初の開始より前にある終了」だけ★＝
    翌日ぶんの終了まで数えると、本物の途中死を見逃す。
    """
    t = str(next_text or "")
    head = t.split(START_MARK, 1)[0] if START_MARK in t else t
    return head.count(END_MARK)


def pair_problem(day: str, text: str, next_text) -> str:
    """★開始と終了が対になっているか★（対でなければ理由を返す）

    ★`next_text` が None ＝翌日のログが無い★
      → 今までどおり「止まっています」と言う（fail-closed）。
      ★見えないものを「大丈夫」にしない★
      ★それを守っているのは `spillover_ends` が 0 を返すこと★
      （2026-09-03。ここに `next_text is not None` を書いていたが、
        壊し方の道具が「消しても何も赤くならない」と教えてくれた
        ＝**効いていない条件**だった。残すと守っていると読み違える）。
    """
    starts = str(text or "").count(START_MARK)
    if starts == 0:
        return f"{day}: 開始の記録がありません"
    # ★★最初の開始より前にある終了は、前の晩の回のもの★★（2026-12-08）
    #   ＝前の晩に 23:55 ごろ始まった回の終了が、この日のログの頭に入る。
    #   数えると「開始3回・終了4回（途中で止まっています）」になっていた
    #   （12/07。番兵が毎回「日付またぎの数え違い」と書き添えていた）。
    #   その終了は前の日の点検が `spillover_ends` で数えている。
    ends = str(text).split(START_MARK, 1)[1].count(END_MARK)
    if starts == ends:
        return ""
    if starts > ends:
        # ★日をまたいだぶんだけを足す★（翌日ぶんの終了は数えない）
        #   ★翌日のログが無いときは 0 が返るので、そのまま報告になる★
        if ends + spillover_ends(next_text) >= starts:
            return ""
    return (f"{day}: 開始 {starts} 回に対して終了 {ends} 回"
            "（途中で止まっています）")


def log_path(day: str) -> str:
    return os.path.join(LOG_DIR, f"add_machine_{day}.log")


def check_log(day: str) -> list:
    """その日のログを読んで、気になる点を返す。"""
    if day < FIRST_RUN_DATE:
        return []          # ★動かし始める前のことは言わない★
    path = log_path(day)
    if not os.path.isfile(path):
        return [f"{day} のログがありません（タスクが動いていない可能性）"]
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    ng = []
    # ★★翌日のログも見る★★（2026-09-03）＝タスクは 23:30 に始まるので、
    #   最後の回の「終了」は日をまたいで翌日のログに入る。
    #   ★その日だけで対にすると、必ず「途中で止まっています」になる★
    #   （番兵が自分で気づいて報告してきた死角）。
    _nx = None
    try:
        _d = date.fromisoformat(day) + timedelta(days=1)
        _np = log_path(_d.isoformat())
        if os.path.isfile(_np):
            with open(_np, encoding="utf-8", errors="replace") as f:
                _nx = f.read()
    except Exception:                      # noqa: BLE001
        _nx = None                         # ★読めなければ今までどおり報告★
    _pp = pair_problem(day, text, _nx)
    if _pp:
        ng.append(_pp)
    for m in re.finditer(r"見張り (\S+): 状態=(\S+)", text):
        if m.group(2) not in ("OK", "FIRST_TIME"):
            ng.append(f"{day}: {m.group(1)} が {m.group(2)}（一覧を読めていません）")
    for m in re.finditer(r"見張り (\S+):.*残存率=([0-9.]+)", text):
        try:
            if float(m.group(2)) < 1.0:
                ng.append(f"{day}: {m.group(1)} の残存率が {m.group(2)}"
                          "（一覧の作りが変わった兆候）")
        except ValueError:
            pass
    # ★★導入日から60日たって待ち行列から外した機種があれば知らせる★★
    #   （2026-10-02・Codex review201）＝ログに1行残るだけだと誰も気づかない。
    #   ★文章は読まず、符丁だけを数える★
    #   ★その晩のぶんだけ数える★＝その日のログは「始まり」から後、
    #   翌日のログは次の「始まり」より前（日をまたいだ部分）。Codex review202。
    _night = (text.split(START_MARK, 1)[1] if START_MARK in text else "") \
        + ((_nx or "").split(START_MARK, 1)[0])
    #   ★やり直せない理由で外したものは🔴★（Codex review203）＝その機種はもう
    #   自動では記事にならない。導入直前に外れた晩も🔴にするため、理由を問わず赤。
    for _code, _what, _mark in (("[PENDING_GAVE_UP]",
                                 "導入日から60日たっても記事にできず、待ち行列から外した", ""),
                                # ★DMMの機種ページが無く、2AIが消えた機種と決めたので外した★（2026-11-15・pending_same.py）
                                ("[PENDING_PAGE_GONE]",
                                 "DMMの機種ページが無くなっていて、2AIが消えた機種と決めたので待ち行列から外した", ""),
                                ("[PENDING_PERMANENT_BLOCK]",
                                 "やり直しても記事にできない理由で、待ち行列から外した", RED)):
        _n = _night.count(_code)
        if _n:
            ng.append(f"{_mark}{day}: {_what}新台が {_n} 件あります"
                      "（その晩のログに名前と理由）")
    if "前回の公開が途中で終わっています" in text:
        # ★いま残っているかどうかで判断する★（2026-07-31・自分で気づいた）
        #   ログは「そのとき出た」記録なので、既に戻してあっても残る。
        #   ログだけで判定すると、解決済みの話を毎日蒸し返してしまう。
        import publish_new_machine as _pub
        if _pub.unfinished():
            ng.append(f"{day}: 公開が途中で終わっています"
                      "（--recover --apply で戻してください）")
    return ng


# ★★導入がまだ先で、世の中に情報が無いだけの止まり方★★（2026-08-30・台帳#507）
#   ★うちの都合ではないので、導入が近づくまで知らせない★
#   ここに無い符丁（サイト監査・公開の関所・取得の失敗・控えが読めない）は
#   **うちの都合**なので、導入がどれだけ先でも知らせる。
PRE_RELEASE_QUIET = ("NO_MATERIAL", "NOT_ENOUGH_DIRECTORIES",
                     "MODEL_CODE_MISSING",
                     # ★導入前のメーカー照合待ち★（2026-10-04）＝相手のページが全項目
                     #   「調査中」の間は、2AIで割れても足す材料が無く、夜のタスクは
                     #   回数を使わずに待つ（手順書の決まり）。毎朝🟡が出ていた
                     #   （L聖闘士星矢・8回）。★3日前を過ぎれば理由を問わず🔴★
                     "MAKER_REVIEW_PENDING",
                     # ★導入日の2AIの判断を待っている・未定・保留★（代役 review447）＝遠いあいだは夜が待つのが正常。
                     #   3日前を過ぎれば上の道で🔴・🟡を決める
                     #   ★答え待ち（RELEASE_ASK_2AI）は入れない★＝2AIが答えないのはうちの都合（代役 review448）
                     "RELEASE_HOLD", "RELEASE_TBD")


def far_from_release(release: str, today=None,
                     days: int = OWNER_ALERT_DAYS) -> bool:
    """★導入まで、まだ十分に先か★（2026-08-30・台帳#507）

    ★読めない日付では黙らない★（fail-loud）＝
    silence する側の判断なので、分からないときは知らせるほうへ倒す。
    ★月までしか分からない導入日は、その月の1日で見る★＝
    いちばん早い可能性で判断する（黙る期間を短いほうへ倒す）。
    """
    import datetime as _dt
    t = str(release or "").strip()
    if len(t) == 7:
        t += "-01"                      # ★いちばん早い日で見る★
    if len(t) != 10:
        return False
    try:
        d = _dt.date.fromisoformat(t)
    except ValueError:
        return False
    now = today or _dt.date.today()
    if isinstance(now, str):
        try:
            now = _dt.date.fromisoformat(now)
        except ValueError:
            return False
    return now < d - _dt.timedelta(days=days)


def check_pending(today=None) -> list:
    """★DMMのカレンダーにまだ載っていない控えが、導入3日前を過ぎていないか★

    （2026-10-02に作り直した）直す前は「見つけてから30日」で知らせていたが、
    導入前は待つのが当たり前なので毎朝おなじ機種が出ていた。
    ★機種ページが分かっているもの（READY）は check_stuck が見る★。
    """
    import pending_machines as _pend
    ng = []
    try:
        data = _pend.load()
    except Exception as e:                # noqa: BLE001
        return [f"待ち行列を読めません: {e}"]
    for it in _pend.due(data, all_states=True):
        if str(it.get("state") or "") == "READY" or it.get("release_tbd"):
            continue
        rel = _pend.release_of(it)
        if rel and not far_from_release(rel, today):
            ng.append(f"{RED}{it.get('name')} は導入日（{rel}）の"
                      f"{OWNER_ALERT_DAYS}日前を過ぎましたが、"
                      "DMMのカレンダーにまだ載らず記事にできていません")
    return ng


def check_stuck(today=None) -> list:
    """★★何度やっても記事にできていない機種がないか★★（2026-08-22新設）

    ★なぜ要るか（実際に5日間気づかなかった）★
      新台タスクは 8/17〜8/21 の5日連続で **1本も公開していない**のに、
      毎日エラーなく完走していた（STATUS: COMPLETED_NO_CHANGE）。
      うちは「静かなのが正常」なのでメールも来ず、番人も異常と見なさない。
      ＝★「異常なし」と「何も作れていない」を区別できていなかった★。

    ★ログの文章を読み取らない★（2026-08-22の判断）
      「公開なし: 候補4件すべて…」のような文はいつでも書き換わる。
      そこを読み取ると、文言を直しただけで見張りが壊れる。
      ★代わりに、待ち行列がすでに持っている数を見る★＝
      `tries`（その機種に何回挑んだか）は毎晩機械が増やしている。

    ★待っているだけの機種と、詰まっている機種を分ける★
      AWAITING_DMM_ID … DMMのカレンダーにまだ載っていない
                        ＝**待つのが正常**（うちの都合ではない）
      READY           … 機種ページは分かっている
                        ＝**材料さえ採れれば作れるはず**なのに作れていない
      前者は check_pending（日数）が見る。ここが見るのは後者だけ。

    実測（2026-08-22）＝q_0001 は13回、q_0004 は20回試して未達だった。
    """
    import pending_machines as _pend
    import release_verdict as _rv
    ng = []
    try:
        data = _pend.load()
    except Exception as e:                # noqa: BLE001
        return [f"待ち行列を読めません: {e}"]
    items = data.get("items") or {}
    rows = list(items.values()) if isinstance(items, dict) else list(items)
    for it in rows:
        if not isinstance(it, dict):
            continue
        if str(it.get("state") or "") != "READY":
            continue          # まだカレンダーに載っていない＝待つのが正常
        # ★★主監視：同じ理由で続けて止まっていないか★★
        #   （2026-08-22・Codexの指摘）
        #   ★全体の「公開0件」だけを見ていると足りない★＝
        #   他の機種が毎日1件ずつ公開される裏で、1機種だけ永久に止まっていても
        #   見つからない。★機種ごとに、同じ理由が続いた回数を見る★。
        #   Nは2＝1回だと「名鑑にまだ載っていない」等の正常な未成立が多すぎ、
        #   3回だと夜間タスク3回ぶんを失って遅い（Codexの助言）。
        streak = int(it.get("blocker_streak") or 0)
        code = str(it.get("last_blocker") or "")
        # ★機種ページで確かめた日付を先に読む★（Codex review423＝発見がカレンダーの古い日付で release_day を書き直し、
        #   機種ページが取れなかった晩に延期前の日付で🔴を出した）
        rel = _pend.alert_release(it)
        # ★★DMMが導入日を「未定」と書いている機種は知らせない★★（2026-10-02）
        #   導入が決まっていないので、情報が無いのは当たり前。
        #   ★見るのは印だけ★＝符丁（RELEASE_TBD）は導入日が決まった晩も
        #   次に止まるまで古いまま残るので、符丁で黙ると決まった機種まで隠れる。
        # ★機種ページに日付があり（page_release）「未定」の印が無い行は、release_tbd があっても機種ページの日付で見る★
        #   （2026-12-21・Codex review434 の3＝2AIが機種ページの日付を延期と記録した晩は release_tbd だけが付く。
        #   下で、その日付への2AIの判断を照会する＝取れない晩も、判断が CONFIRM に変わっても正しく知らせる）
        _page_tbd = bool(it.get("page_undecided") or (it.get("release_tbd") and not it.get("page_release")))
        if _page_tbd:
            # ★★ただし DMMのカレンダーが日付まで出しているなら、導入3日前から🔴★★（2026-11-10・代役の指摘＝
            #   機種ページは「未定」のまま、カレンダーには 12/7 導入と載っている新台が3機種あり、毎晩「未定」の印が
            #   付き直って記事づくりにも🔴にも乗らなかった）。カレンダーの日付は毎晩の発見（dmm_discover）が取り直している
            # ★導入日を受け取ったのが2日以内（今もカレンダーに載っている）で、導入日当日までだけ★（代役の指摘＝
            #   終わりが無く毎朝🔴が出続ける・カレンダーから消えた古い日付でも出ていた）
            # ★見るのはカレンダー専用の欄★（2026-12-20・Codex review420＝release_seen・release_day は機種ページの日付でも、
            #   毎晩の発見がカレンダーの日付で書き直しても動く）
            rel = str(it.get("calendar_day") or "")
            _seen = str(it.get("calendar_seen") or "")
            _td = str(today or date.today().isoformat())[:10]
            try:
                _fresh = bool(_seen) and _pend.calendar_fresh(rel, _seen, _td)     # ★夜と同じ1か所（代役 review449）★
            except ValueError:
                _fresh = False
            if len(rel) == 10 and _fresh and _td <= rel and not far_from_release(rel, today):
                # ★★カレンダーの日付だけでは🔴にしない★★（2026-12-20・運営者の判断「A」＝カレンダーはその1つだけでは足りない。
                #   ドラゴンズドグマ2は機種ページ「未定」・なな徹「2027/3/8」なのに、カレンダーだけ 12/21 のまま残り毎朝🔴が出た）。
                #   ★2AIが「その日付で正しい」と決めた（release_verdict の CONFIRM）ときだけ🔴★。
                #   決まっていなければ🟡で「2AIの判断待ち」を見せる。UNDECIDED（延期・未定と決めた）なら黙る
                _mid = re.match(r"^https?://p-town\.dmm\.com/machines/(\d{1,7})/?$", str(it.get("identity_url") or ""))
                # ★夜の記事づくりと同じ照会★（機種ページが年月を書いていたときの CONFIRM は効かせない・代役 review446）
                _v = _rv.month_verdict(_mid.group(1), rel, "", today=_td) if _mid else ""
                if _v == "CONFIRM":
                    ng.append(
                        f"{RED}{it.get('name')} は機種ページの導入日が「未定」のままですが、DMMのカレンダーでは"
                        f"{rel} 導入（2AIが正しいと確かめ済み）で、{OWNER_ALERT_DAYS}日前を過ぎても記事にできていません"
                        f"（{it.get('identity_url')}）")
                elif _v != "UNDECIDED":
                    ng.append(
                        f"{it.get('name')} は導入日が食い違っています（DMMのカレンダーは {rel}・機種ページは「未定」）。"
                        f"夜の新台タスクの2AIが、どちらが正しいかを決めるまで待っています（{it.get('identity_url')}）")
            continue
        # ★★一度外して、30日ごとの試し直しで戻した機種は🔴にしない★★（2026-11-10・Codexの指摘）＝
        #   導入から60日以上たった機種なので、ここを通すと戻した翌朝に毎回🔴になる。
        #   外したことは外した晩に知らせ済み（PENDING_GAVE_UP）。
        #   ★外すのは🔴だけ★（洗い出し2回目）＝直す前は「同じ理由で続けて止まる」などの🟡まで黙っていた。
        #   戻すとき回数を0にしている（pending_machines.revive）ので、戻したあとの止まり方だけで数える。
        # ★★導入3日前を過ぎても記事にできていない＝運営者へ🔴★★（2026-10-02）
        #   ★止まった理由は問わない★（Codex review200 の指摘）＝取得の失敗や
        #   うちの都合で止まっていても、読者から見れば「導入日に記事が無い」。
        # ★★導入日の根拠がDMMのカレンダーだけの行（機種ページで日付をまだ一度も確かめていない）は、2AIの判断で分ける★★
        #   （2026-12-20・Codex review425＝初めの晩に機種ページが取れないと、カレンダーの日付だけで🔴が出た。
        #   2AIが「未定」と決めていても出た）。CONFIRM＝🔴／UNDECIDED＝黙る／決まっていない＝🟡（夜の2AIへ問いが出る）
        #   ★根拠は「機種ページで確かめた日付（page_release）があるか」だけで見る★（Codex review426＝日付の一致で見ると、
        #   番号の移し替え・2行のまとめで calendar_day が消えたり別の行の日付が来たりして、カレンダーだけの🔴が戻った）。
        #   ★3日前の判定・判断の照会・知らせる文は同じ1つの日付で★（Codex review427＝12/28 への CONFIRM で 12/21 の🔴が出た）。
        #   その日付＝calendar_day（日まで）があればそれ、無ければ使う導入日
        _mid_c = re.match(r"^https?://p-town\.dmm\.com/machines/(\d{1,7})/?$", str(it.get("identity_url") or ""))
        #   ★機種ページが年月までのときも、日付はカレンダーのもの＝同じ扱い★（Codex review442 の2＝同じ月の古いカレンダーの日付で🔴が出た）
        _pr_h = str(it.get("page_release") or "")
        _cal_only = bool(_mid_c) and len(_pr_h) < 10
        _cal_raw = str(it.get("calendar_day") or "")
        #   ★機種ページが年月までなら、同じ月のカレンダーの日付だけ使う★（Codex review443 の4＝別の月の古い日付への判断で🔴が出た）
        #   ★別の月の日付でも、2AIの判断が効いていれば使う★（代役 review445＝判断したときの機種ページの年月が今と同じ CONFIRM、
        #   または UNDECIDED。夜の記事づくりの parse と同じ決まり＝release_verdict.month_verdict）
        #   ★夜の処理と同じく2日以内に見た日付だけ★（代役 review446＝カレンダーから消えた古い日付への CONFIRM で🔴が続いた）。
        #   ★機種ページが年月までなら、別の月の日付も使う（夜の2AIがその日付を確かめる）★＝判断は month_verdict で照会する
        _seen_cu = str(it.get("calendar_seen") or "")[:10]
        _td_cu = str(today or date.today().isoformat())[:10]
        # ★月が替わると、夜の発見は過ぎた月のカレンダーを読まない★（代役 review447）＝新しさは夜と同じ1か所で決める
        _fresh_cu = len(_cal_raw) == 10 and bool(_seen_cu) and _pend.calendar_fresh(_cal_raw, _seen_cu, _td_cu)
        _cal_use = len(_cal_raw) == 10 and _fresh_cu and (not _pr_h or len(_pr_h) == 7)
        #   ★使わないカレンダーの日付を、待ち行列の導入日（alert_release は同じ月のカレンダーの日付を返す）から拾い直さない★
        #   （代役 review446）＝機種ページが年月までなら、その年月で見る
        #   ★機種ページを一度も読めていない行も同じ★（代役 review447＝古いカレンダーの日付への CONFIRM で🔴が続いた）
        _rel_a = (_cal_raw if _cal_use else ((_pr_h if len(_pr_h) == 7 else rel[:7]) if _cal_raw and rel == _cal_raw else rel)) \
            if _cal_only else rel
        # ★★機種ページの日付に、2AIが延期・未定と記録していれば黙る★★（2026-12-21・ドラゴンズドグマ2＝機種ページが延期前の
        #   12/21 に戻った）。★機種ページを取れない晩もここで照会する★（Codex review434 の3）
        #   ★3日前の判定より先に見る★（Codex review436 の2＝機種ページの日付が遠いと、カレンダーの日付の🔴が出なかった）
        _td_pd = str(today or date.today().isoformat())[:10]
        if (not _cal_only and _mid_c and len(_rel_a) == 10
                and _rv.page_day_undecided(_mid_c.group(1), _rel_a,
                                           today=_td_pd)):
            # ★ただしカレンダーに別の新しい日付（2日以内に見た）があれば、その日付への2AIの判断で分ける★（Codex review435 の1）
            #   CONFIRM＝導入3日前から🔴／判断なし＝🟡（夜の2AIへ問いが出る）／UNDECIDED＝黙る
            _cd = str(it.get("calendar_day") or "")
            _cs = str(it.get("calendar_seen") or "")[:10]
            try:
                _cfresh = bool(_cs) and _pend.calendar_fresh(_cd, _cs, _td_pd)     # ★夜と同じ1か所（代役 review449）★
            except ValueError:
                _cfresh = False
            if len(_cd) == 10 and _cd != _rel_a and _cfresh and _td_pd <= _cd and not far_from_release(_cd, today):
                _vc = _rv.month_verdict(_mid_c.group(1), _cd, "", today=_td_pd)   # ★効いている判断で見る（代役 review447）★
                if _vc == "CONFIRM" and not it.get("revived_at"):     # ★戻した機種は🔴にしない（下と同じ）★
                    ng.append(
                        f"{RED}{it.get('name')} は導入日（DMMのカレンダーで {_cd}・2AIが正しいと確かめ済み）の"
                        f"{OWNER_ALERT_DAYS}日前を過ぎましたが、まだ記事にできていません"
                        f"（理由: {code or '記録なし'}／{it.get('identity_url')}）")
                elif _vc == "":
                    ng.append(
                        f"{it.get('name')} は導入日が食い違っています（DMMのカレンダーは {_cd}・機種ページは {_rel_a}＝"
                        f"2AIが延期と記録済み）。夜の新台タスクの2AIが、カレンダーの日付が正しいかを決めるまで待っています"
                        f"（{it.get('identity_url')}）")
            continue
        if _rel_a and not far_from_release(_rel_a, today) and not it.get("revived_at"):
            if _cal_only:
                _v_c = (_rv.month_verdict(_mid_c.group(1), _rel_a, _pr_h if len(_pr_h) == 7 else "",
                                          today=str(today or date.today().isoformat())[:10])
                        if len(_rel_a) == 10 else "")
                if _v_c == "UNDECIDED":
                    continue
                if _v_c != "CONFIRM":
                    # ★夜のタスクが問いを出すのは、カレンダーで見た日が新しい（2日以内）ときだけ★（Codex review428）＝_cal_use が見る
                    if _cal_use:                  # ★使ったカレンダーの日付のときだけ（Codex review444 の3）★
                        ng.append(
                            f"{it.get('name')} は、機種ページで導入日をまだ確かめられていません（DMMのカレンダーでは {_rel_a}"
                            f"{'・機種ページは ' + _pr_h + ' まで' if _pr_h else ''}）。"
                            f"カレンダーの日付だけでは🔴にしません。夜の新台タスクの2AIが、その日付で正しいかを決めます"
                            f"（理由: {code or '記録なし'}／{it.get('identity_url')}）")
                    else:
                        # ★カレンダーの日付も無い（番号の移し替えなどで消えた）ときは、2AIへの問いは出ていない★（Codex review427 の2）
                        ng.append(
                            f"{it.get('name')} は、いまのカレンダーでも機種ページでも導入日を確かめられていません"
                            f"（待ち行列に残っている導入日は {_rel_a}）。🔴にはしません。カレンダーか機種ページで読めた晩に確かめます"
                            f"（理由: {code or '記録なし'}／{it.get('identity_url')}）")
                    continue
            # ★機種ページの日付が延期前のまま残っていることがある★（2026-12-21・ドラゴンズドグマ2）＝夜の新台タスクの2AIが
            #   正しいかを確かめ、延期・未定と記録すれば（release_verdict の UNDECIDED）次の晩から「未定」扱いになって止まる
            ng.append(
                f"{RED}{it.get('name')} は導入日（{_rel_a}）の"
                f"{OWNER_ALERT_DAYS}日前を過ぎましたが、まだ記事にできていません"
                f"（理由: {code or '記録なし'}／{it.get('identity_url')}）"
                + ("／機種ページの日付が延期前のまま残っている場合は、夜の新台タスクの2AIが確かめて止めます"
                   if not _cal_only else ""))
            continue
        # ★★導入がまだ先で、情報が世に出ていないだけなら知らせない★★
        #   （2026-08-30・台帳#507）
        #   ★実測＝導入65日前の2機種が10回続けて出ていた★。
        #   このままだと導入日まで毎朝出続けて、本物の警告が埋もれる。
        if code in PRE_RELEASE_QUIET and far_from_release(_rel_a, today):   # ★同じ日付で見る（Codex review428）★
            continue
        if code and streak >= BLOCKER_STREAK:
            ng.append(
                f"{it.get('name')} が同じ理由で {streak} 回続けて止まっています"
                f"（理由: {code}／{it.get('identity_url')}）")
            continue          # 同じ機種を二重に挙げない

        # ★補助：理由が毎回変わっていても、長く作れていないなら知らせる★
        tries = int(it.get("tries") or 0)
        if tries >= STUCK_TRIES:
            ng.append(
                f"{it.get('name')} は機種ページが分かっているのに "
                f"{tries} 回作れていません（★材料が採れない理由を人が見てください★"
                f"／{it.get('identity_url')}）")
    return ng


def check_now() -> list:
    """いまのサイトの状態（目印・監査）。"""
    import publish_new_machine as _pub
    ng = []
    left = _pub.unfinished()
    if left:
        ng.append(f"公開が途中で終わっています（{left.get('slug')}）")
    ng += _pub.run_site_audit()
    return ng


# ---------------------------------------------------------------- selftest

# ★試験のためだけの入口★（2026-08-31）
#   ★取り込みより先に印だけ出す★＝`--date` を渡す道では
#   `check_stuck()` が `publish_new_machine` を取り込み、
#   その副作用で utf-8 になってしまうので、守りを外しても通ってしまう。
def _render_check() -> int:
    print("✅ ✗ ★")
    return 0


def selftest() -> int:
    results = []
    nl = chr(10)
    import tempfile

    def t(name, cond):
        results.append((name, bool(cond)))
        print(("✅" if cond else "❌") + " " + name)

    # ★★自分の出力を utf-8 に固定しているか★★（2026-08-31・Codexの指摘P1）
    #   ★子を cp932 で起こして確かめる★＝`sys.stdout.encoding` を見るだけでは
    #   試験にならない（呼び出し側が PYTHONIOENCODING=utf-8 を渡していれば、
    #   守りを外しても通ってしまう＝罠④）。
    import subprocess as _sp0
    _env0 = dict(os.environ, PYTHONIOENCODING="cp932")
    _env0.pop("PYTHONUTF8", None)
    _r0 = _sp0.run([sys.executable, os.path.abspath(__file__),
                    "--render-check"],
                   capture_output=True, env=_env0)

    def _utf8_ok(b):
        try:
            txt = (b or b"").decode("utf-8")
        except Exception:                  # noqa: BLE001
            return False
        return any(ord(c) > 127 for c in txt)

    t("★★自分の出力を utf-8 に固定している★★"
      "（Windowsの既定のままだと印が書けず、番人には"
      "「見に行けなかった」としか分からない）",
      b"UnicodeEncodeError" not in (_r0.stderr or b"")
      and _utf8_ok(_r0.stdout))

    global LOG_DIR
    real = LOG_DIR
    d = tempfile.mkdtemp(prefix="uchi_health_")
    try:
        LOG_DIR = d

        def write(day, body):
            with open(os.path.join(d, f"add_machine_{day}.log"), "w",
                      encoding="utf-8") as f:
                f.write(body)

        write("2026-08-01",
              "★新台追加タスク 開始★" + nl
              + "見張り bellco: 状態=OK 一覧=97件 新しいURL=0件 残存率=1.0" + nl
              + "★新台追加タスク 終了★" + nl)
        t("★ふつうに終わっていれば何も言わない★", check_log("2026-08-01") == [])

        write("2026-08-02", "★新台追加タスク 開始★" + nl + "見張り bellco: 状態=OK")
        # ── ★日をまたいだ回を「途中死」と誤らない★（2026-09-03）
        #   ★番兵が自分で気づいて報告してきた死角★＝タスクは 23:30 に
        #   始まるので、23:55以降に始まった回の「終了」は翌日のログに入る。
        #   ★誤警報が続くと本物の警告が埋もれる★ので直した。
        _S, _E = START_MARK, END_MARK
        t("★★日をまたいだ回は「途中で止まった」と言わない★★（2026-09-03）",
          pair_problem("d", _S + nl + _E + nl + _S,
                       _E + nl + "つづき" + nl + _S + nl + _E) == "")
        t("　（対照）翌日に終了が無ければ、今までどおり気づく"
          "＝緩めたのは「日またぎ」だけ",
          "途中で止まっています" in pair_problem(
              "d", _S + nl + _E + nl + _S, _S + nl + _E))
        t("　翌日のログが無いときは「大丈夫」にしない（fail-closed）",
          "途中で止まっています" in pair_problem(
              "d", _S + nl + _E + nl + _S, None))
        t("★翌日ぶんの終了までは数えない★"
          "（数えると本物の途中死を見逃す）",
          "途中で止まっています" in pair_problem(
              "d", _S + nl + _S + nl + _S,
              _E + nl + _S + nl + _E + nl + _E))
        t("　2回とも終わっていれば何も言わない",
          pair_problem("d", _S + nl + _E + nl + _S + nl + _E, "") == "")
        t("　開始が無ければ、今までどおり言う",
          pair_problem("d", "なにもなし", "") == "d: 開始の記録がありません")
        # ── ★前の晩の終了がこの日のログの頭に入る形★（2026-12-08・12/07の実例）
        t("★★頭にある前の晩の終了は数えない★★（開始3・終了4と言わない）",
          pair_problem("d", _E + nl + _S + nl + _E + nl + _S + nl + _E
                       + nl + _S + nl + _E, "") == "")
        t("★★頭の終了で、この日の途中死を打ち消さない★★"
          "（数えると開始2・終了2で黙る）",
          "途中で止まっています" in pair_problem(
              "d", _E + nl + _S + nl + _E + nl + _S, ""))
        t("★★開始だけで終了が無ければ気づく★★（いちばん見つけにくい壊れ方）",
          any("途中で止まって" in x for x in check_log("2026-08-02")))

        write("2026-08-03",
              "★新台追加タスク 開始★" + nl
              + "見張り sammy: 状態=PARSE_SUSPECT 一覧=3件" + nl
              + "★新台追加タスク 終了★")
        t("★一覧を読めていない社に気づく★",
          any("PARSE_SUSPECT" in x for x in check_log("2026-08-03")))

        write("2026-08-04",
              "★新台追加タスク 開始★" + nl
              + "見張り bellco: 状態=OK 一覧=90件 新しいURL=0件 残存率=0.85" + nl
              + "★新台追加タスク 終了★")
        t("★残存率が下がったら気づく★（一覧の作りが変わった兆候）",
          any("残存率" in x for x in check_log("2026-08-04")))

        # ★ログに記録が残っていても、いま解決済みなら言わない★
        write("2026-08-05",
              "★新台追加タスク 開始★" + nl
              + "★前回の公開が途中で終わっています（x / y）★" + nl
              + "★新台追加タスク 終了★")
        import publish_new_machine as _pub2
        t("★★ログに記録が残っていても、いま解決済みなら蒸し返さない★★"
          "（毎日同じことを言われると本当の異常が埋もれる）",
          bool(_pub2.unfinished()) == any("--recover" in x
                                          for x in check_log("2026-08-05")))

        t("　ログが無ければ「動いていない可能性」と言う",
          any("ログがありません" in x for x in check_log("2026-08-09")))
        t("★★動かし始める前の日については何も言わない★★"
          "（毎朝『ログがありません』と言われると本当の異常が埋もれる）",
          check_log("2026-07-01") == [])
    finally:
        LOG_DIR = real
        __import__("shutil").rmtree(d, ignore_errors=True)

    # ★★何度やっても作れていない機種を見つける★★（2026-08-22新設）
    #   ★これが無かったので、5日連続で公開0件でも誰も気づかなかった★
    #   （毎日エラーなく COMPLETED_NO_CHANGE で完走していた）
    import pending_machines as _pend_t
    _keep_load = _pend_t.load
    try:
        def _fake(items):
            # ★試験の行は「機種ページで日付を確かめ済み」（page_release あり）として作る★（2026-12-20＝機種ページで一度も
            #   確かめていない行は2AIの判断で分けるので、その形は別の試験で calendar_day を持たせて見る）
            for _v in items.values():
                if not (_v.get("release_tbd") or _v.get("page_undecided") or "calendar_day" in _v or "page_release" in _v):
                    _r = _pend_t.release_of(_v)
                    if _r:
                        _v["page_release"] = _r
            _pend_t.load = lambda: {"schema": "x", "next_id": 9, "items": items}

        _fake({"q_1": {"name": "詰まっている機種", "state": "READY",
                       "tries": STUCK_TRIES,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        _r = check_stuck()
        t("★★機種ページが分かっているのに作れていない機種を見つける★★"
          "（5日連続0件に誰も気づかなかった型）",
          len(_r) == 1 and "詰まっている機種" in _r[0] and str(STUCK_TRIES) in _r[0])

        _fake({"q_1": {"name": "あと1回", "state": "READY",
                       "tries": STUCK_TRIES - 1}})
        t("　しきい値の手前では知らせない", check_stuck() == [])

        # ★★#507：導入がまだ先なら、材料が無いことを知らせない★★
        #   （2026-08-30。実測＝導入65日前の2機種が10回続けて出ていた）
        _T7 = "2026-08-30"
        t("★★導入まで十分に先か★★（境目は導入3日前・2026-10-02に7日から変えた）",
          far_from_release("2026-11-02", _T7) is True
          and far_from_release("2026-09-03", _T7) is True
          and far_from_release("2026-09-02", _T7) is False)
        t("　★月までしか分からない導入日は、その月の1日で見る★"
          "（黙る期間を短いほうへ倒す）",
          far_from_release("2026-09", _T7) is False
          and far_from_release("2026-11", _T7) is True)
        t("　★読めない日付では黙らない★（分からないときは知らせる側へ）",
          far_from_release("", _T7) is False
          and far_from_release("いつか", _T7) is False
          and far_from_release("2026-13-45", _T7) is False)

        _far = {"q_1": {"name": "導入がまだ先の機種", "state": "READY",
                        "release": "2026-11-02", "tries": 27,
                        "last_blocker": "NO_MATERIAL",
                        "blocker_streak": 10,
                        "identity_url": "https://p-town.dmm.com/machines/1"}}
        _fake(_far)
        t("★★導入がまだ先で材料が無いだけなら、知らせない★★"
          "（このままだと導入日まで毎朝出て、本物の警告が埋もれる）",
          check_stuck(_T7) == [])
        t("　★回数のほうでも知らせない★（27回試していても）",
          not any("作れていません" in x for x in check_stuck(_T7)))
        _fake({"q_1": {**_far["q_1"], "last_blocker": "MAKER_REVIEW_PENDING"}})
        t("★★導入前のメーカー照合待ちも、3日前までは知らせない★★"
          "（相手が全項目『調査中』の間は2AIに足す材料が無く、夜のタスクが待つ決まり・"
          "L聖闘士星矢で毎朝🟡が出ていた）",
          check_stuck(_T7) == []
          and len(check_stuck("2026-10-30")) == 1)
        _fake(_far)
        t("　導入6日前ではまだ知らせない（3日前まで待つ）",
          check_stuck("2026-10-27") == [])
        _red = check_stuck("2026-10-30")
        t("★★導入3日前を過ぎて情報が無ければ、🔴で知らせる★★"
          "（2026-10-02・運営者「黄色じゃないよ それは赤にして」）",
          len(_red) == 1 and _red[0].startswith(RED)
          and "導入がまだ先の機種" in _red[0])
        _fake({"q_1": dict(_far["q_1"], release="2026-10",
                           release_day="2026-10-19", page_release="2026-10")})
        t("★★日まで分かっていれば、その日で数える★★"
          "（月のままだと10/19導入を10/1と読んで誤って知らせた・ウミンチュ）",
          check_stuck("2026-10-02") == []
          and len(check_stuck("2026-10-16")) == 1)
        _fake({"q_1": {"name": "うちの都合で止まる機種", "state": "READY",
                       "release": "2026-10", "release_day": "2026-10-19",
                       "tries": 1, "last_blocker": "SOURCE_FETCH_FAILED",
                       "blocker_streak": 1,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        _rr = check_stuck("2026-10-17")
        t("★★導入3日前を過ぎたら、止まった理由に関係なく🔴★★"
          "（取得の失敗・1回目でも。Codex review200）",
          len(_rr) == 1 and _rr[0].startswith(RED))
        _fake({"q_1": {"name": "まだ一度も止まっていない機種", "state": "READY",
                       "release": "2026-10", "release_day": "2026-10-19",
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        _rn = check_stuck("2026-10-17")
        t("　理由が記録されていない機種も🔴",
          len(_rn) == 1 and _rn[0].startswith(RED))
        _fake({"q_1": {"name": "未定が決まった機種", "state": "READY",
                       "release": "2026-10", "release_day": "2026-10-19",
                       "last_blocker": "RELEASE_TBD", "blocker_streak": 3,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        t("★★導入日が決まったら、古い RELEASE_TBD の符丁が残っていても知らせる★★",
          len(check_stuck("2026-10-17")) == 1)
        _fake({"q_1": {"name": "導入日が未定の機種", "state": "READY",
                       "release": "", "tries": 30,
                       "last_blocker": "RELEASE_TBD", "blocker_streak": 11,
                       "release_tbd": True,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        t("★★DMMが導入日を「未定」と書いている機種は知らせない★★"
          "（ゴジラ対エヴァ2・アサルトリリィが毎朝出ていた）",
          check_stuck(_T7) == [])
        _fake({"q_1": {"name": "カレンダーでは日付が出ている未定の機種", "state": "READY",
                       "release": "2026-10", "calendar_day": "2026-10-19", "calendar_seen": "2026-10-16", "tries": 30,
                       "last_blocker": "RELEASE_TBD", "blocker_streak": 11,
                       "release_tbd": True,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        # ★★カレンダーの日付だけでは🔴にしない＝2AIの判断で分ける★★（2026-12-20・運営者の判断「A」・ドラゴンズドグマ2）
        import release_verdict as _rv_t
        t("★夜の新台タスクが機種ページの日付を2AIへ問いはじめる日と、🔴を出しはじめる日が同じ★（2026-12-21）",
          _rv_t.ALERT_DAYS == OWNER_ALERT_DAYS)
        _keep_rv = _rv_t.STORE
        _rv_t.STORE = os.path.join(d, "release_verdicts.json")
        _rt0 = check_stuck("2026-10-17")
        t("★★2AIの判断がまだ無ければ🔴にせず、🟡で「判断待ち」を見せる★★",
          len(_rt0) == 1 and not _rt0[0].startswith(RED) and "食い違っています" in _rt0[0])
        _rv_t.apply({"machine_id": "1", "day": "2026-10-19", "decision": "UNDECIDED", "by": ["claude", "codex"],
                     "why": "なな徹は別の日付で機種ページも未定・延期とみられる"}, today="2026-10-16")
        t("★★2AIが「未定」と決めた（延期）なら黙る★★", check_stuck("2026-10-17") == [])
        _rv_t.apply({"machine_id": "1", "day": "2026-10-19", "decision": "CONFIRM", "by": ["claude", "codex"],
                     "why": "カレンダーとなな徹が同じ日付で導入日として正しい"}, today="2026-10-16")
        _rt = check_stuck("2026-10-17")
        t("★★機種ページは未定でも、2AIがカレンダーの日付を正しいと決めたら導入3日前から🔴★★（代役の指摘＝12/7導入の新台が見張りから外れていた）",
          len(_rt) == 1 and _rt[0].startswith(RED) and check_stuck("2026-10-01") == [])
        t("　導入日を過ぎたら🔴を出し続けない／古い日付（3日以上受け取っていない）でも出さない（代役の指摘）",
          check_stuck("2026-10-21") == [] and check_stuck("2026-10-20") == [])
        _fake({"q_1": {"name": "導入日を過ぎた未定の機種", "state": "READY",
                       "release": "2026-10", "calendar_day": "2026-10-19", "calendar_seen": "2026-10-20", "tries": 30,
                       "last_blocker": "RELEASE_TBD", "blocker_streak": 11, "release_tbd": True,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        t("　（単独で）日付が新しくても、導入日を過ぎたら出さない", check_stuck("2026-10-20") == [])
        _fake({"q_1": {"name": "古い日付の未定の機種", "state": "READY",
                       "release": "2026-10", "calendar_day": "2026-10-19", "calendar_seen": "2026-10-10", "tries": 30,
                       "last_blocker": "RELEASE_TBD", "blocker_streak": 11, "release_tbd": True,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        t("　（単独で）導入日の前でも、日付を3日以上受け取っていなければ出さない", check_stuck("2026-10-17") == [])
        # ★★2AIが正しいと決めたカレンダーの日付で記事づくりへ進み release_tbd が外れても、機種ページの「未定」の印で見る★★（Codex review420）
        _fake({"q_1": {"name": "確かめ済みの日付で進んだ未定の機種", "state": "READY",
                       "release": "2026-10", "release_day": "2026-10-19", "calendar_day": "2026-10-19",
                       "calendar_seen": "2026-10-18", "tries": 30, "last_blocker": "NO_MATERIAL", "blocker_streak": 3,
                       "page_undecided": True, "identity_url": "https://p-town.dmm.com/machines/1"}})
        t("★★機種ページが「未定」なら、release_tbd が外れていても導入日を過ぎて🔴を出し続けない★★",
          check_stuck("2026-10-20") == [] and len(check_stuck("2026-10-18")) == 1
          and check_stuck("2026-10-18")[0].startswith(RED))
        _rv_t.apply({"machine_id": "1", "day": "2026-10-19", "decision": "UNDECIDED", "by": ["claude", "codex"],
                     "why": "なな徹は別の日付で機種ページも未定・延期とみられる"}, today="2026-10-18")
        t("★★2AIが「未定」に変えたら、待ち行列が書き直される前でも🔴を出さない★★", check_stuck("2026-10-18") == [])
        _fake({"q_1": {"name": "発見が日付で上書きした未定の機種", "state": "READY",
                       "release": "2026-10", "release_day": "2026-10-19", "calendar_day": "2026-10-19",
                       "calendar_seen": "2026-10-18", "tries": 30, "page_undecided": True,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        t("★★毎晩の発見が release_tbd を外し release_day を書いても、2AIが「未定」と決めた機種に🔴を出さない★★（Codex review420 の1）",
          check_stuck("2026-10-18") == [])
        # ★★導入日の根拠がDMMのカレンダーだけの行（初めの晩に機種ページが取れなかった）も、2AIの判断で分ける★★（Codex review425 の2）
        import tempfile as _tf_co
        _rv_t.STORE = os.path.join(_tf_co.mkdtemp(prefix="uchi_rv_co_"), "release_verdicts.json")
        _fake({"q_1": {"name": "機種ページが取れなかった新台", "state": "READY", "release": "2026-12",
                       "release_day": "2026-12-21", "calendar_day": "2026-12-21", "calendar_seen": "2026-12-19",
                       "tries": 1, "last_blocker": "IDENTITY_FAILED", "identity_url": "https://p-town.dmm.com/machines/2"}})
        _co = check_stuck("2026-12-19")
        t("★★機種ページで導入日を確かめていない行は、カレンダーの日付だけで🔴にしない（🟡で見せる）★★",
          len(_co) == 1 and not _co[0].startswith(RED) and "確かめられていません" in _co[0])
        _rv_t.apply({"machine_id": "2", "day": "2026-12-21", "decision": "UNDECIDED", "by": ["claude", "codex"],
                     "why": "なな徹は別の日付で機種ページも未定・延期とみられる"}, today="2026-12-19")
        t("　2AIが「未定」と決めていれば黙る", check_stuck("2026-12-19") == [])
        _rv_t.apply({"machine_id": "2", "day": "2026-12-21", "decision": "CONFIRM", "by": ["claude", "codex"],
                     "why": "カレンダーとなな徹が同じ日付で導入日として正しい"}, today="2026-12-19")
        _co3 = check_stuck("2026-12-19")
        t("　2AIが正しいと決めていれば🔴", len(_co3) == 1 and _co3[0].startswith(RED))
        # ★★機種ページの日付そのものを2AIが延期と記録した機種（ドラゴンズドグマ2・2026-12-21）★★（Codex review434 の3）
        _rv_t.STORE = os.path.join(_tf_co.mkdtemp(prefix="uchi_rv_pd_"), "release_verdicts.json")
        for _lbl, _row_pd in (("夜に印を付けた後", {"release_tbd": True, "last_blocker": "RELEASE_TBD"}),
                              ("機種ページが取れず印がまだ無い", {"last_blocker": "IDENTITY_FAILED"})):
            _fake({"q_1": dict({"name": "機種ページの日付が延期前のままの新台", "state": "READY", "release": "2026-12",
                                "page_release": "2026-12-21", "calendar_day": "2026-12-21", "calendar_seen": "2026-12-19",
                                "tries": 3, "runs": 3, "identity_url": "https://p-town.dmm.com/machines/3"}, **_row_pd)})
            _rv_t.STORE = os.path.join(_tf_co.mkdtemp(prefix="uchi_rv_pd_"), "release_verdicts.json")
            _pd0 = check_stuck("2026-12-21")
            _rv_t.apply({"machine_id": "3", "day": "2026-12-21", "decision": "UNDECIDED", "by": ["claude", "codex"],
                         "why": "機種ページの日付は延期前のままでメーカー公式は翌年3月"}, today="2026-12-21")
            _pd1 = check_stuck("2026-12-21")
            _rv_t.apply({"machine_id": "3", "day": "2026-12-21", "decision": "CONFIRM", "by": ["claude", "codex"],
                         "why": "機種ページの日付がメーカー公式と同じで今の導入日"}, today="2026-12-21")
            _pd2 = check_stuck("2026-12-21")
            t(f"★★機種ページの日付：判断が無ければ🔴・2AIが延期と記録すれば黙る・CONFIRM なら🔴（{_lbl}）★★（Codex review434 の3）",
              len(_pd0) == 1 and _pd0[0].startswith(RED) and _pd1 == []
              and len(_pd2) == 1 and _pd2[0].startswith(RED))
        _rv_t.STORE = os.path.join(_tf_co.mkdtemp(prefix="uchi_rv_pd_"), "release_verdicts.json")
        _rv_t.apply({"machine_id": "3", "day": "2026-12-21", "decision": "UNDECIDED", "by": ["claude", "codex"],
                     "why": "機種ページの日付は延期前のままでメーカー公式は翌年3月"}, today="2026-12-21")
        _fake({"q_1": {"name": "延期の後で別の日付が機種ページに出た新台", "state": "READY", "release": "2026-12",
                       "page_release": "2026-12-22", "tries": 3, "runs": 3, "last_blocker": "IDENTITY_FAILED",
                       "identity_url": "https://p-town.dmm.com/machines/3"}})
        _pd3 = check_stuck("2026-12-21")
        t("　（対照）延期と記録したのと別の日付なら🔴", len(_pd3) == 1 and _pd3[0].startswith(RED))
        # ★★機種ページの日付は延期と記録済みで、カレンダーに新しい別の日付がある★★（Codex review435 の1）
        _fake({"q_1": {"name": "延期後の日付がカレンダーに出た新台", "state": "READY", "release": "2026-12",
                       "page_release": "2026-12-21", "calendar_day": "2026-12-28", "calendar_seen": "2026-12-25",
                       "release_tbd": True, "tries": 3, "runs": 3, "last_blocker": "RELEASE_TBD",
                       "identity_url": "https://p-town.dmm.com/machines/3"}})
        _pc0 = check_stuck("2026-12-25")
        _rv_t.apply({"machine_id": "3", "day": "2026-12-28", "decision": "CONFIRM", "by": ["claude", "codex"],
                     "why": "カレンダーの新しい日付がメーカー公式と同じで今の導入日"}, today="2026-12-25")
        _pc1 = check_stuck("2026-12-25")
        _rv_t.apply({"machine_id": "3", "day": "2026-12-28", "decision": "UNDECIDED", "by": ["claude", "codex"],
                     "why": "カレンダーの新しい日付もまだ決まっていないとみられる"}, today="2026-12-25")
        _pc2 = check_stuck("2026-12-25")
        # ★★延期と記録した機種ページの日付が遠い（カレンダーの日付の方が近い）ときも、カレンダーの日付で知らせる★★（Codex review436 の2）
        _rv_t.STORE = os.path.join(_tf_co.mkdtemp(prefix="uchi_rv_pd_"), "release_verdicts.json")
        _rv_t.apply({"machine_id": "3", "day": "2026-12-28", "decision": "UNDECIDED", "by": ["claude", "codex"],
                     "why": "機種ページの日付はまだ決まっていないとみられる"}, today="2026-12-21")
        _fake({"q_1": {"name": "機種ページの日付が遠い新台", "state": "READY", "release": "2026-12",
                       "page_release": "2026-12-28", "calendar_day": "2026-12-24", "calendar_seen": "2026-12-21",
                       "release_tbd": True, "tries": 3, "runs": 3, "last_blocker": "RELEASE_TBD", "blocker_streak": 5,
                       "identity_url": "https://p-town.dmm.com/machines/3"}})
        _pf0 = check_stuck("2026-12-21")
        _rv_t.apply({"machine_id": "3", "day": "2026-12-24", "decision": "CONFIRM", "by": ["claude", "codex"],
                     "why": "カレンダーの日付がメーカー公式と同じで今の導入日"}, today="2026-12-21")
        _pf1 = check_stuck("2026-12-21")
        # ★★機種ページが年月までのとき、同じ月のカレンダーの日付だけでは🔴にしない★★（Codex review442 の2）
        _keep_store_mo = _rv_t.STORE
        _rv_t.STORE = os.path.join(_tf_co.mkdtemp(prefix="uchi_rv_mo_"), "release_verdicts.json")
        _fake({"q_1": {"name": "機種ページが年月までの新台", "state": "READY", "release": "2026-12",
                       "page_release": "2026-12", "calendar_day": "2026-12-21", "calendar_seen": "2026-12-20",
                       "tries": 3, "runs": 2, "last_blocker": "NO_MATERIAL",
                       "identity_url": "https://p-town.dmm.com/machines/3"}})
        _pm0 = check_stuck("2026-12-21")
        _rv_t.apply({"machine_id": "3", "day": "2026-12-21", "decision": "CONFIRM", "by": ["claude", "codex"],
                     "why": "カレンダーの日付がメーカー公式と同じで今の導入日"}, today="2026-12-21")
        _pm1 = check_stuck("2026-12-21")
        # ★★機種ページが年月までで、カレンダーが別の月なら、その古い日付への判断で🔴にしない★★（Codex review443 の4）
        _fake({"q_1": {"name": "機種ページが別の月になった新台", "state": "READY", "release": "2027-03",
                       "page_release": "2027-03", "calendar_day": "2026-12-21", "calendar_seen": "2026-12-20",
                       "tries": 3, "runs": 2, "last_blocker": "NO_MATERIAL",
                       "identity_url": "https://p-town.dmm.com/machines/3"}})
        _pm2 = check_stuck("2026-12-21")
        # ★★別の月の日付でも、判断したときの年月が今と同じ CONFIRM なら🔴・UNDECIDED なら黙る★★（代役 review445）
        _rv_t.apply({"machine_id": "4", "day": "2026-12-23", "decision": "CONFIRM", "by": ["claude", "codex"],
                     "why": "カレンダーの日付がメーカー公式と同じで今の導入日", "page_month": "2026-11"}, today="2026-12-21")
        _fake({"q_1": {"name": "機種ページが年月までで別の月のカレンダーの新台", "state": "READY",
                       "release": "2026-11", "page_release": "2026-11", "calendar_day": "2026-12-23",
                       "calendar_seen": "2026-12-20", "tries": 3, "runs": 2, "last_blocker": "NO_MATERIAL",
                       "identity_url": "https://p-town.dmm.com/machines/4"}})
        _pm3 = check_stuck("2026-12-21")
        _fake({"q_1": {"name": "機種ページが年月までで別の月のカレンダーの新台", "state": "READY",
                       "release": "2027-02", "page_release": "2027-02", "calendar_day": "2026-12-23",
                       "calendar_seen": "2026-12-20", "tries": 3, "runs": 2, "last_blocker": "NO_MATERIAL",
                       "identity_url": "https://p-town.dmm.com/machines/4"}})
        _pm4 = check_stuck("2026-12-21")
        _rv_t.apply({"machine_id": "4", "day": "2026-12-23", "decision": "UNDECIDED", "by": ["claude", "codex"],
                     "why": "延期のお知らせがありカレンダーの日付はまだ決まっていない"}, today="2026-12-21")
        _pm5 = check_stuck("2026-12-21")
        # ★★カレンダーから消えた（2日より前に見た）日付への CONFIRM では🔴にしない（夜と同じ）★★（代役 review446）
        _rv_t.apply({"machine_id": "5", "day": "2026-12-22", "decision": "CONFIRM", "by": ["claude", "codex"],
                     "why": "カレンダーの日付がメーカー公式と同じで今の導入日"}, today="2026-12-21")
        _fake({"q_1": {"name": "カレンダーから消えた新台", "state": "READY", "release": "2026-12",
                       "page_release": "2026-12", "calendar_day": "2026-12-22", "calendar_seen": "2026-12-15",
                       "tries": 3, "runs": 2, "last_blocker": "NO_MATERIAL",
                       "identity_url": "https://p-town.dmm.com/machines/5"}})
        _pm6 = check_stuck("2026-12-21")
        # ★★年月までの機種ページ＋遠いカレンダーの日付で2AIを待っている間は黙る★★（代役 review446）
        _fake({"q_1": {"name": "遠いカレンダーを待つ新台", "state": "READY", "release": "2026-10",
                       "page_release": "2026-10", "calendar_day": "2027-01-15", "calendar_seen": "2026-12-20",
                       "tries": 3, "runs": 2, "last_blocker": "RELEASE_HOLD",
                       "identity_url": "https://p-town.dmm.com/machines/6"}})
        _pm7 = check_stuck("2026-12-21")
        # ★★機種ページが年月を書いていたときの CONFIRM は、機種ページが「未定」になったら🔴にしない★★（代役 review446）
        _rv_t.apply({"machine_id": "7", "day": "2026-12-23", "decision": "CONFIRM", "by": ["claude", "codex"],
                     "why": "カレンダーの日付がメーカー公式と同じで今の導入日", "page_month": "2026-12"}, today="2026-12-21")
        _fake({"q_1": {"name": "機種ページが未定に変わった新台", "state": "READY", "release": "2026-12",
                       "page_undecided": True, "release_tbd": True, "calendar_day": "2026-12-23", "calendar_seen": "2026-12-21",
                       "tries": 3, "runs": 2, "last_blocker": "RELEASE_TBD",
                       "identity_url": "https://p-town.dmm.com/machines/7"}})
        _pm8 = check_stuck("2026-12-21")
        # ★★機種ページを一度も読めていない行も、古いカレンダーの日付への CONFIRM で🔴にしない★★（代役 review447）
        _fake({"q_1": {"name": "機種ページを読めていない新台", "state": "READY", "release": "2026-12",
                       "release_day": "2026-12-22", "calendar_day": "2026-12-22", "calendar_seen": "2026-12-15",
                       "tries": 3, "runs": 2, "last_blocker": "IDENTITY_FAILED",
                       "identity_url": "https://p-town.dmm.com/machines/5"}})
        _pm9 = check_stuck("2026-12-21")
        # ★★月が替わっても、月末まで載っていた先月の日付への CONFIRM は🔴のまま★★（代役 review447）
        _fake({"q_1": {"name": "先月導入の新台", "state": "READY", "release": "2026-12",
                       "page_release": "2026-12", "calendar_day": "2026-12-22", "calendar_seen": "2026-12-31",
                       "tries": 3, "runs": 2, "last_blocker": "NO_MATERIAL",
                       "identity_url": "https://p-town.dmm.com/machines/5"}})
        _pm10 = check_stuck("2027-01-03")
        # ★★2AIの判断を待つ・保留が続いても、遠いあいだは「続けて止まる」の🟡を出さない★★（代役 review447）
        _fake({"q_1": {"name": "保留が続く新台", "state": "READY", "release": "2027-06",
                       "page_release": "2027-06", "tries": 9, "runs": 8, "last_blocker": "RELEASE_HOLD", "blocker_streak": 8,
                       "identity_url": "https://p-town.dmm.com/machines/8"}})
        _pm11 = check_stuck("2026-12-21")
        # ★★延期と記録した機種ページの日付の道も、年月だったときの CONFIRM では🔴にしない★★（代役 review447）
        _rv_t.apply({"machine_id": "9", "day": "2026-12-21", "decision": "UNDECIDED", "by": ["claude", "codex"],
                     "why": "機種ページの日付は延期前のままでメーカー公式は別の月"}, today="2026-12-21")
        _rv_t.apply({"machine_id": "9", "day": "2026-12-23", "decision": "CONFIRM", "by": ["claude", "codex"],
                     "why": "カレンダーの日付がメーカー公式と同じで今の導入日", "page_month": "2026-12"}, today="2026-12-21")
        _fake({"q_1": {"name": "延期と記録した新台", "state": "READY", "release": "2026-12", "release_tbd": True,
                       "page_release": "2026-12-21", "calendar_day": "2026-12-23", "calendar_seen": "2026-12-21",
                       "tries": 3, "runs": 2, "last_blocker": "RELEASE_TBD",
                       "identity_url": "https://p-town.dmm.com/machines/9"}})
        _pm12 = check_stuck("2026-12-21")
        # ★★2AIの答え待ちが続けば、遠くても「続けて止まる」で知らせる（延期と記録済みの未定は黙る）★★（代役 review448）
        _fake({"q_1": {"name": "答えを待つ新台", "state": "READY", "release": "2027-06",
                       "page_release": "2027-06", "tries": 4, "runs": 3, "last_blocker": "RELEASE_ASK_2AI", "blocker_streak": 3,
                       "identity_url": "https://p-town.dmm.com/machines/8"}})
        _pm13 = check_stuck("2026-12-21")
        _rv_t.STORE = _keep_store_mo          # ★後の試験が別の判断の控えを使えるように戻す★
        t("★★年月までの機種ページ＋別の月のカレンダーの日付：判断したときの年月が今と同じ CONFIRM なら🔴、年月が変わったら🔴にしない、"
          "UNDECIDED なら黙る★★（代役 review445）",
          len(_pm3) == 1 and _pm3[0].startswith(RED) and "2026-12-23" in _pm3[0]
          and not any(x.startswith(RED) for x in _pm4) and _pm5 == [])
        t("★★機種ページが年月までのとき、同じ月のカレンダーの日付は2AIが正しいと決めるまで🔴にしない★★（Codex review442 の2）",
          not any(x.startswith(RED) for x in _pm0) and len(_pm1) == 1 and _pm1[0].startswith(RED))
        t("　機種ページが年月までで、カレンダーが別の月なら、判断したときの年月の無い CONFIRM で🔴にせず、夜の2AIが確かめると書く（Codex review443 の4・代役 review446）",
          not any(x.startswith(RED) for x in _pm2) and any("カレンダーの日付だけでは" in x for x in _pm2))
        t("★★番兵も2日以内に見たカレンダーの日付だけ使う・遠い日付を待つ間は黙る・機種ページが「未定」に変わったら年月のときの CONFIRM で🔴にしない★★（代役 review446）",
          not any(x.startswith(RED) for x in _pm6) and _pm7 == []
          and not any(x.startswith(RED) for x in _pm8) and any("食い違っています" in x for x in _pm8))
        t("★★機種ページを読めていない行も古いカレンダーの日付で🔴にしない・月替わりでも先月末まで載っていた日付への CONFIRM は🔴・"
          "判断待ちや保留が続いても遠いあいだは黙る★★（代役 review447）",
          not any(x.startswith(RED) for x in _pm9) and len(_pm10) == 1 and _pm10[0].startswith(RED) and _pm11 == [])
        t("★★2AIの答え待ちが続けば、遠くても「続けて止まる」の🟡で知らせる★★（代役 review448）",
          len(_pm13) == 1 and "続けて止まっています" in _pm13[0])
        t("★★延期と記録した機種ページの日付の道も、年月だったときの CONFIRM では🔴にせず食い違いの🟡にする★★（代役 review447）",
          not any(x.startswith(RED) for x in _pm12) and any("食い違っています" in x for x in _pm12))
        t("★★延期と記録した機種ページの日付が遠くても、カレンダーの近い日付で：判断なし＝🟡（連続停止の🟡は出さない）・CONFIRM＝🔴★★（Codex review436 の2）",
          len(_pf0) == 1 and "食い違っています" in _pf0[0] and len(_pf1) == 1 and _pf1[0].startswith(RED))
        t("★★機種ページの日付が延期と記録済みでも、カレンダーの新しい日付は：判断なし＝🟡・CONFIRM＝導入3日前から🔴・UNDECIDED＝黙る★★（Codex review435 の1）",
          len(_pc0) == 1 and not _pc0[0].startswith(RED) and "食い違っています" in _pc0[0]
          and len(_pc1) == 1 and _pc1[0].startswith(RED) and "2026-12-28" in _pc1[0] and _pc2 == [])
        _fake({"q_1": {"name": "移し替えた新台", "state": "READY", "release": "2026-12", "release_day": "2026-12-21",
                       "calendar_day": "", "tries": 1, "last_blocker": "IDENTITY_FAILED",
                       "identity_url": "https://p-town.dmm.com/machines/3"}})
        _mv = check_stuck("2026-12-19")
        t("★★番号を移し替えて calendar_day が消えた行・別の行の日付が来た行も、機種ページで確かめていなければ🔴にしない★★（Codex review426 の2）",
          len(_mv) == 1 and not _mv[0].startswith(RED))
        _rv_t.apply({"machine_id": "4", "day": "2026-12-28", "decision": "CONFIRM", "by": ["claude", "codex"],
                     "why": "カレンダーとなな徹が同じ日付で導入日として正しい"}, today="2026-12-19")
        _fake({"q_1": {"name": "まとめた新台", "state": "READY", "release": "2026-12", "release_day": "2026-12-21",
                       "calendar_day": "2026-12-28", "calendar_seen": "2026-12-19", "tries": 1,
                       "last_blocker": "IDENTITY_FAILED", "identity_url": "https://p-town.dmm.com/machines/4"}})
        _mg = check_stuck("2026-12-19")
        # ★12/26 の朝もカレンダーに載っている（2日以内に見た）とき★（代役 review446＝古い日付では夜と同じく使わない）
        _fake({"q_1": {"name": "まとめた新台", "state": "READY", "release": "2026-12", "release_day": "2026-12-21",
                       "calendar_day": "2026-12-28", "calendar_seen": "2026-12-25", "tries": 1,
                       "last_blocker": "IDENTITY_FAILED", "identity_url": "https://p-town.dmm.com/machines/4"}})
        _mg2 = check_stuck("2026-12-26")
        _fake({"q_1": {"name": "古いカレンダーの新台", "state": "READY", "release": "2026-12", "release_day": "2026-12-28",
                       "calendar_day": "2026-12-28", "calendar_seen": "2026-12-19", "tries": 1,
                       "last_blocker": "IDENTITY_FAILED", "identity_url": "https://p-town.dmm.com/machines/5"}})
        _old = check_stuck("2026-12-26")
        _fake({"q_1": {"name": "まだ先の新台", "state": "READY", "release": "2026-12", "release_day": "2026-12-21",
                       "calendar_day": "2026-12-28", "calendar_seen": "2026-12-19", "tries": 3, "blocker_streak": 3,
                       "last_blocker": "NO_MATERIAL", "identity_url": "https://p-town.dmm.com/machines/4"}})
        _q = check_stuck("2026-12-19")
        t("　カレンダーで見た日が古ければ「夜の2AIが決めます」とは書かない／材料待ちの🟡も同じ日付で黙る（Codex review428）",
          len(_old) == 1 and "夜の新台タスクの2AI" not in _old[0] and _q == [])
        t("★★確かめていない行は、3日前の判定・判断・知らせる文を同じ日付（カレンダーの日）で見る★★（Codex review427 の1）",
          _mg == [] and len(_mg2) == 1 and _mg2[0].startswith(RED) and "2026-12-28" in _mg2[0])
        _rv_t.STORE = _keep_rv
        _fake({"q_1": {"name": "試し直しで戻した機種", "state": "READY",
                       "release": "2026-07", "release_day": "2026-07-06", "runs": 0,
                       "revived_at": "2026-10-16",
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        t("★★外して30日ごとの試し直しで戻した機種は🔴にしない★★（2026-11-10・Codexの指摘＝戻した翌朝に毎回🔴だった）",
          check_stuck("2026-10-17") == [])
        _fake({"q_1": {"name": "戻したあとも同じ理由で止まる機種", "state": "READY",
                       "release": "2026-07", "release_day": "2026-07-06", "runs": 0,
                       "revived_at": "2026-10-16", "tries": 2, "last_blocker": "TAIL_CONFLICT",
                       "blocker_streak": BLOCKER_STREAK,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        _rv = check_stuck("2026-10-17")
        t("★★戻した機種でも、戻したあと同じ理由で続けて止まれば知らせる（🔴ではない）★★"
          "（直す前は戻した機種を全部黙らせていた）",
          len(_rv) == 1 and not _rv[0].startswith(RED) and "続けて止まって" in _rv[0])
        _fake({"q_1": {"name": "カレンダー待ちの機種",
                       "state": "AWAITING_DMM_ID",
                       "release": "2026-10", "release_day": "2026-10-19"}})
        _cp = check_pending("2026-10-17")
        t("★★DMMのカレンダー待ちも、導入3日前を過ぎたら🔴★★"
          "（見つけてからの日数では知らせない）",
          check_pending("2026-10-02") == []
          and len(_cp) == 1 and _cp[0].startswith(RED))

        #   ★うちの都合で止まっているものは、導入がどれだけ先でも知らせる★
        _ours = {"q_1": dict(_far["q_1"],
                             last_blocker="BLOCKED_BY_SITE_AUDIT")}
        _fake(_ours)
        t("★★うちの都合で止まっているなら、導入が先でも知らせる★★"
          "（サイト監査・公開の関所・取得の失敗・控えが読めない）",
          len(check_stuck(_T7)) == 1)

        # ★★主監視：同じ理由で続けて止まっている機種★★（2026-08-22）
        #   ★これが要る理由★＝全体の「公開0件」だけを見ていると、
        #   他の機種が毎日1件ずつ公開される裏で、1機種だけ永久に止まっていても
        #   見つからない（Codexの指摘）。
        _fake({"q_1": {"name": "同じ理由で止まる機種", "state": "READY",
                       "tries": 2, "last_blocker": "TAIL_CONFLICT",
                       "blocker_streak": BLOCKER_STREAK,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        _r2 = check_stuck()
        t("★★同じ理由で2回続けて止まったら知らせる★★"
          "（★試した回数がまだ少なくても★）",
          len(_r2) == 1 and "TAIL_CONFLICT" in _r2[0]
          and "同じ理由で止まる機種" in _r2[0])

        _fake({"q_1": {"name": "1回だけ", "state": "READY", "tries": 1,
                       "last_blocker": "TAIL_CONFLICT", "blocker_streak": 1}})
        t("　1回だけなら知らせない（正常な未成立が多いため）", check_stuck() == [])

        _fake({"q_1": {"name": "毎回ちがう理由", "state": "READY", "tries": 3,
                       "last_blocker": "", "blocker_streak": 0}})
        t("　理由が続いていなければ、回数のほうで見る（まだしきい値未満）",
          check_stuck() == [])

        _fake({"q_1": {"name": "両方あてはまる", "state": "READY",
                       "tries": STUCK_TRIES, "last_blocker": "NO_MATERIAL",
                       "blocker_streak": BLOCKER_STREAK}})
        t("★同じ機種を二重に挙げない★", len(check_stuck()) == 1)

        _fake({"q_1": {"name": "カレンダー待ちで理由あり",
                       "state": "AWAITING_DMM_ID", "tries": 9,
                       "last_blocker": "NOT_ENOUGH_DIRECTORIES",
                       "blocker_streak": 9}})
        t("★★カレンダー待ちは理由が続いても知らせない★★"
          "（うちの都合ではない）", check_stuck() == [])

        _fake({"q_1": {"name": "カレンダー待ち", "state": "AWAITING_DMM_ID",
                       "tries": 99}})
        t("★★DMMのカレンダー待ちは何回でも知らせない★★"
          "（うちの都合ではないので、待つのが正常）", check_stuck() == [])

        _fake({})
        t("　待ち行列が空なら何も言わない", check_stuck() == [])

        _pend_t.load = lambda: (_ for _ in ()).throw(RuntimeError("読めません"))
        t("　待ち行列を読めないときは、そう言う（黙らない）",
          any("読めません" in x for x in check_stuck()))
    finally:
        _pend_t.load = _keep_load

    t("　いまのサイトの状態も見られる", isinstance(check_now(), list))
    # ★★「読めなかった」は黙らない★★（2026-08-31・台帳#537）
    #   ★これが無いと★＝出典が1枚も読めない晩も「材料が無い」と同じ符丁になり、
    #   「導入がまだ先なら黙る」に当たって**29回失敗しても無音**だった。
    import add_machine_run as _amr
    # ★★本番が実際に出す文の**組み合わせ**で試す★★（Codexの指摘）
    #   ★私の最初の試験は「投稿欄の失敗」だけを渡していた★ので、
    #   本番では同時に足される「名鑑の個別ページが0件」を通っていなかった。
    #   ＝実装は直したつもりで、本番の形では**また黙っていた**。
    _NOT_ENOUGH = ("名鑑の個別ページが 0 件しか残りません"
                   "（取れない・転送されるページを除いた結果）")
    _NO_MAT = "採用できた材料が0件です"
    _cases = {
        "投稿欄を落とせない": [
            "材料のページを取れません: 投稿欄を落としきれません"
            "（https://p-town.dmm.com/machines/5079）: "
            "落とすはずの箱が見つかりません",
            _NOT_ENOUGH, _NO_MAT],
        "取得そのものが失敗": [
            "材料のページを取れません: 取得できません"
            "（https://p-town.dmm.com/machines/5079）: HTTP 503",
            _NOT_ENOUGH, _NO_MAT],
        "転送された": [
            "材料のページを取れません: 到達先が分かりません"
            "（https://p-town.dmm.com/machines/5079）",
            _NOT_ENOUGH, _NO_MAT],
        # ★★包みの文だけが手がかりの晩★★（2026-09-01・壊し方の確認で判明）
        #   `new_machine_watch` は「ページが大きすぎます」「HTTP 503」のような
        #   **中の語に当たらない文**も投げる（289・295・301行）。
        #   ★この形が無いと、包みの語を消しても試験が赤くならなかった★
        #   （中の語が先に助けていた＝罠③）。
        "ページが大きすぎる": [
            "材料のページを取れません: ページが大きすぎます: "
            "https://p-town.dmm.com/machines/5079",
            _NOT_ENOUGH, _NO_MAT],
        "相手が落ちている": [
            "材料のページを取れません: HTTP 503: "
            "https://p-town.dmm.com/machines/5079",
            _NOT_ENOUGH, _NO_MAT],
    }
    for _name, _probs in _cases.items():
        _c = _amr._blocker_code({"blocked": [], "problems": _probs})
        t(f"★★{_name}晩は黙らない★★"
          "（本番では『名鑑の個別ページが0件』も同時に出る）",
          bool(_c) and _c not in PRE_RELEASE_QUIET)
    _c4 = _amr._blocker_code({"blocked": [], "problems": [
        "読めなかった出典があります（メーカー欄を確かめられない）: chonborista.com",
        "型式名: 型式名が1つの名鑑にしか載っていません"]})
    t("★★名鑑ページの採否を2AIに聞いている晩は、導入前は黙る対象★★"
      "（L聖闘士星矢で毎朝🟡が出ていた）",
      _c4 == "MAKER_REVIEW_PENDING" and _c4 in PRE_RELEASE_QUIET)
    for _bad in ("メーカー名簿を読めません: x", "メーカーが名簿にありません: 'x'",
                 "メーカーが食い違います（期待: a / 名鑑: b）"):
        _c5 = _amr._blocker_code({"blocked": [], "problems": [
            "読めなかった出典があります（メーカー欄を確かめられない）: chonborista.com",
            _bad]})
        t(f"★★メーカーの本物の異常は黙らない★★（{_bad[:12]}…・Codex review215）",
          _c5 == "MAKER_UNRESOLVED" and _c5 not in PRE_RELEASE_QUIET)
    _c2 = _amr._blocker_code({"blocked": [], "problems": [_NO_MAT]})
    t("　本当に材料が無いだけの晩は、今までどおり黙る対象",
      _c2 in PRE_RELEASE_QUIET)
    _c3 = _amr._blocker_code({"blocked": [], "problems": [_NOT_ENOUGH]})
    t("　世にまだ記事が無いだけの晩も、今までどおり黙る対象",
      _c3 in PRE_RELEASE_QUIET)

    t("　待ち行列も見られる", isinstance(check_pending(), list))
    # ★★待ち行列から外した機種を、その晩のぶんだけ数えて知らせる★★（Codex review202）
    import tempfile as _tf
    _keep_dir = globals()["LOG_DIR"]
    with _tf.TemporaryDirectory() as _td:
        globals()["LOG_DIR"] = _td
        try:
            with open(log_path("2026-10-01"), "w", encoding="utf-8") as f:
                f.write("[00:10] ★記録 [PENDING_GAVE_UP] 前の晩のぶん\n"
                        f"[23:30] {START_MARK}\n"
                        "[23:40] ★記録 [PENDING_PERMANENT_BLOCK] x\n")
            with open(log_path("2026-10-02"), "w", encoding="utf-8") as f:
                f.write("[00:05] ★記録 [PENDING_GAVE_UP] a\n"
                        "[00:06] ★記録 [PENDING_GAVE_UP] b\n"
                        f"[00:07] {END_MARK}\n"
                        f"[23:30] {START_MARK}\n"
                        "[23:31] ★記録 [PENDING_GAVE_UP] 次の晩のぶん\n")
            _cl = check_log("2026-10-01")
        finally:
            globals()["LOG_DIR"] = _keep_dir
    t("★★導入日から60日で外した新台を、その晩のぶんだけ数える★★"
      "（日をまたいだ部分も・前後の晩は数えない）",
      any("待ち行列から外した新台が 2 件" in x and "60日" in x for x in _cl))
    t("★★やり直しても記事にできない理由で外した新台も知らせる★★",
      any("やり直しても記事にできない" in x and "1 件" in x for x in _cl))
    t("　それは🔴（もう自動では記事にならない・Codex review203）",
      any(x.startswith(RED) and "やり直しても記事にできない" in x for x in _cl))
    _rmain = []
    _orig = (check_log, check_pending, check_stuck, check_now)
    try:
        globals()["check_log"] = lambda d: []
        globals()["check_pending"] = lambda *a: []
        globals()["check_now"] = lambda: []
        globals()["check_stuck"] = lambda *a: [RED + "赤い機種"]
        sys.argv = ["x", "--date", "2026-10-01"]
        _rmain.append(main())
        globals()["check_stuck"] = lambda *a: ["黄色い機種"]
        _rmain.append(main())
    finally:
        (globals()["check_log"], globals()["check_pending"],
         globals()["check_stuck"], globals()["check_now"]) = _orig
        sys.argv = ["x", "--selftest"]
    t("★★🔴が1件でもあれば終了コード2、それ以外の知らせは1★★"
      "（番兵が終了コードで🔴メールと🟡メールを分ける）",
      _rmain == [2, 1])

    import dmm_discover as _dd_n
    import dmm_machine as _dm_n
    import pending_machines as _pm_n
    import datetime as _dt_n
    # ★★2晩つづけて通す：機種ページで延期後の日付を確かめた翌晩に機種ページが取れなくても、番兵はカレンダーの古い日付で🔴を出さない★★
    #   （2026-12-20・Codex review423＝発見がカレンダーの日付で release_day を書き直していた。ドラゴンズドグマ2の形）
    import tempfile as _tf_n
    _keep_store, _keep_cand, _keep_f = _pm_n.STORE, _dd_n.candidates, _dm_n.fetch
    _row_n = {"id": "5125", "name": "スマスロ 試験機ドグマ2", "url": "https://p-town.dmm.com/machines/5125",
              "release_date": "2026-12-21", "kind": "パチスロ"}

    def _page_dated(_mid, get=None):
        return {"heading": "スマスロ 試験機ドグマ2", "maker": "エンターライズ", "release_date": "2027-03-08",
                "model_code": "", "has_model_code": False, "url": "https://p-town.dmm.com/machines/5125",
                "release_from_calendar": False}

    def _page_down(_mid, get=None):
        raise _dm_n.MachineError("取得できません（HTTP 503）")
    try:
        _pm_n.STORE = os.path.join(_tf_n.mkdtemp(prefix="uchi_disc_n_"), "pending.json")
        _dd_n.candidates = lambda today=None, months_ahead=_dd_n.MONTHS_AHEAD: ([dict(_row_n)], [])
        _dm_n.fetch = _page_dated
        _dd_n.run(apply_it=True)
        _n1 = check_stuck("2026-12-19")
        _it1 = dict(next(iter(_pm_n.load()["items"].values())))
        _dm_n.fetch = _page_down
        _dd_n.run(apply_it=True)
        _n2 = check_stuck("2026-12-19")
        _it2 = dict(next(iter(_pm_n.load()["items"].values())))
    finally:
        _pm_n.STORE, _dm_n.fetch = _keep_store, _keep_f
        _dd_n.candidates = _keep_cand
    # ★★機種ページが月まで・カレンダーが日まで：発見→記事づくりと通しても、番兵は月の1日で早すぎる🔴を出さない★★（Codex review424 の2）
    import add_machine_run as _amr_n

    def _page_month(_mid, get=None):
        return {"id": _mid, "heading": "スマスロ 試験機ドグマ2", "maker": "エンターライズ", "release_date": "2026-12",
                "model_code": "", "has_model_code": False, "url": "https://p-town.dmm.com/machines/5125",
                "release_from_calendar": False}
    try:
        _pm_n.STORE = os.path.join(_tf_n.mkdtemp(prefix="uchi_disc_m_"), "pending.json")
        _dd_n.candidates = lambda today=None, months_ahead=_dd_n.MONTHS_AHEAD: ([dict(_row_n)], [])
        _dm_n.fetch = _page_month
        _dd_n.run(apply_it=True, today=_dt_n.date(2026, 12, 5))
        _dm_m = _pm_n.load()
        _qm = next(iter(_dm_m["items"]))
        _dm_m["items"][_qm]["calendar_seen"] = "2026-12-05"
        _dm_m["items"][_qm] = _amr_n.fill_missing(_dm_m["items"][_qm])
        _pm_n.save(_dm_m)
        _nm = check_stuck("2026-12-05")
        _nm_late = check_stuck("2026-12-19")
    finally:
        _pm_n.STORE, _dm_n.fetch = _keep_store, _keep_f
        _dd_n.candidates = _keep_cand
    t("★★機種ページが月までなら、同じ月のカレンダーの日で番兵が読む（月の1日で早すぎる🔴を出さない・導入3日前からは出す）★★",
      _nm == [] and len(_nm_late) == 1)
    t("★★延期後の日付を機種ページで確かめた晩は、待ち行列の導入日をその日付にして、番兵は黙る★★（Codex review422・423）",
      _it1.get("page_release") == "2027-03-08" and _it1.get("release_day") == "2027-03-08"
      and _it1.get("calendar_day") == "2026-12-21" and _n1 == [])
    t("★★翌晩に機種ページが取れなくても、確かめた日付を覚えていて、カレンダーの古い日付で🔴を出さない★★（Codex review423 の1）",
      _it2.get("page_release") == "2027-03-08" and _n2 == [])

    ng = [n for n, ok in results if not ok]
    print(f"{nl}{len(results) - len(ng)}/{len(results)} 合格")
    if ng:
        print("失敗:", ng)
    return 1 if ng else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="見る日（既定は昨日）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--render-check", action="store_true",
                    help=argparse.SUPPRESS)   # ★試験専用★
    args = ap.parse_args()
    if args.render_check:
        return _render_check()
    if args.selftest:
        return selftest()
    day = args.date or (date.today() - timedelta(days=1)).isoformat()
    ng = check_log(day) + check_pending() + check_stuck() + check_now()
    if not ng:
        print(f"✅ {day}: 気になる点はありません")
        return 0
    print(f"★{day}: 確かめてほしい点が {len(ng)} 件★")
    for x in ng:
        print("  ✗ " + x[:200])
    # ★🔴が1件でもあれば終了コード2★＝番兵が🔴メールにする（2026-10-02）
    return 2 if any(str(x).startswith(RED) for x in ng) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:                # noqa: BLE001
        print(f"★想定外の失敗 {type(e).__name__}: {e}★")
        raise SystemExit(1)
