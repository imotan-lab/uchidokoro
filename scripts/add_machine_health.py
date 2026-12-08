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
                     "MAKER_REVIEW_PENDING")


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
        rel = _pend.release_of(it)
        # ★★DMMが導入日を「未定」と書いている機種は知らせない★★（2026-10-02）
        #   導入が決まっていないので、情報が無いのは当たり前。
        #   ★見るのは印だけ★＝符丁（RELEASE_TBD）は導入日が決まった晩も
        #   次に止まるまで古いまま残るので、符丁で黙ると決まった機種まで隠れる。
        if it.get("release_tbd"):
            # ★★ただし DMMのカレンダーが日付まで出しているなら、導入3日前から🔴★★（2026-11-10・代役の指摘＝
            #   機種ページは「未定」のまま、カレンダーには 12/7 導入と載っている新台が3機種あり、毎晩「未定」の印が
            #   付き直って記事づくりにも🔴にも乗らなかった）。カレンダーの日付は毎晩の発見（dmm_discover）が取り直している
            # ★導入日を受け取ったのが2日以内（今もカレンダーに載っている）で、導入日当日までだけ★（代役の指摘＝
            #   終わりが無く毎朝🔴が出続ける・カレンダーから消えた古い日付でも出ていた）
            _seen = str(it.get("release_seen") or "")
            _td = str(today or date.today().isoformat())[:10]
            _fresh = bool(_seen) and (date.fromisoformat(_td) - date.fromisoformat(_seen[:10])).days <= 2
            if len(str(rel)) == 10 and _fresh and _td <= str(rel) and not far_from_release(rel, today):
                ng.append(
                    f"{RED}{it.get('name')} は機種ページの導入日が「未定」のままですが、DMMのカレンダーでは"
                    f"{rel} 導入で、{OWNER_ALERT_DAYS}日前を過ぎても記事にできていません（{it.get('identity_url')}）")
            continue
        # ★★一度外して、30日ごとの試し直しで戻した機種は🔴にしない★★（2026-11-10・Codexの指摘）＝
        #   導入から60日以上たった機種なので、ここを通すと戻した翌朝に毎回🔴になる。
        #   外したことは外した晩に知らせ済み（PENDING_GAVE_UP）。
        #   ★外すのは🔴だけ★（洗い出し2回目）＝直す前は「同じ理由で続けて止まる」などの🟡まで黙っていた。
        #   戻すとき回数を0にしている（pending_machines.revive）ので、戻したあとの止まり方だけで数える。
        # ★★導入3日前を過ぎても記事にできていない＝運営者へ🔴★★（2026-10-02）
        #   ★止まった理由は問わない★（Codex review200 の指摘）＝取得の失敗や
        #   うちの都合で止まっていても、読者から見れば「導入日に記事が無い」。
        if rel and not far_from_release(rel, today) and not it.get("revived_at"):
            ng.append(
                f"{RED}{it.get('name')} は導入日（{rel}）の"
                f"{OWNER_ALERT_DAYS}日前を過ぎましたが、まだ記事にできていません"
                f"（理由: {code or '記録なし'}／{it.get('identity_url')}）")
            continue
        # ★★導入がまだ先で、情報が世に出ていないだけなら知らせない★★
        #   （2026-08-30・台帳#507）
        #   ★実測＝導入65日前の2機種が10回続けて出ていた★。
        #   このままだと導入日まで毎朝出続けて、本物の警告が埋もれる。
        if code in PRE_RELEASE_QUIET and far_from_release(rel, today):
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
                           release_day="2026-10-19")})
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
                       "release": "2026-10-19", "release_seen": "2026-10-16", "tries": 30,
                       "last_blocker": "RELEASE_TBD", "blocker_streak": 11,
                       "release_tbd": True,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        _rt = check_stuck("2026-10-17")
        t("★★機種ページは未定でも、カレンダーに日付があれば導入3日前から🔴★★（代役の指摘＝12/7導入の新台が見張りから外れていた）",
          len(_rt) == 1 and _rt[0].startswith(RED) and check_stuck("2026-10-01") == [])
        t("　導入日を過ぎたら🔴を出し続けない／古い日付（3日以上受け取っていない）でも出さない（代役の指摘）",
          check_stuck("2026-10-21") == [] and check_stuck("2026-10-20") == [])
        _fake({"q_1": {"name": "導入日を過ぎた未定の機種", "state": "READY",
                       "release": "2026-10-19", "release_seen": "2026-10-20", "tries": 30,
                       "last_blocker": "RELEASE_TBD", "blocker_streak": 11, "release_tbd": True,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        t("　（単独で）日付が新しくても、導入日を過ぎたら出さない", check_stuck("2026-10-20") == [])
        _fake({"q_1": {"name": "古い日付の未定の機種", "state": "READY",
                       "release": "2026-10-19", "release_seen": "2026-10-10", "tries": 30,
                       "last_blocker": "RELEASE_TBD", "blocker_streak": 11, "release_tbd": True,
                       "identity_url": "https://p-town.dmm.com/machines/1"}})
        t("　（単独で）導入日の前でも、日付を3日以上受け取っていなければ出さない", check_stuck("2026-10-17") == [])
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
