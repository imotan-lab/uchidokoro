# -*- coding: utf-8 -*-
"""★DMMの導入カレンダーの日付を使ってよいかを、2AIが決めて控える唯一の場所★（2026-12-20・運営者の判断「A」）

使い方:
  python scripts/release_verdict.py --apply <決定ファイル> [--dry-run]
  python scripts/release_verdict.py --list
  python scripts/release_verdict.py --selftest

★なぜ要るか★（運営者「カレンダーはそのひとつじゃだめかもね」）
  DMMの機種ページが導入日を「未定」と書いていても、DMMの導入カレンダーに日付があれば、
  ★その1か所だけで★ 番兵の「導入3日前」🔴と記事の導入日に使っていた（2026-11-11の決まり「2A」）。
  2026-12-17〜21 のドラゴンズドグマ2は、機種ページ「未定」・なな徹「2027/3/8」なのに、カレンダーだけ 12/21 のまま残り、
  延期された機種に毎朝🔴が出た。★カレンダーと機種ページが食い違うときは、2AIが全部の出典を読んで決める★。
★★DMMの機種ページの日付も同じ★★（2026-12-21・運営者「11時以降に直して」）＝12/21 の朝、ドラゴンズドグマ2の機種ページが
  「未定」から延期前の「2026年12月21日」に戻り、メーカー公式「2027年3月」・なな徹「2027/3/8」と食い違ったまま毎朝🔴が出た。
  ★機種ページの日付に UNDECIDED が記録されていれば、dmm_machine.parse がその日付を「未定」と同じに扱う★（記事に書かない・🔴を出さない）。
  ★聞くのは、機種ページの日付で導入 ALERT_DAYS 日前を過ぎ、一度は試して記事にできていない機種だけ★（page_day_near・
  夜の新台タスクの _fill_missing_dmm）＝新台は毎晩何機種もあるので、全部は聞かない。

★決定ファイル★（Writeツールで書く・by は claude と codex の組、Codexが利用制限なら claude-agent-a と claude-agent-b）
  {"machine_id": "5125", "day": "2026-12-21", "decision": "CONFIRM" か "UNDECIDED", "by": [...], "why": "<15字以上>"}
    CONFIRM   … DMMの日付（day）が今の導入日で正しい＝機種ページが「未定」でもこの日付で記事にしてよい・番兵が導入3日前から🔴
    UNDECIDED … 延期・中止・決まっていない＝「未定」として扱う（🔴を出さない・記事に日付を書かない）
  ★day はDMMが出している日付そのまま（導入カレンダーか機種ページ）★（ほかの名鑑の日付を書く口ではない＝記事に出る導入日はDMMの値）。

★機械が見るのは形だけ★＝機種の番号・日付の形・決定の種類・判断者の組・理由15字。
  ★効くのは同じ (機種の番号, 日付) のときだけ★＝カレンダーの日付が変われば、もう一度2AIへ問いが出る。
  ★「決まっていない」は UNDECIDED_DAYS 日で切れる★（そのあいだに導入が決まっていればカレンダーが正しくなっているので、もう一度聞く）。
  ★控えが読めないときは「使ってよい」と言わない★（fail-closed＝カレンダーの日付を使わず、未定として待つ）。
控え＝Documents/uchidokoro/release_verdicts.json（リポジトリの外）
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "scripts"))

import confirmed_values as _cv                            # noqa: E402
import local_paths as _lp                                 # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:                                         # noqa: BLE001
    pass

STORE = _lp.doc("release_verdicts.json")
MIN_WHY = 15
DECISIONS = ("CONFIRM", "UNDECIDED")
UNDECIDED_DAYS = 7
ALERT_DAYS = 3        # ★番兵の「導入3日前」と同じ★（add_machine_health.OWNER_ALERT_DAYS・自己試験が一致を見る）
_ID = re.compile(r"\d{1,7}")
_DAY = re.compile(r"20\d\d-\d\d-\d\d")


class Unreadable(Exception):
    """控えが読めない（壊れている）"""


def _today() -> str:
    return _dt.date.today().isoformat()


def _is_day(s) -> bool:
    if not isinstance(s, str) or not _DAY.fullmatch(s):
        return False
    try:
        _dt.date.fromisoformat(s)
    except ValueError:
        return False
    return True


def problems(dec) -> list:
    """★決定ファイルが書けるかを見る★（空なら書ける）"""
    if not isinstance(dec, dict):
        return ["決定ファイルが辞書ではありません"]
    out = []
    extra = set(dec) - {"machine_id", "day", "decision", "by", "why", "page_month"}
    if extra:
        out.append(f"知らない鍵があります: {sorted(extra)}")
    if not isinstance(dec.get("machine_id"), str) or not _ID.fullmatch(dec.get("machine_id") or ""):
        out.append("machine_id はDMMの機種ページの番号（数字だけの文字列）です")
    if not _is_day(dec.get("day")):
        out.append("day はカレンダーに載っている日付（YYYY-MM-DD）です")
    if dec.get("decision") not in DECISIONS:
        out.append(f"decision は {'/'.join(DECISIONS)} のどちらかです: {dec.get('decision')!r}")
    _by = dec.get("by")
    if not (isinstance(_by, list) and len(_by) == 2 and all(isinstance(x, str) for x in _by)) \
            or not _cv.judges_exact(_by):
        out.append("by は claude と codex の組（または claude-agent-a と claude-agent-b の組）です")
    if not isinstance(dec.get("why"), str) or len(dec["why"].strip()) < MIN_WHY:
        out.append(f"why は{MIN_WHY}字以上で、なぜそう決めたかを書いてください")
    # ★page_month＝判断したときの機種ページの年月（機種ページが年月までのときだけ・任意）★（2026-12-21・代役 review445）
    if "page_month" in dec and not (isinstance(dec["page_month"], str) and re.fullmatch(r"20\d\d-\d\d", dec["page_month"])):
        out.append("page_month は判断したときの機種ページの年月（YYYY-MM）です")
    return out


def load(path: str = "") -> dict:
    """控えを読む（無ければ空）。★壊れていたら Unreadable★"""
    p = path or STORE
    if not os.path.exists(p):
        return {"schema": 1, "verdicts": {}}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise Unreadable(f"{p}: {type(e).__name__}: {str(e)[:100]}") from e
    if not isinstance(d, dict) or d.get("schema") != 1 or not isinstance(d.get("verdicts"), dict):
        raise Unreadable(f"{p}: 形が違います")
    return d


def _save(d: dict, path: str = "") -> None:
    p = path or STORE
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".release_verdicts_", suffix=".tmp", dir=os.path.dirname(p) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _key(mid: str, day: str) -> str:
    """★控えの鍵＝「機種の番号:日付」★"""
    return f"{mid}:{day}"


def verdict(machine_id, day, path: str = "", today: str = "") -> str:
    """★(機種の番号, カレンダーの日付) に効いている2AIの判断★＝"CONFIRM" / "UNDECIDED" / ""（判断なし）

    ★控えが読めない・記録が壊れているときは ""★＝使ってよいとは言わない（呼ぶ側は「未定」として待ち、2AIへ問う）。
    """
    return _record(machine_id, day, path, today)[0]


def month_verdict(machine_id, day, page_month: str, path: str = "", today: str = "") -> str:
    """★機種ページが年月まで（page_month）のとき、カレンダーの日付 day に効いている2AIの判断★（2026-12-21・代役 review445）

    同じ月の日付なら verdict と同じ。★別の月の日付への CONFIRM は、判断したときの機種ページの年月（page_month）が
    今と同じときだけ効く★（機種ページが延期で別の月に変わっても、古いカレンダーの日付で記事を作らない）。
    """
    dec, rec = _record(machine_id, day, path, today)
    pm = str(page_month or "")
    if dec == "CONFIRM" and pm and not str(day).startswith(pm) and rec.get("page_month") != pm:
        return ""
    # ★機種ページが年月を書いていたときの CONFIRM は、機種ページが「未定」・日付に変わったら（page_month を渡さない）効かせない★
    #   （代役 review446＝延期で機種ページが「未定」に変わったのに、古いカレンダーの日付で記事を作った）＝もう一度聞く
    if dec == "CONFIRM" and not pm and rec.get("page_month"):
        return ""
    return dec


def _record(machine_id, day, path: str = "", today: str = ""):
    """(判断, 記録) を返す。判断が無ければ ("", {})"""
    mid, day = str(machine_id or ""), str(day or "")
    if not _ID.fullmatch(mid) or not _is_day(day):
        return "", {}
    try:
        _vs = load(path)["verdicts"]
    except Unreadable:
        return "", {}
    # ★控えは (機種の番号, 日付) ごと★（2026-12-21・Codex review434＝機種ごとに1件だと、カレンダーの新しい日付を CONFIRM したとき
    #   機種ページの古い日付への UNDECIDED が消え、延期前の日付が戻った）。前からある機種ごとの記録も、同じ日付なら読む
    rec = _vs.get(_key(mid, day))
    if rec is None:
        rec = _vs.get(mid)
    if not isinstance(rec, dict) or problems({k: rec.get(k) for k in ("machine_id", "day", "decision", "by", "why", "page_month")
                                              if k in rec or k != "page_month"}):
        return "", {}
    if rec.get("machine_id") != mid or rec.get("day") != day:
        return "", {}                      # ★カレンダーの日付が変わった＝聞き直す★
    if rec["decision"] == "UNDECIDED":
        at = str(rec.get("decided_at") or "")[:10]
        if not _is_day(at):
            return "", {}
        t = _dt.date.fromisoformat(today or _today())
        if not 0 <= (t - _dt.date.fromisoformat(at)).days < UNDECIDED_DAYS:
            return "", {}                  # ★「決まっていない」は7日で切れる＝もう一度聞く★
    return rec["decision"], rec


def calendar_ok(machine_id, day, path: str = "", today: str = "") -> bool:
    """★カレンダーの日付を、機種ページが「未定」でも使ってよいか★（2AIが CONFIRM したときだけ True）"""
    return month_verdict(machine_id, day, "", path, today) == "CONFIRM"


def page_day_undecided(machine_id, day, path: str = "", today: str = "") -> bool:
    """★機種ページの日付に、2AIが「延期・未定」と記録しているか★（2026-12-21）＝True なら、その日付は「未定」と同じに扱う"""
    return verdict(machine_id, day, path, today) == "UNDECIDED"


def page_day_near(day, today: str = "") -> bool:
    """★機種ページの日付で、導入 ALERT_DAYS 日前を過ぎたか（過ぎた後も含む）★＝番兵が🔴を出しはじめる日

    ★読めない日付は False★（ここは問いを出すかどうかの判断。🔴を出すかは番兵が別に決める）
    """
    if not _is_day(day):
        return False
    t = _dt.date.fromisoformat(today or _today())
    return (_dt.date.fromisoformat(day) - t).days <= ALERT_DAYS


def question_text(name: str, machine_id: str, day: str, page_unread: bool = False, page_day: bool = False,
                  page_said: str = "", page_month: str = "") -> str:
    """★2AIへの問いの文（夜の新台・育成・番兵で同じ文）★

    page_unread＝その晩は機種ページを取れなかった（★「未定」と書いてあったとは言わない★・Codex review426）
    page_day＝日付は機種ページに出ている（導入が近いのに記事にできていない・2026-12-21）
    page_said＝機種ページの日付（2AIが延期と記録済み）。問う日付 day はカレンダーの別の日付（Codex review435 の1）
    """
    if page_said:
        return (f"★導入日が食い違っています★ {name}（DMM {machine_id}）＝DMMの導入カレンダーは {day}、"
                f"機種ページは {page_said}（その日付は2AIが延期・未定と記録済み）"
                f"{'（★今晩は機種ページを取れず、前に機種ページで見た日付です★）' if page_unread else ''}"
                f"／DMMの機種ページ・導入カレンダー・メーカー公式・なな徹などの名鑑を2AIで読み、★{day} が今の導入日として正しいか★を決めてください"
                f"／決定ファイル（machine_id={machine_id}・day={day}・decision＝正しければ CONFIRM、延期・中止・決まっていなければ UNDECIDED・"
                "by・why 15字以上）を書いて python scripts/release_verdict.py --apply <決定ファイル>"
                "／決まるまでは「未定」として待ちます（記事に日付を書かず、導入3日前の🔴も出しません）")
    if page_day:
        return (f"★導入日を確かめてください★ {name}（DMM {machine_id}）＝DMMの機種ページは {day} 導入ですが、"
                "導入が近いのにまだ記事にできていません（延期前の日付が残っていることがあります）"
                f"{'（★今晩は機種ページを取れず、前に機種ページで見た日付です★）' if page_unread else ''}"
                f"／DMMの機種ページ・導入カレンダー・メーカー公式・なな徹などの名鑑を2AIで読み、★{day} が今の導入日として正しいか★を決めてください"
                f"／決定ファイル（machine_id={machine_id}・day={day}・decision＝正しければ CONFIRM、延期・中止・決まっていなければ UNDECIDED・"
                "by・why 15字以上）を書いて python scripts/release_verdict.py --apply <決定ファイル>"
                "／UNDECIDED なら、その日付は「未定」と同じに扱います（記事に日付を書かず、導入3日前の🔴も出しません）")
    _pg = (f"機種ページはこの晩取れず、前に見たときは {page_month} まで（日付なし）" if page_unread and page_month
           else "機種ページはこの晩取れず確かめられていません" if page_unread
           else f"機種ページは {page_month} まで（日付なし）" if page_month else "機種ページは「未定」")
    _hd = "★導入日を確かめられていません★" if page_unread else "★導入日が食い違っています★"
    return (f"{_hd} {name}（DMM {machine_id}）＝DMMの導入カレンダーは {day}、{_pg}"
            f"／DMMの機種ページ・導入カレンダー・なな徹などの名鑑を2AIで読み、★{day} が今の導入日として正しいか★を決めてください"
            f"／決定ファイル（machine_id={machine_id}・day={day}・decision＝正しければ CONFIRM、延期・中止・決まっていなければ UNDECIDED・"
            + (f"page_month={page_month}（★判断したときの機種ページの年月★）・" if page_month else "")
            + "by・why 15字以上）を書いて python scripts/release_verdict.py --apply <決定ファイル>"
            "／決まるまでは「未定」として待ちます（記事に日付を書かず、導入3日前の🔴も出しません）")


def apply(dec: dict, path: str = "", dry_run: bool = False, today: str = "") -> int:
    """書く。0=書いた（dry_run は書けることを確かめた）／1=断った／2=控えが読めない"""
    pr = problems(dec)
    if pr:
        for x in pr:
            print(f"  ✗ {x}")
        return 1
    try:
        d = load(path)
    except Unreadable as e:
        print(f"  ✗ 控えが読めません（書きません）: {e}")
        return 2
    rec = dict(dec, by=sorted(dec["by"]), why=dec["why"].strip(), decided_at=today or _today())
    if dry_run:
        print(f"  書けます（試しなので書いていません）: {rec['machine_id']} {rec['day']} {rec['decision']}")
        return 0
    d["verdicts"][_key(rec["machine_id"], rec["day"])] = rec
    # ★前からある機種ごとの記録が同じ日付なら外す★（新しい鍵の記録が正。別の日付の記録はそのまま残す）
    _old = d["verdicts"].get(rec["machine_id"])
    if isinstance(_old, dict) and _old.get("day") == rec["day"]:
        del d["verdicts"][rec["machine_id"]]
    _save(d, path)
    print(f"  控えました: DMM {rec['machine_id']} のカレンダーの日付 {rec['day']} → {rec['decision']}")
    return 0


def selftest() -> int:
    ok = fail = 0

    def t(label, cond):
        nonlocal ok, fail
        if cond:
            ok += 1
        else:
            fail += 1
            print(f"❌ {label}")

    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "rv.json")
        good = {"machine_id": "5125", "day": "2026-12-21", "decision": "CONFIRM",
                "by": ["claude", "codex"], "why": "DMMの機種ページは未定だがカレンダーとなな徹が同じ日を出している"}
        t("判断が無ければ使わない", calendar_ok("5125", "2026-12-21", p) is False and verdict("5125", "2026-12-21", p) == "")
        t("正しい決定は書ける", apply(good, p, today="2026-12-20") == 0)
        t("CONFIRM のあとは同じ日付で使える", calendar_ok("5125", "2026-12-21", p) is True)
        t("★カレンダーの日付が変われば使わない（聞き直す）★", calendar_ok("5125", "2026-12-28", p) is False
          and verdict("5125", "2026-12-28", p) == "")
        t("別の機種には効かない", calendar_ok("5126", "2026-12-21", p) is False)
        und = dict(good, decision="UNDECIDED", why="なな徹は2027/3/8で機種ページも未定・延期とみられる")
        t("UNDECIDED も書ける", apply(und, p, today="2026-12-20") == 0)
        t("UNDECIDED のあとは使わない", calendar_ok("5125", "2026-12-21", p, today="2026-12-21") is False
          and verdict("5125", "2026-12-21", p, today="2026-12-21") == "UNDECIDED")
        t("★UNDECIDED は7日で切れる（聞き直す）★", verdict("5125", "2026-12-21", p, today="2026-12-26") == "UNDECIDED"
          and verdict("5125", "2026-12-21", p, today="2026-12-27") == "")
        t("★CONFIRM は日数で切れない★", apply(good, p, today="2026-12-01") == 0
          and calendar_ok("5125", "2026-12-21", p, today="2027-01-30") is True)
        for label, bad, word in (
                ("判断者が1人", dict(good, by=["claude"]), "by は"),
                ("判断者の組が混ざる", dict(good, by=["claude", "claude-agent-a"]), "by は"),
                ("理由が短い", dict(good, why="正しい"), "why は"),
                ("決定の種類が違う", dict(good, decision="YES"), "decision は"),
                ("日付の形が違う", dict(good, day="2026-12"), "day は"),
                ("無い日付", dict(good, day="2026-02-30"), "day は"),
                ("番号が数字でない", dict(good, machine_id="51a5"), "machine_id は"),
                ("番号が数値", dict(good, machine_id=5125), "machine_id は"),
                ("知らない鍵", dict(good, after="2027-03-08"), "知らない鍵"),
                ("判断者が1つの文字列（保存で1字ずつに割れる）", dict(good, by="claude,codex"), "by は"),
                ("判断者が数", dict(good, by=42), "by は"),
                ("判断者の組に文字列でないもの", dict(good, by=["claude", 1]), "by は")):
            pr = problems(bad)
            t(f"断る: {label}", any(x.startswith(word) for x in pr))
        t("断った決定は書かない", apply(dict(good, by=["claude"]), p) == 1)
        before = open(p, encoding="utf-8").read()
        t("試しは書かない", apply(dict(good, day="2027-01-05"), p, dry_run=True) == 0
          and open(p, encoding="utf-8").read() == before)
        with open(p, "w", encoding="utf-8") as f:
            f.write("{壊れた")
        t("★控えが読めなければ使わない（fail-closed）★", calendar_ok("5125", "2026-12-21", p) is False)
        t("控えが読めなければ書かない（終了コード2）", apply(good, p) == 2)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"schema": 1, "verdicts": {"5125": dict(good, by=["claude"], decided_at="2026-12-20")}}, f)
        t("★記録そのものが壊れていたら使わない★", calendar_ok("5125", "2026-12-21", p) is False)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"schema": 1, "verdicts": {"5125": dict(good, machine_id="5126", decided_at="2026-12-20")}}, f)
        t("★鍵と中身の番号が違う記録は使わない★", calendar_ok("5125", "2026-12-21", p) is False)
        _qu = question_text("試験機", "5125", "2026-12-21", page_unread=True)
        t("★★取れなかった晩の問いは「未定」と言わない（取れず確かめられていないと書く）★★（Codex review426 の3）",
          "「未定」" not in _qu.split("／")[0] and "取れず" in _qu and "release_verdict.py --apply" in _qu)
        t("問いの文に道具と決める値が入る", "release_verdict.py --apply" in question_text("x", "5125", "2026-12-21")
          and "day=2026-12-21" in question_text("x", "5125", "2026-12-21"))
        _qp = question_text("x", "5125", "2026-12-21", page_day=True)
        t("★★機種ページの日付の問いは「機種ページは◯日」と書き、「未定」とは言わない★★（2026-12-21）",
          "機種ページは 2026-12-21" in _qp and "「未定」" not in _qp.split("／")[0]
          and "release_verdict.py --apply" in _qp and "day=2026-12-21" in _qp)
        _qs = question_text("x", "5125", "2026-12-28", page_said="2026-12-21")
        t("★★機種ページの日付が延期と記録済みで、カレンダーの別の日付を問う文★★（Codex review435 の1）",
          "導入カレンダーは 2026-12-28" in _qs and "機種ページは 2026-12-21" in _qs and "day=2026-12-28" in _qs)
        t("　機種ページを取れなかった晩の問いは、前に見た日付だと書く（Codex review437 の1）",
          "前に機種ページで見た日付" in question_text("x", "5125", "2026-12-21", page_unread=True, page_day=True)
          and "前に機種ページで見た日付" not in _qp)
        t("　取れなかった晩の食い違いの問いも、前に見た日付だと書く（Codex review438 の3）",
          "前に機種ページで見た日付" in question_text("x", "5125", "2026-12-28", page_said="2026-12-21", page_unread=True)
          and "前に機種ページで見た日付" not in _qs)
        t("　年月までの機種ページを取れなかった晩は、前に見た年月を書く（Codex review443 の1）",
          "前に見たときは 2026-12 まで（日付なし）" in question_text("x", "5125", "2026-12-21", page_unread=True, page_month="2026-12"))
        # ★★機種ページが年月まで：別の月の日付への CONFIRM は、判断したときの年月が今と同じときだけ効く★★（代役 review445）
        t("　年月までの問いは、決定ファイルに page_month を書くよう案内する",
          "page_month=2026-12" in question_text("x", "5125", "2027-01-05", page_month="2026-12"))
        t("　page_month の形を見る", problems(dict(good, page_month="2026/12")) != [] and problems(dict(good, page_month="2026-12")) == [])
        _pm = os.path.join(td, "rv_pm.json")
        apply(dict(good, day="2027-01-05", page_month="2026-12"), path=_pm, today="2026-12-21")
        apply(dict(good, day="2026-12-24"), path=_pm, today="2026-12-21")
        apply(dict(good, day="2026-12-28", decision="UNDECIDED", why="延期のお知らせがありカレンダーの日付はまだ決まっていない"),
              path=_pm, today="2026-12-21")
        t("★★年月までの機種ページ：別の月の CONFIRM は、判断したときの年月が同じときだけ効く・同じ月の CONFIRM と UNDECIDED はそのまま★★（代役 review445）",
          [month_verdict("5125", "2027-01-05", "2026-12", path=_pm, today="2026-12-21"),
           month_verdict("5125", "2027-01-05", "2027-03", path=_pm, today="2026-12-21"),
           month_verdict("5125", "2026-12-24", "2027-03", path=_pm, today="2026-12-21"),
           month_verdict("5125", "2026-12-24", "2026-12", path=_pm, today="2026-12-21"),
           month_verdict("5125", "2026-12-28", "2027-03", path=_pm, today="2026-12-21")]
          == ["CONFIRM", "", "", "CONFIRM", "UNDECIDED"])
        t("★★機種ページが年月を書いていたときの CONFIRM は、機種ページが「未定」に変わったら（calendar_ok）効かせない★★（代役 review446）",
          calendar_ok("5125", "2027-01-05", path=_pm, today="2026-12-21") is False
          and calendar_ok("5125", "2026-12-24", path=_pm, today="2026-12-21") is True)
        t("　machine_id と day が同じでも、page_month の付いた記録を verdict も読める",
          verdict("5125", "2027-01-05", path=_pm, today="2026-12-21") == "CONFIRM")
        t("　機種ページが年月までのときは、そう書く（Codex review442 の2）",
          "機種ページは 2026-12 まで（日付なし）" in question_text("x", "5125", "2026-12-21", page_month="2026-12"))
        t("導入3日前から問いの対象（当日・過ぎた後も）", page_day_near("2026-12-21", "2026-12-18")
          and page_day_near("2026-12-21", "2026-12-21") and page_day_near("2026-12-21", "2027-01-10"))
        t("導入4日前より先は問いの対象にしない", not page_day_near("2026-12-21", "2026-12-17"))
        t("読めない日付は問いの対象にしない", not page_day_near("2026-12", "2026-12-20")
          and not page_day_near("2026-02-30", "2026-02-27"))
        _p2 = os.path.join(td, "rv2.json")
        t("判断が無ければ機種ページの日付は「未定」扱いにしない", page_day_undecided("5125", "2026-12-21", _p2) is False)
        apply(und, _p2, today="2026-12-21")
        t("★UNDECIDED のあいだは機種ページの日付を「未定」扱い★", page_day_undecided("5125", "2026-12-21", _p2, today="2026-12-21"))
        t("★別の日付には効かない（機種ページの日付が変われば聞き直す）★",
          page_day_undecided("5125", "2027-03-08", _p2, today="2026-12-21") is False)
        t("★7日で切れる★", page_day_undecided("5125", "2026-12-21", _p2, today="2026-12-28") is False)
        apply(good, _p2, today="2026-12-21")
        t("CONFIRM は「未定」扱いにしない", page_day_undecided("5125", "2026-12-21", _p2, today="2026-12-21") is False)
        _p3 = os.path.join(td, "rv3.json")
        apply(und, _p3, today="2026-12-21")
        apply(dict(good, day="2027-03-08"), _p3, today="2026-12-21")
        t("★★同じ機種の別の日付を CONFIRM しても、古い日付への UNDECIDED は消えない★★（Codex review434 の1）",
          verdict("5125", "2026-12-21", _p3, today="2026-12-22") == "UNDECIDED"
          and verdict("5125", "2027-03-08", _p3, today="2026-12-22") == "CONFIRM")
        with open(_p3, "w", encoding="utf-8") as f:
            json.dump({"schema": 1, "verdicts": {"5125": dict(und, by=["claude", "codex"], decided_at="2026-12-21")}}, f)
        t("前からある機種ごとの記録も、同じ日付なら読む", verdict("5125", "2026-12-21", _p3, today="2026-12-22") == "UNDECIDED"
          and verdict("5125", "2027-03-08", _p3, today="2026-12-22") == "")
        apply(dict(good, day="2027-03-08"), _p3, today="2026-12-22")
        t("　別の日付を書いても、前からある記録は残る", verdict("5125", "2026-12-21", _p3, today="2026-12-22") == "UNDECIDED")
        apply(good, _p3, today="2026-12-22")
        t("　同じ日付を書き直したら、前からある記録は新しい鍵へ移る",
          "5125" not in load(_p3)["verdicts"] and verdict("5125", "2026-12-21", _p3, today="2026-12-22") == "CONFIRM")
    print(f"{ok}/{ok + fail} 合格")
    return 1 if fail else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.list:
        try:
            d = load()
        except Unreadable as e:
            print(f"控えが読めません: {e}")
            return 2
        for mid, r in sorted(d["verdicts"].items()):
            print(f"  DMM {mid}  {r.get('day')}  {r.get('decision')}  {r.get('decided_at')}  {str(r.get('why'))[:60]}")
        return 0
    if a.apply:
        try:
            with open(a.apply, encoding="utf-8") as f:
                dec = json.load(f)
        except (OSError, ValueError) as e:
            print(f"  ✗ 決定ファイルが読めません: {e}")
            return 1
        return apply(dec, dry_run=a.dry_run)
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
