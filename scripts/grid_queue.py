"""★モードごとの「当たりやすいゲーム数」の表（◎○△）を、毎朝どの機種でやるかを決め、済んだ記録を持つ★（2026-12-08・運営者の決定）

使い方:
  python scripts/grid_queue.py --next 5                          … 今朝やる機種（同じ日は最初の割り当てを使い回す）
  python scripts/grid_queue.py --done <slug>                     … 記事とページに反映し、照合まで通したあとに呼ぶ（機械が確かめてから済みにする）
  python scripts/grid_queue.py --tried <slug> --result <結果>     … 済まなかったときの記録（UNDECIDED / NOT_APPLICABLE / UNREADABLE / ERROR）
  python scripts/grid_queue.py --check                           … 番人が毎朝呼ぶ（止まっていれば1・読めなければ2）
  python scripts/grid_queue.py --selftest

★順番（運営者の決定）★＝1日5機種
  ①見直しの期日を14日以上過ぎた機種のうち最も古い1つ（見直しが永遠に後回しにならないように）
  ②前の日に読めなかった・道具が止まった機種（1回だけ・1日2件まで）＝Codex review360 の6（やり直しで①を押し出さない）
  ③人気の上位20機種（DMMの人気順）のうち、まだ済んでいない機種から4つ
  ④新台（導入から30日以内・導入済み）のうち、まだ済んでいないか見直しの期日が来た機種から1つ。無ければ人気の次の候補
  ⑤人気の候補が残っていれば続けて人気から
  ⑥見直しの期日が来た機種（②と合わせて1日2件まで）
  ⑦サイトの並び順（machines.json の順）で、まだ済んでいない機種
★★順位は毎週変わるので、機種ごとに「済んだ記録」を持つ★★（運営者「重複のないように」）。
★済み＝いまの grid の控え（HAS か NONE_CONFIRMED）の指紋が、記事とページに反映した記録（applied_fp）と同じ★
  （Codex review358 の10＝「最後に成功した」だけでは、新しい控えを反映し損ねた機種を済みと数える）。
★対象外＝親の mode の控えが NONE_CONFIRMED の機種★（モードが無いので表を作る列が無い）。
★済みにできるのは、その日に mode_apply が使ったページを取り直して控えどおりと確かめた機種だけ★（mode_apply が書く grid_checks.json を読む・Codex review360 の4）。
  取り直して中身が変わっていたら（STALE）、済みと数えない＝また選ばれる。
★見直しの期日（due_at）は済んだ日に決めて控える★（新台かどうかが後で変わっても、期日超えの知らせが消えないように＝review360 の7）。
"""
import argparse
import datetime as _dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import local_paths as _lp  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MACHINES = os.path.join(BASE, "assets", "data", "machines.json")
DETAILS = os.path.join(BASE, "assets", "data", "machine-details")
STORE = _lp.doc("grid_queue.json")
CHECKS = _lp.doc("grid_checks.json")     # ★mode_apply が書く「使ったページを取り直した結果」★（ここは読むだけ）
RESULTS = ("UNDECIDED", "NOT_APPLICABLE", "UNREADABLE", "ERROR")
#   UNDECIDED      … 2AIで決まらなかった（3回で割れた）
#   NOT_APPLICABLE … 親の mode を決めたら NONE_CONFIRMED だった（表を作らない）
#   UNREADABLE     … 材料が読めなかった
#   ERROR          … 道具が止まった
TRANSIENT = ("UNREADABLE", "ERROR")
PER_DAY = 5
POP_TOP = 20
POP_SLOTS = 4
NEW_SLOTS = 1
NEW_DAYS = 30            # 導入からこの日数までが「新台」
RECHECK_NEW = 7          # 新台の済んだ機種を見直すまでの日数
RECHECK_OLD = 60         # それ以外
RECHECK_PER_DAY = 2      # 見直しは1日これだけまで
FORCE_OVERDUE = 14       # 見直しの期日をこれだけ過ぎたら、ほかより先に1件だけ入れる
RETRY_DAYS = 7           # 決まらなかった機種をもう一度選ぶまでの日数
RETRY_PER_DAY = 2        # 読めなかった・止まった機種のやり直しは1日これだけまで（期日超えの1件より後ろ）
STALL_NEW_DAYS = 7       # まだ済んでいない機種が、これだけ1件も済まなければ番人が知らせる
JST = _dt.timezone(_dt.timedelta(hours=9))


def _today() -> str:
    return _dt.datetime.now(JST).date().isoformat()


def _read_store() -> dict:
    """★無いは空・壊れていたら例外★（黙って0件と読まない）"""
    if not os.path.isfile(STORE):
        return {}
    with open(STORE, encoding="utf-8") as f:
        got = json.load(f)
    if not isinstance(got, dict) or not isinstance(got.get("tried", {}), dict):
        raise ValueError("grid_queue.json の形が違います")
    return got


def _write_store(data: dict) -> None:
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    os.replace(tmp, STORE)


def _days(a: str, b: str) -> int:
    try:
        return (_dt.date.fromisoformat(b[:10]) - _dt.date.fromisoformat(a[:10])).days
    except ValueError:
        return 10 ** 6


def is_new(m: dict, today: str) -> bool:
    rel = str((m or {}).get("release_date") or "")
    if len(rel) < 10:
        return False
    return 0 <= _days(rel, today) <= NEW_DAYS


def popular(machines: list) -> tuple:
    """★人気の上位20機種★ → (並び, 読めなかった理由)。★読めない日と「候補なし」を分ける★（Codex review358 の6）"""
    import popular_machines as _pm
    try:
        store = _pm.load_store()
    except Exception as e:                                   # noqa: BLE001
        return [], f"人気順の控えが読めません（{type(e).__name__}）"
    got = store.get("ranked")
    if not isinstance(got, list) or not got:
        return [], "人気順の控えに順位がありません"
    alive = {m.get("slug") for m in machines if isinstance(m, dict)}
    return [s for s in got if isinstance(s, str) and s in alive][:POP_TOP], ""


def states(verdicts: dict) -> tuple:
    """控えから → (mode の状態 {slug: state}, grid の控え {slug: 控え})"""
    modes, grids = {}, {}
    for k, v in (verdicts or {}).items():
        if not isinstance(v, dict) or "::" not in k:
            continue
        s, kind = k.split("::", 1)
        if kind == "mode":
            modes[s] = str(v.get("state") or "")
        elif kind == "grid":
            grids[s] = v
    return modes, grids


def is_done(slug: str, tried: dict, grids: dict) -> bool:
    g = grids.get(slug)
    t = tried.get(slug) or {}
    c = t.get("checked") if isinstance(t.get("checked"), dict) else {}
    # ★取り直して中身が変わっていた（STALE）控えは済みと数えない★（Codex review360 の4＝古い表を消したのに選ばれない）
    if isinstance(g, dict) and c.get("fp") == g.get("fp") and c.get("answer") == "STALE":
        return False
    return bool(isinstance(g, dict) and g.get("fp") and t.get("applied_fp") == g.get("fp"))


def read_checks() -> dict:
    """★mode_apply の控え★（無いは空・壊れていたら例外）"""
    if not os.path.isfile(CHECKS):
        return {}
    with open(CHECKS, encoding="utf-8") as f:
        got = json.load(f)
    if not isinstance(got, dict):
        raise ValueError("grid_checks.json の形が違います")
    return got


def merge_checks(tried: dict, checks: dict) -> dict:
    """読んだ控えを割り当ての記録に重ねる（書き戻しはしない＝控えの正本は grid_checks.json）"""
    out = {k: dict(v) if isinstance(v, dict) else v for k, v in (tried or {}).items()}
    for s, c in (checks or {}).items():
        if isinstance(c, dict):
            out.setdefault(s, {})["checked"] = dict(c)
    return out


def due_gap(s: str, tried: dict, rows: dict, today: str) -> int:
    """見直しの期日を何日過ぎたか（済んだ記録が無ければ -1）。★期日は済んだ日に控えた due_at★（無い古い記録だけ今の区分で計算）"""
    t = tried.get(s) or {}
    due = str(t.get("due_at") or "")
    if due:
        return _days(due, today)
    last = str(t.get("last_ok_at") or "")
    if not last:
        return -1
    need = RECHECK_NEW if is_new(rows.get(s), today) else RECHECK_OLD
    return _days(last, today) - need


def overdue_list(eligible: list, tried: dict, rows: dict, today: str) -> list:
    """★期日を14日以上過ぎた機種★＝一度でも済んだ機種全部（いま済んでいないものも）。割り当ての先頭枠と番人で同じものを使う"""
    return [s for s in eligible if (tried.get(s) or {}).get("last_ok_at")
            and due_gap(s, tried, rows, today) >= FORCE_OVERDUE]


def pick(n: int, machines: list, modes: dict, grids: dict, tried: dict, today: str,
         pop: list) -> list:
    """★純関数★（試験はここを直接呼ぶ）。並びの決まりはこのファイルの先頭の説明どおり。"""
    rows = {str(m.get("slug")): m for m in machines if isinstance(m, dict) and m.get("slug")}
    order = list(rows)
    eligible = [s for s in order if modes.get(s) != "NONE_CONFIRMED"]

    def recent_fail(s):
        t = tried.get(s) or {}
        return bool(t.get("at")) and t.get("result") in RESULTS and _days(str(t["at"]), today) < RETRY_DAYS

    undone = [s for s in eligible if not is_done(s, tried, grids) and not recent_fail(s)]
    # ★見直しの候補にも「最近決まらなかった」を当てる★（Codex review360 の6＝同じ日に2回選ばれた）
    due = sorted([s for s in eligible if is_done(s, tried, grids) and not recent_fail(s)
                  and due_gap(s, tried, rows, today) >= 0],
                 key=lambda s: -due_gap(s, tried, rows, today))
    retry = sorted([s for s in eligible
                    if str((tried.get(s) or {}).get("result")) in TRANSIENT
                    and int((tried.get(s) or {}).get("fails") or 1) == 1
                    and str((tried.get(s) or {}).get("at", "")) < today
                    and not is_done(s, tried, grids)],
                   key=lambda s: str(tried[s].get("at", "")))
    out = []
    budget_due = RECHECK_PER_DAY

    def add(s):
        """★一度でも済んだ機種（見直し）は、どの枠から入っても1日2件まで★（Codex review362 の2＝
        新しい控えが未反映の機種が人気枠から入り、見直しだけで5件埋まった）"""
        nonlocal budget_due
        if s in out or len(out) >= n:
            return False
        if (tried.get(s) or {}).get("last_ok_at"):
            if budget_due <= 0:
                return False
            budget_due -= 1
        out.append(s)
        return True

    # ★期日を大きく過ぎた見直しを先に★（やり直しが何件あっても押し出されない）
    # ★番人が「期日超え」と知らせるのと同じ集合から選ぶ★（Codex review361 の4＝いま済んでいない機種が漏れていた）
    forced = sorted([s for s in overdue_list(eligible, tried, rows, today) if not recent_fail(s)],
                    key=lambda s: -due_gap(s, tried, rows, today))[:1]
    for s in forced:
        add(s)
    _r = 0
    for s in retry:                     # ★入った数で数える★（Codex review363 の1＝見直しの上限で弾かれた分、初回の機種が飛ばされた）
        if _r >= RETRY_PER_DAY:
            break
        if add(s):
            _r += 1
    pop_undone = [s for s in pop if s in undone]
    k = 0
    for s in pop_undone:
        if k >= POP_SLOTS:
            break
        if add(s):
            k += 1
    new = [s for s in undone if is_new(rows.get(s), today)] + [s for s in due if is_new(rows.get(s), today)]
    for s in new:
        if s in out:
            continue
        if add(s):
            break
    for s in pop_undone:
        add(s)
    for s in due:
        add(s)
    for s in undone:
        add(s)
    return out[:max(0, n)]


def plan_next(n: int, machines: list, modes: dict, grids: dict, tried: dict, today: str,
              pop: list, plan) -> tuple:
    """★同じ日は最初に決めた割り当てを使い回す★（済んだ機種・今日試した機種は除く）→ (今日やる機種, 書く plan か None)"""
    plan = plan if isinstance(plan, dict) else {}
    if plan.get("date") == today:
        got = [s for s in (plan.get("slugs") or []) if isinstance(s, str)
               and str((tried.get(s) or {}).get("at", "")) != today]
        return got[:max(0, n)], None
    got = pick(n, machines, modes, grids, tried, today, pop)
    return got, {"date": today, "slugs": got}


def article_grid(slug: str):
    """記事データの「モード・ゾーン」の中の grid の表（無ければ None・節が無ければ "NO_SECTION"）"""
    import mode_grid as _mg
    p = os.path.join(DETAILS, f"{slug}.json")
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or not isinstance(d.get("sections"), list):
        raise ValueError("記事データの形が違います（sections が並びではない）")
    sec = next((s for s in d.get("sections") or [] if isinstance(s, dict)
                and s.get("title") == _mg.SECTION_TITLE), None)
    if sec is None:
        return "NO_SECTION"
    if not isinstance(sec.get("tables", []), list):
        raise ValueError("モード・ゾーンの節の tables が並びではありません")
    gs = [t for t in sec.get("tables") or [] if _mg.is_grid(t)]
    if len(gs) > 1:
        raise ValueError("grid の表が2つあります")
    return gs[0] if gs else None


def uncommitted(slug: str) -> str:
    """★記事データとページがコミット済みか★（空なら済み）。git が読めなければ問題として返す（fail-closed）"""
    import subprocess
    paths = [f"assets/data/machine-details/{slug}.json", f"machines/{slug}/index.html"]
    try:
        r = subprocess.run(["git", "-C", BASE, "status", "--porcelain", "--"] + paths,
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
    except Exception as e:                                   # noqa: BLE001
        return f"git が読めません（{type(e).__name__}）"
    if r.returncode != 0:
        return "git が読めません"
    return "コミットしていない変更があります: " + r.stdout.strip()[:120] if r.stdout.strip() else ""


def done_problem(slug: str, grids: dict, stale_pages=None, checked=None, today: str = "",
                 slugs=None, dirty=None) -> str:
    """★済みにしてよいか★（空なら よい）（Codex review358 の10・359 の6・360 の4）

    ①その機種が機種一覧にある ②今日、mode_apply がこの控えで使ったページを取り直して控えどおりと確かめた（checked）
    ③記事データが控えから作った姿と同じ ④ページも作り直した姿と同じ
    """
    import build_new_article as _ba
    g = grids.get(slug)
    if not isinstance(g, dict) or g.get("state") not in ("HAS", "NONE_CONFIRMED"):
        return "grid の控えがありません（先に mode_verdict --apply）"
    if slugs is not None and slug not in set(slugs):
        return "機種一覧にない機種です（ページを確かめられません）"
    want = "VALID" if g["state"] == "HAS" else "VALID_NONE"
    c = checked if isinstance(checked, dict) else {}
    if c.get("fp") != g.get("fp") or c.get("at") != today or c.get("answer") != want:
        return ("今日、この控えで使ったページを取り直して確かめた記録がありません"
                "（先に mode_apply を流す。ページが変わっていたら決め直し）")
    try:
        have = article_grid(slug)
    except Exception as e:                                   # noqa: BLE001
        return f"記事データが読めません（{type(e).__name__}: {str(e)[:60]}）"
    if g["state"] == "HAS":
        if have == "NO_SECTION" or have is None:
            return "記事にまだ表が入っていません（先に mode_apply --apply）"
        if have != _ba.grid_table(g["table"]):
            return "記事の表が控えと違います（先に mode_apply --apply）"
    else:
        if isinstance(have, dict):
            return "控えは「無い」なのに記事に古い表が残っています（先に mode_apply --apply）"
    if stale_pages is None:
        import build_machine_pages as _bmp
        stale, broken = _bmp.stale_pages(only={slug})
    else:
        stale, broken = stale_pages(slug)
    if broken:
        return f"ページを作れません（{broken[0]}）"
    if stale:
        return "ページが記事データと合っていません（ページを作り直してからコミット）"
    # ★コミットしていなければ済みにしない★（Codex review361 の2＝前の回で書いて止まった機種を keep から済みにできた）
    d = (dirty or uncommitted)(slug)
    if d:
        return f"{d}（担当を取ってコミットしてから）"
    return ""


def record_done(prev: dict, today: str, fp: str, new: bool = False) -> dict:
    v = dict(prev or {})
    due = (_dt.date.fromisoformat(today) + _dt.timedelta(days=RECHECK_NEW if new else RECHECK_OLD)).isoformat()
    v.update({"at": today, "result": "DONE", "fails": 0, "applied_fp": fp, "last_ok_at": today,
              "due_at": due})
    v.setdefault("first_done_at", today)
    return v


def tried_problem(slug: str, result: str, grids: dict, have=None) -> str:
    """★「表にしない」を、表が載っている控え・記事のまま記録しない★（Codex review361 の3・362 の3＝古い表と済みの記録が残った）"""
    if result != "NOT_APPLICABLE":
        return ""
    g = grids.get(slug)
    if isinstance(g, dict) and g.get("state") == "HAS":
        return ("この機種には「ある」の控え（表）があります＝2AIで「無い」（NONE_CONFIRMED）と控え直してから、"
                "mode_apply で表を外して --done（理由は decisions の why に書く）")
    try:
        cur = have(slug) if have is not None else article_grid(slug)
    except Exception as e:                                   # noqa: BLE001
        return f"記事データが読めません（{type(e).__name__}）"
    if isinstance(cur, dict):
        return "記事にまだ表が載っています＝mode_apply で表を外して --done"
    return ""


def record_tried(prev: dict, today: str, result: str) -> dict:
    """★試した日（at）と、最後に済んだ日（last_ok_at）・初めて済んだ日（first_done_at）は別に持つ★（Codex review359 の7）"""
    v = dict(prev or {})
    fails = int(v.get("fails") or 0) + 1 if result in TRANSIENT else 0
    v.update({"at": today, "result": result, "fails": fails})
    return v


def progress(machines: list, modes: dict, grids: dict, tried: dict, today: str) -> dict:
    """★番人が見る★＝①まだ済んでいない機種が7日1件も済まない ②見直しの期日を14日以上過ぎた機種がある（別々に）"""
    rows = {str(m.get("slug")): m for m in machines if isinstance(m, dict) and m.get("slug")}
    eligible = [s for s in rows if modes.get(s) != "NONE_CONFIRMED"]
    done = [s for s in eligible if is_done(s, tried, grids)]
    remaining = len(eligible) - len(done)
    firsts = [str(v.get("first_done_at") or "") for v in tried.values()]
    last_first = max((x for x in firsts if x), default="")
    started = str((tried.get("__since__") or {}).get("at") or "")
    stalled_new = False
    if remaining:
        base = last_first or started
        stalled_new = bool(base) and _days(base, today) >= STALL_NEW_DAYS
    # ★一度でも済んだ機種は、いま済んでいなくても（控えを決め直して反映し損ねた・出典が変わった）期日で見る★（review360 の7）
    overdue = overdue_list(eligible, tried, rows, today)
    return {"done": len(done), "eligible": len(eligible), "remaining": remaining,
            "last_first_done": last_first or "（まだ1機種も済んでいない）",
            "stalled_new": stalled_new, "overdue": overdue}


def _load_all():
    import mode_verdict as _mv
    with open(MACHINES, encoding="utf-8") as f:
        machines = json.load(f)
    modes, grids = states(_mv._read())
    return machines, modes, grids


def selftest() -> int:
    results = []

    def t(name, cond):
        results.append(bool(cond))
        print(("✅" if cond else "❌") + " " + name)

    T = "2026-12-10"
    ms = [{"slug": s} for s in ("p1", "p2", "p3", "p4", "p5", "p6", "o1", "o2")] \
        + [{"slug": "n1", "release_date": "2026-12-01"}, {"slug": "n2", "release_date": "2026-12-20"}]
    modes = {s["slug"]: "HAS" for s in ms}
    pop = ["p1", "p2", "p3", "p4", "p5", "p6"]
    g = {}
    t("★人気4＋新台1★", pick(5, ms, modes, g, {}, T, pop) == ["p1", "p2", "p3", "p4", "n1"])
    t("★新台がいなければ人気の5つ目★",
      pick(5, [m for m in ms if m["slug"] != "n1"], modes, g, {}, T, pop) == ["p1", "p2", "p3", "p4", "p5"])
    t("★導入前の新台は新台の枠に入れない★（解析がまだ無い）",
      "n2" not in pick(5, ms, modes, g, {}, T, pop))
    _gd = {s: {"fp": "f" + s, "state": "HAS"} for s in ("p1", "p2", "p3", "p4", "p5", "p6", "n1")}
    _td = {s: {"applied_fp": "f" + s, "last_ok_at": "2026-12-09"} for s in _gd}
    t("★★人気が全部済んだら、サイトの並び順で埋める★★（20機種が全部済むのを待たない）",
      pick(5, ms, modes, _gd, _td, T, pop)[:2] == ["o1", "o2"])
    t("★★済んだ機種は、順位が変わっても選ばない★★（機種ごとの済んだ記録）",
      all(s not in pick(5, ms, modes, _gd, _td, T, ["p6", "p5", "p1"]) for s in ("p1", "p5", "p6")))
    _gd2 = {**_gd, "p1": {"fp": "新しい控え", "state": "HAS"}}
    t("★★控えが新しくなったのに反映していない機種は、もう一度選ぶ★★（applied_fp が違う）",
      "p1" in pick(5, ms, modes, _gd2, _td, T, pop))
    t("★モードが無いと決まった機種は選ばない★",
      "p1" not in pick(5, ms, {**modes, "p1": "NONE_CONFIRMED"}, g, {}, T, pop))
    t("★モードがまだ決まっていない機種も選ぶ★（その日にモードを先に決める）",
      "p1" in pick(5, ms, {k: v for k, v in modes.items() if k != "p1"}, g, {}, T, pop))
    t("★決まらなかった機種は7日あける★",
      "p1" not in pick(5, ms, modes, g, {"p1": {"at": "2026-12-08", "result": "UNDECIDED"}}, T, pop))
    t("★読めなかった機種は、翌日に先頭で1回だけやり直す★",
      pick(5, ms, modes, g, {"o2": {"at": "2026-12-09", "result": "UNREADABLE", "fails": 1}}, T, pop)[0] == "o2")
    t("　（2回続けて読めなければ先頭にしない）",
      pick(5, ms, modes, g, {"o2": {"at": "2026-12-09", "result": "UNREADABLE", "fails": 2}}, T, pop)[0] != "o2")
    _td3 = {s: {"applied_fp": "f" + s, "last_ok_at": "2026-12-09"} for s in _gd}
    _td3["n1"] = {"applied_fp": "fn1", "last_ok_at": "2026-12-02"}
    t("★新台の済んだ機種は7日で見直す★", "n1" in pick(5, ms, modes, _gd, _td3, T, pop))
    _td4 = dict(_td3)
    _td4["p6"] = {"applied_fp": "fp6", "last_ok_at": "2026-09-01"}
    t("★★見直しの期日を14日以上過ぎた機種は、ほかより先に1件入る★★",
      pick(5, ms, modes, _gd, _td4, T, pop)[0] == "p6")
    _many = {s: {"applied_fp": "f" + s, "last_ok_at": "2026-10-05"} for s in _gd}
    t("★見直しは1日2件まで★（見直しだけで5件が埋まらない）",
      sum(1 for s in pick(5, ms, modes, _gd, _many, T, pop) if s in _gd) <= 2)
    t("★同じ日は最初の割り当てを使い回す★",
      plan_next(5, ms, modes, g, {}, T, pop, {"date": T, "slugs": ["o1", "o2"]})[0] == ["o1", "o2"])
    t("★今日試した機種は、使い回しから外す★",
      plan_next(5, ms, modes, g, {"o1": {"at": T}}, T, pop, {"date": T, "slugs": ["o1", "o2"]})[0] == ["o2"])
    v = record_done({"first_done_at": "2026-11-01"}, T, "fp1")
    t("★初めて済んだ日は残す・最後に済んだ日を書く★", v["first_done_at"] == "2026-11-01" and v["last_ok_at"] == T)
    t("★見直しの期日を済んだ日に控える★（新台は7日・ほかは60日）",
      record_done({}, T, "f", new=True)["due_at"] == "2026-12-17" and v["due_at"] == "2027-02-08")
    _rt = {s: {"result": "UNREADABLE", "fails": 1, "at": "2026-12-09"} for s in ("p1", "p2", "p3", "p4", "p5")}
    _rt["o1"] = {"applied_fp": "fo1", "last_ok_at": "2026-09-01", "first_done_at": "2026-09-01"}
    _go = {**g, "o1": {"fp": "fo1", "state": "HAS"}}
    _pk = pick(5, ms, modes, _go, _rt, T, pop)
    t("★★期日を大きく過ぎた見直しは、やり直しが何件あっても先頭★★（Codex review360 の6）",
      _pk[0] == "o1" and sum(1 for s in _pk if s in _rt and s != "o1") <= RETRY_PER_DAY)
    _rf = {**_td, "p6": {"applied_fp": "fp6", "last_ok_at": "2026-09-01", "at": "2026-12-09", "result": "UNDECIDED"}}
    t("★★見直しで決まらなかった機種を、7日のうちにまた選ばない★★（Codex review360 の6）",
      "p6" not in pick(5, ms, modes, _gd, _rf, T, pop))
    _nd = {"n1": {"applied_fp": "fn1", "last_ok_at": "2026-11-01", "due_at": "2026-11-08", "first_done_at": "2026-11-01"}}
    t("★★新台でなくなっても、控えた期日で期日超えを知らせ続ける★★（Codex review360 の7）",
      "n1" in progress(ms, modes, _gd, _nd, "2027-01-10")["overdue"])
    _mm = {"p6": {"applied_fp": "古い控え", "last_ok_at": "2026-09-01", "due_at": "2026-10-31",
                  "first_done_at": "2026-09-01"}}
    t("★★控えを決め直して反映し損ねた機種も、期日超えに数える★★（Codex review360 の7）",
      "p6" in progress(ms, modes, _gd, _mm, T)["overdue"])
    _gd5 = {**_gd, "o1": {"fp": "新しい控え", "state": "HAS"}}
    _mm5 = {"o1": {"applied_fp": "古い控え", "last_ok_at": "2026-09-01", "due_at": "2026-10-31",
                   "first_done_at": "2026-09-01"}}
    t("★★期日超えと知らせている機種は、いま済んでいなくても先頭に入る★★（Codex review361 の4）",
      pick(5, ms, modes, _gd5, _mm5, T, pop)[0] == "o1")
    _gd6 = {s: {"fp": "新" + s, "state": "HAS"} for s in ("p1", "p2", "p3", "p4", "p5")}
    _mm6 = {s: {"applied_fp": "旧" + s, "last_ok_at": "2026-09-01", "due_at": "2026-10-31",
                "first_done_at": "2026-09-01"} for s in _gd6}
    _rt7 = {"p1": {"result": "UNREADABLE", "fails": 1, "at": "2026-12-08", "last_ok_at": "2026-09-01"},
            "p2": {"result": "UNREADABLE", "fails": 1, "at": "2026-12-08", "last_ok_at": "2026-09-01"},
            "o2": {"result": "UNREADABLE", "fails": 1, "at": "2026-12-09"},
            "p3": {"applied_fp": "fp3", "last_ok_at": "2026-09-01", "due_at": "2026-10-31"}}
    _gd7 = {"p3": {"fp": "fp3", "state": "HAS"}}
    t("★★見直しの上限で弾かれたやり直しの代わりに、初回の機種のやり直しを入れる★★（Codex review363 の1）",
      "o2" in pick(5, ms, modes, _gd7, _rt7, T, pop))
    t("★★一度済んだ機種（見直し）は、人気枠から入っても1日2件まで★★（Codex review362 の2）",
      sum(1 for s in pick(5, ms, modes, _gd6, _mm6, T, pop) if s in _mm6) == RECHECK_PER_DAY)
    v2 = record_tried(v, "2026-12-11", "UNREADABLE")
    t("★★試して失敗しても、最後に済んだ日は消えない★★（Codex review359 の7）", v2["last_ok_at"] == T)
    pr = progress(ms, modes, {}, {"__since__": {"at": "2026-12-01"}}, T)
    t("★始めてから7日1件も済まなければ止まっている★", pr["stalled_new"])
    pr2 = progress(ms, modes, _gd, {**_many, "p6": {"applied_fp": "fp6", "last_ok_at": "2026-09-01"}}, T)
    t("★見直しの期日を14日以上過ぎた機種を、別に知らせる★", "p6" in pr2["overdue"])
    _gs = {"x": {"fp": "FX", "state": "HAS"}}
    t("★★取り直して変わっていたら（STALE）済みと数えない＝また選ばれる★★（Codex review360 の4）",
      is_done("x", {"x": {"applied_fp": "FX", "checked": {"fp": "FX", "answer": "VALID"}}}, _gs)
      and not is_done("x", {"x": {"applied_fp": "FX", "checked": {"fp": "FX", "answer": "STALE"}}}, _gs))
    t("　（読んだ控えを、割り当ての記録に重ねる）",
      merge_checks({"x": {"applied_fp": "FX"}}, {"x": {"fp": "FX", "answer": "STALE", "at": T}})["x"]["checked"]["answer"]
      == "STALE")
    # ★★済みにする前の照合★★
    import build_new_article as _ba
    import mode_grid as _mg
    global DETAILS
    import tempfile
    keep = DETAILS
    DETAILS = tempfile.mkdtemp(prefix="gq_")
    try:
        GT = {"headers": ["G数", "通常A"], "rows": [["100G", "◎"]],
              "scope": {"from": "AT・ボーナス終了後", "hit": "CZ"}}
        with open(os.path.join(DETAILS, "x.json"), "w", encoding="utf-8") as f:
            json.dump({"sections": [{"title": _mg.SECTION_TITLE, "type": "table",
                                     "tables": [_ba.grid_table(GT)]}]}, f, ensure_ascii=False)
        ok_pages = lambda s: ([], [])                        # noqa: E731
        G1 = {"x": {"state": "HAS", "table": GT, "fp": "FX"}}
        CK = {"fp": "FX", "answer": "VALID", "at": T}

        def dp(grids=G1, pages=ok_pages, checked=CK, slugs=("x",), dirty=lambda s: ""):
            return done_problem("x", grids, pages, checked=checked, today=T, slugs=slugs, dirty=dirty)
        t("★記事とページが控えどおりで、今日確かめていれば済みにできる★", dp() == "")
        t("★★ページが古いままなら済みにしない★★（JSONまで書いて止まった、を済みにしない）",
          dp(pages=lambda s: (["x"], [])) != "")
        t("★記事の表が控えと違えば済みにしない★",
          dp(grids={"x": {**G1["x"], "table": {**GT, "rows": [["100G", "○"]]}}}) != "")
        t("★控えが「無い」なのに古い表が残っていれば済みにしない★",
          dp(grids={"x": {"state": "NONE_CONFIRMED", "table": None, "fp": "FX"}},
             checked={**CK, "answer": "VALID_NONE"}) != "")
        t("★控えが無ければ済みにしない★", dp(grids={}) != "")
        t("★★今日、使ったページを取り直して確かめていなければ済みにしない★★（Codex review360 の4）",
          dp(checked=None) != "" and dp(checked={**CK, "at": "2026-12-09"}) != "")
        t("★★確かめたのが別の控えなら済みにしない★★", dp(checked={**CK, "fp": "古い控え"}) != "")
        t("★★確かめた結果が「変わった」なら済みにしない★★", dp(checked={**CK, "answer": "STALE"}) != "")
        t("★機種一覧にない機種は済みにしない★（ページ照合が空振りする）", dp(slugs=("y",)) != "")
        t("★★コミットしていない記事・ページでは済みにしない★★（Codex review361 の2）",
          dp(dirty=lambda s: "コミットしていない変更があります") != "")
        t("★★表が載っている控えのまま「表にしない」は記録しない★★（Codex review361 の3）",
          tried_problem("x", "NOT_APPLICABLE", G1, have=lambda s: None) != ""
          and tried_problem("x", "NOT_APPLICABLE", {}, have=lambda s: None) == ""
          and tried_problem("x", "UNDECIDED", G1) == "")
        with open(os.path.join(DETAILS, "bad.json"), "w", encoding="utf-8") as f:
            json.dump({"sections": {}}, f)
        t("★記事データの形が壊れていたら「表にしない」は記録しない★（Codex review363 の3）",
          tried_problem("bad", "NOT_APPLICABLE", {}) != "")
        t("★★控えを「無い」にしても、記事に表が残っていれば「表にしない」は記録しない★★（Codex review362 の3）",
          tried_problem("x", "NOT_APPLICABLE", {"x": {"state": "NONE_CONFIRMED"}}, have=lambda s: {"role": "grid"}) != "")
    finally:
        import shutil
        shutil.rmtree(DETAILS, ignore_errors=True)
        DETAILS = keep
    ok = sum(results)
    print(f"\n{ok}/{len(results)} 合格")
    return 0 if ok == len(results) else 1


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:                                        # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="当たりやすいゲーム数の表の割り当てと済んだ記録")
    ap.add_argument("--next", type=int, metavar="N")
    ap.add_argument("--done", metavar="SLUG")
    ap.add_argument("--tried", metavar="SLUG")
    ap.add_argument("--result", choices=RESULTS)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    today = _today()
    try:
        machines, modes, grids = _load_all()
        store = _read_store()
        checks = read_checks()
    except Exception as e:                                   # noqa: BLE001
        print(f"★控えが読めません★（{type(e).__name__}: {str(e)[:80]}）")
        return 2
    store.setdefault("tried", {}).setdefault("__since__", {"at": today})
    for _v in store["tried"].values():
        if isinstance(_v, dict):
            _v.pop("checked", None)          # ★書き戻すのは割り当ての記録だけ★
    tried = merge_checks(store["tried"], checks)
    if a.next is not None:
        pop, why = popular(machines)
        if why:
            print(f"★人気順が読めません★ {why}（人気の枠は使わず、新台とサイトの並び順で選びます）")
        got, plan = plan_next(a.next, machines, modes, grids, tried, today, pop, store.get("plan"))
        if plan is not None:
            store["plan"] = {**plan, "pop_why": why}
            _write_store(store)
        for s in got:
            label = ("人気" if s in pop else "新台" if is_new(next((m for m in machines if m.get("slug") == s), {}), today)
                     else "見直し" if is_done(s, tried, grids) else "並び順")
            mode = modes.get(s) or "未決（先にモード・ゾーンを決める）"
            print(f"{s}\t{label}\tモード={mode}")
        if not got:
            print("今日やる機種はありません")
        return 0
    if a.done:
        bad = done_problem(a.done, grids, checked=(tried.get(a.done) or {}).get("checked"), today=today,
                           slugs=[m.get("slug") for m in machines if isinstance(m, dict)])
        if bad:
            print(f"★済みにしませんでした★ {bad}")
            return 1
        row = next((m for m in machines if isinstance(m, dict) and m.get("slug") == a.done), {})
        store["tried"][a.done] = record_done(store["tried"].get(a.done), today, grids[a.done]["fp"],
                                            new=is_new(row, today))
        _write_store(store)
        print(f"済みにしました: {a.done}（{grids[a.done]['state']}）")
        return 0
    if a.tried:
        if not a.result:
            print("★--result が要ります★")
            return 1
        bad = tried_problem(a.tried, a.result, grids)
        if bad:
            print(f"★記録しませんでした★ {bad}")
            return 1
        store["tried"][a.tried] = record_tried(store["tried"].get(a.tried), today, a.result)
        _write_store(store)
        print(f"記録しました: {a.tried} → {a.result}")
        return 0
    if a.check:
        if "__since__" not in (store.get("tried") or {}) or not os.path.isfile(STORE):
            _write_store(store)
        p = progress(machines, modes, grids, tried, today)
        print(f"当たりやすいゲーム数の表: 済み {p['done']}/{p['eligible']}・最後に初めて済んだ日 {p['last_first_done']}")
        bad = 0
        if p["stalled_new"]:
            print(f"🟡 まだ済んでいない機種が{STALL_NEW_DAYS}日以上1件も済んでいません（朝の STEP 1-MG を確かめる）")
            bad = 1
        if p["overdue"]:
            print(f"🟡 見直しの期日を{FORCE_OVERDUE}日以上過ぎた機種があります: " + "・".join(p["overdue"][:10]))
            bad = 1
        return bad
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
