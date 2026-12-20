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

★決定ファイル★（Writeツールで書く・by は claude と codex の組、Codexが利用制限なら claude-agent-a と claude-agent-b）
  {"machine_id": "5125", "day": "2026-12-21", "decision": "CONFIRM" か "UNDECIDED", "by": [...], "why": "<15字以上>"}
    CONFIRM   … カレンダーの日付（day）が今の導入日で正しい＝機種ページが「未定」でもこの日付で記事にしてよい・番兵が導入3日前から🔴
    UNDECIDED … 延期・中止・決まっていない＝「未定」として扱う（🔴を出さない・記事に日付を書かない）
  ★day はカレンダーに載っている日付そのまま★（ほかの名鑑の日付を書く口ではない＝記事に出る導入日はDMMの値）。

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
    extra = set(dec) - {"machine_id", "day", "decision", "by", "why"}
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


def verdict(machine_id, day, path: str = "", today: str = "") -> str:
    """★(機種の番号, カレンダーの日付) に効いている2AIの判断★＝"CONFIRM" / "UNDECIDED" / ""（判断なし）

    ★控えが読めない・記録が壊れているときは ""★＝使ってよいとは言わない（呼ぶ側は「未定」として待ち、2AIへ問う）。
    """
    mid, day = str(machine_id or ""), str(day or "")
    if not _ID.fullmatch(mid) or not _is_day(day):
        return ""
    try:
        rec = load(path)["verdicts"].get(mid)
    except Unreadable:
        return ""
    if not isinstance(rec, dict) or problems({k: rec.get(k) for k in ("machine_id", "day", "decision", "by", "why")}):
        return ""
    if rec.get("machine_id") != mid or rec.get("day") != day:
        return ""                          # ★カレンダーの日付が変わった＝聞き直す★
    if rec["decision"] == "UNDECIDED":
        at = str(rec.get("decided_at") or "")[:10]
        if not _is_day(at):
            return ""
        t = _dt.date.fromisoformat(today or _today())
        if not 0 <= (t - _dt.date.fromisoformat(at)).days < UNDECIDED_DAYS:
            return ""                      # ★「決まっていない」は7日で切れる＝もう一度聞く★
    return rec["decision"]


def calendar_ok(machine_id, day, path: str = "", today: str = "") -> bool:
    """★カレンダーの日付を、機種ページが「未定」でも使ってよいか★（2AIが CONFIRM したときだけ True）"""
    return verdict(machine_id, day, path, today) == "CONFIRM"


def question_text(name: str, machine_id: str, day: str, page_unread: bool = False) -> str:
    """★2AIへの問いの文（夜の新台・育成・番兵で同じ文）★

    page_unread＝その晩は機種ページを取れなかった（★「未定」と書いてあったとは言わない★・Codex review426）
    """
    _pg = "機種ページはこの晩取れず確かめられていません" if page_unread else "機種ページは「未定」"
    _hd = "★導入日を確かめられていません★" if page_unread else "★導入日が食い違っています★"
    return (f"{_hd} {name}（DMM {machine_id}）＝DMMの導入カレンダーは {day}、{_pg}"
            f"／DMMの機種ページ・導入カレンダー・なな徹などの名鑑を2AIで読み、★{day} が今の導入日として正しいか★を決めてください"
            f"／決定ファイル（machine_id={machine_id}・day={day}・decision＝正しければ CONFIRM、延期・中止・決まっていなければ UNDECIDED・"
            "by・why 15字以上）を書いて python scripts/release_verdict.py --apply <決定ファイル>"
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
    d["verdicts"][rec["machine_id"]] = rec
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
