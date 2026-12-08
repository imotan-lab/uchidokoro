# -*- coding: utf-8 -*-
"""★控えた判断を、実際の記事に書き込む★（2026-09-02・台帳#523の②・7段目）

★Codexのレビュー36の指摘★＝
「`mode_corpus` は読み口しかなく、材料へ入れる生産側がありません」
＝★仕組みは全部あるのに、記事に届く道が無かった★。

★この道具がやること★
  1. いまの証拠の集合を作り直す（★本体1ページだけ★＝軽い確認）
  2. 控えが使えるか確かめる（指紋が違えば使わない）
  3. 記事の節を作って、正しい位置へ入れる／消す

★やらないこと★＝判断しない。文章を書かない。
  出す文言は `build_new_article` が持つ決まり文句だけ。

★書き込むのは1機種だけ★＝`--slug` が要る（罠㉛）。
★既定は書かない★＝`--apply` を付けたときだけ書く。

使い方:
    python scripts/mode_apply.py --slug monkeyv           # 何が起きるか見る
    python scripts/mode_apply.py --slug monkeyv --apply   # 実際に書く
    python scripts/mode_apply.py --selftest
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:                                            # noqa: BLE001
    pass

import build_new_article as _ba                              # noqa: E402
import mode_verdict as _mv                                   # noqa: E402
import local_paths as _lp                                    # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DETAILS = os.path.join(BASE, "assets", "data", "machine-details")
# ★grid の使ったページを取り直した結果の控え★（grid_queue がこのファイルを読む＝互いを取り込まない）
GRID_CHECKS = _lp.doc("grid_checks.json")


def plan(detail: dict, box) -> dict:
    """★記事をどう直すか★を決める（書き込まない）。

    box … `build_new_article.mode_section` が返した節、または None

    返り: {"action": …, "sections": …, "why": …}
      keep   … 変えない
      insert … 入れる
      update … 差し替える
      remove … 消す（★控えが使えなくなった＝欄ごと出さない★）
    """
    if not isinstance(detail, dict) or not isinstance(
            detail.get("sections"), list):
        return {"action": "", "sections": None, "why": "記事の形が違います"}
    secs = list(detail["sections"])
    at = next((i for i, s in enumerate(secs)
               if isinstance(s, dict) and s.get("title") == _ba.MODE_TITLE),
              -1)
    if box is None:
        if at < 0:
            return {"action": "keep", "sections": secs, "why": "控えがありません"}
        # ★控えが使えなくなったら消す★＝古い判断を残さない
        return {"action": "remove", "sections": secs[:at] + secs[at + 1:],
                "why": "控えが使えなくなりました（欄ごと出しません）"}
    if at >= 0:
        if secs[at] == box:
            return {"action": "keep", "sections": secs, "why": "変わりません"}
        secs[at] = box
        return {"action": "update", "sections": secs, "why": "中身が変わりました"}
    # ★入れる位置★＝「基本スペック」の次（無ければ決まった位置）
    titles = [s.get("title") if isinstance(s, dict) else "" for s in secs]
    pos = next((p for ti, p in _ba.OPTIONAL_SECTIONS
                if ti == _ba.MODE_TITLE), 2)
    if "基本スペック" in titles:
        pos = titles.index("基本スペック") + 1
    return {"action": "insert", "sections": secs[:pos] + [box] + secs[pos:],
            "why": "控えができました"}


def corpus_now(slug: str, quick=None, fetch=None, text_of=None):
    """★いまの証拠の集合★（★サイトごとに、本体1ページだけで確かめる★）

    返り: (状態, 集合, 理由)
      "VALID"      … 控えを反映してよい
      "STALE"      … 証拠が変わった＝★節を消す★
      "UNREADABLE" … ★いま確認できないだけ＝何も書かない★

    ★★「確認できない」と「控えが無効」を分ける★★
      （2026-09-02・Codexのレビュー37の重大②）
      ★直す前は両方 None にして節を消していた★＝
      ★当時の★後片づけは記録も消していたので、★普段の手順で必ず節が消えた★。
      一時的な503でも同じだった。
    """
    import page_corpus as _pc
    import mode_ask as _ma

    mp = os.path.join(_ma.WORK, f"{slug}_manifest.json")
    if not os.path.isfile(mp):
        # ★記録が無いのは「確認できない」★（控えが無効になったのではない）
        return "UNREADABLE", None, "証拠の記録がありません（先に mode_ask を）"
    try:
        with open(mp, encoding="utf-8") as f:
            man = json.load(f)
    except Exception as e:                                   # noqa: BLE001
        return "UNREADABLE", None, f"証拠の記録を読めません（{type(e).__name__}）"
    if not isinstance(man, dict):
        return "UNREADABLE", None, "証拠の記録の形が違います"
    saved = man.get("manifest")
    if not isinstance(saved, dict):
        return "UNREADABLE", None, "証拠の記録の形が違います"
    if man.get("slug") != slug:
        return "UNREADABLE", None, \
            f"証拠の記録は別の機種のものです（{man.get('slug')}）"

    roots = man.get("roots")
    per = man.get("per_root")
    # ★★本体URLが無ければ断る★★（Codexのレビュー37の重大③）
    #   ★直す前は0回のループを抜けて、1ページも確認せず古い控えを採用した★
    if not isinstance(roots, list) or not roots:
        return "UNREADABLE", None, "証拠の記録に本体URLがありません"
    if not isinstance(per, dict) or set(per) != {str(x) for x in roots}:
        return "UNREADABLE", None, \
            "証拠の記録に、サイトごとの記録がそろっていません"

    if quick is None:
        import fetched_page as _fp
        import html_check as _hc
        import new_machine_watch as _nmw
        fetch = fetch or (lambda u: _fp.fetch(u, "claim_material"))
        text_of = text_of or (lambda pg: _hc.visible_text(pg.cleaned_html))
        quick = _pc.quick_check
        ctx = _nmw.fetching("claim_material")
    else:
        import contextlib as _cl
        ctx = _cl.nullcontext()

    with ctx:
        for root in roots:
            # ★★サイトごとの記録と比べる★★（重大①）
            #   ★合体した記録と比べると必ず「変わった」になる★
            got, why = quick(_ma.catalog_of(root), root, fetch, text_of,
                             per[str(root)])
            if got == "CHANGED":
                return "STALE", None, f"{root} … {why}"
            if got != "SAME":
                # ★いま読めないだけ★＝何も書かない
                return "UNREADABLE", None, f"{root} … {why or got}"
    return "VALID", saved, ""


def grid_pages_now(slug: str, corpus, fetch=None, text_of=None):
    """★grid の控えが、いま使ったページに照らして使えるか★（Codex review358 の3・review360 の3と4）

    返り: (答え, 理由, 控えの指紋)
      "VALID"      … 控えは「ある」で、使ったページが全部同じ＝表を入れてよい
      "VALID_NONE" … 控えは「無い」で、使ったページが全部同じ＝表を入れない（「無い」も確かめ直す）
      "NONE"       … 控えが無い・使えない（表は入れない）
      "STALE"      … 使ったページの中身が変わった（表は入れない＝割り当てで決め直す）
      "UNREADABLE" … ★いま確かめられないだけ★＝何も書かない（mode_apply 全体を止める）
    ★全部のページを先に取ってから比べる★（取る順番で答えが変わらないように＝1枚目が変わっていて
      2枚目が読めないとき、順番しだいで古い表を消していた）。
    ★quick_check は下位ページの中身の書き換えを見ない★ので、grid は使ったページそのものの指紋で見る。
    """
    import mode_verdict as _mv
    import page_corpus as _pc
    st, gv = _mv.grid_verdict(slug, corpus)
    if st not in ("HAS", "NONE_CONFIRMED"):
        # ★使えない控えの指紋も返す★（呼んだ側が「変わった」と控える＝あとで読み直すと、間に保存された新しい控えに付けてしまう・review363 の2）
        _raw = _mv._read().get(_mv._key(slug, "grid"))
        return "NONE", (gv if isinstance(gv, str) else st), \
            (str(_raw.get("fp") or "") if isinstance(_raw, dict) else "")
    fp = str(gv.get("fp") or "")
    if fetch is None:
        import fetched_page as _fp
        import html_check as _hc
        import new_machine_watch as _nmw
        fetch = lambda u: _fp.fetch(u, "claim_material")            # noqa: E731
        text_of = text_of or (lambda pg: _hc.visible_text(pg.cleaned_html))
        ctx = _nmw.fetching("claim_material")
    else:
        import contextlib as _cl
        ctx = _cl.nullcontext()
    got = {}
    with ctx:
        for u in sorted((gv.get("pages_fp") or {})):
            try:
                got[u] = _pc._fp(text_of(fetch(u)))
            except Exception as e:                           # noqa: BLE001
                return "UNREADABLE", f"使ったページを取れません（{u} … {str(e)[:60]}）", fp
    for u, want in sorted((gv.get("pages_fp") or {}).items()):
        if got.get(u) != want:
            return "STALE", f"使ったページの中身が変わりました（{u}）", fp
    return ("VALID" if st == "HAS" else "VALID_NONE"), "", fp


def note_grid_check(slug: str, answer: str, fp: str) -> None:
    """★確かめた結果を控える★（grid_queue が読む＝--done は「今日、この控えで確かめた」ことを見る／
    STALE なら済みと数えない＝また選ばれる）。{slug: {fp, answer, at}}・壊れていたら例外（黙って上書きしない）"""
    if not fp or answer not in ("VALID", "VALID_NONE", "STALE"):
        return
    import datetime as _dt
    got = {}
    if os.path.isfile(GRID_CHECKS):
        with open(GRID_CHECKS, encoding="utf-8") as f:
            got = json.load(f)
        if not isinstance(got, dict):
            raise ValueError("grid_checks.json の形が違います")
    today = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=9))).date().isoformat()
    got[slug] = {"fp": fp, "answer": answer, "at": today}
    os.makedirs(os.path.dirname(GRID_CHECKS), exist_ok=True)
    tmp = GRID_CHECKS + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(got, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, GRID_CHECKS)


def run(slug: str, apply: bool) -> int:
    p = os.path.join(DETAILS, f"{slug}.json")
    if not os.path.isfile(p):
        print(f"★記事データがありません★（{p}）")
        return 1
    state, corpus, why = corpus_now(slug)
    if state == "UNREADABLE":
        # ★★いま確認できないだけ★★＝★記事を1文字も触らない★
        #   （2026-09-02・Codexのレビュー37の重大②）
        print(f"★いま確認できません★ {why}")
        print("★記事は触っていません★")
        return 1
    grid_fp = None
    gst, gfp = "NONE", ""
    if state != "STALE":
        # ★★grid（当たりやすいゲーム数の表）も同じ書き手が作る★★（Codex review359 の2＝書き手を2つにしない）
        gst, gwhy, gfp = grid_pages_now(slug, corpus)
        if gst == "UNREADABLE":
            print(f"★いま確認できません（当たりやすいゲーム数の表）★ {gwhy}")
            print("★記事は触っていません★")
            return 1
        note_grid_check(slug, gst, gfp)
        if gst == "STALE":
            print(f"★当たりやすいゲーム数の表は載せません★ {gwhy}（割り当てで決め直します）")
        # ★確かめた控えの指紋を渡す★＝その間に控えが差し替わっていたら表を足さない（Codex review360 の3）
        grid_fp = gfp if gst == "VALID" else None
    if state == "STALE" or gst == "NONE":
        # ★★使えない grid の控えは、どの道でも「変わった」と控える★★（Codex review361 の1・362 の1）＝
        #   証拠の集合が変わった（節ごと消す）日も、モードの控えだけ決め直して古い grid が使えなくなった日も、
        #   控えの指紋が同じままだと「済み」と数え、同じ日の古い確認で --done も通っていた
        if state == "STALE":
            _g = _mv._read().get(_mv._key(slug, "grid"))
            gfp = str(_g.get("fp") or "") if isinstance(_g, dict) else ""
        if gfp:
            note_grid_check(slug, "STALE", gfp)
    box = None if state == "STALE" else _ba.mode_box_for(slug, corpus, grid_fp=grid_fp)
    if state == "STALE":
        print(f"★証拠が変わりました★ {why}")
    with open(p, encoding="utf-8") as f:
        detail = json.load(f)
    got = plan(detail, box)
    if not got["action"]:
        print("★" + got["why"] + "★")
        return 1
    print(f"{slug}: {got['action']}（{got['why']}）")
    if got["action"] == "keep":
        return 0
    if not apply:
        print("★書いていません★（実際に書くなら --apply）")
        return 0
    out = dict(detail)
    out["sections"] = got["sections"]
    # ★★モード・ゾーンの表が変わったら、それを前提に2AIが書いた3欄を「未確認」へ戻す★★（2026-11-10）
    #   ＝古い表のまま「立ち回りのコツ」が残らないように。新台経路の機種だけ（翌朝の STEP 0-K が書き直す）
    import derived_sections as _ds
    reverted = _ds.revert_if_basis_changed(detail, out, _ds._row(slug))
    if reverted:
        print("土台が変わったので未確認へ戻しました: " + "・".join(reverted))
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, p)
    # ★書いたあと読み直して確かめる★
    with open(p, encoding="utf-8") as f:
        again = json.load(f)
    if again["sections"] != got["sections"]:
        print("★書いた内容と読み直した内容が違います★")
        return 1
    print("書きました。★ページの作り直しを忘れないこと★"
          f"（build_machine_pages.py --legacy --slug {slug}）")
    return 0


def selftest() -> int:
    ok, cases = 0, []

    def t(name, cond):
        nonlocal ok
        cases.append(name)
        if cond:
            ok += 1
        print(("✅" if cond else "❌") + " " + name)

    BOX = {"title": _ba.MODE_TITLE, "body": ["ありません。"]}
    D = {"sections": [{"title": "天井・恩恵"}, {"title": "基本スペック"},
                      {"title": "当サイトの狙い目"}]}

    g = plan(D, BOX)
    t("★控えができたら、基本スペックの次に入れる★",
      g["action"] == "insert"
      and [s["title"] for s in g["sections"]][:3]
      == ["天井・恩恵", "基本スペック", _ba.MODE_TITLE])

    D2 = {"sections": D["sections"][:2] + [BOX] + D["sections"][2:]}
    t("　同じ中身なら変えない", plan(D2, BOX)["action"] == "keep")

    NEW = {"title": _ba.MODE_TITLE, "body": ["別の中身。"]}
    g2 = plan(D2, NEW)
    t("　中身が変わったら差し替える",
      g2["action"] == "update" and g2["sections"][2] == NEW)

    g3 = plan(D2, None)
    t("★★控えが使えなくなったら、節を消す★★"
      "／★これが無いと、古い「ありません」が残り続ける★",
      g3["action"] == "remove"
      and _ba.MODE_TITLE not in [s.get("title") for s in g3["sections"]])

    t("　もともと無くて控えも無ければ、何もしない",
      plan(D, None)["action"] == "keep")

    D3 = {"sections": [{"title": "天井・恩恵"}, {"title": "当サイトの狙い目"}]}
    g4 = plan(D3, BOX)
    t("　基本スペックが無い記事でも、決まった位置に入れる",
      g4["action"] == "insert"
      and [s["title"] for s in g4["sections"]][2] == _ba.MODE_TITLE)

    t("　記事の形が違えば断る", plan({"sections": "x"}, BOX)["action"] == "")

    # ★★ここから corpus_now★★（2026-09-02・Codexのレビュー37）
    #   ★直す前は plan() しか試しておらず、直した3件を1つも見ていなかった★
    import json as _js
    import tempfile as _tf
    import mode_ask as _ma
    import page_corpus as _pc

    _keep_work = _ma.WORK
    _ma.WORK = _tf.mkdtemp(prefix="mapply_")
    NANA = "https://nana-press.com/kaiseki/machine/644/"
    CHON = "https://chonborista.com/slot/sammy-slot/12345/"

    def _write(man):
        with open(os.path.join(_ma.WORK, "zzz_manifest.json"), "w",
                  encoding="utf-8", newline="\n") as f:
            _js.dump(man, f, ensure_ascii=False)

    _pn = _pc.manifest({NANA: "あ"}, True)
    _pc2 = _pc.manifest({CHON: "い"}, True)
    _all = _pc.manifest({NANA: "あ", CHON: "い"}, True)
    _good = {"manifest": _all, "roots": [NANA, CHON], "slug": "zzz",
             "per_root": {NANA: _pn, CHON: _pc2}}

    def _quick(cat, root, fetch, text_of, saved):
        # ★渡された記録が、そのサイトのものかを見る★
        urls = set(saved.get("urls") or [])
        return ("SAME", "") if urls == {_pc._norm(root)} else \
            ("CHANGED", f"顔ぶれが違います（{sorted(urls)}）")

    try:
        _write(_good)
        st, _c, _w = corpus_now("zzz", quick=_quick, fetch=lambda u: None,
                                text_of=lambda p2: "")
        t("★★サイトごとの記録と比べる（合体した記録では必ず"
          "「変わった」になる）★★", st == "VALID")

        # ★合体した記録を渡していた頃の姿★（対照実験）
        _bad = dict(_good)
        _bad["per_root"] = {NANA: _all, CHON: _all}
        _write(_bad)
        t("　合体した記録だと「変わった」になる（直す前の姿）",
          corpus_now("zzz", quick=_quick, fetch=lambda u: None,
                     text_of=lambda p2: "")[0] == "STALE")

        # ★★記録が無いのは「確認できない」★★（節を消さない）
        _write(_good)
        os.remove(os.path.join(_ma.WORK, "zzz_manifest.json"))
        t("★★記録が無いのは「確認できない」★★"
          "／★直す前は節が消えた（★当時の★後片づけは記録も消していた）★",
          corpus_now("zzz", quick=_quick, fetch=lambda u: None,
                     text_of=lambda p2: "")[0] == "UNREADABLE")

        # ★★一時的に読めないのも「確認できない」★★
        _write(_good)

        def _busy(cat, root, fetch, text_of, saved):
            return "UNREADABLE", "HTTP 503"

        t("★一時的に読めないのも「確認できない」★（節を消さない）",
          corpus_now("zzz", quick=_busy, fetch=lambda u: None,
                     text_of=lambda p2: "")[0] == "UNREADABLE")

        # ★★本体URLが空★★（1ページも確認せず古い控えを採るのを防ぐ）
        _write({"manifest": _all, "roots": [], "slug": "zzz", "per_root": {}})
        t("★★本体URLが空なら断る★★"
          "／★直す前は1ページも確認せず、古い控えを記事へ反映できた★",
          corpus_now("zzz", quick=_quick, fetch=lambda u: None,
                     text_of=lambda p2: "")[0] == "UNREADABLE")

        _write({"manifest": _all, "roots": [NANA, CHON], "slug": "zzz",
                "per_root": {NANA: _pn}})
        t("　サイトごとの記録がそろっていなければ断る",
          corpus_now("zzz", quick=_quick, fetch=lambda u: None,
                     text_of=lambda p2: "")[0] == "UNREADABLE")

        _write({"manifest": _all, "roots": [NANA], "slug": "別の機種",
                "per_root": {NANA: _pn}})
        t("　記録が別の機種のものなら断る",
          corpus_now("zzz", quick=_quick, fetch=lambda u: None,
                     text_of=lambda p2: "")[0] == "UNREADABLE")

        # ★証拠が変わったときだけ STALE★
        _write(_good)

        def _changed(cat, root, fetch, text_of, saved):
            return "CHANGED", "下位ページが増えました"

        t("　証拠が変わったときは STALE（節を消す）",
          corpus_now("zzz", quick=_changed, fetch=lambda u: None,
                     text_of=lambda p2: "")[0] == "STALE")

        # ★★後片づけ（--clean）のあとでも記事へ反映できる★★
        #   （2026-09-02・Codexのレビュー38）
        #   ★直す前は記録まで消していた★ので、
        #   「誤って節を消す」は直った代わりに
        #   ★記事へ永久に届かなくなった★（節を入れる・更新する・消すが全部不可）。
        #   ★私の試験はそこを見ていなかった★＝
        #   「記録が無ければ止まる」までしか試していなかった。
        _write(_good)
        with open(os.path.join(_ma.WORK, "zzz_corpus.txt"), "w",
                  encoding="utf-8") as _f:
            _f.write("本文の写し")
        _ma.clean("zzz")
        t("★後片づけで本文の写しは消える★",
          not os.path.isfile(os.path.join(_ma.WORK, "zzz_corpus.txt")))
        t("★★後片づけのあとでも記事へ反映できる★★"
          "／★記録まで消すと、節を入れる・更新する・消すが全部できなくなる★",
          corpus_now("zzz", quick=_quick, fetch=lambda u: None,
                     text_of=lambda p2: "")[0] == "VALID")
        # ★★記事への書き込みまで通す★★（2026-09-02・Codexのレビュー39の重箱2）
        #   ★「通し」と言うなら、記事が実際に変わるところまで見る★
        _keep_details = globals()["DETAILS"]
        _dtmp = _tf.mkdtemp(prefix="mdet_")
        globals()["DETAILS"] = _dtmp
        _keep_box = _ba.mode_box_for
        try:
            with open(os.path.join(_dtmp, "zzz.json"), "w",
                      encoding="utf-8", newline="\n") as _f:
                _js.dump({"sections": [{"title": "天井・恩恵"},
                                       {"title": "基本スペック"},
                                       {"title": "当サイトの狙い目"},
                                       {"title": "立ち回りのコツ", "body": ["古い表を前提に書いた文です。"]}]},
                         _f, ensure_ascii=False)
            _ba.mode_box_for = lambda s2, c2, grid_fp=None: BOX
            _keep_now = globals()["corpus_now"]
            globals()["corpus_now"] = lambda s2, **k: ("VALID", {"fp": "x"}, "")
            _keep_gpn = globals()["grid_pages_now"]
            globals()["grid_pages_now"] = lambda s2, c2: ("NONE", "", "")
            import derived_sections as _dsx
            _keep_row = _dsx._row
            _dsx._row = lambda s2: {"slug": s2, "publication_policy": "page-decision/v2"}
            try:
                code = run("zzz", True)
            finally:
                globals()["corpus_now"] = _keep_now
                globals()["grid_pages_now"] = _keep_gpn
                _dsx._row = _keep_row
            with open(os.path.join(_dtmp, "zzz.json"), encoding="utf-8") as _f:
                _after = _js.load(_f)
            t("★★後片づけのあと、記事に実際に節が入る★★"
              "／★ここまで見ないと「通し」とは言えない★",
              code == 0
              and [x["title"] for x in _after["sections"]][2] == _ba.MODE_TITLE)
            t("★★モード・ゾーンの表が変わったら、2AIが書いた「立ち回りのコツ」などを未確認へ戻す（新台経路）★★"
              "（直す前は古い表を前提にした文が残った）",
              _after["sections"][-1]["body"] == [_ba.PENDING_TEXT])
        finally:
            _ba.mode_box_for = _keep_box
            globals()["DETAILS"] = _keep_details
            _sh0 = __import__("shutil")
            _sh0.rmtree(_dtmp, ignore_errors=True)

        # ★★当たりやすいゲーム数の表（grid）★★（2026-12-08・Codex review358 の3・359 の2）
        import mode_verdict as _mvg
        import page_corpus as _pcx
        _keep_gv = _mvg.grid_verdict
        try:
            _mvg.grid_verdict = lambda s2, c2: ("HAS", {"fp": "F1", "pages_fp": {"https://a.example/1": _pcx._fp("本文A")}})
            t("★使ったページが同じなら表を入れてよい★",
              grid_pages_now("zzz", {}, fetch=lambda u: "本文A", text_of=lambda pg: pg)[0] == "VALID")
            t("★★使ったページの中身が変わったら表は入れない★★（quick_check は下位ページの書き換えを見ない）",
              grid_pages_now("zzz", {}, fetch=lambda u: "本文B", text_of=lambda pg: pg)[0] == "STALE")

            def _boom(u):
                raise OSError("503")
            t("★取れなければ「いま確かめられない」＝何も書かない★",
              grid_pages_now("zzz", {}, fetch=_boom, text_of=lambda pg: pg)[0] == "UNREADABLE")
            _mvg.grid_verdict = lambda s2, c2: ("UNKNOWN", "控えがありません")
            t("　控えが無ければ表は入れない",
              grid_pages_now("zzz", {}, fetch=_boom, text_of=lambda pg: pg)[0] == "NONE")
            _two = {"https://a.example/1": _pcx._fp("本文A"), "https://a.example/2": _pcx._fp("本文C")}
            _mvg.grid_verdict = lambda s2, c2: ("HAS", {"fp": "F1", "pages_fp": _two})

            def _mixed(u):
                if u.endswith("/2"):
                    raise OSError("503")
                return "変わった本文"
            t("★★1枚目が変わっていて2枚目が読めなければ「いま確かめられない」★★（Codex review360 の3＝取る順番で答えを変えない）",
              grid_pages_now("zzz", {}, fetch=_mixed, text_of=lambda pg: pg)[0] == "UNREADABLE")
            _mvg.grid_verdict = lambda s2, c2: ("NONE_CONFIRMED", {"fp": "F9", "pages_fp": {"https://a.example/1": _pcx._fp("本文A")}})
            t("★★「無い」の控えも使ったページを取り直す★★（Codex review360 の4）",
              grid_pages_now("zzz", {}, fetch=lambda u: "本文B", text_of=lambda pg: pg)[0] == "STALE"
              and grid_pages_now("zzz", {}, fetch=lambda u: "本文A", text_of=lambda pg: pg)[:3:2] == ("VALID_NONE", "F9"))
            # ★確かめた控えの指紋と違う控えなら、表を足さない★（Codex review360 の3）
            _keep_v = _mvg.verdict
            _mvg.verdict = lambda s2, kind, c2: (("HAS", {"table": {"headers": ["モード", "天井"], "rows": [["通常A", "600G"], ["天国", "100G"]]}})
                                                 if kind == "mode" else ("NONE_CONFIRMED", {}))
            _core = {"headers": ["G数", "通常A", "天国"], "rows": [["100G", "－", "天井"], ["200G", "◎", "－"]],
                     "scope": {"from": "AT・ボーナス終了後", "hit": "AT"}}
            _mvg.grid_verdict = lambda s2, c2: ("HAS", {"fp": "F2", "table": _core})
            try:
                def _n_grids(box):
                    return sum(1 for tb in (box or {}).get("tables") or [] if tb.get("role") == "grid")
                t("★★確かめた控えの指紋と、いまの控えが違えば表を足さない★★",
                  _n_grids(_ba.mode_box_for("zzz", {"fp": "x"}, grid_fp="F1")) == 0
                  and _n_grids(_ba.mode_box_for("zzz", {"fp": "x"}, grid_fp="F2")) == 1)
            finally:
                _mvg.verdict = _keep_v
        finally:
            _mvg.grid_verdict = _keep_gv

        # ★★確かめた結果を控える★★（写しの置き場で本物の関数を通す）
        _keep_ck = globals()["GRID_CHECKS"]
        _ckdir = _tf.mkdtemp(prefix="gck_")
        globals()["GRID_CHECKS"] = os.path.join(_ckdir, "grid_checks.json")
        try:
            note_grid_check("zzz", "VALID", "F1")
            note_grid_check("zzz", "UNREADABLE", "F1")
            with open(globals()["GRID_CHECKS"], encoding="utf-8") as _f:
                _ck = _js.load(_f)
            t("★★確かめた結果を控える（読めなかった回は控えない）★★",
              _ck["zzz"]["fp"] == "F1" and _ck["zzz"]["answer"] == "VALID")
            # ★証拠の集合が変わった日（節ごと消す）も、grid の控えを「変わった」と控える★（Codex review361 の1）
            _keep_read = _mv._read
            _keep_now3 = globals()["corpus_now"]
            _dtmp3 = _tf.mkdtemp(prefix="mdet3_")
            _keep_details3 = globals()["DETAILS"]
            try:
                globals()["DETAILS"] = _dtmp3
                with open(os.path.join(_dtmp3, "zzz.json"), "w", encoding="utf-8", newline="\n") as _f:
                    _js.dump({"sections": [{"title": "基本スペック"}]}, _f, ensure_ascii=False)
                _mv._read = lambda: {_mv._key("zzz", "grid"): {"fp": "F1", "state": "HAS"}}
                globals()["corpus_now"] = lambda s2, **k: ("STALE", None, "本体が変わった")
                run("zzz", False)
                with open(globals()["GRID_CHECKS"], encoding="utf-8") as _f:
                    _ck2 = _js.load(_f)
                t("★★証拠の集合が変わった日も、grid の控えを「変わった」と控える★★（表を消したのに済みと数えない）",
                  _ck2["zzz"]["answer"] == "STALE" and _ck2["zzz"]["fp"] == "F1")
                note_grid_check("zzz", "VALID", "F1")
                _keep_gpn3 = globals()["grid_pages_now"]
                globals()["corpus_now"] = lambda s2, **k: ("VALID", {"fp": "新しい証拠"}, "")
                globals()["grid_pages_now"] = lambda s2, c2: ("NONE", "親が決め直された", "F1")
                try:
                    run("zzz", False)
                finally:
                    globals()["grid_pages_now"] = _keep_gpn3
                with open(globals()["GRID_CHECKS"], encoding="utf-8") as _f:
                    _ck3 = _js.load(_f)
                t("★★証拠は同じでも古い grid が使えなくなった日も「変わった」と控える★★（Codex review362 の1）",
                  _ck3["zzz"]["answer"] == "STALE")
            finally:
                _mv._read = _keep_read
                globals()["corpus_now"] = _keep_now3
                globals()["DETAILS"] = _keep_details3
                os.remove(os.path.join(_dtmp3, "zzz.json"))
                os.rmdir(_dtmp3)
        finally:
            os.remove(globals()["GRID_CHECKS"])
            os.rmdir(_ckdir)
            globals()["GRID_CHECKS"] = _keep_ck

        # ★★grid が確かめられない日は、記事を1文字も触らない★★
        _dtmp2 = _tf.mkdtemp(prefix="mdet2_")
        _keep_details2 = globals()["DETAILS"]
        globals()["DETAILS"] = _dtmp2
        _keep_now2 = globals()["corpus_now"]
        _keep_gpn2 = globals()["grid_pages_now"]
        try:
            _p2 = os.path.join(_dtmp2, "zzz.json")
            with open(_p2, "w", encoding="utf-8", newline="\n") as _f:
                _js.dump({"sections": [{"title": "基本スペック"}]}, _f, ensure_ascii=False)
            with open(_p2, encoding="utf-8") as _f:
                _before = _f.read()
            globals()["corpus_now"] = lambda s2, **k: ("VALID", {"fp": "x"}, "")
            globals()["grid_pages_now"] = lambda s2, c2: ("UNREADABLE", "503", "sha256:x")
            _code2 = run("zzz", True)
            with open(_p2, encoding="utf-8") as _f:
                _after2 = _f.read()
            t("★★grid の使ったページが読めない日は、記事を1文字も触らない★★（古い表を消さない・新しい表も入れない）",
              _code2 == 1 and _after2 == _before)
        finally:
            globals()["corpus_now"] = _keep_now2
            globals()["grid_pages_now"] = _keep_gpn2
            globals()["DETAILS"] = _keep_details2
            _sh0.rmtree(_dtmp2, ignore_errors=True)

        _ma.purge("zzz")
        t("　記録ごと消す操作は別にある（普段は使わない）",
          corpus_now("zzz", quick=_quick, fetch=lambda u: None,
                     text_of=lambda p2: "")[0] == "UNREADABLE")
    finally:
        import shutil as _sh
        _sh.rmtree(_ma.WORK, ignore_errors=True)
        _ma.WORK = _keep_work

    print(f"\n{ok}/{len(cases)} 合格")
    return 0 if ok == len(cases) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        description="控えた判断を記事に書き込む（★1機種ずつ★）")
    ap.add_argument("--slug")
    ap.add_argument("--apply", action="store_true",
                    help="実際に書く（★既定は書かない★）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        raise SystemExit(selftest())
    if not a.slug:
        print("★--slug が要ります★（★どこへ書くかを必ず言わせる★・罠㉛）")
        raise SystemExit(1)
    raise SystemExit(run(a.slug, a.apply))
